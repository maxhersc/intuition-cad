"""The dynamics engine: a design's export run forward in time with MuJoCo
(`SIMULATION_DYNAMICS.md` sections 3.2 and 3.4).

THIS FILE RUNS IN A PROCESS OF ITS OWN, never inside the kernel: the kernel
(`motion.py`) starts it with the harness's Python (`ATHENA_ENGINE_PYTHON`,
which has `mujoco` and, optionally, `coacd`) on two files:

    python3 -I dyn_engine.py <request.json> <answer.json>

so a crash or a long run never touches the design. It imports no FreeCAD and
nothing of the kernel's; the tests import it directly.

The request is `{"export": <dyn_export.export()>, "run": {...}}`, the run
already checked by the kernel (`motion.py`): numbers only, in the export's
units (mm, deg, g, s, N, N*m). The answer is in the same units.

HOW A DESIGN BECOMES A MODEL. Every frame is the world's at the as-built pose
(every joint at 0): a part is a MuJoCo body at the origin, its inertia given
in full (`fullinertia`) about its centre, its joint at the stated origin and
axis. A positive value turns the moving part right-handed about the axis, or
slides it toward +axis, as the kernel's pose does. A rigid joint is a body
nested with no joint. A base stands FREE on the table (a free joint) or is
fixed in space. A gear link is an equality between the two joints at the
ratio (lossless: no efficiency is modelled here). A loop joint (section 3.3)
is an equality `connect` at its origin. Collision shapes are the convex hull of
each body's mesh, or, for a concave body with `coacd` installed, its convex
pieces; MuJoCo collides convex shapes only.

THE DRIVES ARE A PLAIN INTERFACE a motor model can sit behind:

    hold     the joint is held where it starts (an equality); the torque it
             takes is the constraint's
    path     the joint is made to follow [[t, value], ...] (minimum-jerk
             between points: zero speed and acceleration at each); the
             torque it takes is the constraint's
    torque   a stated torque (N*m, or N on a slider) against time, [[t, v]]
    servo    a position loop: torque = kp (target - q) - kd q', clipped to
             +-max; target a value or [[t, v]]
    (none)   the joint is free

A CONTROLLER (`run["controller"]`, CONTROLLER_SIM.md) puts the person's own code
in charge of named actuators instead: it runs in a process of its own
(`dyn_control.py`, `controller_host.py`), is called every `period` steps with
the sensors' readings and its commands are held between calls. A joint an
actuator drives has no `drive` of its own.

A WORLD (`run["world"]`, `dyn_world.py`, docs/sim/world.md) is the project's own
file that adds what is around the design to this model before it is compiled, acts
on it step by step and reads it as sensors for the controller. It runs in this
process; with `live` in it a person drives and the run keeps to the wall clock.

The integrator is MuJoCo's semi-implicit Euler at `dt_s` (RK4 on request:
it is wrong with soft constraints, see `INTEGRATOR`); contacts are MuJoCo's soft contacts with a
time constant of `CONTACT_STEPS` steps.
"""
import hashlib
import json
import math
import os
import sys
import time

G = 9.80665
#: Contacts and holds are soft in MuJoCo: a constraint behaves as a stiff
#: spring-damper whose time constant is this many steps (MuJoCo needs >= 2),
#: and a path's position loop has the same time constant. At 4 a light arm
#: raised along a path went unstable under semi-implicit Euler below 0.5 ms
#: (errors of 16 N*m); at 10 its elbow load is the closed form's to 6e-4,
#: 8e-5 and 2e-5 N*m at 0.5, 0.2 and 0.1 ms (`test_dyn_engine`).
CONTACT_STEPS = 10
#: A body whose convex hull holds this much more volume than it does is
#: concave, and is split into convex pieces when `coacd` is installed.
CONCAVE_RATIO = 1.05
#: CoACD's concavity threshold and the most pieces one body may become.
COACD_THRESHOLD = 0.05
COACD_MAX_PIECES = 24
#: Pairs whose collision shapes are closer than this at the start are not
#: tested for contact (they touch or overlap by design, or their hulls do).
START_CLEAR_MM = 0.05
#: A contact deeper than this is reported. mm.
DEPTH_MM = 0.01
#: A support point of a free base higher than this above the table has left
#: it. mm.
LIFT_MM = 0.1
#: MuJoCo's semi-implicit Euler. RK4 conserves a free pendulum's energy to
#: 1e-9 but, with soft constraints (holds, links, contacts), gave an elbow
#: 0.27 to 1.29 N*m where inverse dynamics says 0.147, growing as the step
#: shrank; Euler gave 0.1471 at 1 ms and 0.2 ms (2026-12-04, docs/sim/dynamics.md).
INTEGRATOR = "Euler"
#: Steps of settling before t = 0, while holds and the table take the weight.
SETTLE_STEPS = 25 * CONTACT_STEPS
#: The most points the full series file holds per quantity.
SERIES_POINTS = 20000


def _f(x, places=6):
    return round(float(x), places) + 0.0


def _beside(file):
    """A module beside this file, loaded by path (the engine runs as a
    script with `-I`, so nothing beside it is importable by name)."""
    import importlib.util
    name = "athena_" + file
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, os.path.join(os.path.dirname(os.path.abspath(__file__)), file + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# ── collision shapes ────────────────────────────────────────────────────────

def _read_mesh(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data["v"], data["f"]


def _hull_volume_mm3(vertices_mm):
    """The volume of the convex hull of the points, read from MuJoCo itself
    (a mesh geom of density 1 kg/m3 weighs its hull's volume in m3)."""
    import mujoco
    v = " ".join(f"{x * 1e-3:.9g}" for x in vertices_mm)
    xml = (f'<mujoco><asset><mesh name="m" vertex="{v}" inertia="convex"/></asset>'
           f'<worldbody><body><freejoint/><geom type="mesh" mesh="m" density="1"/>'
           f'</body></worldbody></mujoco>')
    m = mujoco.MjModel.from_xml_string(xml)
    return float(m.body_mass[1]) * 1e9


def collision_pieces(name, record, folder, budget_s=60.0, hull_only=False):
    """The convex pieces (each a flat list of vertices in mm) a body collides
    as, kept by the mesh itself in `hulls/` beside the exports, so an edit of the
    design works out again only the bodies it changed, and the same body at two
    places (four wheels) is worked out once. *hull_only*: its one convex
    hull whatever its shape (`convex`). Returns (pieces, how)."""
    mesh = record["mesh"]
    if hull_only:
        return [_read_mesh(mesh)[0]], {"method": "hull", "note": "taken as its convex hull, as asked (`convex`)"}
    v, f = _read_mesh(mesh)
    corner = [min(v[i::3]) for i in range(3)]

    def moved(points, sign):
        return [x + sign * corner[i % 3] for i, x in enumerate(points)]

    key = hashlib.sha256(json.dumps([[round(x, 3) + 0.0 for x in moved(v, -1)], list(f)]).encode()).hexdigest()[:24]
    keep = os.path.join(os.path.dirname(os.path.abspath(folder)), "hulls", key + ".json")
    if os.path.exists(keep):
        with open(keep, encoding="utf-8") as fh:
            got = json.load(fh)
        return [moved(p, 1) for p in got["pieces"]], got["how"]
    how = {"method": "hull", "volume_mm3": _f(record["volume_mm3"], 3)}
    pieces = [v]
    try:
        hull = _hull_volume_mm3(v)
        how["hull_volume_mm3"] = _f(hull, 3)
        ratio = hull / max(record["volume_mm3"], 1e-12)
        how["hull_ratio"] = _f(ratio, 4)
    except Exception as exc:          # a mesh MuJoCo cannot hull
        how["note"] = f"its hull could not be measured ({exc})"
        ratio = 1.0
    if ratio > CONCAVE_RATIO:
        try:
            import coacd
            import numpy as np
            coacd.set_log_level("error")
            started = time.monotonic()
            parts = coacd.run_coacd(
                coacd.Mesh(np.array(v, dtype=float).reshape(-1, 3),
                           np.array(f, dtype=int).reshape(-1, 3)),
                threshold=COACD_THRESHOLD, max_convex_hull=COACD_MAX_PIECES)
            pieces = [[float(x) for x in np.asarray(pv).reshape(-1)]
                      for pv, _ in parts]
            how.update(method="coacd", pieces=len(pieces),
                       seconds=_f(time.monotonic() - started, 2))
            if time.monotonic() - started > budget_s:
                how["note"] = "the decomposition took longer than its budget"
        except ImportError:
            how["note"] = ("concave, but coacd is not installed, so it collides "
                           "as its single convex hull, which is bigger than it")
    os.makedirs(os.path.dirname(keep), exist_ok=True)
    part = f"{keep}.{os.getpid()}"
    with open(part, "w", encoding="utf-8") as fh:
        json.dump({"pieces": [moved(p, -1) for p in pieces], "how": how}, fh)
    os.replace(part, keep)              # (two runs may be at it at once)
    return pieces, how


# ── the model ───────────────────────────────────────────────────────────────

AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1),
        "-x": (-1, 0, 0), "-y": (0, -1, 0), "-z": (0, 0, -1)}


def _axis(name):
    a = AXES.get(str(name).strip().lower())
    if a is None:
        raise ValueError(f"a joint's axis {name!r} is not one of {sorted(AXES)}")
    return a


def _vec(v, scale=1e-3):
    return " ".join(f"{x * scale:.9g}" for x in v)


def dofs(joint):
    """[(MuJoCo joint name, type, unit scale to SI, unit)] of a joint."""
    motion = joint["motion"]
    n = joint["name"]
    if motion == "revolute":
        return [(n, "hinge", math.pi / 180, "deg")]
    if motion == "slider":
        return [(n, "slide", 1e-3, "mm")]
    if motion == "cylindrical":
        return [(n + ":turn", "hinge", math.pi / 180, "deg"),
                (n + ":slide", "slide", 1e-3, "mm")]
    if motion == "ball":
        return [(n, "ball", None, None)]
    return []


