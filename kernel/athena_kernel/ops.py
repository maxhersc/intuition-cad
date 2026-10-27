"""The catalog's operations.

One function per catalog action, with the action's own slot names as its
keyword arguments. `fusion_actions.render` turns a validated action into a
single call here, so nothing the builder writes becomes code.

EVERY OPERATION CHECKS ITS OWN OUTCOME AND RAISES. The harness stops a batch
at the first operation that did not do what it said, and that is worth
exactly as much as these guards. Three are mandatory on this kernel, each for
a failure it was measured to make silently (CAD_BACKEND.md, section 9):

  * a shell must remove material: an impossible wall returns the solid
    unchanged and raises nothing;
  * a fillet or chamfer must return a VALID solid no bigger than the one it
    was given: an oversize radius returns an invalid shape and raises nothing;
  * every size is read from the exact bounding box.

A raise leaves the document exactly as it was: the server runs each script in
a transaction and aborts it.
"""
import math
import re

import Part

from . import helpers, model, pick, surface
from .assembly import (hinge, joint, joint_limit, make_component,  # noqa: F401
                       pin_socket, unfile_component)
from .gears import (assemble_gears, gear_train, motion_link,  # noqa: F401
                    spur_gear, stack_gear)
from .helpers import V
from .model import KernelError
from .surface import (angled_cut, emboss_text, flute_band,  # noqa: F401
                      perforate_surface, radial_ribs)

MAX_DELETE_BODIES = 64


# ── shared ──────────────────────────────────────────────────────────────────

def _split(value):
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value).split(",") if p.strip()]


def _points(value, who):
    """An outline given as a list of tuples, or as `x,y; x,y,bulge; ...`."""
    if isinstance(value, str):
        value = [[n.strip() for n in group.split(",")]
                 for group in value.split(";") if group.strip()]
    try:
        return [tuple(float(n) for n in point) for point in value]
    except (TypeError, ValueError):
        raise KernelError(
            f"{who}: give the points as `x,y; x,y; ...` in mm, or as a list "
            f"of (x, y) pairs") from None


def _need_solid(shape, what):
    if shape is None or shape.isNull() or not shape.isValid():
        raise KernelError(f"{what} produced an invalid solid")
    if len(shape.Solids) < 1:
        raise KernelError(f"{what} produced no solid")
    return shape


def _exts(shape):
    b = model.bbox(shape)
    return (b.XLength, b.YLength, b.ZLength)


def _zr(shape):
    b = model.bbox(shape)
    return b.ZMin, b.ZMax


# ── setup ───────────────────────────────────────────────────────────────────

def user_parameters(names, values_mm):
    """Create or update named parameters (mm)."""
    wanted, values = _split(names), _split(values_mm)
    if len(wanted) != len(values):
        raise KernelError(f"{len(wanted)} names but {len(values)} values")
    m = model.meta()
    for name, value in zip(wanted, values):
        m["params"][name] = {"value_mm": float(value),
                             "expression": f"{float(value):g} mm",
                             "unit": "mm", "comment": ""}
    model.set_meta(m)
    back = model.meta()["params"]
    for name, value in zip(wanted, values):
        got = back.get(name, {}).get("value_mm")
        print(f"{name} = {value} mm (reads back {got:.4g})")
        if got is None or abs(got - float(value)) > 1e-9:
            raise KernelError(
                f"parameter {name} was set to {value} mm and reads back "
                f"{got!r}")


# ── body makers ─────────────────────────────────────────────────────────────

def revolve_profile(body_name, rim_dia_mm, foot_dia_mm, height_mm,
                    base_z_mm=0.0):
    """A tapered solid of revolution: foot at base_z, rim above it."""
    lo, hi = float(base_z_mm), float(base_z_mm) + height_mm
    r_foot, r_rim = foot_dia_mm / 2.0, rim_dia_mm / 2.0
    face = helpers.face_xz([(0.0, lo), (r_foot, lo), (r_rim, hi), (0.0, hi)],
                           "revolve_profile")
    solid = _need_solid(face.revolve(V(0, 0, 0), V(0, 0, 1), 360),
                        "the revolve")
    want = math.pi / 3.0 * height_mm * (
        r_foot * r_foot + r_foot * r_rim + r_rim * r_rim)
    if abs(solid.Volume - want) > 1e-3 * want:
        raise KernelError(
            f"{body_name} weighs {solid.Volume:.1f} mm3 where a frustum "
            f"Ø{foot_dia_mm:g} to Ø{rim_dia_mm:g} over {height_mm:g} mm weighs "
            f"{want:.1f}: the revolve did not build the profile it was given")
    z_lo, z_hi = _zr(solid)
    if abs(z_lo - lo) > 0.05 or abs(z_hi - hi) > 0.05:
        raise KernelError(
            f"{body_name} was asked to stand z {lo:.1f}..{hi:.1f} mm and "
            f"landed z {z_lo:.1f}..{z_hi:.1f} mm")
    model.add_body(body_name, solid)
    model.log("RevolveFeature", body=body_name)
    print(f"{body_name} volume {solid.Volume:.1f} mm3, "
          f"z {z_lo:.1f}..{z_hi:.1f} mm")


def extrude_rectangle(body_name, length_mm, width_mm, height_mm,
                      corner_r_mm=0.0, base_z_mm=0.0, center_x_mm=0.0,
                      center_y_mm=0.0, operation="new"):
    """A rectangular block, optionally with its four vertical corners rounded.

    `join` and `cut` add it to, or take it out of, the existing body named
    *body_name* in one operation — not a tool body and a combine.
    """
    target = model.find_body(body_name) if operation != "new" else None
    if operation != "new" and target is None:
        raise KernelError(
            f"no body named {body_name!r} to {operation} this block into. "
            f"The design holds {model.body_names()}")
    hx, hy = length_mm / 2.0, width_mm / 2.0
    cx, cy, r = float(center_x_mm), float(center_y_mm), float(corner_r_mm)
    if r < 0:
        raise KernelError(f"corner_r_mm {corner_r_mm} cannot be negative")
    if r > 0 and r >= min(hx, hy):
        raise KernelError(
            f"corner_r_mm {corner_r_mm} does not fit a "
            f"{length_mm}x{width_mm} rectangle: the radius must be under "
            f"half the shorter side ({min(hx, hy):.1f} mm), and "
            f"EDGE_TREATMENT asks for "
            f"{0.05 * min(length_mm, width_mm):.1f}-"
            f"{0.12 * min(length_mm, width_mm):.1f} mm here")
    corners = [(cx - hx, cy - hy), (cx + hx, cy - hy),
               (cx + hx, cy + hy), (cx - hx, cy + hy)]
    outline = helpers.round_loop(corners, r, "extrude_rectangle") if r > 0 else corners
    face = helpers.face_xy(outline, float(base_z_mm), "extrude_rectangle")
    solid = _need_solid(face.extrude(V(0, 0, height_mm)), "the extrude")
    want = (length_mm * width_mm - (4.0 - math.pi) * r * r) * height_mm
    if abs(solid.Volume - want) > 1e-3 * want:
        raise KernelError(
            f"{body_name} weighs {solid.Volume:.1f} mm3 where a "
            f"{length_mm:g} x {width_mm:g} x {height_mm:g} block with corner "
            f"R{r:g} weighs {want:.1f}")
    b = model.bbox(solid)
    if (abs(b.ZMin - base_z_mm) > 0.05
            or abs(b.ZMax - (base_z_mm + height_mm)) > 0.05):
        raise KernelError(
            f"{body_name} was asked to stand z {base_z_mm}.."
            f"{base_z_mm + height_mm:.1f} mm and landed z {b.ZMin:.1f}.."
            f"{b.ZMax:.1f} mm")
    if (abs(b.XMin - (cx - hx)) > 0.05 or abs(b.XMax - (cx + hx)) > 0.05
            or abs(b.YMin - (cy - hy)) > 0.05 or abs(b.YMax - (cy + hy)) > 0.05):
        raise KernelError(
            f"{body_name} was asked for x {cx - hx:.1f}..{cx + hx:.1f}, "
            f"y {cy - hy:.1f}..{cy + hy:.1f} mm and landed x {b.XMin:.1f}.."
            f"{b.XMax:.1f}, y {b.YMin:.1f}..{b.YMax:.1f} mm")
    if target is not None:
        _block_into(target, body_name, solid, operation, b)
        return
    model.add_body(body_name, solid)
    model.log("ExtrudeFeature", body=body_name)
    print(f"{body_name} volume {solid.Volume:.1f} mm3, "
          f"{b.XLength:.1f} x {b.YLength:.1f} mm footprint, "
          f"corner R{corner_r_mm}, x {b.XMin:.1f}..{b.XMax:.1f}, "
          f"y {b.YMin:.1f}..{b.YMax:.1f}, z {b.ZMin:.1f}..{b.ZMax:.1f} mm")


def _block_into(target, body_name, block, operation, b):
    """Join *block* onto, or cut it out of, *target*: the checks `rod` makes.

    The same sentences as the Fusion templates' `_into`, so a builder reads
    one refusal whichever CAD it is building in."""
    shape = model.shape_of(target)
    before = shape.Volume
    result = helpers.one_solid(shape.fuse(block) if operation == "join"
                               else shape.cut(block))
    _need_solid(result, f"the block {operation}")
    moved, full = result.Volume - before, block.Volume
    tb = model.bbox(shape)
    span = (f"{body_name} spans x {tb.XMin:.1f}..{tb.XMax:.1f}, y "
            f"{tb.YMin:.1f}..{tb.YMax:.1f}, z {tb.ZMin:.1f}..{tb.ZMax:.1f} mm")
    print(f"{operation} on {body_name}: volume {before:.1f} -> "
          f"{result.Volume:.1f} mm3 (the shape alone is {full:.1f}), x "
          f"{b.XMin:.1f}..{b.XMax:.1f}, y {b.YMin:.1f}..{b.YMax:.1f}, z "
          f"{b.ZMin:.1f}..{b.ZMax:.1f} mm")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the {operation} left {body_name!r} in "
            f"{len(result.Solids)} pieces. A join that does not overlap the "
            f"body leaves the shape loose; a cut right across it severs it. "
            f"{span}")
    if operation == "cut" and not 1e-6 < -moved <= full * 1.001:
        raise KernelError(
            f"the cut removed nothing: the shape does not overlap "
            f"{body_name!r}. {span}")
    if operation == "join" and not 1e-6 < moved:
        raise KernelError(
            f"the join added nothing: the shape lies wholly inside "
            f"{body_name!r} already. {span}")
    if operation == "join" and moved >= 0.999 * full:
        raise KernelError(
            f"the join added the whole shape ({moved:.1f} mm3): it only "
            f"touches {body_name!r}, so the two share no material. Run it "
            f"INTO the body. {span}")
    model.set_shape(target, result)
    model.log("JoinFeature" if operation == "join" else "CutFeature",
              base="Extrude", body=body_name)


# ── hollowing ───────────────────────────────────────────────────────────────

def _shell_direct(shape, face, wall, up):
    """The kernel's own shell: remove *face* (or each of a list) and thicken
    inward."""
    return shape.makeThickness(face if isinstance(face, list) else [face],
                               -wall, 1e-3)


def _shell_resolved(shape, face, wall, up):
    """The same shell with the kernel resolving where offset faces cross.

    Measured on FreeCAD 1.1.4: a tapered tumbler with a raised band round its
    foot fails the plain shell ("command not done") and builds a valid one
    this way. Slower, so it is the second thing tried rather than the first.
    """
    return shape.makeThickness(face if isinstance(face, list) else [face],
                               -wall, 1e-3, True)


def _shell_by_offset(shape, face, wall, up):
    """Fallback hollowing: offset the whole solid inward and cut it out,
    carried through the open face so the cavity is open."""
    inner = shape.makeOffsetShape(-wall, 1e-3, fill=False)
    if inner.isNull() or not inner.Solids:
        raise KernelError("the inward offset produced nothing")
    cap = helpers.cap_face(inner, "top" if up > 0 else "bottom")
    cutter = inner
    if cap is not None:
        cutter = inner.fuse(cap.extrude(V(0, 0, up * (wall + 1.0))))
    return shape.cut(cutter)


def shell_body(body_name, wall_mm, open_face=None, open_faces=None):
    """Hollow a solid, removing a face so the cavity is OPEN: a flat `top` or
    `bottom` cap, or any faces a selector picks (`open_faces`)."""
    if (open_face is None) == (open_faces is None):
        raise KernelError(
            "give the face to remove either as open_face (top or bottom) or "
            "as open_faces (a selector such as faces(normal=\"+x\")), and "
            "not both")
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    before = shape.Volume
    ext = _exts(shape)
    if open_faces is not None:
        sel = pick.resolve(shape, open_faces, "faces", obj, "open_faces")
        face = sel.items()
        open_face = sel.describe()
        up = 0.0
        if 2.0 * wall_mm >= min(ext) - 0.01:
            raise KernelError(
                f"a {wall_mm} mm wall leaves no cavity in {body_name!r}: its "
                f"thinnest side is {min(ext):.1f} mm and a shell needs more "
                f"than two walls across it. Make the body thicker than two "
                f"walls, or use a thinner wall — resending this cannot "
                f"succeed")
    else:
        if (wall_mm >= ext[2] - 0.01
                or 2.0 * wall_mm >= min(ext[0], ext[1]) - 0.01):
            raise KernelError(
                f"a {wall_mm} mm wall leaves no cavity in {body_name!r}: it "
                f"is {ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm, and "
                f"shelling it open at the {open_face} needs more than one "
                f"wall of height and more than two walls of width. Make the "
                f"body thicker than its wall, or use a thinner wall — "
                f"resending this cannot succeed")
        up = 1.0 if open_face == "top" else -1.0
        face = helpers.cap_face(shape, open_face)
        if face is None:
            raise KernelError(
                f"{body_name!r} has no flat {open_face} face to remove — it "
                f"cannot be opened that way. Give it a flat cap first, or "
                f"open the other end")

    def checked(result, how):
        """*result* if it is the hollowed body it should be, else the reason
        it is not. Every one of these is a way the kernel returns something
        without raising."""
        if result is None or result.isNull():
            return None, "the kernel returned nothing"
        if result.Volume >= before - 1e-6:
            return None, ("the shell removed no material — nothing was "
                          "hollowed, and a sealed body holds nothing and "
                          "cannot be printed")
        if not result.isValid():
            return None, f"the shell left {body_name!r} as an invalid solid"
        if len(result.Solids) != 1:
            return None, (f"the shell split {body_name!r} into "
                          f"{len(result.Solids)} pieces — the face it removed "
                          f"was a side, not a cap")
        got = _exts(result)
        if any(abs(a - b) >= 0.05 for a, b in zip(got, ext)):
            return None, (
                f"the shell changed the OUTSIDE of {body_name!r}: "
                f"{ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm became "
                f"{got[0]:.1f} x {got[1]:.1f} x {got[2]:.1f}. A shell only "
                f"removes the inside")
        return result, how

    result, why = None, ""
    attempts = (("shell", _shell_direct),
                ("shell, crossings resolved", _shell_resolved),
                ("offset cut", _shell_by_offset))
    if open_faces is not None:
        attempts = attempts[:2]       # the offset cut is for a flat cap only
    for how, attempt in attempts:
        try:
            result, why = checked(attempt(shape, face, float(wall_mm), up), how)
        except Exception as exc:
            result, why = None, str(exc)[:120]
        if result is not None:
            break
        print(f"{how} did not work: {why}")
    if (result is None and open_faces is None
            and helpers.open_cavity_at_cap(shape, face, up)):
        raise KernelError(
            f"{body_name!r} is already hollow: its {open_face} is a rim round "
            f"an open cavity, so it has been shelled once and a second shell "
            f"has nothing to remove. Do not repeat this step — it is built. "
            f"Go on to the next step of the plan; to change the wall, "
            f"rewind to before the shell")
    if result is None:
        raise KernelError(
            f"the kernel could not hollow {body_name!r} at a {wall_mm} mm "
            f"wall: {why}. Build the cavity as its own solid instead — the "
            f"same profile, one wall smaller, starting one wall above the "
            f"base — and remove it with `combine` operation cut, or "
            f"`clear_void` for a round cavity")
    print(f"shelled {body_name!r} wall {wall_mm} mm, "
          f"volume {before:.1f} -> {result.Volume:.1f} mm3 ({why})")
    model.set_shape(obj, result)
    model.log("ShellFeature", body=body_name, wall_mm=float(wall_mm))


