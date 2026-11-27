"""A hand-made jewellery box, built inside `freecadcmd` from plain `Part`
solids, for `test_jewellery_box_sheet`: a run folder (`part.step`, `state.json`,
`joints.json`) for the box that passes `benchmark/sheets/jewellery-box.json`,
and one per way it can fail.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_jewellery_box_fixture.py

Nothing here imports Intuition CAD: the box is made the way any CAD would make
it, and the two JSON files are written in the shapes `run_output.py` writes
(see `_robot_arm_fixture.py`).

THE BOX (Z up, closed, all in mm). Three bodies in two parts:

  Base      a tray, 80 x 60 x 30 outside (x -40..40, y -30..30, z 0..30), 2 mm
            walls and floor, with two hinge knuckles behind its back face (x
            -40..-24 and 24..40) whose axis is along X at y = 34, z = 30. The
            knuckles are 7 mm across with a 3.3 mm bore, and sit on webs under
            them, so nothing of the base stands level with its rim behind it.
  Lid       a cap, 80 x 60 x 15 (z 30..45), 2 mm walls and top, sitting flat
            on the tray, with one knuckle between the two of the base
            (x -22..22), the same bore.
  Pin       a 3.0 mm rod along the axis, x -39..39, in the Base part: 0.3 mm
            diametral clearance in each bore.

The joint is `hinge`: Lid about Base, revolute, axis x through (0, 34, 30).
Opened by turning the lid -90 deg about it (a positive turn drives the lid
into the base). Variants change one thing each, named in VARIANTS.
"""
import json
import os

import FreeCAD as App
import Part

OUT = os.environ["ATHENA_FIXTURES"]
V = App.Vector
AX_Y, AX_Z = 34.0, 30.0
KNUCKLE_R = 3.5


def box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def cyl_x(r, x0, x1, y=AX_Y, z=AX_Z):
    return Part.makeCylinder(r, x1 - x0, V(x0, y, z), V(1, 0, 0))


def cyl_z(r, z0, z1, x=0.0, y=AX_Y):
    return Part.makeCylinder(r, z1 - z0, V(x, y, z0), V(0, 0, 1))


def one(shape):
    """The single solid of *shape* (booleans can leave a compound of one)."""
    if len(shape.Solids) != 1:
        raise RuntimeError(f"{len(shape.Solids)} solids, not one")
    return shape.Solids[0]


