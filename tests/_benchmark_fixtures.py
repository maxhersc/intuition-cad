"""Parts for `test_benchmark_scorer`, built inside `freecadcmd` from plain `Part`.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_benchmark_fixtures.py

Writes one STEP per part into the folder. Every measurement kind gets a part
built to pass it and one built to fail it, and each failing part fails for a
reason written beside it. Nothing here imports Intuition CAD: the parts are made the
way any CAD would make them, so the scorer is tested on geometry, not on
Intuition CAD's way of building it.

The board and phone numbers are the example sheet's, so the fixtures and the
sheets agree by construction; they are test geometry, not reference data.
"""
import math
import os

import FreeCAD as App
import Part

OUT = os.environ["ATHENA_FIXTURES"]
V = App.Vector


def box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def rounded(x0, y0, z0, x1, y1, z1, r):
    b = box(x0, y0, z0, x1, y1, z1)
    vertical = [e for e in b.Edges
                if abs((e.Vertexes[1].Point - e.Vertexes[0].Point).z) > 1e-6]
    return b.makeFillet(r, vertical)


def cyl(r, h, at, axis=(0, 0, 1)):
    return Part.makeCylinder(r, h, V(*at), V(*axis))


def save(name, *solids):
    Part.export([_obj(s, f"{name}_{k}") for k, s in enumerate(solids)],
                os.path.join(OUT, name + ".step"))
    # ...and its B-SPLINE TWIN: an identity `transformGeometry` turns every
    # face and edge into a B-spline, planes and circles included, which is what
    # an agent's mirrored parts were (2026-11-26). The scorer must measure the
    # twin as it measures the part.
    Part.export([_obj(s.transformGeometry(App.Matrix()), f"{name}_nurbs_{k}")
                 for k, s in enumerate(solids)],
                os.path.join(OUT, name + "__nurbs.step"))


_doc = App.newDocument("fixtures")


def _obj(shape, label):
    o = _doc.addObject("Part::Feature", label)
    o.Shape = shape
    return o


# ── the Pi 5 style case ─────────────────────────────────────────────────────
# Board 85 x 56, holes 3.5 in, ports as in sheets/examples/pi5-case.json.

HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)]
PORTS_Y = [("usbc", 11.2, 3.2, 10.5, 4.8), ("hdmi0", 25.8, 3.1, 8.0, 4.5),
           ("hdmi1", 39.2, 3.1, 8.0, 4.5)]
PORTS_X = [("eth", 10.2, 8.35, 17.5, 15.0), ("usb1", 29.1, 9.6, 16.0, 17.5),
           ("usb2", 47.0, 9.6, 16.0, 17.5)]


def pi_case(width=62.0, x_wall=2.0, hole_r=1.05, shift_one=0.0,
            port_shift=0.0, drop_port=None, lid_z=26.0, vents=True,
            small_port=None, lid_tilt=0.0):
    """A two-part case. The defaults pass every item of the example sheet."""
    inner_x1 = 92.0 - x_wall
    base = box(0, 0, 0, 92, width, 26).cut(box(2, 2, 2, inner_x1, width - 2, 27))
    bx = 2 + ((inner_x1 - 2) - 85) / 2          # the board, centred
    by = 2 + ((width - 4) - 56) / 2
    bz = 5.0                                    # floor 2 + standoff 3
    for k, (hx, hy) in enumerate(HOLES):
        dx = shift_one if k == 3 else 0.0
        at = (bx + hx + dx, by + hy)
        post = cyl(3.0, 3.0, (at[0], at[1], 2.0))
        base = base.fuse(post).cut(cyl(hole_r, 2.6, (at[0], at[1], 2.5)))
    for name, x, z, w, h in PORTS_Y:
        if name == drop_port:
            continue
        cx = bx + x + port_shift
        if name == small_port:          # centred, but too small for the plug
            w, h = 8.0, 3.0
        base = base.cut(box(cx - w / 2, -1, bz + z - h / 2,
                            cx + w / 2, 3, bz + z + h / 2))
    for name, y, z, w, h in PORTS_X:
        cy = by + y
        base = base.cut(box(inner_x1 - 1, cy - w / 2, bz + z - h / 2,
                            93, cy + w / 2, bz + z + h / 2))
    lid = box(0, 0, lid_z, 92, width, lid_z + 2)
    if lid_tilt:                    # resting on the -X rim, raised at +X
        lid.rotate(V(0, 0, lid_z), V(0, -1, 0), lid_tilt)
    if vents:                       # five slots over board (20..50, 15..40)
        for k in range(5):
            y = by + 17 + 5 * k
            lid = lid.cut(box(bx + 22, y - 1, lid_z - 1, bx + 48, y + 1,
                              lid_z + 3))
    return base.removeSplitter(), lid