# ── finishing ───────────────────────────────────────────────────────────────

#: (document, body) -> the solid before its first edge break, every break made
#: since, and what the solid looked like after the last one. In memory only,
#: and trusted only while the body still IS that last result: a script that
#: was rolled back, a cut made since, a new document or a restarted kernel all
#: fail the comparison, and the record is then dropped rather than used.
_FINISHES = {}


def _look(shape):
    """Enough of a solid to tell whether it is still the one last recorded."""
    box = shape.BoundBox
    return (round(shape.Volume, 3), round(shape.Area, 3), len(shape.Faces),
            len(shape.Edges), round(box.XMin, 3), round(box.YMin, 3),
            round(box.ZMin, 3), round(box.XMax, 3), round(box.YMax, 3),
            round(box.ZMax, 3))


def _break(shape, kind, size, picked):
    out = (shape.makeFillet(float(size), picked) if kind == "fillet"
           else shape.makeChamfer(float(size), picked))
    if out.isNull() or not out.isValid() or len(out.Solids) != 1:
        raise KernelError("invalid solid")
    return out


#: Fractions of a refused size tried, largest first, to name one that takes.
_SMALLER = (0.8, 0.6, 0.45, 0.3, 0.15)


def _largest_that_takes(shape, kind, size, picked):
    """The largest smaller size, to 0.1 mm, that breaks every picked edge.

    A refusal that only says "use a smaller radius" leaves the builder to
    guess: on a 1.8 mm [enclosure] wall it guessed 0.9 after 1.0, failed
    again, and the step was set aside with every edge sharp. The size that
    fits is a fact the kernel can find in a few tries, so it says it.
    """
    tried = []
    for f in _SMALLER:
        cand = round(math.floor(size * f * 10.0) / 10.0, 1)
        if cand < 0.1 or cand >= size or cand in tried:
            continue
        tried.append(cand)
        try:
            _break(shape, kind, cand, picked)
        except Exception:
            continue
        return cand, tried
    return None, tried


def _corners_first(record, kind, size, where):
    """The body with THIS pass made first and its earlier passes after it.

    The kernel rounds a vertical corner before the loop it ends on and never
    after. A plan asks for them in either order, and the only remedy used to
    be the builder rebuilding the body by hand: 20261002_145745 deleted and
    rebuilt its whole part four times over one fillet. The earlier passes are
    re-picked on the new solid by their own `where`, so the result is what
    the right order would have made. None when any pass fails.
    """
    shape = record["base"]
    for kind_, size_, where_ in [(kind, size, where)] + record["passes"]:
        if where_ not in helpers.EDGE_CHOICES:
            return None          # a selector is read against ONE solid only
        picked, _ = helpers.pick_edges(shape, where_)
        if not picked:
            return None
        try:
            shape = _break(shape, kind_, size_, picked)
        except Exception:
            # An earlier pass may itself have skipped a loop it could not
            # take; re-applying it skips the same loop.
            saved = _loops_that_take(shape, kind_, size_, picked)
            if saved is None:
                return None
            shape = saved[0]
    return shape


def _edge_loops(edges):
    """*edges* grouped into runs that share end points."""
    def ends(edge):
        return {(round(v.Point.x, 4), round(v.Point.y, 4), round(v.Point.z, 4))
                for v in edge.Vertexes}
    groups = []
    for edge in edges:
        points, mine = ends(edge), [edge]
        for group in [g for g in groups if g[0] & points]:
            points |= group[0]
            mine += group[1]
            groups.remove(group)
        groups.append((points, mine))
    return [members for _points, members in groups]


def _loops_that_take(shape, kind, size, picked):
    """(result, skipped loops) with every loop that CAN be broken, broken.

    A `where` selects by position, so "top" on a lid with a 0.3 mm label
    recess is the lid's rim AND the recess's: the recess cannot take a 0.5 mm
    round, and the whole pass used to fail for it. None when nothing can be
    saved — a single loop, or no loop that works on its own.
    """
    loops = _edge_loops(picked)
    if len(loops) < 2:
        return None
    good, bad = [], []
    for loop in loops:
        try:
            _break(shape, kind, size, loop)
            good.append(loop)
        except Exception:
            bad.append(loop)
    if not good or not bad:
        return None
    try:
        return _break(shape, kind, size, [e for loop in good for e in loop]), bad
    except Exception:
        return None


def _finish(body_name, size, where, kind, edges=None):
    """Shared body of fillet_edges and chamfer_edges.

    *edges* is a selector (pick.py) and replaces *where*: the edges are what
    it matches NOW, and a selector that matches nothing is a refusal.
    """
    word = "fillet" if kind == "fillet" else "chamfer"
    done = "filleted" if kind == "fillet" else "chamfered"
    label = "radius" if kind == "fillet" else "distance"
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    if edges is not None:
        sel = pick.resolve(shape, edges, "edges", obj, "edges")
        every = sel.items()
        # An edge where two faces already meet smoothly is the seam of a round
        # that is there: there is nothing to break, and it would fail the pass.
        picked = [e for e in every
                  if not helpers._smooth(e, shape.ancestorsOfType(e, Part.Face))]
        desc = sel.describe()
        where = edges
        if not picked:
            print(f"already round: the {len(every)} edge(s) {edges!r} selects "
                  f"on {body_name!r} ({desc}) are seams where two faces "
                  f"already meet smoothly — nothing was {done}, and there is "
                  f"nothing to {word}. This step is done.")
            return
        if len(picked) < len(every):
            desc += (f" ({len(every) - len(picked)} already round, left "
                     f"alone)")
    else:
        picked, desc = helpers.pick_edges(shape, where)
    if not picked:
        # ALREADY ROUND IS NOT A FAILURE. When every edge the selection names
        # is the seam of a round already there (an `[enclosure]` box's
        # corners), there is nothing to break and the step's intent stands
        # built: say so, change nothing, and let the build go on.
        smooth, smooth_desc = helpers.pick_edges(shape, where, include_smooth=True)
        if smooth:
            print(f"already round: the {len(smooth)} edge(s) where={where!r} "
                  f"selects on {body_name!r} ({smooth_desc}) are seams where "
                  f"two faces already meet smoothly — nothing was {done}, and "
                  f"there is nothing to {word}. This step is done.")
            return
        raise KernelError(
            f"no edges matched where={where!r} ({desc}) on {body_name!r} — "
            f"nothing was {done}. The body has "
            f"{len(helpers._real_edges(shape))} edges in total")
    faces_before = len(shape.Faces)
    ext_before = _exts(shape)
    key = (model.doc().Name, body_name)
    record = _FINISHES.get(key)
    if record is not None and record["after"] != _look(shape):
        record = None
    passes = (record["passes"] if record else []) + [(kind, float(size), where)]
    base = record["base"] if record else shape
    note = ""
    try:
        result = _break(shape, kind, size, picked)
    except Exception as exc:
        result = None
        # Measured on FreeCAD 1.1.4: vertical corners round cleanly BEFORE the
        # base loop and fail after it, because each corner edge then ends on a
        # round the kernel cannot carry a second round across.
        if where in ("vertical", "outer_vertical") and record:
            result = _corners_first(record, kind, size, where)
            if result is not None:
                passes = [(kind, float(size), where)] + record["passes"]
                note = (f". Done FIRST, with the {len(record['passes'])} "
                        f"earlier edge pass(es) on {body_name!r} re-applied "
                        f"after it: the kernel rounds a corner before the "
                        f"loop it ends on.")
        if result is None:
            saved = _loops_that_take(shape, kind, size, picked)
            if saved is not None:
                result, skipped = saved
                left = sum(len(loop) for loop in skipped)
                boxes = "; ".join(
                    "x %.1f..%.1f y %.1f..%.1f z %.1f..%.1f" % (
                        min(e.BoundBox.XMin for e in loop),
                        max(e.BoundBox.XMax for e in loop),
                        min(e.BoundBox.YMin for e in loop),
                        max(e.BoundBox.YMax for e in loop),
                        min(e.BoundBox.ZMin for e in loop),
                        max(e.BoundBox.ZMax for e in loop))
                    for loop in skipped[:3])
                note = (f". LEFT SHARP: {left} of the {len(picked)} edges "
                        f"could not take {size} mm and were skipped — the "
                        f"loop(s) at {boxes}. A recess shallower than the "
                        f"{label}, usually; break those at a smaller {label} "
                        f"if they matter.")
                picked = [e for e in picked
                          if not any(e.isSame(s) for loop in skipped for s in loop)]
        if result is None:
            order = ""
            if where in ("vertical", "outer_vertical") and any(
                    kind_ in str(e.get("entity_type", ""))
                    and e.get("body") == body_name
                    for e in model.timeline() for kind_ in ("Fillet", "Chamfer")):
                order = (f" {body_name!r} already has broken edges and the "
                         f"kernel could not redo them in the order it needs "
                         f"(vertical corners FIRST, then the top or base "
                         f"loop) because the body has changed since. Leave "
                         f"these corners sharp, or rebuild the body and "
                         f"break its vertical corners before anything else.")
            fits = ""
            if not order:
                best, tried = _largest_that_takes(shape, kind, float(size), picked)
                fits = (f" {best} mm DOES take all {len(picked)} of them: "
                        f"resend this step with {label} {best}."
                        if best is not None else
                        f" Nor does any smaller {label} tried "
                        f"({', '.join(f'{t} mm' for t in tried)}): narrow "
                        f"`where`, or leave these edges sharp.")
            raise KernelError(
                f"the kernel could not {word} {len(picked)} edges of "
                f"{body_name!r} at {size} mm ({desc}): {str(exc)[:100]}.{order} "
                f"Otherwise the {label} is too large for a face beside one of "
                f"those edges — on a thin wall the two sides meet when it "
                f"reaches half the wall.{fits} Otherwise use a smaller "
                f"{label}, or narrow `where` or the selector (outer_vertical and bottom are "
                f"the safest on a shelled body). Resending it at {size} mm "
                f"cannot succeed") from None
    ext_after = _exts(result)
    for axis, b, a in zip("xyz", ext_before, ext_after):
        if a > b + 0.01:
            raise KernelError(
                f"the {word} made {body_name!r} BIGGER along {axis} "
                f"({b:.1f} -> {a:.1f} mm). Breaking an edge never grows a "
                f"part, so the result is wrong; use a smaller {label}")
        if b - a > max(4.0 * size, 0.25 * b):
            raise KernelError(
                f"the {word} CONSUMED the part: {body_name!r} went from "
                f"{b:.1f} to {a:.1f} mm along {axis}. Use a {label} under "
                f"half the thinnest wall, or narrow `where` or the selector to the outer "
                f"edges — resending this cannot succeed")
    faces_after = len(result.Faces)
    print(f"{done} {len(picked)} edges at {size} mm — {desc}; "
          f"faces {faces_before} -> {faces_after}{note}")
    if faces_after <= faces_before:
        raise KernelError(
            f"the {word} added no faces, so nothing was changed: "
            f"{len(picked)} edges were selected at {size} mm and the count "
            f"stayed at {faces_before}")
    model.set_shape(obj, result)
    _FINISHES[key] = {"base": base, "passes": passes,
                      "after": _look(model.shape_of(obj))}
    if kind == "fillet":
        model.log("FilletFeature", body=body_name, radius_mm=float(size),
                  where=where)
    else:
        model.log("ChamferFeature", body=body_name, distance_mm=float(size),
                  where=where)


def fillet_edges(body_name, radius_mm, where="all", edges=None):
    """Round edges of a body: `where` names a set, `edges` is a selector."""
    _finish(body_name, radius_mm, where, "fillet", edges)


def chamfer_edges(body_name, distance_mm, where="bottom", edges=None):
    """Cut a 45 degree chamfer on edges of a body: `where` names a set,
    `edges` is a selector."""
    _finish(body_name, distance_mm, where, "chamfer", edges)


# ── cuts ────────────────────────────────────────────────────────────────────

def hole(body_name, center_x_mm, center_y_mm, dia_mm, more_centers_mm=None):
    """A round hole straight down Z, all the way through — or the same hole
    at several centres in one cut (`more_centers_mm`, x,y pairs)."""
    extra = ([float(v) for v in str(more_centers_mm).split(",") if v.strip()]
             if more_centers_mm else [])
    if len(extra) % 2:
        raise KernelError(
            f"more_centers_mm is x,y PAIRS and has {len(extra)} numbers — one "
            f"coordinate is missing")
    centres = [(center_x_mm, center_y_mm)] + list(zip(extra[0::2], extra[1::2]))
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    before, genus_before = shape.Volume, model.genus(shape)
    lo, hi = _zr(shape)
    tool = None
    for x, y in centres:
        cyl = Part.makeCylinder(dia_mm / 2.0, (hi - lo) + 2.0,
                                V(x, y, lo - 1.0), V(0, 0, 1))
        tool = cyl if tool is None else tool.fuse(cyl)
    result = _need_solid(helpers.one_solid(shape.cut(tool)), "the hole")
    after, genus_after = result.Volume, model.genus(result)
    print(f"Ø{dia_mm} hole(s) at {centres}; "
          f"volume {before:.1f} -> {after:.1f} mm3")
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if (len(centres) > 1 and isinstance(genus_before, int)
            and isinstance(genus_after, int)
            and genus_after - genus_before < len(centres)):
        raise KernelError(
            f"{len(centres)} holes were asked for and the part has "
            f"{genus_after - genus_before} new hole(s) through it: at least "
            f"one centre of {centres} is not on solid material, or two "
            f"overlap. Check each lands on the body")
    if after >= before - 1e-6:
        raise KernelError(
            "the hole removed no material — its centre is outside the body, "
            "or the diameter is smaller than the tolerance")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the hole cut {body_name!r} into {len(result.Solids)} pieces")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after <= genus_before):
        raise KernelError(
            f"the hole did not go THROUGH {body_name!r} — the count of holes "
            f"through the part is still {genus_after}. It removed material, "
            f"so it bit into the surface, but it clipped an edge and took a "
            f"notch out instead of a bore. Check center_x_mm and center_y_mm "
            f"land on solid material")
    model.set_shape(obj, result)
    model.log("HoleFeature", body=body_name, dia_mm=float(dia_mm))