def build(hx=40.0, wall=2.0, bore_r=1.65, pin_r=1.5, hinge="x", stop=False,
          base_h=30.0, lid_sink=0.0, integral_pin=False, declared="revolute",
          no_pin=False):
    """(bodies [(name, shape, part)], joints) for one box."""
    hy, lid_z0, lid_z1 = 30.0, 30.0, 45.0
    # -- base ---------------------------------------------------------------
    base = box(-hx, -hy, 0, hx, hy, base_h)
    base = base.cut(box(-hx + wall, -hy + wall, wall, hx - wall, hy - wall, base_h + 1))
    # -- lid ----------------------------------------------------------------
    lz0 = lid_z0 - lid_sink
    lid = box(-hx, -hy, lz0, hx, hy, lid_z1 - lid_sink)
    lid = lid.cut(box(-hx + wall, -hy + wall, lz0 - 1, hx - wall, hy - wall,
                      lid_z1 - lid_sink - wall))
    if hinge == "x":
        k_in = hx - 18.0                 # the lid knuckle's half length
        k_out = hx - 16.0                # the base knuckles start here
        for sign in (-1, 1):
            xa, xb = sorted((sign * k_out, sign * hx))
            web = box(xa, hy - 0.5, base_h - 4.0 if base_h < AX_Z else AX_Z - 4.0,
                      xb, AX_Y, min(AX_Z - 1.0, base_h))
            base = base.fuse(web).fuse(cyl_x(KNUCKLE_R, xa, xb))
            base = base.cut(cyl_x(bore_r, xa - 1, xb + 1))
        lid_web = box(-k_in, hy - 0.5, lid_z0, k_in, AX_Y, lid_z0 + 4.0)
        lid = lid.fuse(lid_web).fuse(cyl_x(KNUCKLE_R, -k_in, k_in))
        if integral_pin:
            # a pin printed onto the lid: stubs out of its knuckle into the
            # base's bores, and nothing bored through the lid knuckle
            lid = lid.fuse(cyl_x(pin_r, -(hx - 2.0), hx - 2.0))
            pin = None
        else:
            lid = lid.cut(cyl_x(bore_r, -k_in - 1, k_in + 1))
            pin = cyl_x(pin_r, -(hx - 1.0), hx - 1.0)
        if stop:
            # a buttress at the back right, rising behind the hinge, that a lid
            # turning open meets
            tower = box(hx - 6.0, AX_Y + 2.0, 0, hx, AX_Y + 6.0, 60.0)
            bridge = box(hx - 6.0, hy - 0.5, 0, hx, AX_Y + 6.0, AX_Z - 4.0)
            base = base.fuse(bridge).fuse(tower)
        origin, axis = [0.0, AX_Y, AX_Z], "x"
    else:
        # a swivel: the pin is vertical at the middle of the back, the lid
        # turns flat on the tray
        web_b = box(-KNUCKLE_R, hy - 0.5, 0, KNUCKLE_R, AX_Y, 29.5)
        base = base.fuse(web_b).fuse(cyl_z(KNUCKLE_R, 0, 29.5))
        base = base.cut(cyl_z(bore_r, 2.0, 30.0))
        web_l = box(-KNUCKLE_R, hy - 0.5, lid_z0, KNUCKLE_R, AX_Y, lid_z1)
        lid = lid.fuse(web_l).fuse(cyl_z(KNUCKLE_R, lid_z0, lid_z1))
        lid = lid.cut(cyl_z(bore_r, lid_z0 - 1, lid_z1 - 2.0))
        pin = cyl_z(pin_r, 2.5, lid_z1 - 2.5)
        origin, axis = [0.0, AX_Y, AX_Z], "z"
    bodies = [("BaseBody", one(base), "Base"), ("LidBody", one(lid), "Lid")]
    if pin is not None and not no_pin:
        bodies.insert(1, ("PinBody", one(pin), "Base"))
    joints = [{"name": "hinge", "motion": declared, "part_one": "Lid",
               "part_two": "Base", "origin": origin, "axis": axis, "value": 0.0,
               "min": None, "max": None, "is_suppressed": False}]
    return bodies, joints


# A variant is a name and the keyword arguments of `build`.
VARIANTS = {
    "box_good": {},
    # a printed pin on the lid in place of a separate one: the brief's "or equivalent"
    "box_integral_pin": {"integral_pin": True},
    # 100 mm long
    "box_big": {"hx": 50.0},
    # 0.8 mm walls
    "box_thin": {"wall": 0.8},
    # the joint is declared a slider
    "box_slider": {"declared": "slider"},
    # a vertical pin: a swivel lid, no hinge at the back
    "box_swivel": {"hinge": "z"},
    # a 2 mm bore for the 3 mm pin: 1.0 mm clearance
    "box_pin_loose": {"bore_r": 2.0},
    # a 3.2 mm pin in the 3.3 mm bore: 0.1 mm clearance
    "box_pin_tight": {"pin_r": 1.6},
    # the knuckles are bored and there is no pin
    "box_no_pin": {"no_pin": True},
    # a buttress behind the hinge that the opening lid meets
    "box_stop": {"stop": True},
    # a base 2 mm short: a 2 mm gap under the lid
    "box_gap": {"base_h": 28.0},
    # a lid sunk 1.5 mm into the base
    "box_sunk": {"lid_sink": 1.5},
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
    _bodies, _joints = build(**_kw)
    write(_name, _bodies, _joints)
