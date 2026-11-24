"""A hand-made 5-inch quad frame assembly, built inside `freecadcmd` from plain
`Part` solids, for `test_quad_frame_sheet`. One part built to pass
`benchmark/sheets/quad-frame.json` and one variant per way it can fail.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_quad_frame_fixture.py

Nothing here imports Intuition CAD: the parts are made the way any CAD would make
them, so the scorer is tested on geometry, not on Intuition CAD's way of building it.
The numbers are the brief's own (`TREE_BRIEFS.md`, brief 6); the dimensions of
motors, stacks and propellers in them come from the pages recorded there, and
the rest (plate size, arm width, the stand-off layout) are this fixture's
choices, written down here so a reader can check the sheet against them.

Z is up, the plates are square, the arms leave at 45 degrees and every
interface hole is a 3.4 mm hole (ISO 273 "medium" clearance for M3, from
`parts/fastener/iso-273-m3-holes.json`).
"""
import math
import os

import FreeCAD as App
import Part

OUT = os.environ["ATHENA_FIXTURES"]
V = App.Vector
HOLE_D = 3.4


def box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def cyl(r, h, x, y, z0):
    return Part.makeCylinder(r, h, V(x, y, z0), V(0, 0, 1))


def drill(shape, points, z0, z1, d=HOLE_D):
    for x, y in points:
        shape = shape.cut(cyl(d / 2, z1 - z0 + 2, x, y, z0 - 1))
    return shape


def square(side, cx=0.0, cy=0.0):
    h = side / 2
    return [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]


def rot(points, deg, about=(0, 0)):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [(about[0] + (x - about[0]) * c - (y - about[1]) * s,
             about[1] + (x - about[0]) * s + (y - about[1]) * c)
            for x, y in points]


def frame(motor=79.0, arm_pitch=16.0, bolt_pitch=14.0, plate=100.0,
          t_bottom=3.0, t_top=3.0, arm_t=5.0, arm_w=22.0, boss_r=16.0,
          stack_pitch=30.5, top_holes=True, shift_arm_bolts=0.0,
          slots=True, arm_sink=0.0, standoff_h=30.0, camera=True,
          standoff_shift=0.0):
    """The assembly: bottom plate, top plate, four arms, four stand-offs and
    a camera mount, as separate solids. Each keyword is a way to break it."""
    half = plate / 2
    z_top = t_bottom + standoff_h
    solids = []

    # Bottom plate: stack holes, stand-off holes, the four arms' bolt holes,
    # two strap slots, the camera mount's two bolt holes.
    standoffs = [(12, 36), (-12, 36), (12, -36), (-12, -36)]
    stack = square(stack_pitch)
    c_arm = 36.0 / math.sqrt(2)
    arm_bolts = []
    for k in range(4):
        deg = 45 + 90 * k
        centre = (c_arm * math.cos(math.radians(deg)) * math.sqrt(2),
                  c_arm * math.sin(math.radians(deg)) * math.sqrt(2))
        arm_bolts.append(rot(square(bolt_pitch, *centre), deg, centre))
    cam_bolts = [(45, -10), (45, 10)]

    bottom = box(-half, -half, 0, half, half, t_bottom)
    bottom = drill(bottom, stack + standoffs + cam_bolts, 0, t_bottom)
    for pts in arm_bolts:
        bottom = drill(bottom, pts, 0, t_bottom)
    if slots:
        for y in (-24, 24):
            bottom = bottom.cut(box(-9, y - 2, -1, 9, y + 2, t_bottom + 1))
    solids.append(bottom)

    top = box(-half, -half, z_top, half, half, z_top + t_top)
    holes = stack + standoffs if top_holes else standoffs
    solids.append(drill(top, holes, z_top, z_top + t_top))

    # Arms: a bar from the plate out to a round motor boss, flat on the plate.
    r_motor = motor * math.sqrt(2)
    for k in range(4):
        deg = 45 + 90 * k
        z0 = t_bottom - arm_sink
        arm = box(20, -arm_w / 2, z0, r_motor, arm_w / 2, z0 + arm_t)
        arm = arm.fuse(cyl(boss_r, arm_t, r_motor, 0, z0))
        local_bolts = square(bolt_pitch, 36.0, 0.0)
        if shift_arm_bolts and k == 2:
            local_bolts = [(x + shift_arm_bolts, y) for x, y in local_bolts]
        mount = square(arm_pitch, r_motor, 0.0)
        arm = drill(arm, local_bolts + mount, z0, z0 + arm_t)
        arm.rotate(V(0, 0, 0), V(0, 0, 1), deg)
        solids.append(arm)

    # Stand-offs: 8 mm posts with a 3.4 mm bore, between the plates.
    for n, (x, y) in enumerate(standoffs):
        if n == 0:
            x += standoff_shift
        post = cyl(4.0, standoff_h, x, y, t_bottom)
        solids.append(post.cut(cyl(HOLE_D / 2, standoff_h + 2, x, y, t_bottom - 1)))

    # Camera mount: a foot on the bottom plate at the front and an upright
    # with a 19.5 mm square window for a 19 mm camera, wholly between the
    # plates, held by two bolts through the plate.
    if camera:
        foot = box(40, -15, t_bottom, 50, 15, t_bottom + 3)
        foot = drill(foot, cam_bolts, t_bottom, t_bottom + 3)
        upright = box(40, -14, t_bottom + 3, 43, 14, t_bottom + 29)
        upright = upright.cut(box(39, -9.75, t_bottom + 6, 44,
                                  9.75, t_bottom + 25.5))
        solids.append(foot.fuse(upright).removeSplitter())
    return solids


VARIANTS = {
    "quad_good": {},
    # One arm's bolt holes sit 2 mm along the arm from the plate's: the
    # arm-to-plate interface, which the other three arms keep right.
    "quad_arm_bolts_off": {"shift_arm_bolts": 2.0},
    # Motor holes on a 19 mm square instead of the motor's 16 mm.
    "quad_motor_19": {"arm_pitch": 19.0},
    # The stack's four holes are in the bottom plate only.
    "quad_stack_one_plate": {"top_holes": False},
    # Arms sunk 1 mm into the bottom plate: bodies that overlap.
    "quad_overlap": {"arm_sink": 1.0},
    # Motors pulled in to 62 mm, so the 5.1 in discs are 5.4 mm apart (brief
    # asks 20) and reach in over the stack.
    "quad_props_close": {"motor": 62.0},
    # A plate 1.5 mm thick: under the brief's minimum wall.
    "quad_thin": {"t_top": 1.5},
    # Heavier than the volume limit: 8 mm plates.
    "quad_heavy": {"t_bottom": 8.0, "t_top": 8.0},
    "quad_no_slots": {"slots": False},
    # Stand-offs so short the top plate sits in the prop plane (the test puts
    # that plane 14-16 mm above the arms' top faces). No camera mount, which
    # would not fit between the plates.
    "quad_in_plane": {"standoff_h": 20.0, "camera": False},
    # One stand-off 1.5 mm off the holes the plates agree on.
    "quad_standoff_off": {"standoff_shift": 1.5},
    # No camera mount: ten bodies.
    "quad_no_camera": {"camera": False},
    # Plates 110 mm square: the bottom plate is the wrong size.
    "quad_big_plate": {"plate": 110.0},
}


_doc = App.newDocument("quad")
for name, kw in VARIANTS.items():
    parts = frame(**kw)
    objs = []
    for k, s in enumerate(parts):
        o = _doc.addObject("Part::Feature", f"{name}_{k}")
        o.Shape = s
        objs.append(o)
    Part.export(objs, os.path.join(OUT, name + ".step"))