def cut_pocket(body_name, center_x_mm, center_y_mm, length_mm, width_mm,
               depth_mm):
    """A blind rectangular pocket cut down into the TOP of a body."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    before, genus_before = shape.Volume, model.genus(shape)
    lo, hi = _zr(shape)
    if depth_mm >= (hi - lo) - 0.01:
        raise KernelError(
            f"a {depth_mm} mm pocket is as deep as {body_name!r} is tall "
            f"({hi - lo:.2f} mm), so it would cut straight through and leave "
            f"a rectangular hole rather than a recess. A pocket is blind by "
            f"definition, and resending this cannot succeed. If the opening "
            f"really does go through — a frame, a window, a rim round an "
            f"open middle — it is an `extrude_rectangle` standing clean "
            f"through {body_name!r} with operation `cut`; a round one is "
            f"`hole`. Otherwise reduce depth_mm")
    tool = Part.makeBox(length_mm, width_mm, depth_mm + 1.0,
                        V(center_x_mm - length_mm / 2.0,
                          center_y_mm - width_mm / 2.0, hi - depth_mm))
    result = _need_solid(helpers.one_solid(shape.cut(tool)), "the pocket")
    after = result.Volume
    print(f"{length_mm}x{width_mm} pocket {depth_mm} deep; "
          f"volume {before:.1f} -> {after:.1f} mm3")
    if after >= before - 1e-6:
        raise KernelError(
            "the pocket removed no material — its centre is outside the "
            "body, or the depth is below the top face")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the pocket split {body_name!r} into {len(result.Solids)} pieces")
    expected = length_mm * width_mm * depth_mm
    removed = before - after
    print(f"removed {removed:.1f} mm3 of an expected {expected:.1f} mm3 "
          f"({100.0 * removed / expected:.0f}% of the pocket)")
    genus_after = model.genus(result)
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after > genus_before):
        raise KernelError(
            f"the pocket opened {genus_after - genus_before} new hole(s) "
            f"through {body_name!r} ({genus_before} -> {genus_after}) — it "
            f"broke out of the far side instead of stopping inside. A pocket "
            f"is blind, and resending this cannot succeed: reduce depth_mm, "
            f"or — if the opening is meant to go through — build it as its "
            f"own `extrude_rectangle` body and remove it with `combine` "
            f"operation cut (`hole` if round)")
    if removed < 0.6 * expected:
        raise KernelError(
            f"the pocket removed only {removed:.1f} mm3 of the "
            f"{expected:.1f} mm3 it describes, so most of it is cutting air: "
            f"a rectangle this size does not fit on the face it landed on. "
            f"On a round top a {length_mm}x{width_mm} rectangle reaches "
            f"{math.hypot(length_mm, width_mm) / 2.0:.1f} mm from the centre "
            f"at its CORNERS. Shrink it, move it onto solid material, or use "
            f"`hole` if what you want is round")
    model.set_shape(obj, result)
    model.log("PocketFeature", body=body_name)


def clear_void(body_name, inner_dia_mm, from_z_mm, to_z_mm,
               inner_dia_bottom_mm=None):
    """Re-cut a round space that has to stay EMPTY."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    if to_z_mm <= from_z_mm:
        raise KernelError(
            f"to_z_mm {to_z_mm} must be above from_z_mm {from_z_mm}")
    bb = model.bbox(shape)
    r_top = inner_dia_mm / 2.0
    r_bot = (inner_dia_bottom_mm / 2.0) if inner_dia_bottom_mm else r_top
    r_outer = max(abs(bb.XMax), abs(bb.XMin), abs(bb.YMax), abs(bb.YMin))
    if max(r_top, r_bot) >= r_outer:
        raise KernelError(
            f"a Ø{2 * max(r_top, r_bot):.1f} void is not narrower than "
            f"{body_name!r}, which is Ø{2 * r_outer:.1f} at its widest — "
            f"that would cut the part away rather than clear a space inside "
            f"it")
    before, genus_before = shape.Volume, model.genus(shape)
    if from_z_mm <= bb.ZMin + 1e-6:
        raise KernelError(
            f"from_z_mm {from_z_mm} is at or below the bottom of "
            f"{body_name!r} (z={bb.ZMin:.2f}), so this is not a void inside "
            f"the part — it opens the underside and takes the floor with it. "
            f"A vessel's cavity starts at the TOP of its floor: one wall "
            f"thickness up from the base, not at zero. If a bore really is "
            f"meant to go all the way through, `hole` is the action that "
            f"does that")
    print(f"floor left under the void: {from_z_mm - bb.ZMin:.2f} mm")
    face = helpers.face_xz([(0.0, from_z_mm), (r_bot, from_z_mm),
                            (r_top, to_z_mm), (0.0, to_z_mm)], "clear_void")
    tool = face.revolve(V(0, 0, 0), V(0, 0, 1), 360)
    result = _need_solid(helpers.one_solid(shape.cut(tool)), "clearing the void")
    after = result.Volume
    print(f"void Ø{2 * r_bot:.1f} at z={from_z_mm} to Ø{2 * r_top:.1f} at "
          f"z={to_z_mm}: volume {before:.1f} -> {after:.1f} mm3 "
          f"({before - after:.1f} mm3 was sticking into it)")
    if len(result.Solids) != 1:
        raise KernelError(
            f"clearing the void left {body_name!r} in {len(result.Solids)} "
            f"pieces — the void is cutting through material that was holding "
            f"the part together. Check inner_dia_mm against the wall")
    genus_after = model.genus(result)
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after > genus_before):
        # Say where the floor actually is. The usual cause is a void started
        # below the top of the floor, and "check from_z_mm" does not say what
        # to change it to: the solid on the axis does.
        floor = ""
        try:
            core = shape.common(Part.makeCylinder(
                0.5, bb.ZLength, V(0, 0, bb.ZMin)))
            # The run of solid on the axis that the void's start lands in.
            top = max(model.bbox(piece).ZMax for piece in core.Solids
                      if model.bbox(piece).ZMin - 0.01 <= from_z_mm
                      < model.bbox(piece).ZMax)
            if top > from_z_mm + 0.01:
                floor = (f" The floor under the cavity is solid up to "
                         f"z={top:.2f} on the axis and the void starts at "
                         f"z={from_z_mm:g}, so it takes "
                         f"{top - from_z_mm:.2f} mm of floor with it: start "
                         f"it at from_z_mm={top:.2f}.")
        except Exception:
            pass
        raise KernelError(
            f"clearing the void opened {genus_after - genus_before} new "
            f"hole(s) through {body_name!r} ({genus_before} -> "
            f"{genus_after}).{floor} A void re-cut can only take back what "
            f"reached INTO it, so the part's topology must not change; a new "
            f"hole means the cut broke out through a wall. Check from_z_mm, "
            f"to_z_mm and inner_dia_mm against the space that is actually "
            f"meant to be empty")
    if before - after <= 1e-6:
        print("nothing had intruded: the space was already empty, which is "
              "what a correctly attached feature leaves behind")
        return
    model.set_shape(obj, result)
    model.log("ClearVoidFeature", base="ClearVoid", body=body_name)


# ── booleans and teardown ───────────────────────────────────────────────────

def combine(target_body, tool_body, operation, result_name=None):
    """Join, cut or intersect two existing bodies. The tool is consumed."""
    if target_body == tool_body:
        raise KernelError(
            "target and tool are the same body name — combining a body with "
            "itself is what a build does when it mistakes a completed join "
            "for a loose body")
    target, tool = model.find_body(target_body), model.find_body(tool_body)
    went = _WENT_WITH.get((model.doc().Name, tool_body))
    if tool is None and target is not None and went is not None:
        print(f"{tool_body!r} is a copy of the pattern of {went!r}, and was "
              f"already {operation}{'ed' if operation != 'cut' else ''} with it — nothing "
              f"left to do; this step is done.")
        # The step still owes its name. The AA-cell holder chained
        # result_name AfterCut1 -> AfterCut2 -> ... over the copies; with the
        # rename skipped here, the next cut found no 'AfterCut2'.
        if result_name is not None and result_name != target_body:
            model.rename_body(target, result_name)
            print(f"result named {result_name!r}")
        return
    missing = target_body if target is None else tool_body if tool is None else None
    hit = re.match(r"^(.+)_(\d+)$", missing or "")
    copies = _PATTERN_COPIES.get((model.doc().Name, hit.group(1))) if hit else None
    if copies is not None and model.find_body(hit.group(1)) is not None:
        # 20261012's AA-cell holder planned "six cylinder bodies (PocketTool_1
        # .. PocketTool_6)" and the builder joined PocketTool with _1.._5;
        # a pattern keeps its original's name and numbers the copies from 2.
        raise KernelError(
            f"{missing!r} does not exist: the pattern of {hit.group(1)!r} kept "
            f"the original as {hit.group(1)!r} and named its copies "
            f"{', '.join(repr(c) for c in copies)}. There is nothing to join "
            f"first — a cut or a join with {hit.group(1)!r} takes every copy of "
            f"its pattern with it, so combine {target_body if target is not None else '<target>'!r} "
            f"with {hit.group(1)!r} directly")
    if target is None or tool is None:
        raise KernelError(
            f"combine needs two EXISTING bodies; the design holds "
            f"{model.body_names()}. If there is only one, a previous step "
            f"already joined them and there is nothing left to combine.")
    if (operation == "join" and model.stamp_of(tool, "gear")
            and not model.stamp_of(target, "gear")):
        raise KernelError(
            f"{tool_body!r} is a gear and {target_body!r} is not: joined "
            f"into it, the gear is one solid with its frame and cannot "
            f"turn. A gear stays its own body; its axle is what is fused "
            f"into the frame (spur_gear axle_into). To fix something that "
            f"turns WITH the gear, join that INTO the gear instead")
    a, b = model.shape_of(target), model.shape_of(tool)
    # A PATTERNED TOOL TAKES ITS PATTERN WITH IT. 20261012's AA-cell holder
    # patterned one hole tool 3 x 2, cut the original from the block, and
    # deleted the five copies as leftovers: one hole of six, every step a
    # success. A tool is patterned to be used everywhere it was copied to.
    copies = [n for n in _PATTERN_COPIES.get((model.doc().Name, tool_body), [])
              if n != target_body and model.find_body(n) is not None]
    for name in copies:
        b = b.fuse(model.shape_of(model.find_body(name)))
    before = a.Volume
    bodies_before = len(model.bodies())
    if operation == "join":
        result = helpers.one_solid(a.fuse(b))
        pattern = _one_pattern(target_body, tool_body)
        if pattern is not None and (result.isNull() or len(result.Solids) != 1):
            # The same AA-cell holder, once its copies had the right names,
            # joined PocketTool with PocketTool_2 to "make one tool" before
            # the cut. Copies spaced apart cannot fuse, and they need not:
            # a combine with the original already takes every copy.
            print(f"{target_body!r} and {tool_body!r} are the same pattern of "
                  f"{pattern!r}, and its copies stand apart, so they cannot be "
                  f"fused — and need not be: a cut or a join with {pattern!r} "
                  f"takes every copy of its pattern with it. Nothing changed; "
                  f"this step is done. Combine the target with {pattern!r}.")
            return
        if result.isNull() or not result.isValid() or len(result.Solids) != 1:
            raise KernelError(
                f"the join did not fuse anything: {target_body!r} and "
                f"{tool_body!r} came out as {len(result.Solids)} separate "
                f"pieces. They do not SHARE A VOLUME or a face. Move the tool "
                f"so it runs INTO the target (see JOINING ONE FORM TO "
                f"ANOTHER) and combine again; a boolean cannot fuse what "
                f"does not touch, so re-running this will not help")
    else:
        result = helpers.one_solid(a.cut(b) if operation == "cut" else a.common(b))
        if result.isNull() or not result.Solids or result.Volume < 1e-9:
            raise KernelError(
                f"the {operation} consumed {target_body!r} entirely — "
                f"nothing is left of the target. {tool_body!r} covered all "
                f"of it, so this removed the part rather than shaping it"
                if operation == "cut" else
                f"the intersect left nothing: {target_body!r} and "
                f"{tool_body!r} share no volume")
        if result.Volume >= before - 1e-6:
            raise KernelError(
                f"the {operation} removed nothing: {target_body!r} weighs "
                f"{result.Volume:.1f} mm3, unchanged. {tool_body!r} does not "
                f"overlap it, so there was nothing to {operation} away")
        if not result.isValid():
            raise KernelError(f"the {operation} left an invalid solid")
        if len(result.Solids) != 1:
            raise KernelError(
                f"the {operation} cut {target_body!r} into "
                f"{len(result.Solids)} separate pieces. A body in pieces "
                f"falls apart when it is made; if two parts are what you "
                f"want, build them as two bodies")
    model.set_shape(target, result)
    model.remove_body(tool)
    for name in copies:
        model.remove_body(model.find_body(name))
        _WENT_WITH[(model.doc().Name, name)] = tool_body
    bodies_after = len(model.bodies())
    print(f"{operation} done: bodies {bodies_before} -> {bodies_after}; "
          f"{target_body!r} volume {before:.1f} -> {result.Volume:.1f} mm3"
          + (f"; the {len(copies)} copies of the pattern of {tool_body!r} "
             f"({', '.join(copies)}) went with it" if copies else ""))
    kinds = {"join": "JoinFeature", "cut": "CutFeature",
             "intersect": "IntersectFeature"}
    model.log(kinds[operation], base="Combine", body=target_body,
              tool=tool_body)
    if result_name is not None and result_name != target_body:
        model.rename_body(target, result_name)
        print(f"result named {result_name!r}")


def delete_bodies(body_names):
    """Delete named bodies outright."""
    names = _split(body_names)
    if not names:
        raise KernelError(
            "no body was named. Name every body to delete — this action "
            "never removes whatever it happens to find")
    if len(names) > MAX_DELETE_BODIES:
        raise KernelError(
            f"{len(names)} bodies named and {MAX_DELETE_BODIES} is the "
            f"ceiling for one call — split it across steps. A list this long "
            f"is usually a step that has lost track of what it is removing")
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise KernelError(
            f"named twice: {dupes}. Each body is deleted once, and a "
            f"repeated name means the step is not sure what it is removing")
    have = model.body_names()
    missing = [n for n in names if n not in have]
    if missing:
        raise KernelError(
            f"no body named {missing}. The design holds {have}. Nothing was "
            f"deleted")
    keep = [n for n in have if n not in names]
    for n in names:
        model.remove_body(n)
    now = model.body_names()
    if sorted(now) != sorted(keep):
        raise KernelError(
            f"the delete should have left {sorted(keep)} and left "
            f"{sorted(now)}")
    model.log("RemoveFeature", base="Remove", bodies=names)
    print(f"deleted {len(names)}: {names}; bodies {len(have)} -> {len(now)}")


# ── attachments ─────────────────────────────────────────────────────────────

def _circle_xz(p0, p1, p2):
    try:
        return helpers._circle_through(p0, p1, p2)
    except KernelError:
        raise KernelError(
            "the three arc points are collinear, so there is no arc to sweep "
            "— increase clear_depth_mm") from None


