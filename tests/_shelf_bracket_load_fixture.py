"""A hand-made wall shelf bracket, built inside `freecadcmd` from plain `Part`
solids, for `test_shelf_bracket_load_sheet`: a run folder (`part.step` only; a
bracket has no joints) for the bracket that passes
`benchmark/sheets/shelf-bracket-load.json`, and one per way it can fail.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_shelf_bracket_load_fixture.py

Nothing here imports Intuition CAD. Z up, the wall is the plane x = 0 and the
bracket sticks out along +X (the brief's frame), all in mm.

THE BRACKET (one solid):

  plate    x 0..6, y -30..30, z -80..20, flat against the wall.
  arm      x 6..180, y -15..15, z 0..8, the shelf's seat, on top of the plate's
           middle.
  web      a gusset 6 mm thick (y -3..3) under the arm, 75 mm deep at the plate
           and shrinking to 4 mm at 15 mm short of the arm's end.
  holes    four 5 mm holes through the plate along X, at y = +-22 and
           z = 12 (above the arm) and z = -60 (beside the web).

A variant is a name and the keyword arguments of `bracket`.
"""
import os

import FreeCAD as App
import Part

OUT = os.environ["ATHENA_FIXTURES"]
V = App.Vector


def box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def web(x0, x1, depth, t):
    """A gusset in XZ under the arm: depth at x0, a blunt 4 mm at x1."""
    pts = [V(x0, -t / 2, 0), V(x0, -t / 2, -depth), V(x1, -t / 2, -4.0),
           V(x1, -t / 2, 0)]
    wire = Part.makePolygon(pts + [pts[0]])
    return Part.Face(wire).extrude(V(0, t, 0))


def bracket(x0=0.0, arm=180.0, arm_w=30.0, arm_t=8.0, gusset=True, depth=75.0,
            holes=((22, 12), (-22, 12), (22, -60), (-22, -60)), hole_d=5.0,
            blind=False, edge=False, lip=False, split=False, drop=80.0, web_t=6.0, tail=15.0):
    plate_t = 6.0
    plate = box(x0, -30, -drop, x0 + plate_t, 30, 20)
    arm_s = box(x0 + plate_t, -arm_w / 2, 0, x0 + arm, arm_w / 2, arm_t)
    body = plate.fuse(arm_s)
    gus = None
    if gusset:
        gus = web(x0 + plate_t, x0 + arm - tail, depth, web_t)
        if not split:
            body = body.fuse(gus)
    if lip:
        body = body.fuse(box(x0, -30, 20, x0 + 2.0, 30, 45))
    pts = list(holes)
    if edge:                              # rims 3.6 mm from the plate's edge
        pts = [(23.9, 12), (-23.9, 12), (23.9, -60), (-23.9, -60)]
    for y, z in pts:
        start = x0 + plate_t - 3.0 if blind else x0 - 1.0
        body = body.cut(Part.makeCylinder(hole_d / 2, x0 + plate_t + 1.0 - start,
                                          V(start, y, z), V(1, 0, 0)))
    body = body.removeSplitter()
    return [("Bracket", body)] + ([("Gusset", gus)] if split and gus else [])


VARIANTS = {
    "bracket_good": {},
    # no gusset: an 8 mm arm sags 50 mm and the stress is 1.5 times the limit
    "bracket_plain_arm": {"gusset": False},
    # an arm that ends 120 mm out (a deeper plate and web, so it is stiff enough)
    "bracket_short": {"arm": 120.0, "drop": 130.0, "depth": 120.0, "web_t": 14.0, "tail": 0.0, "arm_t": 12.0},
    # one screw hole
    "bracket_one_screw": {"holes": ((22, 12),)},
    # 3 mm holes: no 4 mm screw goes through
    "bracket_small_holes": {"hole_d": 3.0},
    # holes that stop 3 mm into the plate
    "bracket_blind_holes": {"blind": True},
    # the holes' rims 3.6 mm from the plate's edge: a screw head hangs off it
    "bracket_edge_holes": {"edge": True},
    # a 2 mm lip along the top of the plate
    "bracket_thin": {"lip": True},
    # an arm 260 mm long: fits no way up on the bed
    "bracket_long": {"arm": 260.0},
    # the whole bracket 10 mm out from the wall
    "bracket_off_wall": {"x0": 10.0},
    # the gusset a second solid, not joined to the plate and arm
    "bracket_two_pieces": {"split": True},
}


def write(name, bodies):
    folder = os.path.join(OUT, name)
    os.makedirs(folder, exist_ok=True)
    doc = App.newDocument(name)
    objs = []
    for label, shape in bodies:
        if len(shape.Solids) != 1:
            raise RuntimeError(f"{name}/{label} is {len(shape.Solids)} solids")
        o = doc.addObject("Part::Feature", label)
        o.Shape = shape
        objs.append(o)
    Part.export(objs, os.path.join(folder, "part.step"))
    App.closeDocument(doc.Name)


# Two bars whose beam numbers are worked by hand in the test (E = 2 GPa,
# 49.05 N at 200 mm): a 20 x 30 solid bar (I = 45000 mm4) and the same bar
# with a 10 x 16 mm hole along its whole length (I = 41586.7 mm4).
CALIBRATION = {
    "calib_bar": [("Bar", box(0, -10, 0, 200, 10, 30))],
    "calib_tube": [("Tube", box(0, -10, 0, 200, 10, 30).cut(box(-1, -5, 7, 201, 5, 23)))],
}

for _name, _kw in VARIANTS.items():
    write(_name, bracket(**_kw))
for _name, _bodies in CALIBRATION.items():
    write(_name, _bodies)
