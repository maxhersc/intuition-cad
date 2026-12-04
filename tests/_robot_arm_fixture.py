"""A hand-made desktop robot arm, built inside `freecadcmd` from plain `Part`
solids, for `test_robot_arm_sheet`: a run folder (`part.step`, `state.json`,
`joints.json`) for the arm that passes `benchmark/sheets/robot-arm.json`, and
one per way it can fail.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_robot_arm_fixture.py

Nothing here imports Intuition CAD: the arm is made the way any CAD would make
it, and the two JSON files are written in the shapes `run_output.py` writes
(`state.json` as the kernel's state: a body's name, `volume_cm3`,
`bounding_box_mm` and `component`; `joints.json` as `run_output.joints`), so
the scorer is tested on geometry and on the files, not on how Intuition CAD
built them. `tests/test_kernel_robot_arm_run.py` reads the real ones.

THE ARM (Z up, the table is z = 0, all in mm). Four parts, ten bodies:

  Base      a 120 x 50 x 32 block (x -90..30) with a pocket in its top for
            servo A, whose shaft stands out of the top along the vertical axis
            through x = 0, y = 0; the 60 mm behind the axis is a counterweight,
            so the arm and its 75 g stand. Joint 1 (`base`).
  Link1     a plate 0.5 mm above the base (x -20..53, y -18..18, z 32.5..60),
            a 12 mm hole for servo A's shaft and a pocket for servo B, whose
            shaft points +y out of the plate. Joint 2 (`shoulder`), axis y at
            x = 30, z = 50.
  Link2     a slab on the +y side of Link1 (y 18.2..52.8, x 18..132, 18 mm
            tall), open between the servos to a 3 mm web, a hole for servo B's
            shaft and a pocket for servo C, whose shaft points -y out of the
            slab. Joint 3 (`elbow`), axis y at x = 120, z = 50.
  Link3     a 6 mm plate (y 12..18) back beside Link1's plane, 108..160 long,
            with a 14 mm hole for servo C's shaft.

Until 2026-12-04 the arm reached 205 mm on a solid slab and a 60 mm base; the
brief now asks it to hold 75 g straight out without tipping (BENCHMARK_SPECS.md),
which that arm did not (0.22 N.m at the shoulder, tipping by 42 mm).

Each servo is the brief's stand-in: a 23 x 12.2 x 29 block and a 5 mm shaft,
4 mm long, the shaft's centre 6 mm from one 12.2 mm edge of the 23 x 12.2 face
and centred across it. Pockets are the block plus 0.3 mm a side; every shaft
passes a 12 mm hole (14 mm for the elbow's). Positive turns are right-handed,
so a positive shoulder swings the arm DOWN into the base and a negative one
swings it up; the scorer tries both.
"""
import json
import os

import FreeCAD as App
import Part

OUT = os.environ["ATHENA_FIXTURES"]
V = App.Vector
CLEAR = 0.3
SHAFT_R, SHAFT_L = 2.5, 4.0
SERVO_L, SERVO_W, SERVO_H = 23.0, 12.2, 29.0
SERVO_SHAFT_AT = 6.0


def box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def cyl(axis, r, a0, a1, p, q):
    """A cylinder along *axis* from a0 to a1, centred at (p, q) in the other two
    coordinates (x then y, x then z or y then z, in axis order)."""
    base = {"x": V(a0, p, q), "y": V(p, a0, q), "z": V(p, q, a0)}[axis]
    d = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}[axis]
    return Part.makeCylinder(r, a1 - a0, base, d)


def servo(at, d, u):
    """The stand-in servo. *at* is the shaft's axis at the end of the block
    away from the shaft, *d* the way the shaft points, *u* the way the 23 mm
    side runs from the shaft (the shaft is 6 mm from the end it runs away
    from)."""
    body = box(-SERVO_SHAFT_AT, -SERVO_W / 2, 0, SERVO_L - SERVO_SHAFT_AT,
               SERVO_W / 2, SERVO_H)
    body = body.fuse(Part.makeCylinder(SHAFT_R, SHAFT_L, V(0, 0, SERVO_H), V(0, 0, 1)))
    uy = V(d.y * u.z - d.z * u.y, d.z * u.x - d.x * u.z, d.x * u.y - d.y * u.x)
    m = App.Matrix(u.x, uy.x, d.x, at.x,
                   u.y, uy.y, d.y, at.y,
                   u.z, uy.z, d.z, at.z,
                   0, 0, 0, 1)
    body.transformShape(m)
    return body