def sweep_handle(body_name, attach_dia_mm, wall_mm, top_z_mm, bottom_z_mm,
                 clear_depth_mm, section_dia_mm, attach_dia_bottom_mm=None,
                 attach_mode="land"):
    """Sweep a round bar along an arc and fuse it to the body as a handle.

    The arithmetic is the Fusion action's, unchanged: the ends are sunk into
    the wall by an embed solved against the lean of the swept end cap, so the
    cap cannot reach the cavity (see "The handle went INTO the mug" and "A
    warning is not a mechanism" in CLAUDE.md).
    """
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    span = top_z_mm - bottom_z_mm
    if span <= 0:
        raise KernelError(
            f"top_z_mm {top_z_mm} must be above bottom_z_mm {bottom_z_mm}")
    r_top = attach_dia_mm / 2.0
    r_bot = (attach_dia_bottom_mm / 2.0) if attach_dia_bottom_mm else r_top
    rs = section_dia_mm / 2.0
    bb0 = model.bbox(shape)
    r_actual = max(abs(bb0.XMax), abs(bb0.XMin), abs(bb0.YMax), abs(bb0.YMin))
    if max(r_top, r_bot) > r_actual + 0.05:
        raise KernelError(
            f"you gave the body Ø{2 * max(r_top, r_bot):.1f} where "
            f"{body_name!r} is never wider than Ø{2 * r_actual:.1f}, so the "
            f"handle's ends would start outside it and the join would fuse "
            f"nothing. Read the diameter off the state, at each attachment "
            f"height")
    r_mid = (r_top + r_bot) / 2.0
    z_mid = (top_z_mm + bottom_z_mm) / 2.0
    x_mid = r_mid + clear_depth_mm + rs
    slope = (r_top - r_bot) / span
    sec = math.sqrt(1.0 + slope * slope)
    n_x, n_z = 1.0 / sec, -slope / sec

    def tilts(embed_bot, embed_top):
        pb = (r_bot - embed_bot * sec, bottom_z_mm)
        pt = (r_top - embed_top * sec, top_z_mm)
        ccx, ccz, radius = _circle_xz(pb, (x_mid, z_mid), pt)
        out = []
        for px, pz in (pb, pt):
            t_x, t_z = -(pz - ccz) / radius, (px - ccx) / radius
            dot = abs(n_x * t_x + n_z * t_z)
            out.append(rs * math.sqrt(max(0.0, 1.0 - dot * dot)))
        return out, (pb, pt), (ccx, ccz, radius)

    allow = 0.75 * wall_mm
    floor = max(0.3, 0.15 * wall_mm)
    start = min(rs, wall_mm / 2.0)
    tilt, _, _ = tilts(start, start)
    embed_bot = min(start, max(floor, allow - tilt[0]))
    embed_top = min(start, max(floor, allow - tilt[1]))
    tilt, (p_bot, p_top), (cx, cz, big_r) = tilts(embed_bot, embed_top)
    want = 0.4 * wall_mm
    if attach_mode == "overlap_trim":
        embed_bot = embed_top = float(wall_mm)
        tilt, (p_bot, p_top), (cx, cz, big_r) = tilts(embed_bot, embed_top)
        print(f"OVERLAP-AND-TRIM: both ends driven {wall_mm} mm through the "
              f"wall, so the join cannot miss whatever the arc looks like. "
              f"THE INTERIOR IS BREACHED BY DESIGN — call `clear_void` on "
              f"{body_name} next, or the part keeps two lumps inside it that "
              f"no measurement of the outside can see.")
    else:
        for label, embed, extra in (("lower", embed_bot, tilt[0]),
                                    ("upper", embed_top, tilt[1])):
            print(f"{label} end: centreline buried {embed:.2f} mm, cap edge "
                  f"{embed + extra:.2f} mm into a {wall_mm} mm wall")
            square = 2.0 * (clear_depth_mm + rs + want)
            if embed < want:
                raise KernelError(
                    f"the handle's {label} end can only bury {embed:.2f} mm "
                    f"of centreline, where {want:.2f} mm (0.4 x wall, which "
                    f"is what design_knowledge.ATTACHMENT asks of any "
                    f"attachment) makes a joint. Its end cap leans "
                    f"{extra:.2f} mm past the centreline and that comes out "
                    f"of the same {wall_mm} mm of wall, so the handle would "
                    f"meet the body along a CREASE rather than growing out "
                    f"of it. THE ARC'S SHAPE decides this, not where the "
                    f"ends are put, so moving them does not help. Three ways "
                    f"out, and the last always works: widen the span to "
                    f"about {square:.0f} mm (top_z_mm - bottom_z_mm), which "
                    f"squares the caps up and makes the opening BIGGER, not "
                    f"smaller; or reduce clear_depth_mm, which shortens the "
                    f"span a semicircle needs; or pass "
                    f"attach_mode='overlap_trim' to drive the ends through "
                    f"the wall on purpose and call `clear_void` after it")
    x_bot, x_top = p_bot[0], p_top[0]

    start_pt = V(x_bot, 0.0, bottom_z_mm)
    arc = Part.Arc(start_pt, V(x_mid, 0.0, z_mid),
                   V(x_top, 0.0, top_z_mm)).toShape()
    tangent = arc.tangentAt(arc.FirstParameter)
    section = Part.Wire([Part.makeCircle(rs, start_pt, tangent)])
    try:
        tube = Part.Wire([arc]).makePipeShell([section], True, True)
    except Exception as exc:
        raise KernelError(
            f"the kernel could not sweep the handle ({str(exc)[:100]}). The "
            f"arc is probably tighter than the bar is thick: its radius is "
            f"{big_r:.1f} mm for a Ø{section_dia_mm:g} bar") from None
    _need_solid(tube, "the handle sweep")

    before = shape.Volume
    result = helpers.one_solid(shape.fuse(tube))
    pieces = len(result.Solids)
    print(f"connected pieces: {pieces} (1 means the handle is really attached)")
    if result.isNull() or not result.isValid() or pieces != 1:
        raise KernelError(
            f"the handle did not fuse with {body_name!r}: the result is "
            f"{pieces} separate pieces. Its ends are not inside the wall at "
            f"the heights they land: check the diameter you gave for each "
            f"attachment against the state")
    a0 = math.atan2(p_bot[1] - cz, p_bot[0] - cx)
    a1 = math.atan2(p_top[1] - cz, p_top[0] - cx)
    am = math.atan2(z_mid - cz, x_mid - cx)
    ccw = (a1 - a0) % (2.0 * math.pi)
    theta = ccw if ((am - a0) % (2.0 * math.pi)) <= ccw else 2.0 * math.pi - ccw
    tube_volume = math.pi * rs * rs * big_r * theta
    gained = result.Volume - before
    print(f"handle added {gained:.1f} mm3 against a free-standing tube of "
          f"{tube_volume:.1f} mm3 (less means it is embedded in the wall)")
    if gained >= 0.99 * tube_volume:
        raise KernelError(
            f"the handle added {gained:.1f} mm3, essentially the whole "
            f"{tube_volume:.1f} mm3 of the tube, so it shares no volume with "
            f"{body_name!r} — it is touching the wall, not joined to it")
    print(f"opening {clear_depth_mm:.1f} deep x {span - section_dia_mm:.1f} "
          f"tall; ends at r={x_bot:.2f} (z={bottom_z_mm}) and r={x_top:.2f} "
          f"(z={top_z_mm}), against a wall at r={r_bot:.2f} and r={r_top:.2f}")
    print(f"handle tops out at {model.bbox(result).ZMax:.1f} mm "
          f"(the arc's upper end plus half the section is "
          f"{top_z_mm + rs:.1f})")
    genus = model.genus(result)
    print(f"holes through the part: {genus} (a handle is a loop: at least 1)")
    model.set_shape(obj, result)
    model.log("SweepFeature", body=body_name)


# ── more body makers ────────────────────────────────────────────────────────

def _stand_check(body_name, solid, lo, hi):
    z_lo, z_hi = _zr(solid)
    if abs(z_lo - lo) > 0.05 or abs(z_hi - hi) > 0.05:
        raise KernelError(
            f"{body_name} was asked to stand z {lo:.1f}..{hi:.1f} mm and "
            f"landed z {z_lo:.1f}..{z_hi:.1f} mm")
    return z_lo, z_hi


def revolve_curved_profile(body_name, rim_dia_mm, foot_dia_mm, height_mm,
                           bulge_mm, profile_kind="arc"):
    """A solid of revolution whose side is ONE curve from foot to rim."""
    rim_r, foot_r = rim_dia_mm / 2.0, foot_dia_mm / 2.0
    h, bulge = float(height_mm), float(bulge_mm)
    if abs(bulge) < 0.1:
        raise KernelError(
            f"bulge {bulge} mm is too small to curve anything — three "
            f"collinear points are not an arc. For a straight side use "
            f"revolve_profile; to curve this one, state a bulge of at least "
            f"0.1 mm either way")
    mid_r = (rim_r + foot_r) / 2.0
    if mid_r + bulge <= 0.0:
        raise KernelError(
            f"a bulge of {bulge} mm waists the middle to radius "
            f"{mid_r + bulge:.2f} mm, which crosses the axis it is revolved "
            f"about — there would be nothing left to turn")
    if profile_kind == "arc":
        side = Part.Arc(V(foot_r, 0, 0), V(mid_r + bulge, 0, h / 2.0),
                        V(rim_r, 0, h)).toShape()
    else:
        stations = []
        for i in range(9):
            t = i / 8.0
            r = foot_r + (rim_r - foot_r) * t + bulge * math.sin(math.pi * t)
            if r <= 0.0:
                raise KernelError(
                    f"spline station {i} lands at radius {r:.2f} mm, on or "
                    f"past the axis — reduce the bulge or widen the diameters")
            stations.append(V(r, 0, h * t))
        spline = Part.BSplineCurve()
        spline.interpolate(stations)
        side = spline.toShape()
    wire = Part.Wire([Part.makeLine(V(0, 0, 0), V(foot_r, 0, 0)), side,
                      Part.makeLine(V(rim_r, 0, h), V(0, 0, h)),
                      Part.makeLine(V(0, 0, h), V(0, 0, 0))])
    solid = _need_solid(Part.Face(wire).revolve(V(0, 0, 0), V(0, 0, 1), 360),
                        "the revolve")
    built = solid.Volume
    frustum = math.pi * h / 3.0 * (rim_r ** 2 + rim_r * foot_r + foot_r ** 2)
    delta = built - frustum
    z_lo, z_hi = _zr(solid)
    print(f"{body_name} volume {built:.1f} mm3 vs straight frustum "
          f"{frustum:.1f} mm3 ({delta:+.1f}), z {z_lo:.1f}..{z_hi:.1f} mm")
    if abs(delta) < 0.005 * frustum:
        raise KernelError(
            f"the silhouette came out straight: volume {built:.1f} mm3 is "
            f"the frustum {frustum:.1f} mm3 to within 0.5%. The curve "
            f"collapsed to its chord")
    if (delta > 0) != (bulge > 0):
        raise KernelError(
            f"a bulge of {bulge} mm should have moved the volume "
            f"{'up' if bulge > 0 else 'down'} from the frustum, and it went "
            f"the other way ({delta:+.1f} mm3) — the profile is mirrored")
    _stand_check(body_name, solid, 0.0, h)
    model.add_body(body_name, solid)
    model.log("RevolveFeature", body=body_name)


def revolve_outline(body_name, stations_mm, corner_r_mm=0.0):
    """A solid of revolution from any number of (radius, height) stations."""
    corner_r = float(corner_r_mm)
    prof = [(p[0], p[1], p[2] if len(p) > 2 else 0.0)
            for p in _points(stations_mm, "stations_mm")]
    if corner_r < 0:
        raise KernelError(
            f"corner_r_mm {corner_r_mm} cannot be negative — a corner rounds "
            f"inward or not at all")
    if corner_r and any(b for _r, _z, b in prof):
        raise KernelError(
            f"corner_r_mm {corner_r_mm} rounds every corner of a "
            f"straight-sided silhouette, and these stations already carry "
            f"bulges ({[b for _r, _z, b in prof if b]}). State one or the "
            f"other: put the curve in as bulges if the runs differ, or drop "
            f"the bulges and round the corners")
    for i, (r, _z, _b) in enumerate(prof):
        if r < 0:
            raise KernelError(
                f"station {i} has radius {r} mm. A half-profile is measured "
                f"OUT from the axis, so every radius is zero or more — a "
                f"negative one is the profile written on the wrong side of "
                f"the axis")
    for i in range(len(prof) - 1):
        if prof[i + 1][1] < prof[i][1] - 1e-9:
            raise KernelError(
                f"station {i + 1} sits at height {prof[i + 1][1]} mm, BELOW "
                f"station {i} at {prof[i][1]} mm. State the silhouette from "
                f"the foot upward; two stations at the same height are a "
                f"horizontal step and are fine")
        if prof[i][2] and abs(prof[i + 1][1] - prof[i][1]) < 1e-9:
            raise KernelError(
                f"station {i} bulges {prof[i][2]} mm into a run that ends at "
                f"the same height {prof[i][1]} mm. That step is a flat ring, "
                f"so there is no outward for the bulge to mean — round the "
                f"corner with corner_r_mm, or give the two stations different "
                f"heights")
    if prof[-1][2]:
        raise KernelError(
            f"the last station carries a bulge of {prof[-1][2]} mm, but "
            f"nothing leaves it — a bulge curves the run from its own "
            f"station to the NEXT one. Put it on the station below, or add "
            f"the station it was meant to curve towards")
    if max(r for r, _z, _b in prof) <= 0:
        raise KernelError("every station is on the axis — there is nothing "
                          "to turn")
    z_lo = min(z for _r, z, _b in prof)
    z_hi = max(z for _r, z, _b in prof)
    if z_hi - z_lo <= 0:
        raise KernelError(
            f"every station is at height {z_lo} mm, so the profile is a flat "
            f"line and revolving it makes a disc with no thickness")
    # Drawn with HEIGHT NEGATED, so that travelling up the silhouette has
    # "left of travel" pointing AWAY from the axis: a positive bulge then
    # bows outward, which is the convention the slot states.
    loop = [(r, -z, b) for r, z, b in prof]
    for corner in ((0.0, -z_hi, 0.0), (0.0, -z_lo, 0.0)):
        if (abs(loop[-1][0] - corner[0]) > 1e-9
                or abs(loop[-1][1] - corner[1]) > 1e-9):
            loop.append(corner)
    if (abs(loop[-1][0] - loop[0][0]) < 1e-9
            and abs(loop[-1][1] - loop[0][1]) < 1e-9):
        loop.pop()
    if corner_r:
        radii = [corner_r if abs(pt[0]) > 1e-9 else 0.0 for pt in loop]
        if not any(radii):
            raise KernelError(
                f"corner_r_mm {corner_r_mm} has no corner to round — every "
                f"station sits on the axis")
        loop = helpers.round_loop([(x, y) for x, y, _b in loop], radii,
                                  "revolve_outline")
    expected = helpers.revolved_volume(loop)
    if expected <= 0:
        raise KernelError(
            "the stations enclose no volume once revolved — check the radii")
    min_x, edge = helpers.loop_min_x(loop)
    if min_x < -1e-6:
        raise KernelError(
            f"the silhouette reaches {min_x:.2f} mm on the run leaving point "
            f"{edge} — that is PAST the axis it is revolved about, so the "
            f"solid would pass through itself. It is a bulge that swings "
            f"across: reduce it, or widen the stations it runs between")
    wire = helpers.outline_wire(loop, lambda x, y: V(x, 0.0, -y),
                                "revolve_outline")
    solid = _need_solid(Part.Face(wire).revolve(V(0, 0, 0), V(0, 0, 1), 360),
                        "the revolve")
    built = solid.Volume
    curves = sum(1 for pt in loop if len(pt) > 2 and pt[2])
    z0, z1 = _zr(solid)
    print(f"{body_name} volume {built:.1f} mm3 of an expected "
          f"{expected:.1f} mm3 over {len(prof)} stations ({curves} curved), "
          f"z {z0:.1f}..{z1:.1f} mm")
    if abs(built - expected) > 0.01 * expected:
        raise KernelError(
            f"the body came out {built:.1f} mm3 where the outline describes "
            f"{expected:.1f} mm3 ({100 * built / expected:.0f}%). The profile "
            f"that got revolved is not the one stated")
    _stand_check(body_name, solid, z_lo, z_hi)
    model.add_body(body_name, solid)
    model.log("RevolveFeature", body=body_name)


def extrude_outline(body_name, outline_mm, height_mm, corner_r_mm=0.0,
                    base_z_mm=0.0):
    """A solid from any closed outline of straight edges and arcs."""
    pts = _points(outline_mm, "outline_mm")
    r = float(corner_r_mm)
    flat = [(p[0], p[1]) for p in pts]
    bulges = [(p[2] if len(p) > 2 else 0.0) for p in pts]
    if r < 0:
        raise KernelError(f"corner_r_mm {corner_r_mm} cannot be negative")
    if r and any(bulges):
        raise KernelError(
            f"corner_r_mm {corner_r_mm} rounds EVERY corner of a "
            f"straight-sided outline, and this outline already states curves "
            f"of its own (bulges {[b for b in bulges if b]}). State one or "
            f"the other: put the radius in as bulges if the corners differ, "
            f"or drop the bulges")
    drawn = helpers.round_loop(flat, r, "extrude_outline") if r else pts
    face = helpers.face_xy(drawn, float(base_z_mm), "extrude_outline")
    area = helpers.exact_area(drawn)
    if area <= 1e-9:
        raise KernelError(
            "the outline encloses no area — its points are collinear, or "
            "every arc cancels the polygon they close. Check the coordinates")
    solid = _need_solid(face.extrude(V(0, 0, height_mm)), "the extrude")
    built, want = solid.Volume, area * height_mm
    b = model.bbox(solid)
    print(f"{body_name} volume {built:.1f} mm3 from a {area:.1f} mm2 outline "
          f"x {height_mm} mm, corner R{corner_r_mm}, "
          f"{b.XLength:.1f} x {b.YLength:.1f} mm, "
          f"z {b.ZMin:.1f}..{b.ZMax:.1f} mm")
    if abs(built - want) > 0.002 * want:
        raise KernelError(
            f"the body came out {built:.1f} mm3 where the outline's own "
            f"{area:.1f} mm2 over {height_mm} mm is {want:.1f} mm3 "
            f"({100 * built / want:.0f}%). The profile is not the outline "
            f"that was asked for — check the coordinates and the height")
    _stand_check(body_name, solid, float(base_z_mm),
                 float(base_z_mm) + height_mm)
    model.add_body(body_name, solid)
    model.log("ExtrudeFeature", body=body_name)