save("case_good", *pi_case())
# Fails: Y gap 0.2 (board-fits), +X wall 1 mm (wall), holes 2.6 mm
# (screw-holes), one standoff 1 mm off (standoffs), -Y ports 1.5 mm off and
# one missing (edge-ports), lid sunk 1 mm into the walls (lid-seats), no
# vents (open area), and a stray third solid (two-parts).
bad_base, bad_lid = pi_case(width=60.4, x_wall=1.0, hole_r=1.3, shift_one=1.0,
                            port_shift=1.5, drop_port="hdmi1", lid_z=25.0,
                            vents=False)
save("case_bad", bad_base, bad_lid, box(200, 0, 0, 220, 20, 5))
# Passes overlap, fails the rim gap: the lid floats 1 mm up.
save("case_lid_high", *pi_case(lid_z=27.0))
# Fails the rim gap only along +X: the lid rests on the -X rim and rises to
# about 1.6 mm at the far side, so a gap read at one point can miss it.
save("case_lid_tilted", *pi_case(lid_tilt=1.0))
# Every port centred, but the USB-C opening is 8 x 3: too small for the plug.
save("case_small_port", *pi_case(small_port="usbc"))

# ── an edit: before, a good change, a change that broke something else ─────
good_base, good_lid = pi_case()
save("edit_after_ok", good_base, good_lid.cut(cyl(2, 10, (46, 31, 20))))
save("edit_after_bad", good_base.cut(cyl(2, 10, (10, 50, -1))), good_lid)

# ── a plate of holes ────────────────────────────────────────────────────────


def plate(second_through=4.5):
    p = box(0, 0, 0, 100, 60, 5)
    p = p.cut(cyl(2.25, 7, (20, 30, -1)))                 # through, 4.5
    p = p.cut(cyl(second_through / 2, 7, (80, 30, -1)))   # through
    p = p.cut(cyl(1.5, 3, (50, 15, 2)))                   # blind, 3.0
    notch = box(85, 45, -1, 101, 61, 6)                   # a filleted notch
    p = p.cut(notch)
    inner = [e for e in p.Edges if len(e.Vertexes) == 2
             and abs((e.Vertexes[1].Point - e.Vertexes[0].Point).z) > 1e-6
             and abs(e.Vertexes[0].Point.x - 85) < 1e-6
             and abs(e.Vertexes[0].Point.y - 45) < 1e-6]
    p = p.makeFillet(3.0, inner)
    boss = cyl(4, 8, (50, 45, 5)).cut(cyl(1, 8, (50, 45, 6)))  # hollow boss
    pin = cyl(3, 5, (20, 45, 5))                           # a solid pin
    return p.fuse(boss).fuse(pin).removeSplitter()


save("plate_holes", plate())
# Fails "two 4.5 mm through holes" and "every hole is 4.5, 3 or 2 mm": the
# second through hole is 3.5.
save("plate_holes_bad", plate(second_through=3.5))

# ── a hinge: base, lid and pin ──────────────────────────────────────────────
AXIS = (63.0, 40.0)        # y, z of the pin axis