def plan(export, run):
    """Which part sits under which, the bases and how each is held."""
    joints = [j for j in export["joints"] if not j.get("loop")]
    parent, via = {}, {}
    for j in joints:
        if j["moving"] in parent:
            continue
        parent[j["moving"]], via[j["moving"]] = j["fixed"], j
    parts = {p["name"]: p for p in export["parts"]}
    children = {}
    for child, par in parent.items():
        children.setdefault(par, []).append(child)
    bases = {}
    for p in export["parts"]:
        if p["name"] in parent:
            continue
        base_mode = (run.get("base_of") or {}).get(p["name"], run.get("base", "auto"))
        if base_mode == "fixed":
            bases[p["name"]] = "fixed"
        elif base_mode == "table":
            bases[p["name"]] = "table"
        else:
            bases[p["name"]] = "table" if p.get("on_table") else "fixed"
    return parts, parent, via, children, bases


def build_xml(export, run, exclude=(), hulls=None):
    """The MJCF of *export* under *run*'s drives. *exclude*: part pairs not
    tested for contact. *hulls*: {body: pieces} (else each body's mesh)."""
    dt = float(run["dt_s"])
    tc = max(CONTACT_STEPS * dt, 2 * dt)
    parts, parent, via, children, bases = plan(export, run)
    bodies = export["bodies"]
    drives = run.get("drives", {})
    friction = run.get("friction", {})
    damping = run.get("damping", {})
    springs = run.get("springs") or {}
    mu = float(run.get("table_friction") or 0.0)
    # no friction is a contact with no friction directions: a friction of 0 in a cone that has
    # them is ill-conditioned, and threw a machine on four sprung legs off the table
    def grip(mu):
        return f'friction="{mu} 0.005 0.0001"' if mu > 0 else 'condim="1"'

    def put(part):
        """Where the frame of a part's design is, in the world (`dyn_fleet.py`)."""
        at = (run.get("placed") or {}).get((run.get("design_of") or {}).get(part, ""))
        return (f'pos="{_vec(at[:3])}" quat="{" ".join(f"{x:.12g}" for x in at[3:])}"' if at else 'pos="0 0 0"')

    slip = grip(mu)
    # An accelerating frame (a machine on a moving vehicle) is the same as
    # gravity minus that acceleration (d'Alembert): g_eff = g - a.
    acc = run.get("frame_acceleration_mps2") or [0.0, 0.0, 0.0]
    down = run.get("gravity", True)
    down = down if isinstance(down, list) else [0.0, 0.0, -G if down else 0.0]
    gravity = " ".join(f"{g - a:.9g}" for g, a in zip(down, acc))
    collide = run.get("collisions", True)
    # a controlled motor's rotor, reflected through its transmission (N^2 J),
    # is inertia the joint carries: MuJoCo's `armature`
    acting = _beside("dyn_fleet").controllers_of(run)
    armature = {a["joint"]: a["armature_kgm2"] for c in acting.values()
                for a in (c.get("actuators") or {}).values() if a.get("armature_kgm2")}
    assets, worldbody, actuators, equalities = [], [], [], []
    mesh_ids = {}
    standing = _standing(export, bases)

    def geoms(body_names, owner):
        out, its = [], grip((run.get("slip_of") or {}).get(owner, mu))
        for b in body_names:
            pieces = (hulls or {}).get(b)
            if pieces is None:
                pieces = [_read_mesh(bodies[b]["mesh"])[0]]
            for k, piece in enumerate(pieces):
                mname = f"m{len(mesh_ids)}"
                mesh_ids[(b, k)] = mname
                assets.append(f'<mesh name="{mname}" vertex="{_vec(piece)}" '
                              f'inertia="convex"/>')
                # with `collisions` off a machine standing free still stands on the table
                flags = ('contype="1" conaffinity="1"' if collide else
                         f'contype="0" conaffinity="{int(owner in standing)}"')
                out.append(f'<geom name="{owner}|{b}|{k}" type="mesh" mesh="{mname}" '
                           f'{flags} {its} '
                           f'solref="{tc:.6g} 1" group="{2 if (run.get("design_of") or {}).get(owner) else 1}"/>')
        return out

    # a spring between two points with a rigid stop: a site at each end, and a
    # tendon between them whose limited length the stop is (its force and its
    # damper are applied step by step, `simulate`)
    sites, tendons = {}, []
    for key, s in springs.items():
        if not s.get("between") or s["stop_stiffness"] or (s["stop_low"], s["stop_high"]) == (None, None):
            continue
        for n, end in enumerate(s["between"]):
            sites.setdefault(_end_body(export, end), []).append(
                f'<site name="ps:{key}:{n}" pos="{_vec(end["at"])}" size="0.0005"/>')
        lo = (s["stop_low"] or 0.0) * 1e-3
        hi = 1e3 if s["stop_high"] is None else s["stop_high"] * 1e-3
        tendons.append(f'<spatial name="ps:{key}" limited="true" range="{lo:.12g} {hi:.12g}" '
                       f'solreflimit="{tc:.6g} 1"><site site="ps:{key}:0"/>'
                       f'<site site="ps:{key}:1"/></spatial>')

    def inertial(p):
        m = p.get("mass_g") or 0.0
        if m <= 0 or p.get("com_mm") is None:
            # A part with nothing that weighs: a speck, so MuJoCo can move it.
            return '<inertial pos="0 0 0" mass="1e-9" diaginertia="1e-15 1e-15 1e-15"/>'
        i = p["inertia_g_mm2"]
        k = 1e-9      # g*mm^2 -> kg*m^2
        full = [i[0][0] * k, i[1][1] * k, i[2][2] * k, i[0][1] * k, i[0][2] * k,
                i[1][2] * k]
        # MuJoCo refuses a tensor that is not positive definite by a margin:
        # a thin or point-like part is lifted to a tiny floor.
        floor = 1e-15
        full = [max(full[0], floor), max(full[1], floor), max(full[2], floor)] + full[3:]
        return (f'<inertial pos="{_vec(p["com_mm"])}" mass="{m * 1e-3:.9g}" '
                f'fullinertia="{" ".join(f"{x:.9g}" for x in full)}"/>')

    def joint_xml(j):
        out = []
        for name, kind, scale, _ in dofs(j):
            attrs = [f'name="{name}"', f'type="{kind}"', f'pos="{_vec(j["origin_mm"])}"']
            if kind != "ball":
                attrs.append(f'axis="{" ".join(str(a) for a in _axis(j["axis"]))}"')
                lo, hi = j.get("min"), j.get("max")
                if kind == "hinge" and j["motion"] == "cylindrical":
                    lo = hi = None      # a cylindrical joint's limits are its slide's
                s = springs.get(name)
                if s and not s["stop_stiffness"]:
                    # a rigid stop is a limit of the joint, within the design's own
                    if s["stop_low"] is not None:
                        lo = s["stop_low"] if lo is None else max(lo, s["stop_low"])
                    if s["stop_high"] is not None:
                        hi = s["stop_high"] if hi is None else min(hi, s["stop_high"])
                if lo is not None or hi is not None:
                    lo = -1e6 if lo is None else lo
                    hi = 1e6 if hi is None else hi
                    attrs.append(f'range="{lo * scale:.9g} {hi * scale:.9g}" '
                                 f'limited="true" solreflimit="{tc:.6g} 1"')
            fr = friction.get(j["name"])
            if fr:
                attrs.append(f'frictionloss="{fr:.9g}"')
            if armature.get(j["name"]) and kind == "hinge":
                attrs.append(f'armature="{armature[j["name"]]:.9g}"')
            # per deg -> per rad, per mm -> per m
            per_si = 180 / math.pi if kind == "hinge" else 1e3
            s = springs.get(name)
            dm = 0.0 if kind == "ball" else damping.get(j["name"], 0.0)
            if s:
                # a damper that differs each way is set step by step (`simulate`)
                dm += max(s["damping_compression"], s["damping_extension"])
                if s["stiffness"] and not s["curve"]:
                    # MuJoCo's own joint spring, its preload as a shifted rest
                    rest = (s["free_at"] + s["preload"] / s["stiffness"]) * scale
                    attrs.append(f'stiffness="{s["stiffness"] * per_si:.9g}"')
                    attrs.append(f'springref="{rest:.12g}"')
            if dm:
                attrs.append(f'damping="{dm * per_si:.9g}"')
            out.append(f'<joint {" ".join(attrs)}/>')
        return out

    def body(name, depth):
        p = parts[name]
        lines = [f'<body name="{name}" {put(name) if name in bases else 'pos="0 0 0"'}>']
        if name in bases:
            if bases[name] == "table":
                lines.append(f'<freejoint name="{name}:free"/>')
        else:
            j = via[name]
            if j["motion"] != "rigid":
                lines += joint_xml(j)
        lines.append(inertial(p))
        lines += geoms(p["bodies"], name)
        lines += sites.get(name, [])
        if run.get("tip") and run["tip"]["part"] == name:
            lines.append(f'<site name="tip" pos="{_vec(run["tip"]["at_mm"])}" size="0.001"/>')
        for c in sorted(children.get(name, [])):
            lines += body(c, depth + 1)
        lines.append("</body>")
        return lines

    worldbody.append(f'<geom name="table" type="plane" size="0 0 1" '
                     f'{slip} solref="{tc:.6g} 1" '
                     f'contype="1" conaffinity="1"/>')
    worldbody += sites.get("world", [])
    for loose in export.get("loose", []):
        worldbody.append(f'<body name="loose:{loose["name"]}" {put("loose:" + loose["name"])}>')
        worldbody += geoms(loose["bodies"], f'loose:{loose["name"]}')
        worldbody += sites.get(f'loose:{loose["name"]}', [])
        worldbody.append("</body>")
    for b in sorted(bases):
        worldbody += body(b, 0)

    # gear links: driven = ratio x driver, in SI units of each joint
    joints = {j["name"]: j for j in export["joints"]}
    for k in export.get("links", []):
        a, b = joints.get(k["driver"]), joints.get(k["driven"])
        if not a or not b or not dofs(a) or not dofs(b):
            continue
        da, db = dofs(a)[0], dofs(b)[0]
        if da[2] is None or db[2] is None:
            continue
        r = k["ratio"] * db[2] / da[2]
        equalities.append(f'<joint name="link:{k["name"]}" joint1="{db[0]}" '
                          f'joint2="{da[0]}" polycoef="0 {r:.12g} 0 0 0" '
                          f'solref="{tc:.6g} 1"/>')
    # loop joints: the two parts held together at the joint's origin
    for j in export["joints"]:
        if j.get("loop"):
            equalities.append(f'<connect name="loop:{j["name"]}" body1="{j["moving"]}" '
                              f'body2="{j["fixed"]}" anchor="{_vec(j["origin_mm"])}" '
                              f'solref="{tc:.6g} 1"/>')
    # drives
    start = run.get("start", {})
    for name, d in sorted(drives.items()):
        j = joints[name]
        mj, kind, scale, _ = dofs(j)[0]
        if d["kind"] == "hold":
            q0 = start.get(name, 0.0) * scale
            equalities.append(f'<joint name="drive:{name}" joint1="{mj}" '
                              f'polycoef="{q0:.12g} 0 0 0 0" solref="{tc:.6g} 1"/>')
        elif d["kind"] == "path":
            # a stiff position loop with the path's speed fed forward; its
            # gains are set from the joint's inertia once compiled (`_path_gains`)
            actuators.append(f'<general name="drive:{name}" joint="{mj}" '
                             f'gaintype="fixed" biastype="affine" gainprm="1" '
                             f'biasprm="0 -1 0" ctrllimited="false" forcelimited="false"/>')
        elif d["kind"] == "torque":
            actuators.append(f'<motor name="drive:{name}" joint="{mj}" gear="1" '
                             f'ctrllimited="false"/>')
        elif d["kind"] == "servo":
            kp = d["kp"] / scale
            kd = d["kd"] / scale
            lim = (f'forcelimited="true" forcerange="{-d["max"]:.9g} {d["max"]:.9g}"'
                   if d.get("max") else 'forcelimited="false"')
            actuators.append(f'<general name="drive:{name}" joint="{mj}" '
                             f'gaintype="fixed" biastype="affine" '
                             f'gainprm="{kp:.9g}" biasprm="0 {-kp:.9g} {-kd:.9g}" '
                             f'ctrllimited="false" {lim}/>')
    # a controller's actuators: a plain force on the joint, set every step from
    # the actuator's model and the command it holds (`dyn_control.Actuator`)
    for name, a in sorted((f"{who}/{n}" if who else n, a) for who, c in acting.items()
                          for n, a in (c.get("actuators") or {}).items()):
        mj = dofs(joints[a["joint"]])[0][0]
        actuators.append(f'<motor name="act:{name}" joint="{mj}" gear="1" '
                         f'ctrllimited="false"/>')
    # SETTLING: before t = 0 the joints that are free, or driven by a stated
    # torque or a servo, are held where they start while the holds, the paths'
    # loops and the table take the weight; they are let go at t = 0
    for j in export["joints"]:
        if j.get("loop") or (j["name"] in drives and drives[j["name"]]["kind"] in
                             ("hold", "path")):
            continue
        for k, (mj, kind, scale, _) in enumerate(dofs(j)):
            if kind == "ball" or (k and j["motion"] != "cylindrical"):
                continue
            q0 = (start.get(j["name"], 0.0) if k == 0 else 0.0) * scale
            equalities.append(f'<joint name="settle:{mj}" joint1="{mj}" '
                              f'polycoef="{q0:.12g} 0 0 0 0" solref="{tc:.6g} 1"/>')
    excl = "".join(f'<exclude body1="{a}" body2="{b}"/>' for a, b in sorted(exclude))
    xml = (f'<mujoco model="design">'
           f'<compiler angle="radian" inertiafromgeom="false" autolimits="true"/>'
           f'<option timestep="{dt:.9g}" gravity="{gravity}" '
           f'integrator="{run.get("integrator", INTEGRATOR)}">'
           f'<flag energy="enable"/></option>'
           f'<asset>{"".join(assets)}</asset>'
           f'<worldbody>{"".join(worldbody)}</worldbody>'
           f'<contact>{excl}</contact>'
           f'<equality>{"".join(equalities)}</equality>'
           + (f'<tendon>{"".join(tendons)}</tendon>' if tendons else "") +
           f'<actuator>{"".join(actuators)}</actuator></mujoco>')
    return xml, bases