def extrude_polygon(body_name, sides, across_mm, height_mm,
                    measured_across="flats", rotate_deg=0.0,
                    center_x_mm=0.0, center_y_mm=0.0, base_z_mm=0.0,
                    operation="new"):
    """A regular polygon prism, centred at (center_x_mm, center_y_mm) and
    standing from base_z_mm — a new body, or joined onto / cut out of the
    existing body named *body_name*."""
    target = model.find_body(body_name) if operation != "new" else None
    if operation != "new" and target is None:
        raise KernelError(
            f"no body named {body_name!r} to {operation} this prism into. "
            f"The design holds {model.body_names()}")
    n = int(sides)
    if n < 3 or n > 24:
        raise KernelError(
            f"a polygon has 3 to 24 sides here, not {n} — for a round body "
            f"use revolve_profile or loft, which build a real circle rather "
            f"than a 24-sided approximation of one")
    if measured_across == "flats" and n % 2:
        raise KernelError(
            f"a {n}-sided polygon has a VERTEX opposite every flat, so there "
            f"is no across-flats distance to build to. State measured_across "
            f"as 'corners' (the circle through the vertices) and give that "
            f"diameter")
    radius = ((across_mm / 2.0) / math.cos(math.pi / n)
              if measured_across == "flats" else across_mm / 2.0)
    start = math.radians(rotate_deg)
    cx, cy, z = float(center_x_mm), float(center_y_mm), float(base_z_mm)
    pts = [(cx + radius * math.cos(start + 2.0 * math.pi * k / n),
            cy + radius * math.sin(start + 2.0 * math.pi * k / n))
           for k in range(n)]
    solid = _need_solid(helpers.face_xy(pts, z, "extrude_polygon").extrude(
        V(0, 0, height_mm)), "the extrude")
    built = solid.Volume
    area = (n / 2.0) * radius * radius * math.sin(2.0 * math.pi / n)
    want = area * height_mm
    flats = 2.0 * radius * math.cos(math.pi / n)
    print(f"{body_name}: {n} sides, {2 * radius:.2f} mm across corners / "
          f"{flats:.2f} mm across flats, volume {built:.1f} mm3 "
          f"(expected {want:.1f})")
    if abs(built - want) > 0.005 * want:
        raise KernelError(
            f"{body_name} came out {built:.1f} mm3 where a {n}-gon "
            f"{2 * radius:.2f} mm across corners by {height_mm} mm tall is "
            f"{want:.1f} mm3")
    _stand_check(body_name, solid, z, z + height_mm)
    if target is not None:
        _block_into(target, body_name, solid, operation, model.bbox(solid))
        return
    model.add_body(body_name, solid)
    model.log("ExtrudeFeature", body=body_name)


def extrude_ellipse(body_name, center_x_mm, center_y_mm, major_dia_mm,
                    minor_dia_mm, height_mm, rotate_deg=0.0, base_z_mm=0.0):
    """An oval prism."""
    a, b = major_dia_mm / 2.0, minor_dia_mm / 2.0
    if b > a:
        raise KernelError(
            f"minor_dia_mm {minor_dia_mm} is larger than major_dia_mm "
            f"{major_dia_mm}. The MAJOR one is the long diameter — swap them "
            f"rather than turning the oval, or the rotate_deg you state will "
            f"be measured from the wrong axis")
    t = math.radians(rotate_deg)
    cx, cy, z = float(center_x_mm), float(center_y_mm), float(base_z_mm)
    if abs(a - b) < 1e-9:
        edge = Part.makeCircle(a, V(cx, cy, z))
    else:
        edge = Part.Ellipse(
            V(cx + a * math.cos(t), cy + a * math.sin(t), z),
            V(cx - b * math.sin(t), cy + b * math.cos(t), z),
            V(cx, cy, z)).toShape()
    solid = _need_solid(Part.Face(Part.Wire([edge])).extrude(
        V(0, 0, height_mm)), "the extrude")
    built = solid.Volume
    want = math.pi / 4.0 * major_dia_mm * minor_dia_mm * height_mm
    z_lo, z_hi = _zr(solid)
    print(f"{body_name} volume {built:.1f} mm3 of an expected {want:.1f} "
          f"mm3, Ø{major_dia_mm} x Ø{minor_dia_mm} turned {rotate_deg} deg, "
          f"z {z_lo:.1f}..{z_hi:.1f} mm")
    if abs(built - want) > 0.01 * want:
        raise KernelError(
            f"the body came out {built:.1f} mm3 where an Ø{major_dia_mm} x "
            f"Ø{minor_dia_mm} ellipse {height_mm} mm tall is {want:.1f} mm3 "
            f"({100 * built / want:.0f}%) — the section that got extruded is "
            f"not the oval that was asked for")
    _stand_check(body_name, solid, z, z + height_mm)
    model.add_body(body_name, solid)
    model.log("ExtrudeFeature", body=body_name)


def loft(body_name, bottom_dia_mm, top_dia_mm, height_mm, base_z_mm=0.0):
    """A straight blend between two round sections: a frustum between two
    heights."""
    z0 = float(base_z_mm)
    r_lo, r_hi = bottom_dia_mm / 2.0, top_dia_mm / 2.0
    lower = Part.Wire([Part.makeCircle(r_lo, V(0, 0, z0))])
    upper = Part.Wire([Part.makeCircle(r_hi, V(0, 0, z0 + height_mm))])
    solid = _need_solid(Part.makeLoft([lower, upper], True, True), "the loft")
    want = math.pi / 3.0 * height_mm * (r_lo * r_lo + r_lo * r_hi + r_hi * r_hi)
    built = solid.Volume
    print(f"{body_name} volume {built:.1f} mm3 (frustum expects {want:.1f})")
    if abs(built - want) > 0.01 * want:
        raise KernelError(
            f"the loft weighs {built:.1f} mm3 where the frustum between "
            f"{bottom_dia_mm} and {top_dia_mm} over {height_mm} mm is "
            f"{want:.1f} — it is not the shape those numbers describe")
    _stand_check(body_name, solid, z0, z0 + height_mm)
    model.add_body(body_name, solid)
    model.log("LoftFeature", body=body_name)


def rod(body_name, axis, start_x_mm, start_y_mm, start_z_mm, length_mm,
        dia_mm, operation):
    """A cylinder along X, Y or Z from a start point: new, joined or cut."""
    u = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}[axis]
    start = V(start_x_mm, start_y_mm, start_z_mm)
    target = model.find_body(body_name)
    if operation == "new" and target is not None:
        raise KernelError(
            f"a body named {body_name!r} already exists — a new rod needs a "
            f"name of its own, or use operation 'join'/'cut' to act on that "
            f"body")
    if operation != "new" and target is None:
        raise KernelError(
            f"no body named {body_name!r} to {operation} the rod into. The "
            f"design holds {model.body_names()}")
    cyl = Part.makeCylinder(dia_mm / 2.0, length_mm, start, V(*u))
    full = math.pi / 4.0 * dia_mm * dia_mm * length_mm
    k = "xyz".index(axis)
    s0 = (start_x_mm, start_y_mm, start_z_mm)[k]
    if operation == "new":
        b = model.bbox(cyl)
        lo = (b.XMin, b.YMin, b.ZMin)[k]
        hi = (b.XMax, b.YMax, b.ZMax)[k]
        print(f"rod {body_name} along {axis}: {lo:.2f} -> {hi:.2f} mm, "
              f"volume {cyl.Volume:.1f} of {full:.1f} mm3")
        if abs(lo - s0) > 0.05 or abs(hi - (s0 + length_mm)) > 0.05:
            raise KernelError(
                f"the rod runs {lo:.2f} -> {hi:.2f} along {axis}, not {s0} -> "
                f"{s0 + length_mm}")
        if abs(cyl.Volume - full) > 0.01 * full:
            raise KernelError(
                f"the rod weighs {cyl.Volume:.1f} mm3 where a Ø{dia_mm} x "
                f"{length_mm} cylinder is {full:.1f}")
        model.add_body(body_name, cyl)
        model.log("ExtrudeFeature", base="Rod", body=body_name)
        return
    shape = model.shape_of(target)
    before = shape.Volume
    result = helpers.one_solid(shape.fuse(cyl) if operation == "join"
                               else shape.cut(cyl))
    _need_solid(result, f"the rod {operation}")
    moved = result.Volume - before
    print(f"rod {operation} on {body_name} along {axis}: volume "
          f"{before:.1f} -> {result.Volume:.1f} mm3 (a free rod is "
          f"{full:.1f})")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the rod {operation} left {body_name!r} in "
            f"{len(result.Solids)} pieces. A join that does not overlap the "
            f"body leaves the rod loose; a cut that crosses it severs it")
    if operation == "join" and not 1e-6 < moved <= full * 1.001:
        raise KernelError(
            f"the join added {moved:.1f} mm3 — the rod lies wholly inside "
            f"{body_name!r} already, so nothing was added")
    if operation == "join" and moved >= 0.999 * full:
        raise KernelError(
            f"the join added {moved:.1f} mm3, the whole of the rod's "
            f"{full:.1f}: it only touches {body_name!r}. Start it INSIDE the "
            f"body so the two share material")
    if operation == "cut" and not 1e-6 < -moved <= full * 1.001:
        raise KernelError(
            f"the cut removed {-moved:.1f} mm3 — the rod does not pass "
            f"through {body_name!r} where it was stated")
    model.set_shape(target, result)
    model.log("JoinFeature" if operation == "join" else "CutFeature",
              base="Rod", body=body_name)


# ── more cuts ───────────────────────────────────────────────────────────────

_FACE_DIRS = {"top": (0.0, 0.0, 1.0), "bottom": (0.0, 0.0, -1.0),
              "front": (0.0, -1.0, 0.0), "back": (0.0, 1.0, 0.0),
              "left": (-1.0, 0.0, 0.0), "right": (1.0, 0.0, 0.0)}
_FACE_AXES = {"top": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
              "bottom": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
              "front": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
              "back": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
              "left": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
              "right": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0))}


def _footprint_on_face(face_obj, centre, normal, shape, length_mm, width_mm,
                       corner_r_mm, face):
    """True when the pocket's outline lies inside the face's OUTER boundary.

    The face is taken with its inner loops filled (`Part.Face(OuterWire)`), so
    a hole in it does not count as being off it. Cannot tell -> False, which
    keeps the strict volume test: an unreadable geometry must not be what
    switches a guard off.
    """
    try:
        if shape == "round":
            outline = Part.Face(Part.Wire([Part.makeCircle(
                length_mm / 2.0, centre, normal)]))
        else:
            u, v = (V(*a) for a in _FACE_AXES[face])
            ha, hb = length_mm / 2.0, width_mm / 2.0
            corners = [(-ha, -hb), (ha, -hb), (ha, hb), (-ha, hb)]
            loop = (helpers.round_loop(corners, float(corner_r_mm),
                                       "face_pocket")
                    if corner_r_mm else corners)
            outline = Part.Face(helpers.outline_wire(
                loop, lambda a, b: centre + u * a + v * b, "face_pocket"))
        filled = Part.Face(face_obj.OuterWire)
        return filled.common(outline).Area >= 0.99 * outline.Area
    except Exception:  # noqa: BLE001 — see the docstring
        return False


def _pocket_outline(centre, normal, shape, length_mm, width_mm, corner_r_mm,
                    face):
    """The pocket's footprint as a planar face centred at *centre*."""
    if shape == "round":
        return Part.Face(Part.Wire([Part.makeCircle(
            length_mm / 2.0, centre, normal)]))
    u, v = (V(*a) for a in _FACE_AXES[face])
    ha, hb = length_mm / 2.0, width_mm / 2.0
    corners = [(-ha, -hb), (ha, -hb), (ha, hb), (-ha, hb)]
    loop = (helpers.round_loop(corners, float(corner_r_mm), "face_pocket")
            if corner_r_mm else corners)
    return Part.Face(helpers.outline_wire(
        loop, lambda a, b: centre + u * a + v * b, "face_pocket"))


#: A footprint is "hanging off" a face when more than this share of it is past
#: the face's edge AND it reaches further past than HANG_REACH_MM. A finger
#: notch or a slot open to the edge overshoots on purpose, by a millimetre or
#: two; an opening in the wrong coordinate frame overshoots by a part's width.
HANG_SHARE = 0.30
HANG_REACH_MM = 5.0


def _hang_off(solid, face_obj, centre, normal, shape, length_mm, width_mm,
              corner_r_mm, face, level):
    """How far a pocket's footprint hangs past the edge of the face it is on.

    Returns None when it does not (or this cannot be told), else a sentence:
    what share of the footprint is off the face and how far it reaches, and —
    when the face is wide enough to take the opening at all — the centre that
    fits it, measured on the body.

    A THROUGH-CUT WAS NEVER ASKED WHERE IT LANDED. The blind pocket was
    refused for cutting air, and a window (through='yes') was not: 20261013's
    iPhone case cut a 72 x 148 screen opening centred 74 mm up a 151.6 mm face
    — it ran 0..148 on a face that ends at 75.8 — and the kernel answered
    "removed 51%" and succeeded. Half the front stayed shut, the lip built
    from the same coordinates sat in the wrong place, and nothing said so
    until the render. The cause was upstream (the position was measured from
    the phone's bottom edge, not from the case's centre), but a position that
    is off the face is something the face can say.
    """
    try:
        outline = _pocket_outline(centre, normal, shape, length_mm, width_mm,
                                  corner_r_mm, face)
        # Every flat face at the same level counts: a part whose top is two
        # separate faces is not hung over by a slot that spans both.
        level_faces = [f for f in solid.Faces if model.is_planar(f)
                       and abs(sum(a * b for a, b in zip(
                           model.outward(f), (normal.x, normal.y, normal.z)))
                           - 1.0) < 1e-3
                       and abs(f.CenterOfMass.x * normal.x
                               + f.CenterOfMass.y * normal.y
                               + f.CenterOfMass.z * normal.z - level) < 1e-3]
        filled = [Part.Face(f.OuterWire) for f in (level_faces or [face_obj])]
        on = outline.common(filled[0]) if len(filled) == 1 else None
        if on is None:
            union = filled[0]
            for extra in filled[1:]:
                union = union.fuse(extra)
            on = outline.common(union)
        off = outline.cut(on)
        share = off.Area / outline.Area if outline.Area > 0 else 0.0
        if share <= HANG_SHARE or not off.Vertexes:
            return None
        reach = max(Part.Vertex(v.Point).distToShape(
            on if on.Area > 0 else Part.Face(face_obj.OuterWire))[0]
            for v in off.Vertexes)
        if reach <= HANG_REACH_MM:
            return None
    except Exception:  # noqa: BLE001 — cannot tell; the other guards stay on
        return None
    size = (f"Ø{length_mm:g}" if shape == "round"
            else f"{length_mm:g} x {width_mm:g}")
    said = (f"a {size} {face} opening centred at ({centre.x:.2f}, "
            f"{centre.y:.2f}, {centre.z:.2f}) has {100 * share:.0f}% of its "
            f"area past the edge of the {face} face, reaching {reach:.1f} mm "
            f"beyond it")
    # The centre that fits it: slide the centre back inside the face's own
    # extent along each of the face's axes, then check the result is on the face.
    try:
        u, v = (V(*a) for a in _FACE_AXES[face])
        lo = [1e9, 1e9]
        hi = [-1e9, -1e9]
        for f in (level_faces or [face_obj]):
            for p in f.OuterWire.Vertexes:
                for k, axis in enumerate((u, v)):
                    d = p.Point.dot(axis)
                    lo[k], hi[k] = min(lo[k], d), max(hi[k], d)
        half = ((length_mm / 2.0, length_mm / 2.0) if shape == "round"
                else (length_mm / 2.0, width_mm / 2.0))
        fit = V(centre.x, centre.y, centre.z)
        for k, axis in enumerate((u, v)):
            span = hi[k] - lo[k]
            if span + 1e-6 < 2.0 * half[k]:
                return said + (f". The face is only {span:.1f} mm across that "
                               f"way, narrower than the opening: it needs a "
                               f"smaller opening or a plan change, and "
                               f"resending cannot work")
            here = centre.dot(axis)
            want = min(max(here, lo[k] + half[k]), hi[k] - half[k])
            fit = fit + axis * (want - here)
        trial = _pocket_outline(fit, normal, shape, length_mm, width_mm,
                                corner_r_mm, face)
        if trial.cut(Part.Face(face_obj.OuterWire)).Area <= 0.01 * trial.Area:
            mid = V(0, 0, 0)
            for axis, a, b in ((u, lo[0], hi[0]), (v, lo[1], hi[1])):
                mid = mid + axis * ((a + b) / 2.0)
            mid = mid + normal * centre.dot(normal)
            return (said + f". The nearest centre that lies on the face is "
                    f"({fit.x:.2f}, {fit.y:.2f}, {fit.z:.2f}); the face's own "
                    f"centre is ({mid.x:.2f}, {mid.y:.2f}, {mid.z:.2f}). The "
                    f"face runs "
                    f"{lo[0]:.2f}..{hi[0]:.2f} along its first axis and "
                    f"{lo[1]:.2f}..{hi[1]:.2f} along its second; a position "
                    f"measured from the part's own edge or from the article's "
                    f"corner, instead of from this origin, lands here")
    except Exception:  # noqa: BLE001
        pass
    return said + (". Move it onto the face — the position is measured from "
                   "this part's origin, in millimetres")


