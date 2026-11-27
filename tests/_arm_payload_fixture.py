"""A hand-made desktop robot arm for `test_arm_payload_sheet`, built inside
`freecadcmd` from plain `Part` solids: a run folder (`part.step`, `state.json`,
`joints.json`) for the arm that passes `benchmark/sheets/arm-payload.json`, and
one per way it can fail.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_arm_payload_fixture.py

Nothing here imports Intuition CAD (see `_robot_arm_fixture.py`, whose file
shapes these follow). THE ARM (Z up, mm, shown straight out along +X). Four
parts, seven bodies, the servos plain 23 x 12.2 x 29 blocks as the brief asks:

  Base      a plate 200 x 90 x 8 (x -60..140, y -45..45, z 0..8) with servo A
            standing on it (x -6..17, y -6.1..6.1, z 8..37). Joint 1 (`base`):
            the vertical axis through x = 0, y = 0.
  Link1     a 3 mm plate on servo A (x -14..46, y -14..14, z 37..40) carrying
            servo B on its top (x 14..37, y -6.1..6.1, z 40..69). Joint 2
            (`shoulder`): axis y through (x 25, z 55).
  Link2     a 3 x 12 mm bar beside servo B (x 16..130, y 6.3..9.3, z 49..61)
            carrying servo C at its far end (x 107..130, y 9.4..21.6, z 49..78).
            Joint 3 (`elbow`): axis y through (x 118.5, z 63.5).
  Link3     a 3 x 13 mm bar beside servo C (x 108..185, y 21.8..24.8,
            z 57..70): the tip, 185 mm from the base axis.

Each servo weighs 9 g and the rest 1.24 g/cm3: about 270 g, 178 g of it the
base, and 50 g at the tip, so the centre of mass is 70 mm out and the base
reaches 140: the arm does not tip. With the arm out, the shoulder holds
about 0.10 N.m of the 0.15 it is given. A positive turn of the shoulder
drives the arm DOWN into the plate and a negative one lifts it; the scorer
tries both.
"""
import json
import os

import FreeCAD as App
import Part

OUT = os.environ["ATHENA_FIXTURES"]
V = App.Vector
SW_L, SW_W, SW_H = 23.0, 12.2, 29.0


def box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def one(shape):
    if len(shape.Solids) != 1:
        raise RuntimeError(f"{len(shape.Solids)} solids, not one")
    return shape.Solids[0]


def arm(tip=185.0, servos=3, base_x=(-60.0, 140.0), base_y=45.0,
        shoulder_dz=0.0, elbow_motion="revolute", elbow_roll=False,
        base_axis="z", link3_t=3.0, link3_w=0.0, bent_deg=0.0, posts=False,
        boss=False):
    """(bodies [(name, shape, part)], joints) for one arm."""
    # -- base ---------------------------------------------------------------
    base = box(base_x[0], -base_y, 0, base_x[1], base_y, 8)
    if posts:
        # two posts on the plate that Link1's plate meets turning the base joint
        # about 40 degrees either way
        for sy in (-1, 1):
            base = base.fuse(box(23, 28 if sy > 0 else -34, 8, 29,
                                 34 if sy > 0 else -28, 45))
    servo_a = box(-6, -SW_W / 2, 8, -6 + SW_L, SW_W / 2, 8 + SW_H)
    # -- link 1 -------------------------------------------------------------
    link1 = box(-14, -14, 37, 46, 14, 40)
    servo_b = box(14, -SW_W / 2, 40, 14 + SW_L, SW_W / 2, 40 + SW_H)
    if boss:
        # a block through the servo: an overlap that turning does not change
        link1 = link1.fuse(box(20, -3, 40, 30, 3, 70))
    # -- link 2 -------------------------------------------------------------
    link2 = box(16, 6.3, 49, 130, 9.3, 61)
    servo_c = box(107, 9.4, 49, 107 + SW_L, 9.4 + SW_W, 49 + SW_H)
    # -- link 3 -------------------------------------------------------------
    x0 = 132.0 if elbow_roll else 108.0
    link3 = box(x0, 21.8, 57, tip, 21.8 + link3_t + link3_w, 70)
    if bent_deg:
        # raised about the elbow's axis: the arm is not straight out
        link3.rotate(V(118.5, 0, 63.5), V(0, 1, 0), -bent_deg)
    # -- what is declared ---------------------------------------------------
    elbow_origin = [132.0, 21.0, 63.5] if elbow_roll else [118.5, 0.0, 63.5]
    joints = [
        {"name": "base", "motion": "revolute", "part_one": "Link1", "part_two": "Base",
         "origin": [0.0, 0.0, 37.0], "axis": base_axis, "value": 0.0, "min": None,
         "max": None, "is_suppressed": False},
        {"name": "shoulder", "motion": "revolute", "part_one": "Link2",
         "part_two": "Link1", "origin": [25.0, 0.0, 55.0 + shoulder_dz], "axis": "y",
         "value": 0.0, "min": None, "max": None, "is_suppressed": False},
        {"name": "elbow", "motion": elbow_motion, "part_one": "Link3",
         "part_two": "Link2", "origin": elbow_origin,
         "axis": "x" if elbow_roll else "y",
         "value": 0.0, "min": None, "max": None, "is_suppressed": False},
    ]
    bodies = [("BaseBody", one(base), "Base"), ("ServoBase", one(servo_a), "Base"),
              ("Link1Body", one(link1), "Link1"), ("ServoShoulder", one(servo_b), "Link1"),
              ("Link2Body", one(link2), "Link2"), ("Link3Body", one(link3), "Link3")]
    if servos >= 3:
        bodies.insert(5, ("ServoElbow", one(servo_c), "Link2"))
    return bodies, joints


# A variant is a name and the keyword arguments of `arm`.
VARIANTS = {
    "arm_good": {},
    # a tip 155 mm out
    "arm_short": {"tip": 155.0},
    # a tip 215 mm out
    "arm_long": {"tip": 215.0},
    # no third servo
    "arm_two_servos": {"servos": 2},
    # the shoulder's axis declared 20 mm above its servo
    "arm_axis_off": {"shoulder_dz": 20.0},
    # the elbow is a slider
    "arm_slider": {"elbow_motion": "slider"},
    # the elbow rolls about X: not parallel to the shoulder
    "arm_roll": {"elbow_roll": True},
    # the base joint turns about a horizontal axis
    "arm_base_horizontal": {"base_axis": "x"},
    # Link3 a 45 mm slab: 52 g more on the end
    "arm_heavy": {"link3_w": 42.0},
    # a base 60 mm square: the arm tips it over
    "arm_tips": {"base_x": (-30.0, 30.0), "base_y": 30.0},
    # the tip raised 35 degrees: not straight out
    "arm_bent": {"bent_deg": 35.0},
    # two posts on the base that the arm meets turning the base joint
    "arm_posts": {"posts": True},
    # a block through servo B: an overlap
    "arm_boss": {"boss": True},
    # Link3 1.0 mm thick
    "arm_thin": {"link3_t": 1.0},
}


def write(name, bodies, joints):
    folder = os.path.join(OUT, name)
    os.makedirs(folder, exist_ok=True)
    doc = App.newDocument(name)
    objs, state_bodies = [], []
    for label, shape, part in bodies:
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