# ── profiles ────────────────────────────────────────────────────────────────

def _min_jerk(points, t):
    """The value of a minimum-jerk path through [[t, v], ...] at *t*: each
    segment eases from rest to rest (s = 10u^3 - 15u^4 + 6u^5). Returns
    (value, speed, acceleration)."""
    if t <= points[0][0]:
        return points[0][1], 0.0, 0.0
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t <= t1:
            span = t1 - t0
            if span <= 0:
                return v1, 0.0, 0.0
            u = (t - t0) / span
            s = 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5
            ds = (30 * u ** 2 - 60 * u ** 3 + 30 * u ** 4) / span
            dds = (60 * u - 180 * u ** 2 + 120 * u ** 3) / span ** 2
            return v0 + (v1 - v0) * s, (v1 - v0) * ds, (v1 - v0) * dds
    return points[-1][1], 0.0, 0.0


def _linear(points, t):
    if t <= points[0][0]:
        return points[0][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t <= t1:
            return v0 if t1 <= t0 else v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return points[-1][1]


# ── a run ───────────────────────────────────────────────────────────────────

def _compile(xml):
    import mujoco
    return mujoco.MjModel.from_xml_string(xml)


def _end_body(export, end):
    """The model's body an end of a point spring is on: "world" for the ground."""
    if end.get("body") is None:
        return "world"
    return export["bodies"][end["body"]]["part"] or f"loose:{end['body']}"


def _cfrc_has_tendon_limits():
    """Whether this MuJoCo's `cfrc_ext` counts a tendon limit's force: asked of it, on one mass
    held by a tendon, since versions differ and a joint's load must count the force once."""
    import mujoco
    m = mujoco.MjModel.from_xml_string(
        '<mujoco><worldbody><site name="b" pos="0 0 1"/><body name="m" pos="0 0 0">'
        '<joint type="slide" axis="0 0 1"/><geom size="0.01" mass="1" contype="0" conaffinity="0"/>'
        '<site name="a"/></body></worldbody><tendon><spatial limited="true" range="0 0.9">'
        '<site site="a"/><site site="b"/></spatial></tendon></mujoco>')
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)         # 1 m long, limited to 0.9: the limit is pushing
    mujoco.mj_rnePostConstraint(m, d)
    return abs(float(d.cfrc_ext[1][5])) > 1e-6


class _PointSprings:
    """The springs between two points: each step, the force along the line between the ends,
    on the body at each (`xfrc_applied`, so what a joint carries includes it)."""

    def __init__(self, m, d, export, springs, sp, dt):
        import mujoco
        import numpy as np
        self.m, self.d, self.sp, self.mujoco, self.np = m, d, sp, mujoco, np
        self.rows, self.u, self.notes = [], {}, []
        self.counted = None                 # whether `cfrc` already has a rigid stop's force
        for key, s in springs.items():
            if not s.get("between"):
                continue
            ends = []
            for end in s["between"]:
                body = _end_body(export, end)
                bid = 0 if body == "world" else mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, body)
                ends.append((bid, np.array(end["at"], float) * 1e-3))
            self.rows.append({"key": key, "s": s, "ends": ends, "n": np.zeros(3),
                              "law": sp.Law(key, s["force"]) if s.get("force") else None,
                              "tendon": mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_TENDON, f"ps:{key}"),
                              "reached": {"low": None, "high": None}, "peak": None, "last": None})
        if any(row["tendon"] >= 0 for row in self.rows):
            self.counted = _cfrc_has_tendon_limits()
        M = np.zeros((m.nv, m.nv))
        if self.rows and m.nv:
            mujoco.mj_fullM(m, d, M)
        for row in self.rows:
            s = row["s"]
            _, J, _, _ = self.state(row)
            if not m.nv:
                continue
            give = float(J @ np.linalg.solve(M, J))       # 1 / the mass the spring feels
            k = s["stiffness"] + (s["stop_stiffness"] or 0.0)
            if s["curve"]:
                k += max(abs((b[1] - a[1]) / (b[0] - a[0])) for a, b in zip(s["curve"], s["curve"][1:]))
            c = max(s["damping_compression"], s["damping_extension"])
            if math.sqrt(max(k * 1e3 * give, 0.0)) * dt > 0.2 or c * 1e3 * give * dt > 0.5:
                self.notes.append(f"the spring {row['key']} is stiff or damped for this step: give a "
                                  f"smaller dt_s")

    def state(self, row):
        """(length mm, d length / d qpos, the two points m, the unit vector from 0 to 1)."""
        np, d = self.np, self.d
        points, jacs = [], []
        for bid, local in row["ends"]:
            point = d.xpos[bid] + d.xmat[bid].reshape(3, 3) @ local
            J = np.zeros((3, self.m.nv))
            self.mujoco.mj_jac(self.m, d, J, None, point, bid)
            points.append(point)
            jacs.append(J)
        delta = points[1] - points[0]
        length = float(np.linalg.norm(delta))
        if length > 1e-9:
            row["n"] = delta / length           # (at no length, the last direction)
        return length * 1e3, row["n"] @ (jacs[1] - jacs[0]), points, row["n"]

    def forces(self, row):
        """Now: length, speed (mm/s), points, unit, spring, damper, elastic stop (N)."""
        s = row["s"]
        length, J, points, n = self.state(row)
        speed = float(J @ self.d.qvel) * 1e3
        spring = self.sp.push(s, length, row["law"], speed, float(self.d.time), self.u.get(row["key"]))
        damper = -s["damping_compression" if speed >= 0 else "damping_extension"] * speed
        return length, speed, points, n, spring, damper, self.sp.stop_push(s, length)

    def put(self, row, points, force):
        """*force* (N, apart) on the body at each end."""
        np, d = self.np, self.d
        for (bid, _), point, sign in zip(row["ends"], points, (-1.0, 1.0)):
            if bid:
                f = sign * force * row["n"]
                d.xfrc_applied[bid, :3] += f
                d.xfrc_applied[bid, 3:] += np.cross(point - d.xipos[bid], f)

    def apply(self):
        for row in self.rows:
            _, _, points, _, spring, damper, stop = self.forces(row)
            self.put(row, points, spring + damper + stop)

    def rigid(self, row, length):
        """The push of a rigid stop now: the tendon limit's, as the solver found it."""
        d, s = self.d, row["s"]
        if row["tendon"] < 0 or not d.nefc:
            return 0.0
        sel = ((d.efc_type[:d.nefc] == self.mujoco.mjtConstraint.mjCNSTR_LIMIT_TENDON)
               & (d.efc_id[:d.nefc] == row["tendon"]))
        if not sel.any():
            return 0.0
        size = float(d.efc_force[:d.nefc][sel].sum())
        lo, hi = s["stop_low"], s["stop_high"]
        high = lo is None or (hi is not None and length > (lo + hi) / 2)
        return -size if high else size

    def ends_at(self, row, points, total):
        """What each end's mount takes, for a load case or a stress."""
        out = []
        for end, (bid, _), point, sign in zip(row["s"]["between"], row["ends"], points, (-1.0, 1.0)):
            f = sign * total * row["n"]
            turn = self.d.xmat[bid].reshape(3, 3)
            out.append({"body": end.get("body"), "at": end["at"],
                        "point_mm": [_f(v * 1e3, 4) for v in point],
                        "force_n": [_f(v, 6) for v in f],
                        "force_body_n": [_f(v, 6) for v in turn.T @ f]})
        return out