def _pocket_miss(solid, face_obj, centre, normal, face, shape, length_mm,
                 width_mm):
    """Why a pocket at *centre* removed nothing, as one actionable sentence.

    "Not on the face, or off the edge of it" sent 20261008_181909's builder
    round eight times: four M3 holes at (41.75, 25.65) on the top of a box
    whose top was a 1.7 mm rim, and the builder kept changing Z — the one
    coordinate that cannot matter on a top face — because nothing said that
    point was over the cavity, or that no point on a 1.7 mm rim takes a 3.2 mm
    hole. So it says both: what is under the point, where the nearest material
    of that face is and how wide it runs, and either a centre that fits or
    that none can. Measured on the body, never inferred from its box.
    """
    u, v = (V(*a) for a in _FACE_AXES[face])
    hu, hv = ((length_mm / 2.0, length_mm / 2.0) if shape == "round"
              else (length_mm / 2.0, (width_mm or length_mm) / 2.0))

    def solid_at(p):
        return solid.isInside(p - normal * 0.1, 1e-6, True)

    where = f"({centre.x:.2f}, {centre.y:.2f}, {centre.z:.2f})"
    if solid_at(centre):
        return (f"the pocket removed nothing, though {where} has material "
                f"under it — the {face} face picked is not the one at that "
                f"point")
    dist, pairs, _info = face_obj.distToShape(Part.Vertex(centre))
    near = pairs[0][0]
    toward = near - centre
    if toward.Length < 1e-6:
        return (f"the pocket removed nothing: there is no material under "
                f"{where}, on the edge of the {face} face")
    toward.normalize()
    run = 0.0
    while run < 500.0 and solid_at(near + toward * (run + 0.05)):
        run += 0.05
    # The footprint's half-extent along the way into the face, and across it.
    along = abs(toward.dot(u)) * hu + abs(toward.dot(v)) * hv
    across = abs(toward.dot(u)) * hv + abs(toward.dot(v)) * hu
    side = toward.cross(normal)
    size = (f"Ø{length_mm:g}" if shape == "round"
            else f"{length_mm:g} x {width_mm:g}")
    head = (f"the pocket removed nothing: there is no material under {where} "
            f"(it is over an opening or off the part). The nearest {face} "
            f"face is {dist:.2f} mm away at ({near.x:.2f}, {near.y:.2f}, "
            f"{near.z:.2f}) and runs {run:.2f} mm wide there")
    fit = near + toward * (run / 2.0)
    if run >= 2.0 * along and all(
            solid_at(fit + side * k * across) for k in (-1.0, 1.0)):
        return (f"{head}; a {size} opening fits centred at ({fit.x:.2f}, "
                f"{fit.y:.2f}, {fit.z:.2f})")
    return (f"{head}, narrower than a {size} opening — no position on that "
            f"face can take it. This needs a plan change (a boss or a thicker "
            f"wall to cut into, or a smaller opening); resending cannot work")


def _merged_window(before, after, centre, normal, face, shape, length_mm,
                   width_mm, depth_mm):
    """Whether a through-cut that added no hole joined one already there.

    True when part of its footprint was ALREADY open through the wall before
    the cut, and afterwards every point of the footprint is open at the cut's
    depth and just beyond it (so the cut reached the far side of the wall,
    and nothing stands behind it). A cut short of the wall, or into a boss
    behind it, still leaves material there and is still refused.
    """
    u, v = (V(*a) for a in _FACE_AXES[face])
    ha = length_mm / 2.0 - 0.3
    hb = (length_mm if shape == "round" else (width_mm or 0.0)) / 2.0 - 0.3
    if ha <= 0 or hb <= 0:
        return False
    steps = (-1.0, -0.5, 0.0, 0.5, 1.0)
    samples = []
    for a in steps:
        for b in steps:
            if shape == "round" and a * a + b * b > 1.0:
                continue
            samples.append(centre + u * (a * ha) + v * (b * hb))

    def open_at(shape_, point, d):
        return not shape_.isInside(point - normal * d, 1e-6, True)

    beyond = depth_mm + 0.5
    was_open = any(open_at(before, p, 0.5) and open_at(before, p, beyond)
                   for p in samples)
    now_open = all(open_at(after, p, 0.5) and open_at(after, p, depth_mm - 0.1)
                   and open_at(after, p, beyond) for p in samples)
    return was_open and now_open


def _broke_through(before, after, centre, normal, face, shape, length_mm,
                   width_mm, depth_mm):
    """Whether a through-cut opened a way from the face into what stands behind.

    A FINGER NOTCH THROUGH THE RIM OF AN OPEN POCKET ADDS NO HOLE: it is a
    U-cut, open at the top, and the hole count cannot move. The kernel refused
    every such notch as "opened no passage" — four in a row on 20261012's
    SD-card holder, which the planner had been told to notch through each
    pocket's own wall — and the holder came out with no way to lift a card.
    True when some point of the footprint that was solid wall before the cut
    is open afterwards from the face through the cut's whole depth and just
    beyond it: the cut reached the far side of the wall and nothing stands
    behind it there. A cut short of the wall, or into a boss behind it, still
    leaves material at that depth and is still refused.
    """
    u, v = (V(*a) for a in _FACE_AXES[face])
    ha = length_mm / 2.0 - 0.3
    hb = (length_mm if shape == "round" else (width_mm or 0.0)) / 2.0 - 0.3
    if ha <= 0 or hb <= 0:
        return False
    steps = (-1.0, -0.5, 0.0, 0.5, 1.0)
    samples = [centre + u * (a * ha) + v * (b * hb) for a in steps for b in steps
               if shape != "round" or a * a + b * b <= 1.0]

    def open_at(shape_, point, d):
        return not shape_.isInside(point - normal * d, 1e-6, True)

    beyond = depth_mm + 0.5
    return any(not open_at(before, p, 0.5) and open_at(after, p, 0.5)
               and open_at(after, p, depth_mm - 0.1) and open_at(after, p, beyond)
               for p in samples)


def face_pocket(body_name, face, center_x_mm, center_y_mm, center_z_mm,
                length_mm, depth_mm, shape="rect", width_mm=None,
                corner_r_mm=0.0, through="no", on_face=None):
    """A pocket cut into a picked flat face: blind, or THROUGH the wall there.

    `through='yes'` is a window: a port cut-out, a header slot, a vent. It
    must open exactly one passage, so a depth short of the wall is refused
    and so is one that carries on through the wall opposite.
    """
    is_through = through == "yes"
    obj = model.get_body(body_name)
    solid = model.shape_of(obj)
    if shape == "rect" and not width_mm:
        raise KernelError(
            "a rect pocket needs width_mm as well as length_mm — those are "
            "its two sides. For a single diameter, state shape='round'")
    if shape == "round" and width_mm:
        raise KernelError(
            f"a round pocket is one diameter, and length_mm already carries "
            f"it ({length_mm} mm). Drop width_mm, or state shape='rect'")
    if shape == "round" and corner_r_mm:
        raise KernelError("a round pocket has no corners to round")
    chosen = None
    if on_face is not None:
        # The face is the one a selector matches, and it must be ONE flat face
        # that looks along an axis: the pocket's two sides are drawn along the
        # axes square to it.
        sel = pick.resolve(solid, on_face, "faces", obj, "on_face")
        if len(sel) != 1:
            raise KernelError(
                f"on_face must pick ONE face and {on_face!r} picked "
                f"{len(sel)}: {sel.describe()}. Narrow it with at=, nearest= "
                f"or area=")
        chosen = sel.items()[0]
        if not model.is_planar(chosen):
            raise KernelError(
                f"on_face picked a {pick._surface(chosen)} face; a pocket "
                f"is cut into a FLAT face")
        look = model.outward(chosen)
        face = next((w for w, d in _FACE_DIRS.items()
                     if sum(a * b for a, b in zip(look, d)) > 0.999), None)
        if face is None:
            raise KernelError(
                f"on_face picked a face looking along "
                f"({look[0]:.2f}, {look[1]:.2f}, {look[2]:.2f}); a pocket "
                f"needs a face square to x, y or z (use `angled_cut` for a "
                f"slanted one)")
    elif face is None:
        raise KernelError("give the face as `face` (top, bottom, front, "
                          "back, left, right) or as `on_face` (a selector)")
    n = _FACE_DIRS[face]
    flat = [f for f in solid.Faces if model.is_planar(f)
            and sum(a * b for a, b in zip(model.outward(f), n)) > 0.9]
    if chosen is not None:
        flat = [chosen]
    if not flat:
        raise KernelError(
            f"{body_name!r} has no flat {face} face to cut into. A round "
            f"side is a cylinder, not a plane — flatten it first, or cut "
            f"from a face that is flat")

    def along(f):
        c = f.CenterOfMass
        return c.x * n[0] + c.y * n[1] + c.z * n[2]

    face_obj = max(flat, key=along)
    level = along(face_obj)
    centre = V(center_x_mm, center_y_mm, center_z_mm)
    off = centre.x * n[0] + centre.y * n[1] + centre.z * n[2] - level
    centre = centre - V(*n) * off             # dropped onto the face's plane
    normal = V(*n)
    start = centre + normal * 1.0             # one mm outside, cutting inward
    if shape == "round":
        tool = Part.makeCylinder(length_mm / 2.0, depth_mm + 1.0, start,
                                 normal * -1.0)
        area = math.pi / 4.0 * length_mm * length_mm
    else:
        u, v = (V(*a) for a in _FACE_AXES[face])
        ha, hb = length_mm / 2.0, width_mm / 2.0
        corners = [(-ha, -hb), (ha, -hb), (ha, hb), (-ha, hb)]
        outline = (helpers.round_loop(corners, float(corner_r_mm),
                                      "face_pocket")
                   if corner_r_mm else corners)
        wire = helpers.outline_wire(
            outline, lambda a, b: start + u * a + v * b, "face_pocket")
        tool = Part.Face(wire).extrude(normal * -(depth_mm + 1.0))
        area = helpers.exact_area(outline)
    before, genus_before = solid.Volume, model.genus(solid)
    shells_before = len(solid.Shells)
    result = _need_solid(helpers.one_solid(solid.cut(tool)), "the pocket")
    removed, want = before - result.Volume, area * depth_mm
    # WHERE THE POCKET STANDS, not how much it removed, is what says whether it
    # hangs off the face. A counterbore over a hole removes only the RING the
    # hole left (a 3.5 mm pocket over a 2.8 mm hole is 36% of the cylinder it
    # describes), and the old test read that as "cutting air" and refused a
    # correct part (20261008_144235). The face's OUTER boundary, with its inner
    # loops (holes) filled in, is what a pocket must stay inside; the volume
    # shortfall only means something once it has not.
    on_face = _footprint_on_face(face_obj, centre, normal, shape, length_mm,
                                 width_mm, corner_r_mm, face)
    print(f"{face} pocket in {body_name}: removed {removed:.1f} mm3 of an "
          f"expected {want:.1f} mm3 ({100.0 * removed / want:.0f}%), "
          f"volume {before:.1f} -> {result.Volume:.1f} mm3")
    if removed < 0.6 * want and on_face:
        print(f"the pocket lies wholly on the {face} face; the rest of the "
              f"cylinder or box it describes was already empty (a hole or "
              f"pocket cut earlier)")
    if removed <= 1e-6:
        raise KernelError(_pocket_miss(solid, face_obj, centre, normal, face,
                                       shape, length_mm, width_mm))
    genus_after = model.genus(result)
    print(f"holes through the part: {genus_before} -> {genus_after}")
    counted = isinstance(genus_before, int) and isinstance(genus_after, int)
    # A window is one new passage. Breaking into a SEALED cavity merges two
    # shells instead of adding a handle, so that counts as the passage too.
    opened = ((genus_after - genus_before)
              + max(0, shells_before - len(result.Shells))) if counted else None
    if is_through and counted and opened < 1 and _merged_window(
            solid, result, centre, normal, face, shape, length_mm, width_mm,
            depth_mm):
        # ONE OPENING MADE WIDER IS STILL ONE OPENING. A window cut beside or
        # across one already there joins it, so the hole count does not move
        # — and this used to refuse it as "opened no passage ... stops inside
        # the material". A Pi 5 case's USB-A opening next to its Ethernet
        # opening was refused that way at every depth the builder tried
        # (20261011_080957, 20261011_070636, 20261011_024959). What a window
        # has to do is leave its whole footprint open through the wall.
        print("the window joins an opening already there; its whole "
              "footprint is open through the wall")
        opened = 1
    if is_through and counted and opened < 1 and _broke_through(
            solid, result, centre, normal, face, shape, length_mm, width_mm,
            depth_mm):
        print("the cut breaks through the wall into the space behind it — a "
              "notch through an open rim adds no hole, and this is one")
        opened = 1
    if is_through and counted and opened < 1:
        raise KernelError(
            f"the opening was meant to go THROUGH {body_name!r} and it "
            f"opened no passage ({genus_before} -> {genus_after}): "
            f"depth_mm {depth_mm} stops inside the material at "
            f"({center_x_mm}, {center_y_mm}, {center_z_mm}). Make depth_mm "
            f"at least the wall's thickness there")
    if is_through and counted and opened > 1:
        raise KernelError(
            f"the opening went through {opened} walls of {body_name!r}, not "
            f"one: depth_mm {depth_mm} carries it across the cavity and out "
            f"of the far side. Make depth_mm the thickness of the one wall")
    if not is_through and counted and genus_after > genus_before:
        raise KernelError(
            f"the pocket opened {genus_after - genus_before} new hole(s) "
            f"through {body_name!r} ({genus_before} -> {genus_after}) — it "
            f"came out of the far side. A pocket is blind unless it is sent "
            f"with through='yes', and resending this cannot succeed: if the "
            f"opening is MEANT to go through the wall (a port, a slot, a "
            f"window), send the same call with through='yes'; otherwise "
            f"reduce depth_mm below the part's thickness")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the cut severed {body_name!r} into {len(result.Solids)} "
            f"pieces. The pocket is deeper than the material behind it")
    if is_through and not on_face:
        hung = _hang_off(solid, face_obj, centre, normal, shape, length_mm,
                         width_mm, corner_r_mm, face, level)
        if hung:
            raise KernelError(
                f"the window hangs off the {face} face: {hung}. If it is "
                f"MEANT to run out past the edge (a slot open to the side), "
                f"cut it as its own `extrude_rectangle` body with `combine` "
                f"operation cut")
    if not is_through and removed < 0.6 * want and not on_face:
        raise KernelError(
            f"the pocket removed only {removed:.1f} mm3 of the {want:.1f} it "
            f"describes, so most of it is cutting air — it hangs off the "
            f"edge of the {face} face. Shrink it or move it onto solid "
            f"material")
    if len(result.Shells) > shells_before:
        raise KernelError(
            f"the pocket left a SEALED void inside {body_name!r}: nothing "
            f"shows on the outside. Check which face looks {face} at "
            f"({center_x_mm}, {center_y_mm}, {center_z_mm})")
    model.set_shape(obj, result)
    model.log("PocketFeature", body=body_name, face=face,
              through=is_through)