def arm(ax=0.0, xs=30.0, zs=50.0, x_e=120.0, tip=160.0, servos=3,
        elbow_dz=0.0, elbow_motion="revolute", elbow_roll=False, fin=False,
        claw=False, disc=False, link3_t=6.0, base_len=120.0):
    """(bodies [(name, shape, part)], joints, parts) for one arm."""
    # -- servos -------------------------------------------------------------
    servo_a = servo(V(ax, 0, 3), V(0, 0, 1), V(1, 0, 0))                 # z 3..32, shaft up
    servo_b = servo(V(xs, -14.5, zs), V(0, 1, 0), V(1, 0, 0))            # y -14.5..14.5
    if elbow_roll:
        # shaft +x along the arm at y = 27: a roll joint, about x
        servo_c = servo(V(x_e - 19.8, 27.0, zs), V(1, 0, 0), V(0, 1, 0))
    else:
        servo_c = servo(V(x_e, 50.0, zs), V(0, -1, 0), V(-1, 0, 0))      # y 21..50, shaft -y
    # -- base ---------------------------------------------------------------
    # the base runs back from x = 30: what is behind the base axis is the
    # counterweight that keeps the arm and its 75 g standing
    base = box(30 - base_len, -25, 0, 30, 25, 32)
    base = base.cut(box(ax - 6 - CLEAR, -SERVO_W / 2 - CLEAR, 2.5,
                        ax + 17 + CLEAR, SERVO_W / 2 + CLEAR, 40))
    if fin:
        # a low rib out of the base, 75 degrees round the base axis towards -Y,
        # ending in a 70 mm post at 44-50 mm out. Link1 (z 32.5 and up) sweeps
        # over the rib and meets the post turning the base joint negative.
        f = box(15, -1.5, 0, 50, 1.5, 32).fuse(box(44, -9, 0, 50, 9, 70))
        f.rotate(V(0, 0, 0), V(0, 0, 1), -75)
        base = base.fuse(f)
    # -- link 1 -------------------------------------------------------------
    link1 = box(-20, -18, 32.5, 53, 18, 60)
    link1 = link1.cut(box(xs - 6 - CLEAR, -14.8, zs - 6.1 - CLEAR,
                          xs + 17 + CLEAR, 14.8, 100))
    link1 = link1.cut(cyl("y", 6, 14, 19, xs, zs))
    link1 = link1.cut(cyl("z", 6, 32, 61, ax, 0))
    if disc:
        # a boss under the plate sunk 1.5 mm into the base, round the axis
        boss = cyl("z", 15, 30.5, 32.5, ax, 0).cut(cyl("z", 6, 30, 33, ax, 0))
        link1 = link1.fuse(boss)
    # -- link 2 -------------------------------------------------------------
    link2 = box(xs - 12, 18.2, zs - 9, x_e + 12, 52.8, zs + 9)
    link2 = link2.cut(cyl("y", 6, 18, 21, xs, zs))
    # an open channel between the two servos: a 3 mm web on the -y side, so
    # the arm is light enough to lift the brief's 75 g (2026-12-04)
    link2 = link2.cut(box(xs + 14, 21.2, zs - 10, x_e - 20, 53, zs + 10))
    if elbow_roll:
        # the shaft leaves through the slab's +x end wall
        link2 = link2.cut(box(x_e - 19.8 - CLEAR, 21 - CLEAR, zs - 6.1 - CLEAR,
                              x_e + 9.2 + CLEAR, 44 + CLEAR, 100))
        link2 = link2.cut(cyl("x", 6, x_e + 9, x_e + 13, 27, zs))
    else:
        link2 = link2.cut(box(x_e - 17 - CLEAR, 20.7, zs - 6.1 - CLEAR,
                              x_e + 6 + CLEAR, 50.3, 100))
        link2 = link2.cut(cyl("y", 6, 18, 21, x_e, zs))
    # -- link 3 -------------------------------------------------------------
    if elbow_roll:
        link3 = box(x_e + 12.2, 19, zs - 10, tip, 35, zs + 10)
        link3 = link3.cut(cyl("x", 5.5, x_e + 12, x_e + 15.2, 27, zs))
    else:
        link3 = box(x_e - 12, 18 - link3_t, zs - 10, tip, 18, zs + 10)
        link3 = link3.cut(cyl("y", 7, 11, 19, x_e, zs))
        if claw:
            link3 = link3.fuse(box(x_e + 20, 12, zs - 90, x_e + 26, 18, zs + 10))
    # -- what is declared ---------------------------------------------------
    elbow_axis = "x" if elbow_roll else "y"
    elbow_origin = ([x_e + 12.2, 27.0, zs] if elbow_roll else [x_e, 0.0, zs + elbow_dz])
    joints = [
        {"name": "base", "motion": "revolute", "part_one": "Link1", "part_two": "Base",
         "origin": [ax, 0.0, 34.0], "axis": "z", "value": 0.0, "min": None,
         "max": None, "is_suppressed": False},
        {"name": "shoulder", "motion": "revolute", "part_one": "Link2",
         "part_two": "Link1", "origin": [xs, 0.0, zs], "axis": "y", "value": 0.0,
         "min": None, "max": None, "is_suppressed": False},
        {"name": "elbow", "motion": elbow_motion, "part_one": "Link3",
         "part_two": "Link2", "origin": elbow_origin, "axis": elbow_axis,
         "value": 0.0, "min": None, "max": None, "is_suppressed": False},
    ]
    bodies = [("BaseBody", base, "Base"), ("ServoBase", servo_a, "Base"),
              ("Link1Body", link1, "Link1"), ("ServoShoulder", servo_b, "Link1"),
              ("Link2Body", link2, "Link2"), ("Link3Body", link3, "Link3")]
    if servos >= 3:
        bodies.insert(5, ("ServoElbow", servo_c, "Link2"))
    return bodies, joints


