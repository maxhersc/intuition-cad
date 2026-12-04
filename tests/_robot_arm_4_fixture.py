"""A hand-made four-joint desktop robot arm, built inside `freecadcmd` from plain
`Part` solids, for `test_robot_arm_4_sheet`: a run folder (`part.step`,
`state.json`, `joints.json`) for the arm that passes
`benchmark/sheets/robot-arm-4.json`, and one per way it can fail.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_robot_arm_4_fixture.py

Nothing here imports Intuition CAD (see `_robot_arm_fixture.py`, whose layout
this extends by one joint). The sheet leaves the layout to the agent, so this is
ONE layout, chosen here and written down so a reader can check the sheet
against it. Z up, the table is z = 0, all in mm. Five parts, nine bodies:

  Base   a 60 x 50 x 32 block (the footprint is the brief's 120 x 120 at most)
         with a pocket for servo A, whose shaft stands out of the top on the
         vertical axis through x = 0, y = 0. Joint 1 (`base`).
  Link1  a plate 0.5 mm over the base (x -20..53, y +-18, z 32.5..60) with a
         pocket for servo B, shaft out at +y. Joint 2 (`shoulder`), axis y at
         x = 30, z = 50.
  Link2  a slab on the +y side of Link1 (y 18.2..52.8, x 18..162) with a pocket
         for servo C, shaft out at -y. Joint 3 (`elbow`), axis y at x = 150.
  Link3  a block y -18..18, x 138..196, beside Link1's plane, with a pocket for
         servo D, shaft out at -y. Joint 4 (`wrist`), axis y at x = 175.
  Link4  a 6 mm plate on Link3's -y side (y -24.2..-18.2, x 163..250, z 38..62), the tip.

Each servo is the brief's stand-in: a 23 x 12.2 x 29 block with a 5 mm, 4 mm
long shaft 6 mm from one 12.2 mm edge of the 23 x 12.2 face and centred
across it. Pockets are the block plus 0.3 mm a side, open at the top. A
positive turn about +y swings the arm DOWN, so the shoulder is clear going up
and the base is hit going down: the scorer tries both signs.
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
    base = {"x": V(a0, p, q), "y": V(p, a0, q), "z": V(p, q, a0)}[axis]
    d = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}[axis]
    return Part.makeCylinder(r, a1 - a0, base, d)


def servo(at, d, u):
    """The stand-in servo: *at* is the shaft's axis at the block's far end,
    *d* the way the shaft points, *u* the way the 23 mm side runs."""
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


def arm(ax=0.0, xs=30.0, zs=50.0, x_e=150.0, x_w=175.0, tip=240.0, servos=4,
        wrist_dz=0.0, wrist_motion="revolute", wrist_roll=False, fin=False,
        link4_t=4.0, base_len=120.0, disc=False):
    """(bodies [(name, shape, part)], joints) for one arm."""
    # -- servos -------------------------------------------------------------
    servo_a = servo(V(ax, 0, 3), V(0, 0, 1), V(1, 0, 0))                 # z 3..32
    servo_b = servo(V(xs, -14.5, zs), V(0, 1, 0), V(1, 0, 0))            # y -14.5..14.5
    servo_c = servo(V(x_e, 50.0, zs), V(0, -1, 0), V(-1, 0, 0))          # y 21..50
    if wrist_roll:
        # shaft +x out of Link3's end at y = -8: a roll joint, about x
        servo_d = servo(V(160.0, -8.0, zs), V(1, 0, 0), V(0, 1, 0))
    else:
        servo_d = servo(V(x_w, 14.5, zs), V(0, -1, 0), V(1, 0, 0))       # y -14.5..14.5
    # -- base ---------------------------------------------------------------
    # the base runs back from x = 30: behind the axis is the counterweight
    base = box(30 - base_len, -25, 0, 30, 25, 32)
    base = base.cut(box(ax - 6 - CLEAR, -SERVO_W / 2 - CLEAR, 2.5,
                        ax + 17 + CLEAR, SERVO_W / 2 + CLEAR, 40))
    if fin:
        # a rib and a 70 mm post on the base that Link1 meets turning the base
        # joint negative (as in the three-joint fixture)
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
        # a boss under the plate sunk 1.5 mm into the base
        link1 = link1.fuse(cyl("z", 15, 30.5, 32.5, ax, 0).cut(cyl("z", 6, 30, 33, ax, 0)))
    # -- link 2 -------------------------------------------------------------
    link2 = box(xs - 12, 18.2, zs - 9, x_e + 12, 52.8, zs + 9)
    link2 = link2.cut(cyl("y", 6, 18, 21, xs, zs))
    # open between the servos to a 3 mm web, light enough to lift (2026-12-04)
    link2 = link2.cut(box(xs + 14, 21.2, zs - 10, x_e - 20, 53, zs + 10))
    link2 = link2.cut(box(x_e - 17 - CLEAR, 20.7, zs - 6.1 - CLEAR,
                          x_e + 6 + CLEAR, 50.3, 100))
    link2 = link2.cut(cyl("y", 6, 18, 21, x_e, zs))
    # -- link 3 -------------------------------------------------------------
    if wrist_roll:
        link3 = box(x_e - 12, -18, zs - 8, 192, 18, zs + 8)
        link3 = link3.cut(cyl("y", 7, 11, 19, x_e, zs))
        link3 = link3.cut(box(160 - 0.3, -14.0 - 0.3, zs - 6.1 - CLEAR,
                              189 + 0.3, 9.0 + 0.3, 100))
        link3 = link3.cut(cyl("x", 6, 189, 193, -8.0, zs))
    else:
        link3 = box(x_e - 12, -18, zs - 8, x_w + 21, 18, zs + 8)
        link3 = link3.cut(cyl("y", 7, 11, 19, x_e, zs))
        link3 = link3.cut(box(x_w - 6 - CLEAR, -14.8, zs - 6.1 - CLEAR,
                              x_w + 17 + CLEAR, 14.8, 100))
        link3 = link3.cut(cyl("y", 6, -19, -14, x_w, zs))
    # -- link 4 -------------------------------------------------------------
    if wrist_roll:
        flange = box(192.2, -20, zs - 12, 196.2, 4, zs + 12)
        flange = flange.cut(cyl("x", 8, 192, 197, -8.0, zs))
        link4 = flange.fuse(box(196.2, -14, zs - 6, tip, -2, zs + 6))
    else:
        link4 = box(x_w - 12, -18.2 - link4_t, zs - 9, tip, -18.2, zs + 9)
        link4 = link4.cut(cyl("y", 8, -26, -17, x_w, zs))
    # -- what is declared ---------------------------------------------------
    wrist_axis = "x" if wrist_roll else "y"
    wrist_origin = ([189.0, -8.0, zs] if wrist_roll
                    else [x_w, 0.0, zs + wrist_dz])

    def joint(name, one, two, origin, axis, motion="revolute"):
        return {"name": name, "motion": motion, "part_one": one, "part_two": two,
                "origin": origin, "axis": axis, "value": 0.0, "min": None,
                "max": None, "is_suppressed": False}
    joints = [
        joint("base", "Link1", "Base", [ax, 0.0, 34.0], "z"),
        joint("shoulder", "Link2", "Link1", [xs, 0.0, zs], "y"),
        joint("elbow", "Link3", "Link2", [x_e, 0.0, zs], "y"),
        joint("wrist", "Link4", "Link3", wrist_origin, wrist_axis, wrist_motion),
    ]
    bodies = [("BaseBody", base, "Base"), ("ServoBase", servo_a, "Base"),
              ("Link1Body", link1, "Link1"), ("ServoShoulder", servo_b, "Link1"),
              ("Link2Body", link2, "Link2"), ("ServoElbow", servo_c, "Link2"),
              ("Link3Body", link3, "Link3"), ("Link4Body", link4, "Link4")]
    if servos >= 4:
        bodies.insert(7, ("ServoWrist", servo_d, "Link3"))
    return bodies, joints


# A variant is a name and the keyword arguments of `arm`.
VARIANTS = {
    "arm4_good": {},
    # the elbow's pivot and the tip pulled in: the arm reaches 215 mm
    "arm4_short": {"tip": 215.0},
    # no fourth servo (and so a joint with none)
    "arm4_three_servos": {"servos": 3},
    # the wrist's axis 3 mm above its servo's shaft
    "arm4_axis_off": {"wrist_dz": 3.0},
    # the wrist is a slider
    "arm4_slider": {"wrist_motion": "slider"},
    # the base axis 4 mm out from x = 0
    "arm4_base_off": {"ax": 4.0},
    # the wrist rolls about X: not parallel to the shoulder and the elbow
    "arm4_roll": {"wrist_roll": True},
    # a rib and post on the base that Link1 meets turning the base joint negative
    "arm4_fin": {"fin": True},
    # a boss sunk into the base: an overlap at rest that turning does not change
    "arm4_disc": {"disc": True},
    # Link4 1.5 mm thick
    "arm4_thin": {"link4_t": 1.5},
    # a wrist link 257 mm long (x 163..420): fits no bed
    "arm4_long": {"tip": 420.0},
    # a base 130 mm long: outside the 120 x 120 mm square
    "arm4_big_base": {"base_len": 130.0},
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