def hinge(pin_r=1.5, stop=False):
    base = box(0, 0, 0, 80, 60, 40).cut(box(2, 2, 2, 78, 58, 41))
    for x0, x1 in ((0, 20), (60, 80)):
        knuckle = cyl(3, x1 - x0, (x0, AXIS[0], AXIS[1]), (1, 0, 0))
        base = base.fuse(knuckle).fuse(box(x0, 58, 37, x1, AXIS[0], 40))
    if stop:                     # a block the lid meets before 90°
        base = base.fuse(box(22, 63.5, 46, 58, 70, 60)).fuse(
            box(22, 66, 0, 58, 70, 46)).fuse(box(22, 59, 0, 58, 67, 2))
    lid = box(0, 0, 40, 80, 60, 43)
    lid = lid.fuse(cyl(3, 36, (22, AXIS[0], AXIS[1]), (1, 0, 0))).fuse(
        box(22, 58, 40, 58, AXIS[0], 43))
    for x0, x1 in ((0, 20), (60, 80)):
        base = base.cut(cyl(1.7, x1 - x0 + 2, (x0 - 1, AXIS[0], AXIS[1]), (1, 0, 0)))
    lid = lid.cut(cyl(1.7, 38, (21, AXIS[0], AXIS[1]), (1, 0, 0)))
    pin = cyl(pin_r, 82, (-1, AXIS[0], AXIS[1]), (1, 0, 0))
    return base.removeSplitter(), lid.removeSplitter(), pin


save("hinge_good", *hinge())
# Fails: the lid meets a stop before 90° (motion), the pin is 2 mm in a
# 3.4 mm bore (fit).
save("hinge_bad", *hinge(pin_r=1.0, stop=True))
# Fails "the pin runs along X": it runs along Y. Also a box 45 tall, which
# fails a size-by-faces item asking for 43.
# A block beside it makes the rod the third body by volume, as the pin is.
save("rod_y", box(0, 0, 0, 80, 60, 45),
     cyl(1.5, 70, (40, -5, 50), (0, 1, 0)), box(200, 0, 0, 210, 10, 10))

# ── a phone case ────────────────────────────────────────────────────────────
PHONE = (147.6, 71.6, 7.8, 8.0)


def phone_case(gap=0.2, lip=True, port=True, button=True, wall=1.8,
               end_wall=3.8):
    """The -X end wall is thicker than the rest, so the cavity is off the
    case's centre and a reference placed in it has to slide to its gaps."""
    w, d, h, r = PHONE
    floor = 1.5
    cx0, cy0 = end_wall, wall
    cx1, cy1 = cx0 + w + 2 * gap, cy0 + d + 2 * gap
    top = floor + h + 2 * gap + 1.5
    shell = rounded(0, 0, 0, cx1 + wall, cy1 + wall, top, r + wall)
    shell = shell.cut(rounded(cx0, cy0, floor, cx1, cy1, floor + h + 2 * gap,
                              r + gap))
    inset = 1.7 if lip else 0.0
    shell = shell.cut(rounded(cx0 + inset, cy0 + inset, floor + h + 2 * gap,
                              cx1 - inset, cy1 - inset, top + 1,
                              max(1.0, r + gap - inset)))
    pz = floor + gap + 3.9                      # the port's height
    if port:
        cy = cy0 + gap + d / 2
        shell = shell.cut(box(-1, cy - 6.5, pz - 3.5, cx0 + 1, cy + 6.5,
                              pz + 3.5))
    if button:
        bx = cx0 + gap + 40
        outer_y = cy1 + wall
        shell = shell.fuse(box(bx - 5, outer_y - 0.1, pz - 2,
                               bx + 5, outer_y + 0.6, pz + 2))
    return shell.removeSplitter()


save("phone_good", phone_case())
# Fails: 1.2 mm gaps (fit), no lip (retains), no port, no button, and
# 1.0 mm walls.
save("phone_bad", phone_case(gap=1.2, lip=False, port=False, button=False,
                             wall=1.0, end_wall=1.0))

# ── a vase ──────────────────────────────────────────────────────────────────


def revolved(radius, z0, z1, step=10):
    zs = [z0 + (z1 - z0) * k / 20 for k in range(21)]
    pts = [V(radius(z), 0, z) for z in zs]
    spline = Part.BSplineCurve()
    spline.interpolate(pts)
    wire = Part.Wire([Part.makeLine(V(0, 0, z0), pts[0]), spline.toShape(),
                      Part.makeLine(pts[-1], V(0, 0, z1)),
                      Part.makeLine(V(0, 0, z1), V(0, 0, z0))])
    return Part.Face(wire).revolve(V(0, 0, 0), V(0, 0, 1), 360)