def _through_holes_near(shape, x, y, reach, lo, hi):
    """Round holes already through *shape* within *reach* of (x, y).

    Each is (centre x, centre y, diameter, distance), nearest first. A hole is
    a CLOSED circular edge on a vertical axis whose bore holds no material
    from the bottom of the part to the top. The closed test is what leaves
    out a rounded corner, which is a quarter arc about a vertical axis too.
    """
    found = {}
    for edge in shape.Edges:
        curve = getattr(edge, "Curve", None)
        if type(curve).__name__ != "Circle" or not edge.isClosed():
            continue
        if abs(abs(curve.Axis.z) - 1.0) > 1e-6:
            continue
        cx, cy, dia = curve.Center.x, curve.Center.y, 2.0 * curve.Radius
        away = math.hypot(cx - x, cy - y)
        key = (round(cx, 2), round(cy, 2), round(dia, 2))
        if away > reach or key in found:
            continue
        probe = Part.makeCylinder(0.49 * dia, (hi - lo) + 2.0,
                                  V(cx, cy, lo - 1.0))
        if shape.common(probe).Volume <= 0.02 * probe.Volume:
            found[key] = away
    return [(*key, found[key]) for key in sorted(found, key=found.get)]


def counterbore(body_name, center_x_mm, center_y_mm, clearance_dia_mm,
                head_dia_mm, head_depth_mm):
    """A through hole for a screw's shank with a recess for its head.

    OR THE RECESS ALONE, OVER A HOLE ALREADY THERE. `[enclosure]` with screws
    drills the lid's clearance holes itself, and a counterbore centred on one
    of them adds no new passage — so the old test, "the part must gain a
    hole", refused every correctly placed counterbore as having "clipped an
    edge". 20261012_231545's builder then moved the centre four times, never
    told where the hole was, and the step was given up. A hole already under
    the centre is now read before the cut: the recess must then leave the
    hole count as it was and remove the RING the hole left. A centre that
    lands BESIDE a hole, close enough to merge with it, is refused with that
    hole's centre in the message, because that is the number the caller is
    missing.
    """
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    if head_dia_mm <= clearance_dia_mm:
        raise KernelError(
            f"the head recess must be WIDER than the shank hole — "
            f"{head_dia_mm} is not wider than {clearance_dia_mm}")
    lo, hi = _zr(shape)
    if head_depth_mm >= hi - lo:
        raise KernelError(
            "the head recess is as deep as the whole part, which leaves no "
            "material for the screw to pull against")
    before, genus_before = shape.Volume, model.genus(shape)
    near = _through_holes_near(shape, center_x_mm, center_y_mm,
                               (head_dia_mm + clearance_dia_mm) / 2.0, lo, hi)
    over = next((h for h in near if h[3] <= 0.05), None)
    shank = Part.makeCylinder(clearance_dia_mm / 2.0, (hi - lo) + 2.0,
                              V(center_x_mm, center_y_mm, lo - 1.0))
    head = Part.makeCylinder(head_dia_mm / 2.0, head_depth_mm + 1.0,
                             V(center_x_mm, center_y_mm, hi - head_depth_mm))
    result = _need_solid(helpers.one_solid(shape.cut(shank.fuse(head))),
                         "the counterbore")
    genus_after = model.genus(result)
    print(f"counterbore Ø{clearance_dia_mm} shank, Ø{head_dia_mm} head "
          f"{head_depth_mm} deep; volume {before:.1f} -> "
          f"{result.Volume:.1f} mm3; holes {genus_before} -> {genus_after}")
    if over is not None:
        print(f"over the Ø{over[2]:g} hole already through {body_name!r} at "
              f"({over[0]:g}, {over[1]:g}): the recess is cut into it")
    if result.Volume >= before - 1e-6:
        raise KernelError(
            f"the counterbore removed no material — {body_name!r} already "
            f"has a recess this size there" if over is not None else
            "the counterbore removed no material — its centre is outside "
            "the body")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the counterbore cut {body_name!r} into {len(result.Solids)} "
            f"pieces")
    counted = isinstance(genus_before, int) and isinstance(genus_after, int)
    if over is None and counted and genus_after <= genus_before:
        beside = next((h for h in near if h[3] > 0.05), None)
        if beside is not None:
            raise KernelError(
                f"the counterbore at ({center_x_mm:g}, {center_y_mm:g}) is "
                f"{beside[3]:.2f} mm from the Ø{beside[2]:g} hole already "
                f"through {body_name!r} at ({beside[0]:g}, {beside[1]:g}), so "
                f"it ran into that hole instead of making its own. A recess "
                f"for that hole goes at its centre: send center_x_mm="
                f"{beside[0]:g}, center_y_mm={beside[1]:g}")
        raise KernelError(
            f"the counterbore did not go THROUGH {body_name!r}: it clipped "
            f"an edge. Check its centre lands on solid material")
    if over is not None and counted and genus_after != genus_before:
        raise KernelError(
            f"the recess over the hole at ({over[0]:g}, {over[1]:g}) changed "
            f"the holes through {body_name!r} from {genus_before} to "
            f"{genus_after}: it broke into something beside it")
    if over is None:
        want = (math.pi / 4.0 * clearance_dia_mm ** 2 * (hi - lo - head_depth_mm)
                + math.pi / 4.0 * head_dia_mm ** 2 * head_depth_mm)
    else:
        bore = min(over[2], clearance_dia_mm)
        want = (math.pi / 4.0 * (head_dia_mm ** 2 - bore ** 2) * head_depth_mm
                + math.pi / 4.0 * (clearance_dia_mm ** 2 - bore ** 2)
                * (hi - lo - head_depth_mm))
    if before - result.Volume < 0.6 * want:
        raise KernelError(
            f"the counterbore removed {before - result.Volume:.1f} mm3 of "
            f"the {want:.1f} it describes: the head recess hangs off the "
            f"part")
    model.set_shape(obj, result)
    model.log("HoleFeature", base="Counterbore", body=body_name)


