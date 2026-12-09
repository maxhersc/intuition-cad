"""A hand-made 5-inch quad frame, a DIFFERENT layout from `_quad_frame_fixture`,
built inside `freecadcmd` from plain `Part` solids, for
`test_quad_frame_open_sheet`: one frame built to pass
`benchmark/sheets/quad-frame-open.json` and one variant per way it can fail.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_quad_frame_open_fixture.py

The sheet leaves the layout to the agent, so this is ONE layout, chosen here
(it is not the brief's, and the sheet knows none of its numbers): a 100 x 64
plate under another, four stand-offs on the stack's own 30.5 mm holes (so the
stack's holes go through three bodies), four arms bolted to the top of the
bottom plate by two bolts each, leaving at 45 degrees and ending in a round
boss with the motor's 16 mm square of holes, and two strap slots in the bottom
plate. Z is up. Ten bodies, about 93 cm3. Every interface hole is 3.4 mm
(ISO 273 "medium" clearance for M3).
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


def frame(motor_side=150.0, motor_pitch=16.0, t_bottom=3.0, t_top=3.0,
          stack_in_top=True, stack_in_standoffs=True, slots="two",
          arm_holes=True, arm_sink=0.0, monolith=False, blocker=False, arms_first=False,
          standoff_extra=0.0, nurbs_arms=False):
    """The bodies of one frame. Each keyword is a way to break it."""
    standoff_h = 30.0
    z_top = t_bottom + standoff_h
    stack = square(30.5)
    # where an arm (leaving at 45 degrees + k x 90) is bolted to the plate: two
    # holes 31 mm out along the arm, 6 mm either side of its centre line
    arm_bolts = []
    for k in range(4):
        a = math.radians(45 + 90 * k)
        c, s = math.cos(a), math.sin(a)
        arm_bolts.append([(31 * c - side * s, 31 * s + side * c) for side in (-6, 6)])
    r_motor = motor_side / 2 * math.sqrt(2)
    extra = [(-40, 0), (40, 0)] if monolith else []

    bottom = box(-50, -32, 0, 50, 32, t_bottom)
    bottom = drill(bottom, stack + extra, 0, t_bottom)
    if arm_holes:
        for pts in arm_bolts:
            bottom = drill(bottom, pts, 0, t_bottom)
    if slots == "two":
        for y in (-23.5, 23.5):
            bottom = bottom.cut(box(-9, y - 2, -1, 9, y + 2, t_bottom + 1))
    elif slots == "small":
        for y in (-23.5, 23.5):
            bottom = bottom.cut(box(-7, y - 2, -1, 7, y + 2, t_bottom + 1))
    elif slots == "one":
        bottom = bottom.cut(box(-9, 21.5, -1, 9, 25.5, t_bottom + 1))
    elif slots == "along_y":
        # the same two 18 x 4 mm slots, run along Y (exp2: an agent's slots
        # along Y read as no opening, the sizes compared in the face's order)
        for x in (-20, 20):
            bottom = bottom.cut(box(x - 2, -9, -1, x + 2, 9, t_bottom + 1))

    top = box(-50, -32, z_top, 50, 32, z_top + t_top)
    holes = (stack if stack_in_top else []) + extra
    top = drill(top, holes, z_top, z_top + t_top)

    standoffs = []
    for n, (x, y) in enumerate(stack):
        if n == 0:
            x += standoff_extra
        post = cyl(4.0, standoff_h, x, y, t_bottom)
        if stack_in_standoffs:
            post = post.cut(cyl(HOLE_D / 2, standoff_h + 2, x, y, t_bottom - 1))
        standoffs.append(post)

    arms = []
    for k in range(4):
        z0 = t_bottom - arm_sink
        arm = box(27, -10, z0, r_motor, 10, z0 + 5)
        arm = arm.fuse(cyl(20, 5, r_motor, 0, z0))
        local_bolts = [(31, -6), (31, 6)]
        mount = square(motor_pitch, r_motor, 0.0)
        arm = drill(arm, (local_bolts if arm_holes else []) + mount, z0, z0 + 5)
        arm.rotate(V(0, 0, 0), V(0, 0, 1), 45 + 90 * k)
        if nurbs_arms:
            # an identity transformGeometry turns every face into a B-spline, as
            # an agent's mirrored arms were (exp2): the holes are the same holes
            arm = arm.transformGeometry(App.Matrix())
        arms.append(arm)

    solids = (arms + [bottom, top] if arms_first else [bottom, top] + arms) + standoffs
    if blocker:
        # a 3 mm bar lying on the plate across the slot at +y (touching it, not
        # overlapping), so the strap could not pass
        solids.append(box(-11, 20, t_bottom, 11, 26.5, t_bottom + 3))
    if monolith:
        # the plate, arms and stand-offs as ONE body, and the top plate: two bodies
        one = solids[0]
        for s in arms + standoffs:
            one = one.fuse(s)
        solids = [one.removeSplitter(), top]
    return solids


VARIANTS = {
    "open_good": {},
    # motors on a 19 mm square instead of the motor's 16 mm
    "open_motor_19": {"motor_pitch": 19.0},
    # motors pulled in to a 140 mm square: 130 mm discs 10 mm apart (brief: 15)
    "open_props_close": {"motor_side": 140.0},
    # the stack's holes in the bottom plate only, the stand-offs solid
    "open_stack_one_plate": {"stack_in_top": False, "stack_in_standoffs": False},
    # ...but with bored stand-offs under a top plate with no holes: the approximation
    # the sheet says it has (a plate and a stand-off read as two bodies)
    "open_stack_plate_and_post": {"stack_in_top": False},
    # arms without bolt holes (and the plate without theirs): nothing but the
    # stack's holes go through two bodies
    "open_unbolted": {"arm_holes": False},
    "open_no_slots": {"slots": "none"},
    "open_one_slot": {"slots": "one"},
    # two slots 14 x 4 mm: under 16 mm
    "open_small_slots": {"slots": "small"},
    # a bar on the plate across one slot, within 5 mm of it
    "open_slot_blocked": {"blocker": True},
    # arms sunk 1 mm into the plate
    "open_overlap": {"arm_sink": 1.0},
    # arms level with the plate (their lowest plane is the plate's, so they
    # overlap it: only the strap-slots item is scored on this one) and listed
    # first in the file: the bottommost body is the PLATE, the larger of the tie
    "open_level_arms": {"arm_sink": 3.0, "arms_first": True},
    # a 1.5 mm top plate
    "open_thin": {"t_top": 1.5},
    # 8 mm plates: heavier than 110 cm3
    "open_heavy": {"t_bottom": 8.0, "t_top": 8.0},
    # plate, arms and stand-offs fused: two bodies
    "open_monolith": {"monolith": True, "arm_holes": False},
    # the good frame with its arms' faces turned to B-splines: it must still pass
    "open_nurbs_arms": {"nurbs_arms": True},
    # the good frame with its slots along Y: it must still pass
    "open_slots_y": {"slots": "along_y"},
}


_doc = App.newDocument("quadopen")
for name, kw in VARIANTS.items():
    objs = []
    for k, s in enumerate(frame(**kw)):
        o = _doc.addObject("Part::Feature", f"{name}_{k}")
        o.Shape = s
        objs.append(o)
    Part.export(objs, os.path.join(OUT, name + ".step"))