def vase(radius, ribs=12, rib_z=(10, 190), rib_h=lambda z: 2.0, hole=False):
    outer = revolved(radius, 0, 200)
    body = outer.cut(revolved(lambda z: radius(z) - 2, 2, 201))
    big = revolved(lambda z: radius(z) + rib_h(z), rib_z[0], rib_z[1])
    for k in range(ribs):
        wedge = Part.makeCylinder(200, rib_z[1] - rib_z[0], V(0, 0, rib_z[0]),
                                  V(0, 0, 1), 3)
        wedge.rotate(V(0, 0, 0), V(0, 0, 1), k * 360.0 / ribs - 1.5)
        body = body.fuse(big.common(wedge).cut(outer))
    if hole:
        body = body.cut(cyl(3, 80, (-90, 0, 100), (1, 0, 0)))
    return body.removeSplitter()


def bulge(z):
    return 40 + 15 * math.sin(math.pi * z / 200) - 8 * (z / 200) ** 2


save("vase_good", vase(bulge))
# The same vase lying on its side: the frame has to stand it up.
lying = vase(bulge)
lying.rotate(V(0, 0, 0), V(0, 1, 0), 90)
save("vase_lying", lying)
# Fails: 11 ribs, a straight cylinder (no bulge), ribs over 40 % of the
# height growing from 1 to 4 mm, and a hole in the side.
# Twelve even ribs, so the count passes; they cover 40 % of the height and
# grow from 1 to 4 mm, which fails coverage and height variation.
save("vase_short", vase(bulge, rib_z=(60, 140),
                        rib_h=lambda z: 1 + 3 * (z - 60) / 80))
save("vase_bad", vase(lambda z: 45.0, ribs=11, rib_z=(60, 140),
                      rib_h=lambda z: 1 + 3 * (z - 60) / 80, hole=True))

# ── a shelf bracket ─────────────────────────────────────────────────────────


def countersunk(shape, at, axis, outward, top_d=8.5, deg=90.0):
    """A 4.5 mm hole through, countersunk at the *outward* end."""
    a = V(*axis)
    p = V(*at)
    shape = shape.cut(Part.makeCylinder(2.25, 20, p - a * 10, a))
    depth = (top_d - 4.5) / 2 / math.tan(math.radians(deg / 2))
    o = V(*outward)
    return shape.cut(Part.makeCone(top_d / 2, 2.25, depth, p, o * -1))


def bracket(web=(80, 65), sink_side=1, deg=90.0, close_hole=False, tilt=0.0):
    """An L: a 150 mm arm along X, a 120 mm upright along Y, 40 wide, 5 thick.

    The outer faces are y = 0 (the arm's top, in use) and x = 0 (the wall
    side). *sink_side* -1 puts the countersinks on the inner faces instead.
    """
    out = sink_side > 0
    horiz = box(0, 0, 0, 150, 5, 40)
    for x in (100.0, 135.0):
        horiz = countersunk(horiz, (x, 0 if out else 5, 20), (0, 1, 0),
                            (0, -1, 0) if out else (0, 1, 0), deg=deg)
    vert = box(0, 0, 0, 5, 120, 40)
    for y in (85.0, 113.0 if close_hole else 105.0):
        vert = countersunk(vert, (0 if out else 5, y, 20), (1, 0, 0),
                           (-1, 0, 0) if out else (1, 0, 0), deg=deg)
    if tilt:
        vert.rotate(V(0, 0, 0), V(0, 0, 1), tilt)
    web_face = Part.Face(Part.makePolygon([V(5, 5, 17.5), V(5 + web[0], 5, 17.5),
                                          V(5, 5 + web[1], 17.5), V(5, 5, 17.5)]))
    gusset = web_face.extrude(V(0, 0, 5))
    return horiz.fuse(vert).fuse(gusset).removeSplitter()


save("bracket_good", bracket())
# Fails: countersinks on the inside and at 82°, a hole 2.75 mm from the end,
# a web reaching 20 % of the arms, the upright 2° off square.
# Countersinks of the right size and angle, on the inner faces.
save("bracket_inside", bracket(sink_side=-1))
save("bracket_bad", bracket(web=(30, 25), sink_side=-1, deg=82.0,
                            close_hole=True, tilt=2.0))