def slot_cut(body_name, center_x_mm, center_y_mm, length_mm, width_mm,
             depth_mm=1.0, through="yes", rotate_deg=0.0):
    """An obround slot, through the body or to a depth from the top."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    if length_mm <= width_mm:
        raise KernelError(
            f"a slot's length ({length_mm} mm) must exceed its width "
            f"({width_mm} mm): equal is just a round hole, so use `hole`; "
            f"smaller means the two are the wrong way round")
    lo, hi = _zr(shape)
    span = hi - lo
    is_through = through == "yes"
    if not is_through and depth_mm >= span - 0.01:
        raise KernelError(
            f"a {depth_mm} mm slot is as deep as {body_name!r} is tall "
            f"({span:.2f} mm), so it would cut through rather than stop "
            f"inside. Reduce depth_mm, or set through to 'yes'")
    depth = span + 2.0 if is_through else float(depth_mm)
    r = width_mm / 2.0
    c = (length_mm - width_mm) / 2.0
    ang = math.radians(rotate_deg)
    ca, sa = math.cos(ang), math.sin(ang)
    z = hi - depth + (1.0 if is_through else 0.0)

    def at(u, v):
        return V(center_x_mm + u * ca - v * sa, center_y_mm + u * sa + v * ca, z)

    wire = Part.Wire([
        Part.makeLine(at(-c, r), at(c, r)),
        Part.Arc(at(c, r), at(c + r, 0.0), at(c, -r)).toShape(),
        Part.makeLine(at(c, -r), at(-c, -r)),
        Part.Arc(at(-c, -r), at(-c - r, 0.0), at(-c, r)).toShape()])
    tool = Part.Face(wire).extrude(V(0, 0, depth + 1.0))
    before, genus_before = shape.Volume, model.genus(shape)
    result = _need_solid(helpers.one_solid(shape.cut(tool)), "the slot")
    removed = before - result.Volume
    area = math.pi * r * r + (length_mm - width_mm) * width_mm
    want = area * min(depth, span)
    genus_after = model.genus(result)
    print(f"{length_mm}x{width_mm} slot "
          f"({'through' if is_through else str(depth_mm) + ' deep'}); volume "
          f"{before:.1f} -> {result.Volume:.1f} mm3, removed {removed:.1f} "
          f"of an expected {want:.1f} mm3; holes {genus_before} -> "
          f"{genus_after}")
    if removed <= 1e-6:
        raise KernelError(
            "the slot removed no material — its centre is outside the body")
    if isinstance(genus_before, int) and isinstance(genus_after, int):
        if is_through and genus_after <= genus_before:
            raise KernelError(
                f"the slot was meant to go THROUGH {body_name!r} and the "
                f"part gained no hole ({genus_before} -> {genus_after}) — it "
                f"clipped an edge and took a notch instead")
        if not is_through and genus_after > genus_before:
            raise KernelError(
                f"the slot opened {genus_after - genus_before} new hole(s) "
                f"through {body_name!r} ({genus_before} -> {genus_after}) — "
                f"a blind slot must stop inside. Reduce depth_mm, or set "
                f"through to 'yes' if it really is meant to break out")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the slot split {body_name!r} into pieces — it cut across the "
            f"whole part rather than through a wall of it")
    if removed < 0.6 * want:
        raise KernelError(
            f"the slot removed only {removed:.1f} mm3 of the {want:.1f} mm3 "
            f"it describes, so most of it is cutting air: it reaches "
            f"{length_mm / 2.0:.1f} mm either side of ({center_x_mm}, "
            f"{center_y_mm}) and is running off the material. Shorten it or "
            f"move it onto solid material")
    model.set_shape(obj, result)
    model.log("PocketFeature", base="Slot", body=body_name)


def groove(body_name, center_z_mm, width_mm, depth_mm, operation="cut",
           surface_dia_mm=None, surface_dia_bottom_mm=None,
           surface_dia_top_mm=None):
    """A ring turned about Z at a stated height: cut in, or raised out.

    Where the body is round across the ring, the ring follows the surface
    read off it (see "reading the surface" in `surface.py`) and the three
    surface diameters are NOT USED. Where it is not round, a fluted or a
    square body, there is no one surface for a turned ring to follow, and the
    stated diameter is used exactly as it always was.
    """
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    bb = model.bbox(shape)
    z_lo = center_z_mm - width_mm / 2.0
    z_hi = center_z_mm + width_mm / 2.0
    if z_hi <= bb.ZMin or z_lo >= bb.ZMax:
        raise KernelError(
            f"a ring spanning z {z_lo:.1f}..{z_hi:.1f} mm lies outside "
            f"{body_name!r}, which runs z {bb.ZMin:.1f}..{bb.ZMax:.1f} mm")
    cut = operation == "cut"
    stated = surface._stated(("surface_dia_mm", surface_dia_mm),
                             ("surface_dia_bottom_mm", surface_dia_bottom_mm),
                             ("surface_dia_top_mm", surface_dia_top_mm))
    read = surface.ring_profile(shape, z_lo, z_hi)
    if read is not None:
        prof, mer = read
        surface._measured(body_name, stated, prof)
        if cut:
            offending = []
            for r, z, at in prof:
                # Past the body's end the ray meets no material, so the wall
                # there reads infinite and a ring hanging off a rim passes.
                wall = mer.material_along(r, at, -1.0, 0.0)
                if depth_mm >= wall - 1e-6:
                    offending.append((z, depth_mm, wall, r - wall < 1e-3))
            if offending:
                raise KernelError(
                    surface._too_deep(body_name, "groove", 0.0, offending))
        pts = [(r, z) for r, z, _at in prof]
        _normals, _miters, kinks = surface._normals_and_kinks(pts)
        sunk = surface.STANDOFF_MM
        inner = [(r - (depth_mm if cut else sunk), z) for r, z in pts]
        outer = [(r + (sunk if cut else depth_mm), z) for r, z in pts]
        last = len(pts) - 1
    else:
        print("the body is not round across the ring, so the stated surface "
              "diameter is used")
        r_widest = max(abs(bb.XMax), abs(bb.XMin), abs(bb.YMax),
                       abs(bb.YMin))
        edge_lo, edge_hi = surface_dia_bottom_mm, surface_dia_top_mm
        if (edge_lo is None) != (edge_hi is None):
            raise KernelError(
                "surface_dia_bottom_mm and surface_dia_top_mm state the "
                "diameter at the ring's two edges and only mean anything "
                "together — give both, or give surface_dia_mm alone for a "
                "surface that does not change across the ring")
        if edge_lo is not None and surface_dia_mm:
            raise KernelError(
                f"surface_dia_mm Ø{surface_dia_mm} says the surface is one "
                f"diameter across the ring and the edge pair Ø{edge_lo}/"
                f"Ø{edge_hi} says it is not. State one or the other")
        if edge_lo is not None:
            r_lo, r_hi = edge_lo / 2.0, edge_hi / 2.0
        else:
            r_lo = r_hi = ((surface_dia_mm / 2.0) if surface_dia_mm
                           else r_widest)
        for which, r in (("lower edge", r_lo), ("upper edge", r_hi)):
            if r > r_widest + 0.05:
                raise KernelError(
                    f"you gave {body_name!r} Ø{2 * r:.1f} at its {which} "
                    f"where it is never wider than Ø{2 * r_widest:.1f} — read "
                    f"the diameter off the state at the height the ring "
                    f"actually lands")
        pts = [(r_lo, z_lo), (r_hi, z_hi)]
        kinks = []
        inner = [(r - (depth_mm if cut else 1.0), z) for r, z in pts]
        outer = [(r + (1.0 if cut else depth_mm), z) for r, z in pts]
        last = 1
    if min(r for r, _z in inner) <= 0.0:
        raise KernelError(
            f"depth {depth_mm} mm is not less than the radius of "
            f"{body_name!r} ({min(r for r, _z in pts):.1f} mm), so the ring "
            f"would cross the axis it is turned about")

    def to3d(r, z):
        return V(r, 0.0, z)

    edges = (surface._chain(inner, kinks, to3d)
             + [Part.makeLine(to3d(*inner[-1]), to3d(*outer[-1]))]
             + surface._chain(outer[::-1], [last - k for k in reversed(kinks)],
                              to3d)
             + [Part.makeLine(to3d(*outer[0]), to3d(*inner[0]))])
    ring = Part.Face(Part.Wire(edges)).revolve(V(0, 0, 0), V(0, 0, 1), 360)
    before = shape.Volume
    result = helpers.one_solid(shape.cut(ring) if cut else shape.fuse(ring))
    _need_solid(result, "the ring")
    pieces = len(result.Solids)
    radii = [r for r, _z in pts]
    print(f"{operation} ring on {body_name}: z {z_lo:.1f}..{z_hi:.1f} mm, "
          f"depth {depth_mm} mm off r {min(radii):.1f}..{max(radii):.1f} mm; "
          f"pieces {pieces}; volume {before:.1f} -> {result.Volume:.1f} mm3")
    if pieces != 1:
        raise KernelError(
            f"the ring left {body_name!r} in {pieces} pieces. Cut deeper "
            f"than the wall it severs the body into loose rings; raised "
            f"clear of the surface it leaves a floating band. Reduce "
            f"depth_mm below the wall thickness"
            + ("" if read is not None else
               ", or state the surface diameter at the ring's own height"))
    if cut and result.Volume >= before - 1e-6:
        raise KernelError(
            "the groove removed no material — at that height the ring sits "
            "outside the surface"
            + ("" if read is not None else
               ". State the surface diameter at the ring's own height"))
    if not cut and result.Volume <= before + 1e-6:
        raise KernelError(
            "the raised band added no material — at that height it sits "
            "inside the surface, so nothing is standing proud of anything")
    model.set_shape(obj, result)
    model.log("RevolveFeature", base="Groove", body=body_name,
              operation=operation)


# ── patterns ────────────────────────────────────────────────────────────────

#: (document, original) -> the names of the copies a pattern made of it.
_PATTERN_COPIES: dict = {}
#: (document, copy) -> the original it went with into a combine.
_WENT_WITH: dict = {}


def _one_pattern(a, b):
    """The original whose pattern both bodies belong to, or None."""
    for (doc, name), copies in _PATTERN_COPIES.items():
        if doc == model.doc().Name and {a, b} <= {name, *copies}:
            return name
    return None


def _copies(body_name, shapes):
    """Add each shape as a new body named after the original."""
    names = [f"{body_name}_{n}" for n in range(2, len(shapes) + 2)]
    for name, shape in zip(names, shapes):      # a taken name is refused here
        model.add_body(name, shape)
    _PATTERN_COPIES[(model.doc().Name, body_name)] = list(names)
    return names


def pattern_circular(body_name, count, axis="z", angle_deg=360.0):
    """N copies of a body about an axis through the origin."""
    obj = model.get_body(body_name)
    count = int(count)
    if count < 2:
        raise KernelError(
            f"count {count} makes no copies — a pattern of one is the body "
            f"you already have. State how many there are AFTERWARDS")
    if not 0 < angle_deg <= 360:
        raise KernelError(f"angle_deg {angle_deg} must be over 0 and at "
                          f"most 360")
    direction = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}[axis]
    step = angle_deg / count if angle_deg >= 360 else angle_deg / (count - 1)
    shape = model.shape_of(obj)
    made = []
    for k in range(1, count):
        copy = shape.copy()
        copy.rotate(V(0, 0, 0), direction, step * k)
        made.append(copy)
    before = len(model.bodies())
    names = _copies(body_name, made)
    after = len(model.bodies())
    print(f"patterned {body_name} into {count} about {axis} over "
          f"{angle_deg} deg ({step:.2f} deg apart): bodies {before} -> "
          f"{after}; the copies are {names}")
    if after - before != count - 1:
        raise KernelError(
            f"asked for {count} and the body count moved by {after - before}")
    model.log("CircularPatternFeature", base="Pattern", body=body_name,
              count=count)


def pattern_rectangular(body_name, count_x, spacing_x_mm, count_y=1,
                        spacing_y_mm=1.0):
    """Copies of a body in a row or a grid."""
    obj = model.get_body(body_name)
    nx, ny = int(count_x), int(count_y)
    if nx < 1 or ny < 1:
        raise KernelError("a pattern count is at least 1 (1 means no repeat)")
    if nx == 1 and ny == 1:
        raise KernelError(
            "count_x and count_y are both 1, so this pattern would build "
            "nothing")
    shape = model.shape_of(obj)
    made = []
    for iy in range(ny):
        for ix in range(nx):
            if ix == 0 and iy == 0:
                continue
            copy = shape.copy()
            copy.translate(V(ix * spacing_x_mm, iy * spacing_y_mm, 0))
            made.append(copy)
    before = len(model.bodies())
    names = _copies(body_name, made)
    after = len(model.bodies())
    print(f"patterned {body_name} {nx}x{ny}; bodies {before} -> {after} "
          f"(expected {before + nx * ny - 1}); the copies are {names}")
    if after != before + nx * ny - 1:
        raise KernelError(
            f"expected {before + nx * ny - 1} bodies and got {after}")
    model.log("RectangularPatternFeature", base="Pattern", body=body_name,
              count=nx * ny)


# ── materials ───────────────────────────────────────────────────────────────

#: name -> (density g/cm3, colour). What a material IS to this kernel: what a
#: part weighs and what it looks like. Matched loosely, because the planner
#: writes "PLA", "PLA plastic" and "pla (matte white)" for one thing.
MATERIALS = {
    "pla": (1.24, (226, 226, 220)), "petg": (1.27, (206, 222, 232)),
    "abs": (1.04, (232, 228, 214)), "asa": (1.07, (224, 224, 216)),
    "nylon": (1.14, (236, 234, 224)), "tpu": (1.21, (72, 76, 84)),
    "resin": (1.18, (198, 206, 214)), "polycarbonate": (1.20, (214, 226, 234)),
    "polypropylene": (0.90, (236, 238, 236)), "acrylic": (1.18, (212, 230, 238)),
    "aluminium": (2.70, (196, 200, 206)), "aluminum": (2.70, (196, 200, 206)),
    "stainless": (7.93, (188, 192, 198)), "steel": (7.85, (150, 156, 164)),
    "brass": (8.50, (204, 174, 104)), "copper": (8.96, (196, 124, 88)),
    "titanium": (4.51, (168, 172, 178)), "bronze": (8.80, (176, 132, 84)),
    "oak": (0.75, (196, 160, 112)), "walnut": (0.65, (120, 88, 64)),
    "wood": (0.70, (198, 166, 122)), "plywood": (0.68, (208, 180, 136)),
    "glass": (2.50, (206, 228, 232)), "ceramic": (2.40, (236, 232, 222)),
    "stoneware": (2.30, (214, 204, 188)), "porcelain": (2.40, (242, 240, 234)),
    "silicone": (1.10, (220, 96, 88)), "rubber": (1.20, (58, 60, 64)),
}


def material_of(name):
    """(key, density, colour) for a material name, or None when unknown."""
    text = str(name).lower()
    for key in sorted(MATERIALS, key=len, reverse=True):
        if key in text:
            return (key,) + MATERIALS[key]
    return None


def set_material(material, body_names=None):
    """Assign a material to the named bodies, or to every body."""
    known = material_of(material)
    if known is None:
        raise KernelError(
            f"no material matches {material!r}. Known: "
            f"{', '.join(sorted(MATERIALS))}. Name the closest one.")
    key, density, colour = known
    names = _split(body_names) if body_names else model.body_names()
    if not names:
        raise KernelError("there is no body to give a material to")
    for name in names:
        obj = model.get_body(name)
        model.stamp(obj, "material", {"name": str(material), "key": key,
                                      "density_g_cm3": density,
                                      "colour": list(colour)})
        got = model.stamp_of(obj, "material") or {}
        if got.get("key") != key:
            raise KernelError(f"the material did not take on {name!r}")
        grams = model.shape_of(obj).Volume / 1000.0 * density
        print(f"{name}: {material} ({key}, {density} g/cm3) — {grams:.1f} g")
    model.log("MaterialFeature", base="Material", material=str(material),
              bodies=names)


# ── sweep ───────────────────────────────────────────────────────────────────
#
# A profile carried along a path: the one operation behind a handle, a cable,
# a pipe, a rail, a spring's wire. It knows nothing about any of them.

def _sweep_path(points, style):
    """(wire, start point, start tangent, turning, min bend radius, segments).

    *turning* is the total turn of the path in radians, counting a corner of
    a polyline as 2 tan(theta/2) (what a mitred joint adds to a centroid path).
    """
    pts = [V(*p) for p in points]
    for a, b in zip(pts, pts[1:]):
        if (a - b).Length < 1e-6:
            raise KernelError(
                f"two consecutive path points coincide at "
                f"({a.x:g}, {a.y:g}, {a.z:g}): a path moves between its points")
    if style == "polyline" or (style in ("spline", "arc") and len(pts) == 2):
        edge_list = [Part.makeLine(a, b) for a, b in zip(pts, pts[1:])]
        wire = Part.Wire(edge_list)
        turning, segments = 0.0, [(b - a).Length for a, b in zip(pts, pts[1:])]
        for e1, e2 in zip(edge_list, edge_list[1:]):
            t1, t2 = e1.tangentAt(e1.LastParameter), e2.tangentAt(e2.FirstParameter)
            theta = math.acos(max(-1.0, min(1.0, t1.dot(t2))))
            if theta > math.radians(179.0):
                raise KernelError(
                    "the path doubles back on itself at a corner; a section "
                    "cannot turn through 180 degrees")
            turning += 2.0 * math.tan(theta / 2.0)
        first = edge_list[0]
        return wire, pts[0], first.tangentAt(first.FirstParameter), turning, \
            math.inf, segments, edge_list
    if style == "arc":
        if len(pts) != 3:
            raise KernelError(
                f"an arc path is exactly three points (start, a point on the "
                f"arc, end); {len(pts)} were given. For more points use "
                f"path_style spline or polyline")
        try:
            edge = Part.Arc(pts[0], pts[1], pts[2]).toShape()
        except Exception:
            raise KernelError(
                "the three arc points lie on one straight line, so no arc "
                "passes through them. Use a polyline, or move the middle one "
                "off the line") from None
        radius = edge.Curve.Radius
        wire = Part.Wire([edge])
        return wire, pts[0], edge.tangentAt(edge.FirstParameter), \
            wire.Length / radius, radius, [wire.Length], [edge]
    if style != "spline":
        raise KernelError(f"path_style is spline, polyline or arc, not {style!r}")
    curve = Part.BSplineCurve()
    curve.interpolate(pts)
    edge = curve.toShape()
    wire = Part.Wire([edge])
    lo, hi = edge.FirstParameter, edge.LastParameter
    n = 200
    kappas = [edge.curvatureAt(lo + (hi - lo) * i / n) for i in range(n + 1)]
    turning = sum(kappas) / (n + 1) * wire.Length
    top = max(kappas)
    return wire, pts[0], edge.tangentAt(lo), turning, \
        (1.0 / top if top > 1e-9 else math.inf), [wire.Length], [edge]


def sweep(body_name, path_points_mm, profile="circle", profile_dia_mm=None,
          profile_width_mm=None, profile_height_mm=None,
          profile_outline_mm=None, path_style="spline", operation="new"):
    """Carry a profile along a path: a new body, or joined to / cut from one.

    The profile sits at the path's first point, square to the path there.
    `width` runs to the right of the direction of travel and `height` along
    the path's up (world Z, or X when the path starts along Z); an outline's
    points are (right, up, bulge) from the path point.
    """
    if operation not in ("new", "join", "cut"):
        raise KernelError(f"operation is new, join or cut, not {operation!r}")
    pts = [tuple(float(c) for c in p) for p in path_points_mm]
    if len(pts) < 2:
        raise KernelError("a path needs at least two points")
    wire, start, tangent, turning, bend, segments, path_edges = \
        _sweep_path(pts, path_style)
    length = wire.Length
    t0 = V(tangent.x, tangent.y, tangent.z)
    t0.normalize()
    ref = V(0, 0, 1) if abs(t0.z) < 0.999 else V(1, 0, 0)
    up = ref - t0 * ref.dot(t0)
    up.normalize()
    right = t0.cross(up)

    def to3d(a, b):
        return start + right * a + up * b

    if profile == "circle":
        if not profile_dia_mm:
            raise KernelError("a circle profile needs profile_dia_mm")
        if profile_width_mm or profile_height_mm or profile_outline_mm:
            raise KernelError("a circle profile is one diameter: leave out "
                              "width, height and outline")
        pwire = Part.Wire([Part.makeCircle(profile_dia_mm / 2.0, start, t0)])
    elif profile == "rect":
        if not (profile_width_mm and profile_height_mm):
            raise KernelError("a rect profile needs profile_width_mm and "
                              "profile_height_mm")
        if profile_dia_mm or profile_outline_mm:
            raise KernelError("a rect profile is a width and a height: leave "
                              "out the diameter and the outline")
        hw, hh = profile_width_mm / 2.0, profile_height_mm / 2.0
        pwire = helpers.outline_wire(
            [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)], to3d, "sweep")
    elif profile == "outline":
        if not profile_outline_mm:
            raise KernelError("an outline profile needs profile_outline_mm")
        if profile_dia_mm or profile_width_mm or profile_height_mm:
            raise KernelError("an outline profile is its points: leave out "
                              "the diameter, width and height")
        pwire = helpers.outline_wire(_points(profile_outline_mm, "sweep"),
                                     to3d, "sweep")
    else:
        raise KernelError(f"profile is circle, rect or outline, not {profile!r}")
    pface = Part.Face(pwire)
    area = pface.Area
    if area < 1e-6:
        raise KernelError("the profile has no area")
    offset = (pface.CenterOfMass - start).Length

    # the section must fit round every bend, or it crosses itself
    reach = max((v - start).Length for v in pwire.discretize(96))
    if reach >= bend * 0.999:
        raise KernelError(
            f"the profile reaches {reach:.1f} mm from the path and the path "
            f"bends with a radius of {bend:.1f} mm: the section would cross "
            f"itself. Use a smaller profile or a gentler path")
    if len(path_edges) > 1:
        # a mitred corner needs room along both segments
        corners = []
        for e1, e2 in zip(path_edges, path_edges[1:]):
            t1, t2 = e1.tangentAt(e1.LastParameter), e2.tangentAt(e2.FirstParameter)
            corners.append(math.tan(math.acos(max(-1.0, min(1.0, t1.dot(t2)))) / 2.0))
        for i, seg in enumerate(segments):
            need = reach * ((corners[i - 1] if i > 0 else 0.0)
                            + (corners[i] if i < len(corners) else 0.0))
            if need > seg + 1e-6:
                raise KernelError(
                    f"segment {i + 1} of the path is {seg:.1f} mm long and "
                    f"the profile's {reach:.1f} mm reach needs {need:.1f} mm "
                    f"of it to turn the corners at its ends. Lengthen the "
                    f"segment or use a smaller profile")

    target = model.find_body(body_name)
    if operation == "new" and target is not None:
        raise KernelError(
            f"a body named {body_name!r} already exists: a new sweep needs a "
            f"name of its own, or use operation join or cut on that body")
    if operation != "new" and target is None:
        raise KernelError(
            f"no body named {body_name!r} to {operation} the sweep into. The "
            f"design holds {model.body_names()}")

    # Frenet framing is wrong on a spline (measured 2.5% light) and the
    # default corner mode halves a polyline's volume; these are the settings
    # that came out at the exact volume, and the check below keeps them honest.
    solid = _need_solid(wire.makePipeShell([pwire], True, False, 1),
                        "the sweep")
    if solid.Volume < 0:
        solid.reverse()
    swept = abs(solid.Volume)
    slack = area * offset * turning
    want_lo, want_hi = area * length - slack, area * length + slack
    if not (want_lo * 0.99 <= swept <= want_hi * 1.01):
        raise KernelError(
            f"the sweep weighs {swept:.1f} mm3 where a {area:.1f} mm2 profile "
            f"carried {length:.1f} mm along its path is {area * length:.1f}: "
            f"the kernel did not build the sweep it was given")
    box = model.bbox(solid)
    slackbox = reach + 0.05
    for label, p in (("start", pts[0]), ("end", pts[-1])):
        if not (box.XMin - slackbox <= p[0] <= box.XMax + slackbox
                and box.YMin - slackbox <= p[1] <= box.YMax + slackbox
                and box.ZMin - slackbox <= p[2] <= box.ZMax + slackbox):
            raise KernelError(f"the sweep does not reach the path's {label} "
                              f"point {p}")
    print(f"sweep {body_name}: a {profile} profile of {area:.1f} mm2 along a "
          f"{path_style} path of {length:.1f} mm, volume {swept:.1f} mm3, "
          f"x {box.XMin:.1f}..{box.XMax:.1f} y {box.YMin:.1f}..{box.YMax:.1f} "
          f"z {box.ZMin:.1f}..{box.ZMax:.1f} mm")
    if operation == "new":
        model.add_body(body_name, solid)
        model.log("SweepFeature", body=body_name, operation=operation,
                  length_mm=round(length, 3))
        return
    obj = target
    base = model.shape_of(obj)
    before = base.Volume
    result = _need_solid(helpers.one_solid(
        base.fuse(solid) if operation == "join" else base.cut(solid)),
        f"the {operation}")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the {operation} left {body_name!r} in {len(result.Solids)} "
            f"pieces: " + ("the sweep does not touch it. Start or end the "
                           "path inside the body" if operation == "join" else
                           "the sweep cut it in two"))
    if operation == "join":
        overlap = before + swept - result.Volume
        if overlap < max(0.1, 1e-3 * swept):
            raise KernelError(
                f"the sweep touches {body_name!r} along a surface only "
                f"({overlap:.2f} mm3 shared): nothing was joined. Sink the "
                f"path's ends into the body")
    else:
        removed = before - result.Volume
        if removed < max(0.01, 1e-4 * swept):
            raise KernelError(
                f"the sweep removed {removed:.2f} mm3 from {body_name!r}: it "
                f"does not pass through it")
    print(f"{operation}: {body_name} volume {before:.1f} -> "
          f"{result.Volume:.1f} mm3")
    model.set_shape(obj, result)
    model.log("SweepFeature", body=body_name, operation=operation,
              length_mm=round(length, 3))
