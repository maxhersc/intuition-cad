"""A hand-made two-stage spur gearbox, built inside `freecadcmd` from plain
`Part` solids, for `test_gearbox_sheet`: a run folder (`part.step`,
`state.json`, `joints.json`) for the box that passes
`benchmark/sheets/gearbox.json`, and one per way it can fail.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_gearbox_fixture.py

Nothing here imports Intuition CAD: the gears are cut from the textbook
involute (the teeth are the standard 20 deg tooth, module 2, 0.15 mm of
backlash) and the two JSON files are written in the shapes `run_output.py`
writes (`state.json` as the kernel's state, `joints.json` as
`run_output.joints`), so the scorer is tested on geometry and on the files.

THE BOX (Z is the shafts' axis, all in mm). Four parts, five bodies:

  Housing   a Base (a 5 mm floor and a 3 mm wall round a 154 x 82 mm cavity,
            z 0..21) and a Lid (a 5 mm plate, z 21..26), both grounded. Every
            shaft has a 3.4 mm hole through the floor or the lid where it
            leaves the box, and a 2 mm deep recess where it ends inside.
  Input     a 12-tooth gear on a 6 mm shaft at (0, 0), the gear at z 6..12,
            the shaft from z -12 (12 mm out under the floor) to z 22.
  Mid       a 36-tooth gear (z 6..12) and a 12-tooth gear (z 14..20) on one
            6 mm shaft at (48, 0), z 4..22: the compound gear of the middle.
  Output    a 36-tooth gear at (96, 0), z 14..20, on a shaft from z 4 to 38
            (12 mm out above the lid).

Input drives Mid 3:1 (12 and 36 teeth, centres 48 apart = 12 + 36 pitch
radii), and Mid drives Output 3:1: 9:1 in all. Three revolute joints (one per
turning part, to the Housing about Z) are declared at each shaft's axis.

A variant is a name and the keyword arguments of `box`.
"""
import json
import math
import os

import FreeCAD as App
import Part

OUT = os.environ["ATHENA_FIXTURES"]
V = App.Vector
MODULE, PA, BACKLASH = 2.0, 20.0, 0.15


def gear_outline(m, z, cx, cy, phase_deg, square=False):
    """The tooth outline as (x, y) points, the textbook involute tooth."""
    rp = m * z / 2.0
    rb = rp * math.cos(math.radians(PA))
    ra, rf = rp + m, rp - 1.25 * m
    pitch = 2 * math.pi / z
    ph = math.radians(phase_deg)
    pts = []
    if square:
        w = pitch * 0.35
        for k in range(z):
            c = ph + k * pitch
            for r, a in ((rf, c - w), (ra, c - w), (ra, c + w), (rf, c + w)):
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return pts

    def inv(t):
        return math.tan(t) - t

    psi_p = math.pi / (2 * z) - (BACKLASH / 2.0) / rp

    def psi(r):
        r = max(r, rb)
        return psi_p + inv(math.radians(PA)) - inv(math.acos(min(1.0, rb / r)))

    r0 = max(rb, rf)
    radii = [r0 + (ra - r0) * i / 7.0 for i in range(8)]
    for k in range(z):
        c = ph + k * pitch
        polar = []
        if rf < rb:
            polar.append((rf, c - psi(rb)))
        polar += [(r, c - psi(r)) for r in radii]
        polar.append((ra, c))
        polar += [(r, c + psi(r)) for r in reversed(radii)]
        if rf < rb:
            polar.append((rf, c + psi(rb)))
        polar.append((rf, c + pitch / 2))
        pts += [(cx + r * math.cos(a), cy + r * math.sin(a)) for r, a in polar]
    return pts


def mesh_phase(theta_deg, phase1, z1, z2):
    """The phase that puts a z2 gear's gap on a z1 gear's tooth when the z2
    gear sits at *theta_deg* from it."""
    d1 = (theta_deg - phase1) % (360.0 / z1)
    return (theta_deg + 180.0 + d1 * z1 / z2 - 180.0 / z2) % 360.0


def gear_level(z, cx, z0, z1, phase, square=False):
    pts = [V(x, y, z0) for x, y in gear_outline(MODULE, z, cx, 0.0, phase, square)]
    face = Part.Face(Part.makePolygon(pts + [pts[0]]))
    return face.extrude(V(0, 0, z1 - z0))


def shaft(cx, z0, z1, r=3.0):
    return Part.makeCylinder(r, z1 - z0, V(cx, 0, z0), V(0, 0, 1))


def one(shape):
    shape = shape.removeSplitter()
    if len(shape.Solids) != 1:
        raise RuntimeError(f"{len(shape.Solids)} solids, not one")
    return shape.Solids[0]