def _part_of_geom(m, gid):
    import mujoco
    name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, gid) or ""
    return name.split("|")[0] if "|" in name else ("table" if name == "table" else name)


def _set_start(m, d, export, run):
    import mujoco
    for jname, value in (run.get("start") or {}).items():
        j = next((x for x in export["joints"] if x["name"] == jname), None)
        if j is None or not dofs(j):
            continue
        mj, kind, scale, _ = dofs(j)[0]
        if scale is None:
            continue
        jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, mj)
        d.qpos[m.jnt_qposadr[jid]] = value * scale


def _standing(export, bases):
    """The parts of every machine whose base stands free on the table: {part: its base}. It may
    stand on its legs or wheels, so the table holds up all of them."""
    return {part: p["name"] for p in export["parts"] if bases.get(p["name"]) == "table"
            for part in (p.get("subtree") or [p["name"]])}


def start_contacts(m, d):
    """Part pairs whose collision shapes are within START_CLEAR_MM at the
    start: {(a, b): least distance mm}."""
    out = {}
    for c in _contacts(d):
        a, b = _part_of_geom(m, c[0]), _part_of_geom(m, c[1])
        if a == b:
            continue
        key = tuple(sorted((a, b)))
        out[key] = min(out.get(key, math.inf), c[2] * 1e3)
    return {k: v for k, v in out.items() if v < START_CLEAR_MM}


def _contacts(d):
    n = d.ncon
    if n == 0:
        return []
    g1, g2, dist = d.contact.geom1[:n], d.contact.geom2[:n], d.contact.dist[:n]
    return list(zip(g1.tolist(), g2.tolist(), dist.tolist()))


def assembled(export, run, hulls=None):
    """(MuJoCo XML, {base: mode}, model, data at the start, {pair of parts not tested: gap})."""
    import mujoco
    xml, bases = build_xml(export, run, hulls=hulls)
    m = _compile(xml)
    d = mujoco.MjData(m)
    _set_start(m, d, export, run)
    mujoco.mj_forward(m, d)
    excluded = {}
    if run.get("collisions", True):
        # a base standing free on the table must stand on it: its own contact
        # with the table is never excluded, nor that of a leg or a wheel of its
        # machine that touches the table (one drawn below it still is)
        standing = _standing(export, bases)
        of = run.get("design_of") or {}         # (two designs that touch are two things that touch)
        excluded = {k: v for k, v in start_contacts(m, d).items()
                    if len({of.get(p, "") for p in k if p != "table"}) == 1 and not ("table" in k and any(bases.get(p) == "table" or (p in standing and v > -START_CLEAR_MM)
                                                 for p in k))}
        # parts a joint or a gear link ties together are never tested
        for j in export["joints"]:
            excluded.setdefault(tuple(sorted((j["moving"], j["fixed"]))), None)
        joints_by = {j["name"]: j for j in export["joints"]}
        for k in export.get("links", []):
            a, b = joints_by.get(k["driver"]), joints_by.get(k["driven"])
            if a and b:
                excluded.setdefault(tuple(sorted((a["moving"], b["moving"]))), None)
        pairs = [p for p in excluded if "table" not in p]
        named = [(a.replace("table", "world"), b.replace("table", "world"))
                 for a, b in excluded if "table" in (a, b)]
        xml, bases = build_xml(export, run, exclude=pairs + named, hulls=hulls)
        m = _compile(xml)
        d = mujoco.MjData(m)
        _set_start(m, d, export, run)
        mujoco.mj_forward(m, d)
    return xml, bases, m, d, excluded


def spec_of(request):
    """The design of a request (`motion`'s, prepared and not run) as a MuJoCo `MjSpec`, for a
    simulation of the project's own: its parts with the masses and inertias of their exact solids,
    its joints, links and motors, and its collision shapes."""
    import mujoco
    export, run = request["export"], request["run"]
    spec = mujoco.MjSpec.from_string(assembled(export, run, hulls_of(export, run)[0])[0])
    spec.compiler.inertiafromgeom = mujoco.mjtInertiaFromGeom.mjINERTIAFROMGEOM_AUTO
    return spec


