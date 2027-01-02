"""Loads from a motion become stress cases (SIMULATION_DYNAMICS.md 4.4).

A `simulate("motion")` answer keeps, for each joint, the two worst instants
of the run (`worst`): the largest force through the joint (`force`) and the
largest load about its axis (`load`), each with the whole reaction (the force
the fixed part puts on the moving one, in N, and its moment about the joint's
origin, in N*m), where both parts were turned, and the pose. This module turns
one of them into the arguments `simulate("stress")` takes, on either part, IN
THAT PART'S AS-BUILT FRAME, because `stress` analyses the body as built.

    load_case(motion_answer, joint, side="moving" | "fixed",
              instant="force" | "load", faces=None, body=None, fixed=None,
              moment=False)

PURE: no FreeCAD, no kernel and no model; a dict in, a dict out.

WHAT `stress` NEEDS, and what is the caller's: `stress(body, fixed, loads=[{faces,
force_n}], gravity)`. The force is computed here. Which FACES carry it (the
bore or the boss at the joint), which body of the part, and which faces hold
the part still are the caller's (a selector each: `pick.py`); nothing here
guesses a face. Until they are given the case says so and is not `ready`.

WHAT IT CANNOT CARRY, said in every case:
* the joint's MOMENT about its origin: `stress` takes forces on faces and no
  moment (not built there). The part along the joint's axis is the drive's
  torque (carried by whatever drives it, a horn or a key), the part across it
  goes through the bearing; a bore carries it as uneven pressure along its
  length. It is given, split along and across the axis, so the caller can put
  it on as a couple of two face forces or know what was left out.
* the part's OWN inertia at that instant: the force at the joint holds
  everything outboard, its inertia included, but `stress` puts only gravity
  on the analysed body.
* gravity's direction: `stress`'s `gravity` acts along the as-built -Z. When
  the part is turned at that instant, gravity in its frame is not -Z, and the
  case says by how much (`gravity` is set true only when the part is turned
  under `LEVEL_DEG`).
"""
import math

#: A part turned by less than this at the instant is taken as level for its
#: own weight. Degrees.
LEVEL_DEG = 0.5


def _t(R, v):
    """R^T v: a world vector in the frame R turns to the world."""
    return [sum(R[i][k] * v[i] for i in range(3)) for k in range(3)]


def _norm(v):
    return math.sqrt(sum(x * x for x in v))


def _turned_deg(R):
    trace = R[0][0] + R[1][1] + R[2][2]
    return math.degrees(math.acos(max(-1.0, min(1.0, (trace - 1) / 2))))


def _r(v, places=6):
    return round(float(v), places) + 0.0


def load_case(motion_answer, joint, side="moving", instant="force", faces=None,
              body=None, fixed=None, moment=False):
    """`moment=True` also puts the joint's moment on the load, in the shape the
    FEM session proposed (`moment_nmm`, N*mm, `about_mm`, the joint's origin in
    the part's frame); `stress` reads that as NOT MEASURED until it carries
    moments, so it is off by default."""
    if side not in ("moving", "fixed"):
        raise ValueError("`side` is \"moving\" (the part the joint turns) or \"fixed\"")
    if instant not in ("force", "load"):
        raise ValueError("`instant` is \"force\" (the largest force through the joint) "
                         "or \"load\" (the largest load about its axis)")
    rows = [r for r in motion_answer.get("joints", []) if r.get("joint") == joint]
    if not rows:
        names = sorted({r.get("joint") for r in motion_answer.get("joints", [])})
        raise ValueError(f"the motion has no joint {joint!r}; it has {names}")
    row = rows[0]
    snap = (row.get("worst") or {}).get(instant)
    if snap is None:
        raise ValueError(f"the motion kept no `{instant}` instant for {joint!r}")
    part = row[side]
    R = snap["R_moving"] if side == "moving" else snap["R_fixed"]
    at = snap["at_moving_mm"] if side == "moving" else snap["at_fixed_mm"]
    sign = 1.0 if side == "moving" else -1.0
    f = [sign * x for x in snap["force_world_n"]]
    mom = [sign * x for x in snap["moment_world_nm"]]
    f_b, m_b = _t(R, f), _t(R, mom)
    origin = _t(R, [snap["origin_world_mm"][i] - at[i] for i in range(3)])
    axis = _t(R, snap["axis_world"])
    along = sum(m_b[i] * axis[i] for i in range(3))
    across = [m_b[i] - along * axis[i] for i in range(3)]
    gravity = _t(R, [0.0, 0.0, -1.0])
    turned = _turned_deg(R)
    usual = "gravity_mps2" not in motion_answer         # (`stress` knows 9.80665 down and no other)
    level = turned < LEVEL_DEG and usual
    missing = [what for what, v in (("faces", faces), ("body", body), ("fixed", fixed))
               if v in (None, "", [])]
    load = {"faces": faces or "<the caller's selector: the faces of the part at the "
                              "joint that carry it (its bore or boss)>",
            "force_n": [_r(x) for x in f_b]}
    if moment:
        load["moment_nmm"] = [_r(x * 1e3, 4) for x in m_b]
        load["about_mm"] = [_r(x, 4) for x in origin]
    args = {"body": body or f"<a body of {part}>",
            "fixed": fixed or f"<the caller's selector: the faces that hold {part} still>",
            "loads": [load], "gravity": level}
    not_carried = [] if moment else [
        f"the moment at the joint: {abs(along):.4g} N*m along its axis (the drive's "
        f"torque) and {_norm(across):.4g} N*m across it (through the bearing), about "
        f"its origin; `stress` takes no moment, so it is left out unless put on as a "
        f"couple of face forces"]
    not_carried += [
        f"{part}'s own inertia at t = {snap['t_s']:g} s (the joint's force holds "
        f"everything outboard, inertia included; `stress` adds only gravity)"]
    if not usual:
        not_carried.append(
            f"{part}'s own weight: gravity in this run was not 9.80665 m/s2 down, which is the only one "
            f"`stress` has, so `gravity` is left false; put the weight on as a load if it matters")
    elif not level:
        not_carried.append(
            f"{part} is turned {turned:.3g} deg at that instant, so its weight acts "
            f"along {[_r(x, 4) for x in gravity]} in its as-built frame, not -Z: "
            f"`gravity` is left false; put the weight on as a load if it matters")
    why = ("the largest force through the joint" if instant == "force"
           else "the largest load about its axis")
    out = {"joint": joint, "side": side, "part": part, "t_s": _r(snap["t_s"], 5),
           "instant": instant, "why": why,
           "pose": {k: _r(v, 4) for k, v in snap["pose"].items()},
           "frame": f"{part} as built (the frame `stress` analyses it in)",
           "force_n": [_r(x) for x in f_b], "force_magnitude_n": _r(_norm(f_b)),
           "moment_nm": [_r(x) for x in m_b], "moment_along_axis_nm": _r(along),
           "moment_across_axis_nm": _r(_norm(across)),
           "origin_mm": [_r(x, 4) for x in origin],
           "axis": [_r(x, 6) for x in axis], "turned_deg": _r(turned, 4),
           "gravity_direction": [_r(x, 6) for x in gravity],
           "stress_args": args, "missing": missing, "ready": not missing,
           "not_carried": not_carried}
    out["summary"] = (
        f"{joint} at t = {snap['t_s']:g} s ({why}): {part} takes "
        f"{_norm(f_b):.4g} N at the joint, {[_r(x, 4) for x in f_b]} in its as-built "
        f"frame" + ("" if not missing else
                    f"; the caller still names {', '.join(missing)} for `stress`"))
    return out