def box(z2=36, x_out_extra=0.0, out_thick=6.0, out_up=38.0, in_down=-12.0,
        rib=False, floor_recess=2.0, length_extra=0.0, joint_off=0.0,
        no_mid_joint=False, square=False, single_stage=False):
    xa, xb = 0.0, 48.0
    zc = 12
    xc = xb
    xd = xc + MODULE * (zc + z2) / 2.0 + x_out_extra
    if single_stage:
        xd = xa + MODULE * (12 + 36) / 2.0
    phase_b = mesh_phase(0.0, 0.0, 12, 36)
    phase_d = mesh_phase(0.0, 0.0, zc, z2)
    # -- housing ------------------------------------------------------------
    x0, x1 = -20.0, 140.0 + length_extra
    base = Part.makeBox(x1 - x0, 88, 21, V(x0, -44, 0))
    base = base.cut(Part.makeBox(x1 - x0 - 6, 82, 16, V(x0 + 3, -41, 5)))
    lid = Part.makeBox(x1 - x0, 88, 5, V(x0, -44, 21))
    r_in = 3.4
    for cx in (xa, xb, xd):
        base = base.cut(Part.makeCylinder(r_in, 2.0 + floor_recess, V(cx, 0, 5 - floor_recess), V(0, 0, 1)))
    base = base.cut(Part.makeCylinder(r_in, 6, V(xa, 0, -1), V(0, 0, 1)))     # input leaves down
    for cx in (xa, xb):
        lid = lid.cut(Part.makeCylinder(r_in, 2.0, V(cx, 0, 21), V(0, 0, 1)))   # blind recess
    lid = lid.cut(Part.makeCylinder(r_in, 6, V(xd, 0, 20), V(0, 0, 1)))         # output leaves up
    if rib:
        # a post from the end wall into the gap D's teeth pass through at rest
        base = base.fuse(Part.makeBox(7.0, 2.6, 6.0, V(xd + 35.0, -1.3, 14)))
    # -- turning parts ------------------------------------------------------
    inp = one(gear_level(12, xa, 6, 12, 0.0, square).fuse(shaft(xa, in_down, 22)))
    mid = one(gear_level(36, xb, 6, 12, phase_b, square)
              .fuse(gear_level(12, xc, 14, 20, 0.0, square)).fuse(shaft(xb, 4, 22)))
    out = one(gear_level(z2, xd, 14, 14 + out_thick, phase_d, square)
              .fuse(shaft(xd, 4, out_up)))
    bodies = [("Base", one(base), "Housing"), ("Lid", one(lid), "Housing"),
              ("InputBody", inp, "Input"), ("MidBody", mid, "Mid"),
              ("OutputBody", out, "Output")]
    if single_stage:
        # the input drives the output direct, 12 to 36, both on one layer
        inp = one(gear_level(12, xa, 14, 20, 0.0, square).fuse(shaft(xa, -12, 22)))
        out = one(gear_level(36, xd, 14, 20, mesh_phase(0.0, 0.0, 12, 36), square)
                  .fuse(shaft(xd, 4, 38)))
        bodies = [bodies[0], bodies[1], ("InputBody", inp, "Input"),
                  ("OutputBody", out, "Output")]
    joints = []
    for name, part, cx in (("input", "Input", xa), ("mid", "Mid", xb), ("output", "Output", xd)):
        if part == "Mid" and (no_mid_joint or single_stage):
            continue
        off = joint_off if part == "Mid" else 0.0
        joints.append({"name": name, "motion": "revolute", "part_one": part,
                       "part_two": "Housing", "origin": [cx + off, 0.0, 12.0],
                       "axis": "z", "value": 0.0, "min": None, "max": None,
                       "is_suppressed": False})
    return bodies, joints


# A variant is a name and the keyword arguments of `box`.
VARIANTS = {
    "gb_good": {},
    # the second stage 12 to 30: 7.5:1 overall, the output pulled in to mesh
    "gb_ratio_7p5": {"z2": 30},
    # the output 3 mm too far from the middle shaft: it does not mesh
    "gb_far": {"x_out_extra": 3.0},
    # a post from the end wall in the path of the output gear's teeth
    "gb_rib": {"rib": True},
    # the output gear 8 mm thick: it runs into the lid
    "gb_gear_in_lid": {"out_thick": 8.0},
    # no joint declared for the middle shaft
    "gb_no_joint": {"no_mid_joint": True},
    # the middle shaft's joint 3 mm off its axis
    "gb_joint_off": {"joint_off": 3.0},
    # the output shaft out of the lid by 4 mm
    "gb_short_shaft": {"out_up": 30.0},
    # the floor under the middle shaft's recess 1.5 mm thick
    "gb_thin_floor": {"floor_recess": 3.5},
    # a housing 190 mm long: fits no bed
    "gb_big_housing": {"length_extra": 30.0},
    # one stage, 3:1, and two gears
    "gb_single_stage": {"single_stage": True},
    # square teeth: the pitch circles touch and the teeth cannot pass
    "gb_square_teeth": {"square": True},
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
              "origin_mm": [0.0, 0.0, 0.0], "is_grounded": p == "Housing"}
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
    _bodies, _joints = box(**_kw)
    write(_name, _bodies, _joints)