def simulate(export, run, hulls=None, hull_notes=None, exchange=None, give_up=None, talk=None):
    """Run *export* under *run*. Returns the answer dict (mm, deg, N, N*m, J).

    *exchange*(what this run is at) -> what others hold on it until the next, called every
    `run["exchange_steps"]` steps and at the end: `simulate("coupled")`. *give_up*(why, error):
    what ends the process when a call into the world's file never returns."""
    import mujoco
    import numpy as np

    started = time.monotonic()
    dt = float(run["dt_s"])
    duration = float(run["duration_s"])
    limit_s = float(run.get("time_limit_s", 30.0))
    xml, bases, m, d, excluded = assembled(export, run, hulls)

    # what the project says is around it (docs/sim/world.md)
    world = live = None
    if run.get("world"):
        dw = _beside("dyn_world")
        _beside("files_read").follow()
        live = dw.Live.reached(run["world"]["live"]) if run["world"].get("live") else None
        if live:
            run["world"]["live"]["said"] = live
        world = dw.World(run["world"], export, run, live)
        world._talk = talk
        if give_up:
            world.watch(give_up)
        m = world.compiled(xml)
        d = mujoco.MjData(m)
        _set_start(m, d, export, run)
        mujoco.mj_forward(m, d)
        world.ready(d)

    joints = [j for j in export["joints"] if not j.get("loop") and dofs(j)
              and dofs(j)[0][1] != "ball"]
    jinfo = []
    for j in joints:
        for mj, kind, scale, unit in dofs(j):
            jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, mj)
            jinfo.append({"name": mj, "joint": j["name"], "kind": kind,
                          "scale": scale, "unit": unit, "jid": jid,
                          "qadr": m.jnt_qposadr[jid], "vadr": m.jnt_dofadr[jid],
                          "body": m.jnt_bodyid[jid]})
    first_dof = {}
    for j in jinfo:
        first_dof.setdefault(j["joint"], j["name"])
    drives = run.get("drives", {})
    eq_of, act_of = {}, {}
    for name, dspec in drives.items():
        if dspec["kind"] == "hold":
            eq_of[name] = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_EQUALITY, f"drive:{name}")
        else:
            act_of[name] = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, f"drive:{name}")
    site = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, "tip") if run.get("tip") else -1
    # the person's controller (CONTROLLER_SIM.md): started before t = 0
    loop, stop, act_ids = None, None, {}
    acting = _beside("dyn_fleet").controllers_of(run)
    if acting:
        ctl = _beside("dyn_control")
        loop = (ctl.Loop(acting[""], dt, jinfo, workdir=os.getcwd(), world=world) if list(acting) == [""]
                else ctl.Loops(acting, dt, jinfo, workdir=os.getcwd(), world=world))
        act_ids = {n: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, f"act:{n}")
                   for n in loop.actuators}
        try:
            loop.start()
        except ctl.Stop as exc:
            stop = exc
    free_bases = [b for b, mode in bases.items() if mode == "table"]
    base_ids = {b: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, b) for b in bases}
    # the support points of each free base: hull vertices on the table at start
    supports, drawn = {}, set(world._drawn[1]) if world else set()
    for b in free_bases:
        bid = base_ids[b]
        pts = []
        for g in range(m.ngeom):
            if m.geom_bodyid[g] != bid or m.geom_type[g] != mujoco.mjtGeom.mjGEOM_MESH or g in drawn:
                continue
            mid = m.geom_dataid[g]
            va, vn = m.mesh_vertadr[mid], m.mesh_vertnum[mid]
            local = m.mesh_vert[va:va + vn]
            placed = d.geom_xpos[g] + local @ d.geom_xmat[g].reshape(3, 3).T
            pts.append(placed[placed[:, 2] < 0.05e-3])
        allp = np.vstack(pts) if pts else np.zeros((0, 3))
        # in the base body's own frame (identity at the start)
        supports[b] = allp - d.xpos[bid]
    # and the legs or wheels each stands on: a part is on the table while its lowest point is
    legs, feet = {b: [] for b in free_bases}, set()
    table_geom = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "table")
    owner = {mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, p): b
             for p, b in _standing(export, bases).items() if p != b}
    for bid, b in owner.items():
        for g in range(m.ngeom):
            if m.geom_bodyid[g] == bid and m.geom_type[g] == mujoco.mjtGeom.mjGEOM_MESH and g not in drawn:
                mid = m.geom_dataid[g]
                local = m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid] + m.mesh_vertnum[mid]]
                low = float((d.geom_xpos[g] + local @ d.geom_xmat[g].reshape(3, 3).T)[:, 2].min())
                if abs(low) < START_CLEAR_MM * 1e-3:
                    legs[b].append((g, local))
                    feet.add(_part_of_geom(m, g))

    nsteps = int(round(duration / dt))
    nj = len(jinfo)
    times = np.zeros(nsteps + 1)
    Q = np.zeros((nsteps + 1, nj))
    QD = np.zeros((nsteps + 1, nj))
    LOAD = np.zeros((nsteps + 1, nj))
    DRIVE = np.full((nsteps + 1, nj), np.nan)
    FACROSS = np.zeros((nsteps + 1, nj))
    FALONG = np.zeros((nsteps + 1, nj))
    MACROSS = np.zeros((nsteps + 1, nj))
    TIP = np.zeros(nsteps + 1)
    BASEF = {b: np.zeros((nsteps + 1, 3)) for b in bases}
    WHERE = {b: np.zeros((nsteps + 1, 7)) for b in free_bases}   # pos (mm), quaternion
    RISE = {b: np.full(nsteps + 1, -np.inf) for b in free_bases}
    TILT = {b: np.zeros(nsteps + 1) for b in free_bases}
    KE = np.zeros(nsteps + 1)
    PE = np.zeros(nsteps + 1)
    POWER = np.zeros(nsteps + 1)
    na = len(loop.actuators) if loop else 0
    TAU = np.zeros((nsteps + 1, na))           # each actuator's torque, joint SI
    SAT = np.zeros((nsteps + 1, na), dtype=bool)
    CUR = np.full((nsteps + 1, na), np.nan)    # winding current, A
    contacts = {}
    res6 = np.zeros(6)
    SNAP = [{} for _ in jinfo]

    # springs, dampers and stops (`springs.py`)
    springs = run.get("springs") or {}
    sp = _beside("springs") if springs else None
    points = (_PointSprings(m, d, export, springs, sp, dt)
              if any(s.get("between") for s in springs.values()) else None)
    npt = len(points.rows) if points else 0
    PSPRING, PDAMPER, PSTOP, PLEN, PSPEED = (np.zeros((nsteps + 1, npt)) for _ in range(5))
    LOADF = np.zeros((m.nbody, 6))               # the loads from outside, apart from springs
    sprung = []          # (key, spring, its column in Q, its damping before any damper)
    for c, j in enumerate(jinfo):
        s = springs.get(j["name"])
        if s:
            per_si = 180 / math.pi if j["kind"] == "hinge" else 1e3
            sprung.append((j["name"], s, c, run.get("damping", {}).get(j["joint"], 0.0), per_si))
    SPRING = np.zeros((nsteps + 1, len(sprung)))   # the spring's push toward +axis, N*m or N
    DAMPER = np.zeros((nsteps + 1, len(sprung)))
    STOP = np.zeros((nsteps + 1, len(sprung)))
    STORED = np.zeros(nsteps + 1)                  # energy MuJoCo does not count, J
    reached = [{"low": None, "high": None} for _ in sprung]
    notes = list(points.notes) if points else []
    laws = {key: sp.Law(key, s["force"]) for key, s, *_ in sprung if s.get("force")}
    given_u = {}                                   # what `exchange` holds on a force law's `u`

    def joint_push(key, s, q, v):
        return sp.push(s, q, laws.get(key), v, float(d.time), given_u.get(key))

    if sprung:
        M = np.zeros((m.nv, m.nv))
        mujoco.mj_fullM(m, d, M)
        for key, s, c, _, per_si in sprung:
            k = s["stiffness"] + (s["stop_stiffness"] or 0.0)
            if s["curve"]:
                k += max(abs((b[1] - a[1]) / (b[0] - a[0])) for a, b in zip(s["curve"], s["curve"][1:]))
            turn = math.sqrt(k * per_si / max(M[jinfo[c]["vadr"], jinfo[c]["vadr"]], 1e-12)) * dt
            if turn > 0.2:
                notes.append(f"the spring on {key} turns through {turn:.2g} rad of its own swing "
                             f"in one step: give a smaller dt_s")

    def spring_forces():
        """Set each damper for the way its joint is going, and put on the joint what MuJoCo's
        own spring does not: a curve, a bare preload, an elastic stop."""
        for key, s, c, plain, per_si in sprung:
            j = jinfo[c]
            q = d.qpos[j["qadr"]] / j["scale"]
            way = "damping_compression" if d.qvel[j["vadr"]] >= 0 else "damping_extension"
            m.dof_damping[j["vadr"]] = (plain + s[way]) * per_si
            extra = sp.stop_push(s, q)
            if s["curve"] or not s["stiffness"]:
                extra += joint_push(key, s, q, d.qvel[j["vadr"]] / j["scale"])
            d.qfrc_applied[j["vadr"]] = extra

    def spring_record(k):
        STORED[k] = 0.0
        for n, (key, s, c, _, _) in enumerate(sprung):
            j = jinfo[c]
            q = d.qpos[j["qadr"]] / j["scale"]
            v = d.qvel[j["vadr"]] / j["scale"]
            SPRING[k, n] = joint_push(key, s, q, v)
            DAMPER[k, n] = -s["damping_compression" if v >= 0 else "damping_extension"] * v
            STOP[k, n] = sp.stop_push(s, q)
            STORED[k] += sp.stored(s, q, spring=bool(s["curve"] or not s["stiffness"]))
            for end, sign in (("low", -1), ("high", 1)):
                at = s[f"stop_{end}"]
                if at is None:
                    continue
                if reached[n][end] is None and sign * (q - at) > (0 if s["stop_stiffness"] else -1e-6):
                    reached[n][end] = float(d.time)
            if not s["stop_stiffness"] and d.nefc:
                sel = ((d.efc_type[:d.nefc] == mujoco.mjtConstraint.mjCNSTR_LIMIT_JOINT)
                       & (d.efc_id[:d.nefc] == j["jid"]))
                if sel.any():
                    size = float(d.efc_force[:d.nefc][sel].sum())
                    ends = [s["stop_low"], s["stop_high"]]
                    high = ends[0] is None or (ends[1] is not None and q > sum(ends) / 2)
                    # (a design limit inside the stop is the joint's, not the stop's)
                    at = ends[1 if high else 0]
                    if at is not None and (q - at) * (1 if high else -1) > -1e-6:
                        STOP[k, n] = -size if high else size

    held = {"loads": {}, "targets": {}, "torques": {}, "springs": {}}    # what `exchange` last gave
    waited = 0.0

    stepped = []                                 # in a world, the work of each step (J)
    outside = [np.zeros((m.nbody, 6)), np.zeros(m.nv)]       # the world's own forces, this step

    def apply_controls(t):
        if world:
            d.qfrc_applied[:] = 0
        if sprung:
            spring_forces()
        if points:                              # where the ends are now, not a step ago
            mujoco.mj_kinematics(m, d)
            mujoco.mj_comPos(m, d)
        if world:
            d.qfrc_applied[:] += outside[1]
        if points or held["loads"] or world:
            d.xfrc_applied[:] = outside[0]
            # a load from outside the machine (the air's, say): on the moving part alone
            for j in jinfo:
                v = held["loads"].get(j["joint"])
                if v is not None and j["name"] == first_dof[j["joint"]]:
                    turns = j["kind"] == "hinge"
                    d.xfrc_applied[j["body"], 3 * turns:3 + 3 * turns] += v * d.xaxis[j["jid"]]
            LOADF[:] = d.xfrc_applied
            if points:
                points.apply()
        for name, dspec in drives.items():
            j = next(x for x in jinfo if x["joint"] == name)
            if dspec["kind"] == "path":
                v, vd, _ = _min_jerk(dspec["points"], t)
                d.ctrl[act_of[name]] = (v + lead[name] * vd) * j["scale"]
            elif dspec["kind"] == "torque":
                d.ctrl[act_of[name]] = (held["torques"][name] if name in held["torques"]
                                        else _linear(dspec["points"], t))
            elif dspec["kind"] == "servo":
                tgt = dspec["target"]
                v = _min_jerk(tgt, t)[0] if isinstance(tgt, list) else held["targets"].get(name, tgt)
                d.ctrl[act_of[name]] = v * j["scale"]

    def record(k):
        now = []
        if points:
            for row in points.rows:
                length, speed, ps, n, spring, damper, stop = points.forces(row)
                rigid = points.rigid(row, length)
                now.append((length, speed, ps, spring, damper, stop, rigid))
            # where this MuJoCo's `cfrc` leaves out a tendon limit's force, put it
            # where the other loads are while what the joints carry is worked out
            kept = d.xfrc_applied.copy()
            if points.counted is False:
                for row, got in zip(points.rows, now):
                    points.put(row, got[2], got[6])
        mujoco.mj_rnePostConstraint(m, d)
        springs_on = None
        if points:
            # every spring force on each body, the rigid stops' too, to keep off the table's
            d.xfrc_applied[:] = kept
            for row, got in zip(points.rows, now):
                points.put(row, got[2], got[6])
            springs_on = d.xfrc_applied.copy()
            d.xfrc_applied[:] = kept
        times[k] = d.time
        for b in free_bases:
            WHERE[b][k, :3] = d.xpos[base_ids[b]] * 1000.0
            WHERE[b][k, 3:] = d.xquat[base_ids[b]]
        for c, j in enumerate(jinfo):
            Q[k, c] = d.qpos[j["qadr"]] / j["scale"]
            QD[k, c] = d.qvel[j["vadr"]] / j["scale"]
            b = j["body"]
            root = m.body_rootid[b]
            cf = d.cfrc_int[b]
            p = d.xanchor[j["jid"]]
            ax = d.xaxis[j["jid"]]
            f = cf[3:]
            mom = cf[:3] + np.cross(d.subtree_com[root] - p, f)
            if j["kind"] == "hinge":
                along = float(ax @ mom)
                LOAD[k, c] = -along
                macross = mom - along * ax
                MACROSS[k, c] = float(np.linalg.norm(macross))
                fal = float(ax @ f)
                FALONG[k, c] = fal
                FACROSS[k, c] = float(np.linalg.norm(f - fal * ax))
            else:
                fal = float(ax @ f)
                LOAD[k, c] = -fal
                FALONG[k, c] = fal
                FACROSS[k, c] = float(np.linalg.norm(f - fal * ax))
                MACROSS[k, c] = float(np.linalg.norm(mom))
            # the worst instants, kept whole for a load case (section 4.4)
            fmag = float(np.linalg.norm(f))
            for which, size in (("force", fmag), ("load", abs(LOAD[k, c]))):
                best = SNAP[c].get(which)
                if best is None or size > best["size"]:
                    SNAP[c][which] = {
                        "size": size, "t_s": float(d.time),
                        "force_world_n": f.tolist(), "moment_world_nm": mom.tolist(),
                        "origin_world_mm": (p * 1e3).tolist(),
                        "R_moving": d.xmat[b].reshape(3, 3).tolist(),
                        "R_fixed": d.xmat[m.body_parentid[b]].reshape(3, 3).tolist(),
                        "at_moving_mm": (d.xpos[b] * 1e3).tolist(),
                        "at_fixed_mm": (d.xpos[m.body_parentid[b]] * 1e3).tolist(),
                        "axis_world": d.xaxis[j["jid"]].tolist(),
                        "pose": {jj["name"]: float(d.qpos[jj["qadr"]] / jj["scale"])
                                 for jj in jinfo}}
            name = j["joint"]
            if name in eq_of:
                DRIVE[k, c] = 0.0
            elif name in act_of:
                DRIVE[k, c] = float(d.actuator_force[act_of[name]])
        if eq_of and d.nefc:
            types = d.efc_type[:d.nefc]
            ids = d.efc_id[:d.nefc]
            forces = d.efc_force[:d.nefc]
            for c, j in enumerate(jinfo):
                e = eq_of.get(j["joint"])
                if e is None:
                    continue
                sel = (types == mujoco.mjtConstraint.mjCNSTR_EQUALITY) & (ids == e)
                DRIVE[k, c] = float(forces[sel].sum())
        if site >= 0:
            mujoco.mj_objectVelocity(m, d, mujoco.mjtObj.mjOBJ_SITE, site, res6, 0)
            TIP[k] = float(np.linalg.norm(res6[3:])) * 1e3
        for b, bid in base_ids.items():
            if bases[b] == "table":
                # what the table pushes: a spring on the base is not the table's
                BASEF[b][k] = d.cfrc_ext[bid][3:] - (springs_on[bid, :3] if points else
                                                     d.xfrc_applied[bid, :3] if world else 0.0)
            else:
                BASEF[b][k] = d.cfrc_int[bid][3:]
        for i in range(d.ncon if owner else 0):         # and what it pushes on the legs
            pair = int(d.contact.geom1[i]), int(d.contact.geom2[i])
            if min(pair) < 0:
                continue
            # (in a world, any thing that is not of its own design, and not the table alone)
            if world.of[pair[0]] == world.of[pair[1]] if world else table_geom not in pair:
                continue
            for other in pair:
                if int(m.geom_bodyid[other]) in owner:
                    mujoco.mj_contactForce(m, d, i, res6)
                    push = d.contact.frame[i].reshape(3, 3).T @ res6[:3]        # on geom2
                    BASEF[owner[int(m.geom_bodyid[other])]][k] += push if other == pair[1] else -push
        for b in free_bases:
            bid = base_ids[b]
            R = d.xmat[bid].reshape(3, 3)
            if len(supports[b]):
                z = (d.xpos[bid] + supports[b] @ R.T)[:, 2]
                RISE[b][k] = float(z.max()) * 1e3
            for g, local in legs[b]:
                low = d.geom_xpos[g][2] + float((local @ d.geom_xmat[g].reshape(3, 3)[2]).min())
                RISE[b][k] = max(RISE[b][k], low * 1e3)
            TILT[b][k] = math.degrees(math.acos(max(-1.0, min(1.0, R[2, 2]))))
        if sprung:
            spring_record(k)
        PE[k], KE[k] = d.energy[0] + STORED[k], d.energy[1]
        # the work of what does not store: a spring's is in PE, a damper's is lost
        # (in a world that is counted step by step, `stepped`)
        POWER[k] = 0.0 if world else float((d.qfrc_actuator + d.qfrc_constraint + d.qfrc_passive
                                            - d.qfrc_spring) @ d.qvel)
        for n, (key, s, c, _, _) in enumerate(sprung):
            if s.get("force"):                  # a law's work is work: nothing stores it
                POWER[k] += float((SPRING[k, n] - s["preload"]) * d.qvel[jinfo[c]["vadr"]])
        for i, (row, got) in enumerate(zip(points.rows if points else (), now)):
            length, speed, ps, spring, damper, stop, rigid = got
            s = row["s"]
            PLEN[k, i], PSPEED[k, i] = length, speed
            PSPRING[k, i], PDAMPER[k, i], PSTOP[k, i] = spring, damper, stop + rigid
            STORED[k] += sp.stored(s, length)
            POWER[k] += (damper + (spring - s["preload"] if s.get("force") else 0.0)) * speed * 1e-3
            for end, sign in (("low", -1), ("high", 1)):
                at = s[f"stop_{end}"]
                if at is not None and row["reached"][end] is None \
                        and sign * (length - at) > (0 if s["stop_stiffness"] else -1e-3):
                    row["reached"][end] = float(d.time)
            total = spring + damper + stop + rigid
            row["last"] = {"t_s": _f(d.time, 5), "total_n": _f(total, 6),
                           "ends": points.ends_at(row, ps, total)}
            if row["peak"] is None or abs(total) > abs(row["peak"]["total_n"]):
                row["peak"] = row["last"]
        if points:
            PE[k] = d.energy[0] + STORED[k]
        if world:
            POWER[k] += float(outside[1] @ d.qvel)
            world.touched(d)
        if held["loads"] or world:
            for b in (np.nonzero(LOADF.any(axis=1))[0].tolist() if world else {j["body"] for j in jinfo}):
                # its turning and its centre's speed, in the world's axes
                mujoco.mj_objectVelocity(m, d, mujoco.mjtObj.mjOBJ_BODY, b, res6, 0)
                POWER[k] += float(LOADF[b, 3:] @ res6[:3] + LOADF[b, :3] @ res6[3:])
        if run.get("collisions", True):
            for g1, g2, dist in _contacts(d):
                if dist * 1e3 > -DEPTH_MM:
                    continue
                if world:
                    if g1 < 0 or g2 < 0 or world.of[g1] != "" or world.of[g2] != "":
                        continue                # with the world's things and other designs: `World.touched`
                    a, b = world.owners[g1], world.owners[g2]
                else:
                    a, b = _part_of_geom(m, g1), _part_of_geom(m, g2)
                if a == b:
                    continue
                key = tuple(sorted((a, b)))
                if "table" in key and feet.intersection(key):
                    continue                    # what it stands on, sunk by the soft contact's own hair
                hit = contacts.get(key)
                if hit is None:
                    contacts[key] = {"parts": list(key), "t_s": _f(d.time, 5),
                                     "depth_mm": _f(-dist * 1e3, 4),
                                     "joints": {jj["name"]: _f(d.qpos[jj["qadr"]] / jj["scale"], 5)
                                                for jj in jinfo},
                                     "base": {bb: {"pos_mm": [_f(x * 1e3) for x in d.xpos[base_ids[bb]]],
                                                   "quat": [_f(x, 9) for x in d.xquat[base_ids[bb]]]}
                                              for bb in free_bases},
                                     "deepest_mm": _f(-dist * 1e3, 4)}
                else:
                    hit["deepest_mm"] = max(hit["deepest_mm"], _f(-dist * 1e3, 4))

    # the paths' loops: critically damped at omega = 1 / (CONTACT_STEPS dt)
    # on the joint's own inertia at the start, the path's speed fed forward
    lead = {}
    if any(x["kind"] == "path" for x in drives.values()):
        M = np.zeros((m.nv, m.nv))
        mujoco.mj_fullM(m, d, M)
        omega = 1.0 / (CONTACT_STEPS * dt)
        for name, dspec in drives.items():
            if dspec["kind"] != "path":
                continue
            j = next(x for x in jinfo if x["joint"] == name)
            inertia = max(M[j["vadr"], j["vadr"]], 1e-12)
            kp, kv = inertia * omega ** 2, 2 * inertia * omega
            a = act_of[name]
            m.actuator_gainprm[a, 0] = kp
            m.actuator_biasprm[a, 1], m.actuator_biasprm[a, 2] = -kp, -kv
            lead[name] = kv / kp
    # settle from rest, then start the clock (`build_xml`, SETTLING)
    settle = [i for i in range(m.neq)
              if (mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_EQUALITY, i) or "").startswith("settle:")]
    if world:
        world.put(bases)
        mujoco.mj_forward(m, d)
    apply_controls(0.0)
    for _ in range(SETTLE_STEPS if world is None or world.settle else 0):
        mujoco.mj_step(m, d)
        d.time = 0.0
        if world:
            world.hold()                # (what the world added waits where it was put)
        apply_controls(0.0)
    d.qvel[:] = 0.0
    for i in settle:
        d.eq_active[i] = 0
        # a lock is soft and sags a little under load: the joint it held starts
        # exactly where it was asked to
        jid = m.eq_obj1id[i]
        d.qpos[m.jnt_qposadr[jid]] = m.eq_data[i, 0]
    d.time = 0.0
    mujoco.mj_forward(m, d)
    if world:
        world.began()
        mujoco.mj_forward(m, d)
    record(0)
    done, cut, crashed = 0, False, None
    every_frame = (max(1, int(round(1 / (world.limits["frames_hz"] * dt))),
                       -(-nsteps // max(1, int(world.limits["frames"])))) if world else 0)
    if world:
        world.keep_frame(0.0)
    if live:
        live.say({"told": world.told()})

    def actuate(k):
        for c, (_, got) in enumerate(loop.apply(d, act_ids).items()):
            TAU[k, c], SAT[k, c] = got[0], got[1]
            CUR[k, c] = np.nan if got[2] is None else abs(got[2])

    every = int(run.get("exchange_steps") or 0)

    def trade(k):
        """Say where the run is after *k* steps, and what it did since the last time; take
        what the others hold on it from here."""
        since = slice(max(k - every, 0) + (k > 0), k + 1)
        joints_, rows = {}, []
        for c, j in enumerate(jinfo):
            if j["name"] != first_dof[j["joint"]]:
                continue
            tq = np.nan_to_num(DRIVE[since, c])
            joints_[j["joint"]] = {"value": float(Q[k, c]), "speed": float(QD[k, c]),
                                   "torque": float(tq.mean()),
                                   "torque_rms": float(np.sqrt((tq ** 2).mean())),
                                   "load": float(LOAD[since, c].mean())}
        for c, (name, a) in enumerate(loop.actuators.items() if loop else ()):
            ran = slice(max(k - every, 0), max(k, 1))
            tq, amps = (TAU[ran, c], CUR[ran, c]) if k else (np.zeros(1), np.zeros(1))
            row = {"name": name, "torque": float(tq.mean()),
                   "torque_rms": float(np.sqrt((tq ** 2).mean()))}
            if not np.all(np.isfinite(amps)):       # the world ended the run inside this exchange: what was last
                known = CUR[:k, c][np.isfinite(CUR[:k, c])]
                amps = known[-1:] if len(known) else amps
            if a.motor is not None and np.all(np.isfinite(amps)):
                row["current"] = float(amps.mean())
                if a.motor.resistance is not None:
                    row["heat_w"] = float((amps ** 2).mean() * a.motor.resistance)
            rows.append(row)
        where = {}
        for b in free_bases:
            v = np.zeros(6)
            mujoco.mj_objectVelocity(m, d, mujoco.mjtObj.mjOBJ_BODY, base_ids[b], v, 0)
            where[b] = {**dict(zip("xyz", WHERE[b][k, :3].tolist())), "speed": float(np.linalg.norm(v[3:]))}
        on = {key: {"spring": float(SPRING[k, n] + STOP[k, n]),
                    "spring_travel": float(Q[k, c] - s["free_at"]),
                    "spring_speed": float(QD[k, c])}
              for n, (key, s, c, _, _) in enumerate(sprung)}
        for i, row in enumerate(points.rows if points else ()):
            on[row["key"]] = {"spring": float(PSPRING[k, i] + PSTOP[k, i]),
                              "spring_travel": float(PLEN[k, i] - row["s"]["free_at"]),
                              "spring_length": float(PLEN[k, i]), "spring_speed": float(PSPEED[k, i])}
        return exchange({"k": k, "t": float(times[k]), "joints": joints_, "actuators": rows,
                         "bases": where, "springs": on, "outputs": dict(loop.outputs) if loop else {},
                         "world": world.numbers() if world else {}}) or {}

    for k in range(1, nsteps + 1):
        if every and (k - 1) % every == 0:
            before = time.monotonic()
            got = trade(k - 1)
            waited += time.monotonic() - before
            for key in held:
                held[key] = got.get(key) or {}
            given_u.clear()
            given_u.update(held["springs"])
            if points:
                points.u = given_u
            if loop is not None:
                loop.signals = got.get("signals") or {}
            if world:
                world._values = got.get("values") or {}
        if world:
            try:
                outside[:] = world.before(k - 1, round((k - 1) * dt, 12))
            except dw.WorldStop as exc:
                crashed = exc
                cut = f"{exc.why} (t = {(k - 1) * dt:.6g} s): nothing after it is known"
                break
            if live:
                live.keep_time((k - 1) * dt, world)
                if live.over:
                    world.stop("the person stopped driving")
            if world.ended:
                break
        if loop is not None:
            if stop is None:
                try:
                    # the time from the step count: d.time sums dt and drifts
                    # (0.3 s read as 0.29999...)
                    loop.due(k - 1, round((k - 1) * dt, 12), d)
                except ctl.Stop as exc:
                    stop = exc
                except Exception as exc:
                    if world is None or not isinstance(exc, dw.WorldStop):
                        raise
                    crashed = exc               # (a sensor of the world raised)
                    cut = f"{exc.why} (t = {(k - 1) * dt:.6g} s): nothing after it is known"
                    break
            if stop is not None:
                cut = f"{stop.why} (t = {(k - 1) * dt:.6g} s): nothing after it is known"
                break
            actuate(k - 1)
        apply_controls(d.time)
        before_v = d.qvel.copy() if world else None
        mujoco.mj_step(m, d)
        if world:
            # a tyre's friction jumps from step to step, so its work is the force the step
            # used on the mean of its speeds, which is what the step did; a trapezoid is not
            stepped.append(float((d.qfrc_actuator + d.qfrc_constraint + d.qfrc_passive - d.qfrc_spring)
                                 @ (before_v + d.qvel)) * 0.5 * dt + world._jump)
        apply_controls(d.time)
        mujoco.mj_forward(m, d)
        record(k)
        done = k
        if world and k % every_frame == 0:
            world.keep_frame(k * dt)
        if not np.all(np.isfinite(d.qpos)) or \
                d.warning[mujoco.mjtWarning.mjWARN_BADQACC].number > 0:
            # MuJoCo resets an unstable model and carries on: nothing after
            # this step is the design's motion
            cut = ("the model went unstable (an acceleration was not finite): "
                   "the step is too coarse for it, try a smaller dt_s")
            break
        if k % 200 == 0 and not live and \
                time.monotonic() - started - waited - getattr(world, "asked", 0.0) > limit_s:
            cut = f"the run took longer than its {limit_s:g} s limit"
            break
    if every and not cut:
        trade(nsteps)
    n = done + 1
    if loop is not None:
        loop.close()
        if stop is None or done:
            actuate(done)          # the torque at the last instant, on the held command
        for c, a in enumerate(loop.actuators.values()):
            cc = next(i for i, j in enumerate(jinfo) if j["joint"] == a.joint)
            DRIVE[:n, cc] = TAU[:n, c]
    times, Q, QD, LOAD, DRIVE = times[:n], Q[:n], QD[:n], LOAD[:n], DRIVE[:n]

    # energy: dE = the work of every non-conservative force (trapezoid)
    step_j = 0.5 * (POWER[1:n] + POWER[:n - 1]) * dt
    if world:
        step_j += np.array(stepped[:n - 1])
    for i, (_, s, c, _, _) in enumerate(sprung):
        if not s["stop_stiffness"] and not world:
            # a rigid stop's impact is an impulse of the semi-implicit step: the force at the
            # step's start on the mean of the speeds is its work, which the trapezoid is not
            f, v = STOP[:n, i], QD[:n, c] * jinfo[c]["scale"]
            step_j += 0.5 * v[1:] * (f[:-1] - f[1:]) * dt
    for i, row in enumerate(points.rows if points else ()):
        if row["tendon"] >= 0 and not world:
            f, v = PSTOP[:n, i], PSPEED[:n, i] * 1e-3
            step_j += 0.5 * v[1:] * (f[:-1] - f[1:]) * dt
    W =np.concatenate(([0.0], np.cumsum(step_j)))
    E = PE[:n] + KE[:n]
    resid = (E - E[0]) - W
    scale = max(float(np.max(KE[:n])), float(np.max(np.abs(W))), 1e-12)
    energy = {"start_j": _f(E[0], 9), "end_j": _f(E[-1], 9),
              "kinetic_peak_j": _f(np.max(KE[:n]), 9),
              "work_j": _f(W[-1], 9), "drift_j": _f(resid[-1], 9),
              "drift_peak_j": _f(np.max(np.abs(resid)), 9),
              "scale_j": _f(scale, 9),
              "drift_fraction": _f(np.max(np.abs(resid)) / scale, 9)
              if scale > 1e-9 else None}

    out_joints = {}
    for c, j in enumerate(jinfo):
        load = LOAD[:, c]
        kpk = int(np.argmax(np.abs(load)))
        row = {"joint": j["joint"], "dof": j["name"], "unit": j["unit"],
               "load_unit": "N*m" if j["kind"] == "hinge" else "N",
               "start": _f(Q[0, c]), "end": _f(Q[-1, c]),
               "min": _f(Q[:, c].min()), "max": _f(Q[:, c].max()),
               "speed_peak": _f(np.max(np.abs(QD[:, c]))),
               "load_start": _f(load[0], 9), "load_end": _f(load[-1], 9),
               "load_peak": _f(load[kpk], 9), "load_peak_t_s": _f(times[kpk], 5),
               "carried_peak": {
                   "force_across_n": _f(FACROSS[:n, c].max(), 6),
                   "force_along_n": _f(np.max(np.abs(FALONG[:n, c])), 6),
                   "moment_across_nm": _f(MACROSS[:n, c].max(), 6)},
               "carried_end": {"force_across_n": _f(FACROSS[n - 1, c], 6),
                               "force_along_n": _f(FALONG[n - 1, c], 6),
                               "moment_across_nm": _f(MACROSS[n - 1, c], 6)},
               "at_peak": {"force_across_n": _f(FACROSS[kpk, c], 6),
                           "force_along_n": _f(FALONG[kpk, c], 6),
                           "moment_across_nm": _f(MACROSS[kpk, c], 6),
                           "pose": {jj["joint"]: _f(Q[kpk, cc]) for cc, jj in enumerate(jinfo)}}}
        row["worst"] = {w: {k2: v for k2, v in snap.items() if k2 != "size"}
                        for w, snap in SNAP[c].items()}
        drv = DRIVE[:, c]
        if np.all(np.isfinite(drv)):
            dk = int(np.argmax(np.abs(drv)))
            row.update(drive_peak=_f(drv[dk], 9), drive_peak_t_s=_f(times[dk], 5),
                       drive_start=_f(drv[0], 9), drive_end=_f(drv[-1], 9))
        if j["joint"] in drives and drives[j["joint"]]["kind"] == "path":
            want = np.array([_min_jerk(drives[j["joint"]]["points"], t)[0] for t in times])
            row["tracking_error_peak"] = _f(np.max(np.abs(Q[:, c] - want)))
        out_joints.setdefault(j["joint"], []).append(row)

    base_out = {}
    for b in bases:
        F = BASEF[b][:n]
        mag = np.linalg.norm(F, axis=1)
        entry = {"mode": bases[b], "reaction_peak_n": _f(mag.max()),
                 "reaction_start_n": [_f(x) for x in F[0]],
                 "reaction_end_n": [_f(x) for x in F[-1]],
                 "vertical_min_n": _f(F[:, 2].min()), "vertical_max_n": _f(F[:, 2].max())}
        if b in RISE and world:
            at = WHERE[b][:n]
            entry.update(tilt_peak_deg=_f(TILT[b][:n].max(), 4),
                         moved_mm=[_f(x, 3) for x in at[-1, :3] - at[0, :3]],
                         path_mm=_f(np.linalg.norm(np.diff(at[:, :3], axis=0), axis=1).sum(), 3),
                         lifts_off=None, stands_on=len(legs[b]))
        elif b in RISE:
            rise = RISE[b][:n]
            lifted = np.nonzero(rise > LIFT_MM)[0]
            entry.update(rise_peak_mm=_f(rise.max(), 4) if np.isfinite(rise.max()) else None,
                         tilt_peak_deg=_f(TILT[b][:n].max(), 4),
                         lifts_off=bool(len(lifted)),
                         lifts_off_t_s=_f(times[lifted[0]], 5) if len(lifted) else None,
                         support_points=int(len(supports[b])), stands_on=len(legs[b]))
        base_out[b] = entry

    # the series, decimated to SERIES_POINTS
    step = max(1, n // SERIES_POINTS)
    series = {"t_s": [_f(x, 6) for x in times[::step]],
              "joints": {j["name"]: {"value": [_f(x) for x in Q[::step, c]],
                                     "speed": [_f(x) for x in QD[::step, c]],
                                     "load": [_f(x, 9) for x in LOAD[::step, c]]}
                         for c, j in enumerate(jinfo)},
              "energy_j": [_f(x, 9) for x in E[::step]],
              "work_j": [_f(x, 9) for x in W[::step]]}
    if free_bases:
        series["bases"] = {b: [[_f(x, 5) for x in row] for row in WHERE[b][:n:step]]
                           for b in free_bases}
    if site >= 0:
        series["tip_speed_mm_s"] = [_f(x, 4) for x in TIP[:n:step]]
    if loop is not None:
        series["controller"] = loop.series(step)
        series["actuators"] = {
            name: {"torque": [_f(x, 9) for x in TAU[:n:step, c]],
                   "saturated": [bool(x) for x in SAT[:n:step, c]],
                   **({"current_a": [_f(x, 6) for x in CUR[:n:step, c]]}
                      if a.motor is not None else {})}
            for c, (name, a) in enumerate(loop.actuators.items())}
    told = None
    if world:
        told, late = world.finished(cut or None, (n - 1) * dt, crashed)
        if late:
            crashed = late
            cut = cut or f"{late.why}: its checks are not complete"
        if crashed:
            told["error"] = crashed.error
        series["world"] = world.series()
    spring_out = []
    for i, (key, s, c, _, _) in enumerate(sprung):
        u = sp.units(s["slide"])
        total = SPRING[:n, i] + STOP[:n, i]
        x = Q[:, c]
        kpk = int(np.argmax(np.abs(SPRING[:n, i])))
        row = {"joint": key, "units": u, "stated": sp.words(key, s),
               "force_start": _f(SPRING[0, i], 9), "force_end": _f(SPRING[n - 1, i], 9),
               "force_peak": _f(SPRING[kpk, i], 9), "force_peak_t_s": _f(times[kpk], 5),
               "damper_peak": _f(DAMPER[:n, i][np.argmax(np.abs(DAMPER[:n, i]))], 9),
               "stop_force_peak": _f(STOP[:n, i][np.argmax(np.abs(STOP[:n, i]))], 9),
               "value_min": _f(x.min()), "value_max": _f(x.max()),
               "travel_min": _f(x.min() - s["free_at"]), "travel_max": _f(x.max() - s["free_at"]),
               "travel_used": _f(x.max() - x.min()),
               "reached_stop": {end: None if t is None else _f(t, 5) for end, t in reached[i].items()},
               "rigid_stop": not s["stop_stiffness"] and (s["stop_low"], s["stop_high"]) != (None, None)}
        if s["stop_low"] is not None and s["stop_high"] is not None:
            row["share_of_stop_to_stop"] = _f(row["travel_used"] / (s["stop_high"] - s["stop_low"]), 4)
        outside = sp.off_curve(s, x.min(), x.max())
        if outside:
            notes.append(f"the spring on {key}: {outside}")
        spring_out.append(row)
        series.setdefault("springs", {})[key] = {
            "force": [_f(v, 9) for v in total[::step]], "damper": [_f(v, 9) for v in DAMPER[:n:step, i]],
            "stop": [_f(v, 9) for v in STOP[:n:step, i]],
            "travel": [_f(v - s["free_at"]) for v in x[::step]]}
    for i, row in enumerate(points.rows if points else ()):
        s, key = row["s"], row["key"]
        u = sp.units(True)
        total, x = PSPRING[:n, i] + PSTOP[:n, i], PLEN[:n, i]
        kpk = int(np.argmax(np.abs(PSPRING[:n, i])))
        out_row = {"joint": key, "between": s["between"], "units": u, "stated": sp.words(key, s),
                   "force_start": _f(PSPRING[0, i], 9), "force_end": _f(PSPRING[n - 1, i], 9),
                   "force_peak": _f(PSPRING[kpk, i], 9), "force_peak_t_s": _f(times[kpk], 5),
                   "damper_peak": _f(PDAMPER[:n, i][np.argmax(np.abs(PDAMPER[:n, i]))], 9),
                   "stop_force_peak": _f(PSTOP[:n, i][np.argmax(np.abs(PSTOP[:n, i]))], 9),
                   "length_built": _f(s["built_mm"]), "length_start": _f(x[0]), "length_end": _f(x[-1]),
                   "value_min": _f(x.min()), "value_max": _f(x.max()),
                   "travel_min": _f(x.min() - s["free_at"]), "travel_max": _f(x.max() - s["free_at"]),
                   "travel_used": _f(x.max() - x.min()),
                   "reached_stop": {end: None if t is None else _f(t, 5) for end, t in row["reached"].items()},
                   "rigid_stop": row["tendon"] >= 0,
                   "at_peak": row["peak"], "at_end": row["last"]}
        if s["stop_low"] is not None and s["stop_high"] is not None:
            out_row["share_of_stop_to_stop"] = _f(out_row["travel_used"] / (s["stop_high"] - s["stop_low"]), 4)
        outside = sp.off_curve(s, x.min(), x.max())
        if outside:
            notes.append(f"the spring {key}: {outside}")
        spring_out.append(out_row)
        series.setdefault("springs", {})[key] = {
            "force": [_f(v, 9) for v in total[::step]],
            "damper": [_f(v, 9) for v in PDAMPER[:n:step, i]],
            "stop": [_f(v, 9) for v in PSTOP[:n:step, i]],
            "length": [_f(v) for v in x[::step]],
            "travel": [_f(v - s["free_at"]) for v in x[::step]]}
    samples = int(run.get("samples", 21))
    pick = np.unique(np.linspace(0, n - 1, max(2, samples)).round().astype(int))
    table = {"t_s": [_f(times[i], 5) for i in pick],
             "joints": {j["name"]: [_f(Q[i, c], 4) for i in pick] for c, j in enumerate(jinfo)},
             "loads": {j["name"]: [_f(LOAD[i, c], 6) for i in pick] for c, j in enumerate(jinfo)}}
    out = {"ok": not cut, "cut_short": cut or None, "steps": done, "steps_wanted": nsteps,
           "dt_s": dt, "duration_s": _f(times[-1], 6), "duration_wanted_s": duration,
           "integrator": run.get("integrator", INTEGRATOR), "contact_time_constant_s": max(CONTACT_STEPS * dt, 2 * dt),
           "wall_s": _f(time.monotonic() - started, 3),
           "joints": out_joints, "bases": base_out, "energy": energy,
           "contacts": list(contacts.values()),
           "excluded": [{"parts": list(k), "start_gap_mm": None if v is None else _f(v, 4),
                         "why": "joined by a joint or a gear link" if v is None
                         else "their collision shapes touch or overlap at the start"}
                        for k, v in sorted(excluded.items())],
           "table_samples": table, "series": series,
           "hulls": hull_notes or {}, "mujoco": mujoco.__version__}
    if world:
        out["world"] = told
        table["world"] = world.samples(table["t_s"])
        if live:
            out["world"]["slow"] = _f(live.behind, 3)
    if sprung or points:
        out["springs"], out["spring_notes"] = spring_out, notes
    if site >= 0:
        k = int(np.argmax(TIP[:n]))
        out["tip"] = {"speed_peak_mm_s": _f(TIP[k], 4), "t_s": _f(times[k], 5)}
    if loop is not None:
        out["controller"] = loop.report(times, TAU, SAT, CUR, n)
        if stop is not None:
            out["controller"]["stopped"] = {"why": stop.why, "t_s": _f(times[-1], 6),
                                            **{k: v for k, v in stop.error.items()
                                               if k != "traceback"}}
            if stop.error.get("traceback"):
                out["controller"]["stopped"]["traceback"] = stop.error["traceback"]
        table["actuators"] = {name: [_f(TAU[i, c], 6) for i in pick]
                              for c, name in enumerate(loop.actuators)}
    return out


def hulls_of(export, run):
    hulls, notes = None, {}
    if run.get("collisions", True):
        hulls = {}
        for name, record in export["bodies"].items():
            convex = run.get("convex") or []
            pieces, how = collision_pieces(name, record, export["folder"],
                                           hull_only=convex is True or name in convex)
            hulls[name], notes[name] = pieces, how
    return hulls, notes


def run_request(request, give_up=None):
    export, run = request["export"], request["run"]
    hulls, notes = hulls_of(export, run)
    return simulate(export, run, hulls=hulls, hull_notes=notes,
                    exchange=_exchange if run.get("exchange_steps") else None, give_up=give_up,
                    talk=_exchange if run.get("wired") else None)


def _exchange(state):
    """One line each way with the kernel, on this process's own pipes."""
    sys.__stdout__.write(json.dumps(state) + "\n")
    sys.__stdout__.flush()
    line = sys.__stdin__.readline()
    if not line:
        raise SystemExit(1)             # the kernel has gone, or stopped the run
    return json.loads(line)


def main(argv):
    with open(argv[1], encoding="utf-8") as fh:
        request = json.load(fh)

    def write(answer):
        with open(argv[2], "w", encoding="utf-8") as fh:
            json.dump(answer, fh)

    def give_up(why, error):
        answer = {"ok": None, "error": why, "world_error": error}
        write(answer)
        said = ((request["run"].get("world") or {}).get("live") or {}).get("said")
        if said:
            said.say({"answer": answer})
        os._exit(0)                   # the thread that hangs cannot be asked to stop

    try:
        answer = run_request(request, give_up)
    except Exception as exc:          # said to the kernel, which says it on
        import traceback
        answer = {"ok": None, "error": f"{type(exc).__name__}: {exc}",
                  "traceback": traceback.format_exc()[-2000:]}
        if type(exc).__name__ == "WorldStop":
            answer.update(error=exc.why, world_error=exc.error)
    write(answer)
    live = (request["run"].get("world") or {}).get("live")
    if live:
        said = live.get("said")       # (none when it never got to the page's server)
        if said:
            said.say({"answer": answer})
        sys.__stdout__.flush()
        os._exit(0)                   # a thread of it is still reading
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