# A variant is a name and the keyword arguments of `arm`.
VARIANTS = {
    "arm_good": {},
    # a 140 mm arm: the elbow and the tip pulled in
    "arm_short": {"x_e": 100.0, "tip": 140.0},
    # no third servo
    "arm_two_servos": {"servos": 2},
    # the elbow's axis 3 mm above its servo's shaft
    "arm_axis_off": {"elbow_dz": 3.0},
    # the elbow is a slider
    "arm_slider": {"elbow_motion": "slider"},
    # the base axis 4 mm out from x = 0 (servo, pocket and hole move with it)
    "arm_base_off": {"ax": 4.0},
    # the elbow rolls about X: not parallel to the shoulder
    "arm_roll": {"elbow_roll": True, "tip": 165.0},
    # a rib and post on the base that Link1 meets turning the base joint negative
    "arm_fin": {"fin": True},
    # a claw on Link3 that only the folded pose (shoulder up, elbow down) meets
    "arm_claw": {"claw": True},
    # a boss sunk into the base: an overlap at rest that turning does not change
    "arm_disc": {"disc": True},
    # Link3 1.5 mm thick
    "arm_thin": {"link3_t": 1.5},
    # a base 300 mm long: fits no bed
    "arm_big_base": {"base_len": 300.0},
}


def write(name, bodies, joints):
    folder = os.path.join(OUT, name)
    os.makedirs(folder, exist_ok=True)
    doc = App.newDocument(name)
    objs, state_bodies = [], []
    for label, shape, part in bodies:
        if len(shape.Solids) != 1:
            raise RuntimeError(f"{name}/{label} is {len(shape.Solids)} solids, not one")
        o = doc.addObject("Part::Feature", label)
        o.Shape = shape
        objs.append(o)
        b = shape.optimalBoundingBox()
        state_bodies.append({
            "name": label, "component": part,
            "volume_cm3": round(shape.Volume / 1000.0, 4),
            "bounding_box_mm": {
                "min": [round(b.XMin, 3), round(b.YMin, 3), round(b.ZMin, 3)],
                "max": [round(b.XMax, 3), round(b.YMax, 3), round(b.ZMax, 3)]}})
    Part.export(objs, os.path.join(folder, "part.step"))
    names = []
    for _, _, part in bodies:
        if part not in names:
            names.append(part)
    parts = [{"name": p, "bodies": [b[0] for b in bodies if b[2] == p],
              "body_count": sum(1 for b in bodies if b[2] == p),
              "origin_mm": [0.0, 0.0, 0.0], "is_grounded": p == "Base"}
             for p in names]
    with open(os.path.join(folder, "state.json"), "w") as fh:
        json.dump({"design_name": name, "bodies": state_bodies,
                   "components": [{"name": p["name"], "body_count": p["body_count"],
                                   "is_grounded": p["is_grounded"]} for p in parts],
                   "joints": [{"name": j["name"], "motion": j["motion"],
                               "part_one": j["part_one"], "part_two": j["part_two"],
                               "is_suppressed": False} for j in joints]}, fh, indent=1)
    with open(os.path.join(folder, "joints.json"), "w") as fh:
        json.dump({"joints": joints, "parts": parts, "loose_bodies": []}, fh, indent=1)
    App.closeDocument(doc.Name)


for _name, _kw in VARIANTS.items():
    _bodies, _joints = arm(**_kw)
    write(_name, _bodies, _joints)
