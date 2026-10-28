"""The general core operations on the real kernel (FRONTIER.md 6.7; MAX-26).

A profile on any plane or planar face, then extruded, revolved or lofted;
every volume below is hand arithmetic, never read back from the kernel:
a 40 x 20 x 10 plate (8000), a Ø6 boss 8 tall (pi 9 x 8), a ring of
5..10 radius 20 tall (pi 75 x 20), a cone frustum of Ø20 to Ø10 over 30
(pi 30/3 x (100 + 50 + 25)), a rectangle-to-rectangle loft (the prismatoid
rule: (A1 + 4 Am + A2) / 6 x h).

What the tests keep true:

* THE FRAME. `xy` is x,y with normal +Z; `yz` is y,z with normal +X; `xz` is
  x,z with normal -Y; a face is its outward normal with u along world X (Y
  when the face is square to X). A position on a face reads as its world
  coordinate. A join on a face goes out of the body, a cut goes in.
* A NEW BODY WEIGHS ITS PROFILE'S AREA TIMES ITS LENGTH, a revolve its area
  times the path its centroid travels, a loft between its thinnest and widest
  section carried the whole way. Anything else is a kernel that built
  something other than what was drawn.
* A JOIN IS ONE PIECE AND HEAVIER; A CUT REMOVES SOMETHING AND LEAVES ONE
  PIECE. A tool that misses, lies wholly inside, or severs is refused.
* A PROFILE THAT CROSSES THE AXIS IT TURNS ABOUT is refused.
* Nothing here is a kind of part: plates, bosses, rings, cones.

Every guard was broken on purpose; the list is in the PR.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before fusion_actions is imported

from _harness import check, report, section

import fusion_actions

from _kernel_harness import SLOW, fresh, ok, refused, run  # noqa: E402

PI = math.pi


def vol(reply, name):
    b = next((b for b in reply["state"]["bodies"] if b["name"] == name), None)
    return b["volume_cm3"] * 1000.0 if b else None


def box_of(reply, name):
    return next(b for b in reply["state"]["bodies"]
                if b["name"] == name)["bounding_box_mm"]


def lumps(reply, name):
    return next(b for b in reply["state"]["bodies"]
                if b["name"] == name)["disjoint_lumps"]


def near(a, b, tol=0.5):
    return a is not None and abs(a - b) <= tol


def op(name, *args, **kw):
    inner = ", ".join([repr(a) for a in args]
                      + [f"{k}={v!r}" for k, v in kw.items()])
    return f"ops.{name}({inner})"


def plate():
    ok(op("extrude_profile", "Plate", shape="rect", length_mm=40,
          width_mm=20, distance_mm=10, center_u_mm=20, center_v_mm=10))


TOP = 'faces(normal="+z")'
SIDE = 'faces(normal="+x")'

# ═════════════════════════════════════════════════════════════════════════════
section("extrude_profile: the frame and the volumes")
fresh()
r = ok(op("extrude_profile", "Plate", shape="rect", length_mm=40,
          width_mm=20, distance_mm=10, center_u_mm=20, center_v_mm=10))
bb = box_of(r, "Plate")
check("a 40 x 20 rectangle pushed 10 on xy: 8000 mm3",
      near(vol(r, "Plate"), 8000), vol(r, "Plate"))
check("...x 0..40, y 0..20, z 0..10 (u is x, v is y, normal +z)",
      near(bb["min"][0], 0, .01) and near(bb["max"][0], 40, .01)
      and near(bb["max"][1], 20, .01) and near(bb["min"][2], 0, .01)
      and near(bb["max"][2], 10, .01), bb)

fresh()
r = ok(op("extrude_profile", "F", shape="rect", length_mm=40, width_mm=20,
          distance_mm=5, plane="xz"))
bb = box_of(r, "F")
check("on xz the profile is x,z and the normal is -y: y -5..0, z -10..10",
      near(bb["min"][1], -5, .01) and near(bb["max"][1], 0, .01)
      and near(bb["min"][2], -10, .01) and near(bb["max"][2], 10, .01), bb)
fresh()
r = ok(op("extrude_profile", "S", shape="rect", length_mm=40, width_mm=20,
          distance_mm=5, plane="yz"))
bb = box_of(r, "S")
check("on yz the profile is y,z (40 along y, 20 along z), normal +x: x 0..5",
      near(bb["min"][0], 0, .01) and near(bb["max"][0], 5, .01)
      and near(bb["max"][1] - bb["min"][1], 40, .01)
      and near(bb["max"][2] - bb["min"][2], 20, .01), bb)
fresh()
r = ok(op("extrude_profile", "O", shape="circle", dia_mm=10, distance_mm=6,
          plane="xy", offset_mm=20, direction="reverse"))
bb = box_of(r, "O")
check("an offset of 20 and direction reverse: z 14..20",
      near(bb["min"][2], 14, .01) and near(bb["max"][2], 20, .01), bb)
fresh()
r = ok(op("extrude_profile", "Y", shape="circle", dia_mm=10, distance_mm=6,
          direction="symmetric"))
bb = box_of(r, "Y")
check("symmetric about the plane: z -3..3, and pi 25 x 6 = 471",
      near(bb["min"][2], -3, .01) and near(bb["max"][2], 3, .01)
      and near(vol(r, "Y"), PI * 25 * 6), bb)

fresh()
r = ok(op("extrude_profile", "E", shape="ellipse", length_mm=30, width_mm=10,
          distance_mm=4))
bb = box_of(r, "E")
check("an ellipse 30 x 10: pi 15 x 5 x 4 = 942, long along u",
      near(vol(r, "E"), PI * 15 * 5 * 4) and near(bb["max"][0], 15, .01), bb)
fresh()
r = ok(op("extrude_profile", "E", shape="ellipse", length_mm=10, width_mm=30,
          distance_mm=4))
bb = box_of(r, "E")
check("...and 10 x 30 is long along v",
      near(vol(r, "E"), PI * 5 * 15 * 4) and near(bb["max"][1], 15, .01), bb)
fresh()
r = ok(op("extrude_profile", "L", shape="slot", length_mm=30, width_mm=10,
          distance_mm=5))
bb = box_of(r, "L")
check("a slot 30 x 10: ((30-10) x 10 + pi 25) x 5 = 1393, 30 long",
      near(vol(r, "L"), (20 * 10 + PI * 25) * 5, 1)
      and near(bb["max"][0] - bb["min"][0], 30, .01), vol(r, "L"))
fresh()
r = ok(op("extrude_profile", "R", shape="rect", length_mm=20, width_mm=20,
          corner_r_mm=3, distance_mm=2))
check("a 20 square with R3 corners: (400 - (4 - pi) 9) x 2",
      near(vol(r, "R"), (400 - (4 - PI) * 9) * 2, .5), vol(r, "R"))
fresh()
r = ok(op("extrude_profile", "T", shape="outline",
          outline_mm="0,0; 30,0; 0,20", distance_mm=3))
check("a right triangle 30 x 20: 300 x 3 = 900",
      near(vol(r, "T"), 900), vol(r, "T"))
fresh()
r = ok(op("extrude_profile", "H", shape="outline",
          outline_mm="-10,0,10; 10,0,10", distance_mm=2))
check("an outline of two semicircular edges is a disc: pi 100 x 2 = 628",
      near(vol(r, "H"), PI * 100 * 2, 1), vol(r, "H"))
fresh()
ring = [(10 * math.cos(a * PI / 4), 10 * math.sin(a * PI / 4))
        for a in range(8)]
r = ok(op("extrude_profile", "Sp", shape="spline", outline_mm=ring,
          distance_mm=2))
check("a closed spline through 8 points of a Ø20 circle: within 1% of pi 100 x 2",
      abs(vol(r, "Sp") - PI * 100 * 2) < 0.01 * PI * 100 * 2, vol(r, "Sp"))

# ═════════════════════════════════════════════════════════════════════════════
section("extrude_profile on a face, join and cut")
fresh()
plate()
r = ok(op("extrude_profile", "Plate", shape="circle", dia_mm=6,
          center_u_mm=10, center_v_mm=10, on_face=TOP, distance_mm=8,
          operation="join"))
bb = box_of(r, "Plate")
check("a Ø6 boss on the top face joins OUT of the body: +pi 9 x 8 = 226",
      near(vol(r, "Plate"), 8000 + PI * 9 * 8, .5) and lumps(r, "Plate") == 1,
      vol(r, "Plate"))
check("...top now at z 18", near(bb["max"][2], 18, .01), bb)
at = run("""
f = [f for f in body("Plate").Faces if hasattr(f.Surface, "Radius")
     and abs(f.Surface.Radius - 3) < 1e-6][0]
print("AT %.2f %.2f" % (f.CenterOfMass.x, f.CenterOfMass.y))
""")["stdout"]
check("...at world (10, 10): a position on a face reads as its world coordinate",
      "AT 10.00 10.00" in at, at)

fresh()
plate()
r = ok(op("extrude_profile", "Plate", shape="circle", dia_mm=4,
          center_u_mm=5, center_v_mm=7, on_face=SIDE, distance_mm=3,
          operation="cut"))
check("a Ø4 cut on the +x face, left at the default, goes IN: pi 4 x 3 = 38",
      near(vol(r, "Plate"), 8000 - PI * 4 * 3, .3), vol(r, "Plate"))
at = run("""
f = [f for f in body("Plate").Faces if hasattr(f.Surface, "Radius")][0]
c = f.CenterOfMass
print("AT %.1f %.1f %.1f" % (c.x, c.y, c.z))
""")["stdout"]
check("...on the face x = 40 at u = y = 5, v = z = 7, its wall at x 37..40",
      "AT 38.5 5.0 7.0" in at, at)

fresh()
plate()
r = ok(op("extrude_profile", "Plate", shape="rect", length_mm=10,
          width_mm=10, center_u_mm=20, center_v_mm=10, through="yes",
          operation="cut", direction="symmetric"))
check("a symmetric through cut of a 10 square: 1000 gone, one piece",
      near(vol(r, "Plate"), 7000) and lumps(r, "Plate") == 1, vol(r, "Plate"))

fresh()
plate()
r = ok(op("extrude_profile", "Plate", shape="rect", length_mm=10, width_mm=8,
          center_u_mm=15, center_v_mm=5, plane="yz", offset_mm=38,
          distance_mm=6, operation="join"))
check("a join from a yz plane at x = 38 overlaps the plate by 2: +8 x 10 x 4",
      near(vol(r, "Plate"), 8000 + 8 * 10 * 4) and lumps(r, "Plate") == 1,
      vol(r, "Plate"))
fresh()
plate()
r = ok(op("extrude_profile", "Plate", shape="rect", length_mm=10,
          width_mm=10, center_u_mm=20, center_v_mm=10, through="yes",
          operation="cut"))
check("a through cut from the xy plane runs on up through the plate: 1000 gone",
      near(vol(r, "Plate"), 7000) and lumps(r, "Plate") == 1, vol(r, "Plate"))

# ═════════════════════════════════════════════════════════════════════════════
section("extrude_profile: refusals")
fresh()
plate()
before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
EP = "extrude_profile"
cases = [
    ("a join that touches nothing", op(EP, "Plate", shape="circle", dia_mm=4,
        center_u_mm=100, center_v_mm=100, distance_mm=5, operation="join"),
        "pieces"),
    ("a join wholly inside the body", op(EP, "Plate", shape="circle",
        dia_mm=4, center_u_mm=20, center_v_mm=10, distance_mm=5,
        operation="join"), "added nothing"),
    ("a cut that misses the body", op(EP, "Plate", shape="circle", dia_mm=4,
        center_u_mm=100, center_v_mm=100, distance_mm=5, operation="cut"),
        "does not pass through"),
    ("a cut across the middle that severs it", op(EP, "Plate", shape="rect",
        length_mm=4, width_mm=30, center_u_mm=20, center_v_mm=10,
        through="yes", operation="cut"), "in two"),
    ("a join into a body that does not exist", op(EP, "Nope", shape="circle",
        dia_mm=4, distance_mm=5, operation="join"), "no body named"),
    ("a new body under a taken name", op(EP, "Plate", shape="circle",
        dia_mm=4, distance_mm=5), "already exists"),
    ("a face that matches several faces", op(EP, "Plate", shape="circle",
        dia_mm=4, on_face='faces(kind="plane")', distance_mm=5,
        operation="join"), "6 faces"),
    ("a face that matches nothing", op(EP, "Plate", shape="circle", dia_mm=4,
        on_face='faces(normal="+z", at="min z")', distance_mm=5,
        operation="join"), "matched no faces"),
    ("a new body on a face with no face_body", op(EP, "Other", shape="circle",
        dia_mm=4, on_face=TOP, distance_mm=5), "face_body"),
    ("an unknown plane", op(EP, "A", shape="circle", dia_mm=4, plane="ab",
        distance_mm=5), "xy, xz or yz"),
    ("an unknown shape", op(EP, "A", shape="star", dia_mm=4, distance_mm=5),
        "shape is one of"),
    ("an unknown direction", op(EP, "A", shape="circle", dia_mm=4,
        distance_mm=5, direction="up"), "direction is"),
    ("neither a distance nor through", op(EP, "A", shape="circle", dia_mm=4),
        "distance_mm"),
    ("both a distance and through", op(EP, "Plate", shape="circle",
        dia_mm=4, distance_mm=5, through="yes", operation="cut"), "not both"),
    ("through on a new body", op(EP, "A", shape="circle", dia_mm=4,
        through="yes"), "for a cut"),
    ("a zero distance", op(EP, "A", shape="circle", dia_mm=4, distance_mm=0),
        "more than 0"),
    ("a circle with no diameter", op(EP, "A", shape="circle",
        distance_mm=5), "needs dia_mm"),
    ("a rect given a diameter too", op(EP, "A", shape="rect", length_mm=4,
        width_mm=4, dia_mm=3, distance_mm=5), "does not take dia_mm"),
    ("a rect with only a length", op(EP, "A", shape="rect", length_mm=4,
        distance_mm=5), "needs width_mm"),
    ("a slot shorter than it is wide", op(EP, "A", shape="slot", length_mm=4,
        width_mm=9, distance_mm=5), "longer than it is wide"),
    ("an outline with a centre", op(EP, "A", shape="outline",
        outline_mm="0,0; 9,0; 0,9", center_u_mm=5, distance_mm=5),
        "its own points"),
    ("an outline that crosses itself", op(EP, "A", shape="outline",
        outline_mm="0,0; 9,9; 9,0; 0,9", distance_mm=5), "crosses itself"),
    ("a spline of two points", op(EP, "A", shape="spline",
        outline_mm="0,0; 9,9", distance_mm=5), "at least 3"),
    ("a spline with a bulge", op(EP, "A", shape="spline",
        outline_mm="0,0,1; 9,0; 0,9", distance_mm=5), "no bulges"),
    ("an outline of three collinear points", op(EP, "A", shape="outline",
        outline_mm="0,0; 5,0; 10,0", distance_mm=5), "area"),
    ("an operation that is none of the three", op(EP, "Plate",
        shape="circle", dia_mm=4, distance_mm=5, operation="weld"),
        "new, join or cut"),
    ("a corner radius too big for the side", op(EP, "A", shape="rect",
        length_mm=10, width_mm=10, corner_r_mm=9, distance_mm=5),
        "radius"),
]
for label, script, word in cases:
    why = refused(script)
    check(f"{label}: refused", word in why, why)
after = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
check("...and every refusal left the design exactly as it was", before == after)
fresh()
ok(op("extrude_profile", "Cyl", shape="circle", dia_mm=20, distance_mm=10))
why = refused(op(EP, "Cyl", shape="circle", dia_mm=4,
                 on_face='faces(kind="cylinder")', distance_mm=5,
                 operation="join"))
check("a curved face to draw on is refused", "not flat" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("revolve_section")
RS = "revolve_section"
fresh()
r = ok(op(RS, "Ring", axis_mm="0,0,0,1", outline_mm="5,0; 10,0; 10,20; 5,20"))
bb = box_of(r, "Ring")
check("a 5 x 20 section at radius 5..10 turned about z: pi 75 x 20 = 4712",
      near(vol(r, "Ring"), PI * 75 * 20, .5), vol(r, "Ring"))
check("...Ø20 across, z 0..20", near(bb["max"][0], 10, .01)
      and near(bb["min"][2], 0, .01) and near(bb["max"][2], 20, .01), bb)
fresh()
r = ok(op(RS, "Q", axis_mm="0,0,0,1", outline_mm="5,0; 10,0; 10,20; 5,20",
          angle_deg=90))
check("a quarter turn is a quarter of it: 1178",
      near(vol(r, "Q"), PI * 75 * 20 / 4, .5), vol(r, "Q"))
fresh()
r = ok(op(RS, "Tor", shape="circle", dia_mm=10, center_u_mm=30,
          center_v_mm=0, plane="xy", axis_mm="0,0,0,1"))
check("a Ø10 circle 30 from the axis (Pappus): 2 pi 30 x pi 25 = 14804",
      near(vol(r, "Tor"), 2 * PI * 30 * PI * 25, 2), vol(r, "Tor"))
fresh()
r = ok(op(RS, "Tilt", shape="rect", length_mm=10, width_mm=4,
          center_u_mm=20, center_v_mm=0, plane="xy",
          axis_mm="0,0,1,1"))
check("an axis along the xy diagonal: the rect is 14.14 from it, "
      "area 40 x 2 pi 14.14 = 3553",
      near(vol(r, "Tilt"), 40 * 2 * PI * (20 / math.sqrt(2)), 3),
      vol(r, "Tilt"))
fresh()
r = ok(op(RS, "Cone", axis_mm="0,0,0,1", outline_mm="0,0; 10,0; 0,30"))
check("a right triangle on the axis turned: a cone, pi 100 x 30 / 3 = 1047",
      near(vol(r, "Cone"), PI * 100 * 30 / 3, .5), vol(r, "Cone"))
fresh()
ok(op("extrude_profile", "Blk", shape="rect", length_mm=40, width_mm=40,
      distance_mm=10, center_u_mm=0, center_v_mm=0))
r = ok(op(RS, "Blk", shape="circle", dia_mm=6, center_u_mm=0,
          center_v_mm=14, on_face=TOP, axis_mm="-20,0,20,0", operation="cut"))
check("a revolve cut on the top face (a circle turned about a line in it) "
      "groove: lighter and one piece",
      vol(r, "Blk") < 16000 and lumps(r, "Blk") == 1, vol(r, "Blk"))
before = vol(r, "Blk")
fresh()
ok(op("extrude_profile", "Blk", shape="rect", length_mm=40, width_mm=40,
      distance_mm=10))
why = refused(op(RS, "Blk", shape="circle", dia_mm=6, center_u_mm=0,
                 center_v_mm=60, on_face=TOP, axis_mm="-20,0,20,0",
                 operation="cut"))
check("a revolve cut that misses the body is refused",
      "does not pass through" in why, why)
why = refused(op(RS, "Blk", shape="circle", dia_mm=6, center_u_mm=0,
                 center_v_mm=60, on_face=TOP, axis_mm="-20,0,20,0",
                 operation="join"))
check("...and a revolve join that touches nothing is refused",
      "pieces" in why, why)

fresh()
RC = [
    ("a profile that crosses the axis", op(RS, "A", axis_mm="0,0,0,1",
        outline_mm="-5,0; 5,0; 5,9; -5,9"), "crosses the axis"),
    ("a centre on the axis that still crosses", op(RS, "A", shape="circle",
        dia_mm=4, axis_mm="0,0,0,1"), "crosses the axis"),
    ("three axis points", op(RS, "A", axis_mm="0,0,0,1,0,2",
        outline_mm="5,0; 9,0; 9,9"), "four numbers"),
    ("an axis of one point twice", op(RS, "A", axis_mm="1,1,1,1",
        outline_mm="5,0; 9,0; 9,9"), "same point"),
    ("an angle over 360", op(RS, "A", axis_mm="0,0,0,1",
        outline_mm="5,0; 9,0; 9,9", angle_deg=400), "at most 360"),
    ("an angle of 0", op(RS, "A", axis_mm="0,0,0,1",
        outline_mm="5,0; 9,0; 9,9", angle_deg=0), "at most 360"),
    ("an outline with no points", op(RS, "A", axis_mm="0,0,0,1"),
        "needs outline_mm"),
]
for label, script, word in RC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("loft_sections")
LS = "loft_sections"
fresh()
r = ok(op(LS, "Cone", distances_mm=[0, 30], sizes_mm=[20, 10]))
bb = box_of(r, "Cone")
check("a Ø20 circle to a Ø10 over 30: pi 30 / 3 x (100 + 50 + 25) = 5498",
      near(vol(r, "Cone"), PI * 30 / 3 * 175, 1), vol(r, "Cone"))
check("...z 0..30", near(bb["min"][2], 0, .01) and near(bb["max"][2], 30, .01), bb)
fresh()
r = ok(op(LS, "Sq", section="rect", distances_mm=[0, 30], sizes_mm=[20, 10],
          widths_mm=[20, 10], offset_mm=100, ruled="yes"))
check("a 20 square to a 10 square over 30 (prismatoid): 7000",
      near(vol(r, "Sq"), 7000, 1), vol(r, "Sq"))
check("...starting at the plane's offset, z 100..130",
      near(box_of(r, "Sq")["min"][2], 100, .01), box_of(r, "Sq"))
fresh()
r = ok(op(LS, "Skew", distances_mm=[0, 10], sizes_mm=[10, 10],
          centers_u_mm=[0, 20]))
bb = box_of(r, "Skew")
check("a Ø10 circle moved 20 along u over 10: a slanted cylinder, "
      "pi 25 x 10 = 785, x -5..25",
      near(vol(r, "Skew"), PI * 25 * 10, 1) and near(bb["max"][0], 25, .01)
      and near(bb["min"][0], -5, .01), bb)
fresh()
r = ok(op(LS, "Three", distances_mm=[0, 20, 40], sizes_mm=[10, 20, 10]))
check("three sections (10, 20, 10): between the thin and the wide carried "
      "the whole way, and z 0..40",
      PI * 25 * 40 < vol(r, "Three") < PI * 100 * 40
      and near(box_of(r, "Three")["max"][2], 40, .01), vol(r, "Three"))
fresh()
r = ok(op(LS, "Cone", distances_mm="0,30", sizes_mm="20,10", plane="yz"))
check("distances and sizes written as strings, on the yz plane: x 0..30",
      near(box_of(r, "Cone")["max"][0], 30, .01), box_of(r, "Cone"))
fresh()
ok(op("extrude_profile", "Blk", shape="rect", length_mm=40, width_mm=40,
      distance_mm=10))
r = ok(op(LS, "Blk", distances_mm=[0, 20], sizes_mm=[20, 10], on_face=TOP,
          operation="join"))
check("a loft on a face joins out of it: heavier, one piece, top at z 30",
      vol(r, "Blk") > 16000 and lumps(r, "Blk") == 1
      and near(box_of(r, "Blk")["max"][2], 30, .01), vol(r, "Blk"))

fresh()
LC = [
    ("one section", op(LS, "A", distances_mm=[0], sizes_mm=[5]),
        "at least two"),
    ("distances that do not increase", op(LS, "A", distances_mm=[0, 0],
        sizes_mm=[5, 5]), "increase"),
    ("a size missing for a section", op(LS, "A", distances_mm=[0, 5, 9],
        sizes_mm=[5, 5]), "one for each"),
    ("no sizes", op(LS, "A", distances_mm=[0, 5]), "sizes_mm"),
    ("a rect with no widths", op(LS, "A", section="rect",
        distances_mm=[0, 5], sizes_mm=[5, 5]), "widths_mm"),
    ("a circle with widths", op(LS, "A", distances_mm=[0, 5],
        sizes_mm=[5, 5], widths_mm=[1, 1]), "leave out widths_mm"),
    ("an unknown section", op(LS, "A", section="star", distances_mm=[0, 5],
        sizes_mm=[5, 5]), "circle or rect"),
    ("an unknown ruled", op(LS, "A", distances_mm=[0, 5], sizes_mm=[5, 5],
        ruled="maybe"), "yes or no"),
    ("a size of zero", op(LS, "A", distances_mm=[0, 5], sizes_mm=[5, 0]),
        "more than 0"),
]
for label, script, word in LC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("drill: holes of every kind on any face")
DR = "drill"


def block():
    ok(op("extrude_profile", "Blk", shape="rect", length_mm=40, width_mm=30,
          distance_mm=10, center_u_mm=20, center_v_mm=15))


def genus(name):
    out = run(f'print("G", genus(body({name!r})))')["stdout"]
    return int(out.split("G")[1].split()[0])


fresh()
block()
r = ok(op(DR, "Blk", on_face=TOP, centers_u_mm=[10], centers_v_mm=[15],
          dia_mm=6))
check("a simple Ø6 through hole in a 10 mm block: -pi 9 x 10 = 283",
      near(vol(r, "Blk"), 12000 - PI * 9 * 10, .3), vol(r, "Blk"))
check("...one hole through it (genus 1)", genus("Blk") == 1)
fresh()
block()
r = ok(op(DR, "Blk", on_face=TOP, centers_u_mm=[10, 30], centers_v_mm=[15, 15],
          dia_mm=6, depth_mm=4))
check("two blind Ø6 x 4: -2 pi 9 x 4 = 226, and still no hole through it",
      near(vol(r, "Blk"), 12000 - 2 * PI * 9 * 4, .3) and genus("Blk") == 0,
      vol(r, "Blk"))
fresh()
block()
r = ok(op(DR, "Blk", on_face=TOP, centers_u_mm=[20], centers_v_mm=[15],
          dia_mm=4, depth_mm=8, kind="counterbore", cbore_dia_mm=8,
          cbore_depth_mm=3))
check("a counterbore Ø4 x 8 with Ø8 x 3: pi 16 x 3 + pi 4 x 5 = 213",
      near(vol(r, "Blk"), 12000 - (PI * 16 * 3 + PI * 4 * 5), .3),
      vol(r, "Blk"))
fresh()
block()
r = ok(op(DR, "Blk", on_face=TOP, centers_u_mm=[20], centers_v_mm=[15],
          dia_mm=4, kind="countersink", csk_dia_mm=8, csk_angle_deg=90))
# frustum from r 4 to r 2 over 2 mm, then Ø4 for the rest of 10
frustum = PI * 2 / 3 * (16 + 8 + 4)
check("a 90 degree countersink Ø8 over a Ø4 through hole: frustum "
      "pi 2/3 x 28 + pi 4 x 8 = 159",
      near(vol(r, "Blk"), 12000 - frustum - PI * 4 * 8, .3), vol(r, "Blk"))
fresh()
block()
r = ok(op(DR, "Blk", on_face=TOP, centers_u_mm=[20], centers_v_mm=[15],
          kind="tapped", thread="M3", depth_mm=6))
check("an M3 tapped hole is drilled at its 2.5 tap size, 6 deep: pi 1.5625 x 6",
      near(vol(r, "Blk"), 12000 - PI * 1.25 ** 2 * 6, .3), vol(r, "Blk"))
check("...and the log records the kind, so the thread is not lost",
      "'kind': 'tapped'" in run("print(model.timeline()[-1])")["stdout"])
fresh()
block()
r = ok(op(DR, "Blk", on_face='faces(normal="+x")', centers_u_mm=[15],
          centers_v_mm=[5], dia_mm=4, depth_mm=12))
at = run("""
f = [f for f in body("Blk").Faces if hasattr(f.Surface, "Radius")][0]
c = f.CenterOfMass
print("AT %.1f %.1f %.1f" % (c.x, c.y, c.z))
""")["stdout"]
check("a hole in the +x face at u = y = 15, v = z = 5, 12 deep, goes IN: "
      "centre of its wall at x 34", "AT 34.0 15.0 5.0" in at, at)

fresh()
block()
before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
DC = [
    ("a hole off the face", op(DR, "Blk", on_face=TOP, centers_u_mm=[100],
        centers_v_mm=[15], dia_mm=4), "not on the face"),
    ("a hole whose edge crosses the face's edge", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[2], centers_v_mm=[15], dia_mm=6), "edge of the face"),
    ("two holes that run into each other", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[10, 14], centers_v_mm=[15, 15], dia_mm=6),
        "run into each other"),
    ("a blind hole deeper than the block", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, depth_mm=15),
        "deeper than the body"),
    ("a different number of u and v", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[10, 20], centers_v_mm=[15], dia_mm=4), "one position"),
    ("no diameter", op(DR, "Blk", on_face=TOP, centers_u_mm=[20],
        centers_v_mm=[15]), "needs dia_mm"),
    ("an unknown kind", op(DR, "Blk", on_face=TOP, centers_u_mm=[20],
        centers_v_mm=[15], dia_mm=4, kind="slotted"), "kind is"),
    ("a tapped hole with an unknown thread", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], kind="tapped", thread="M7"),
        "names its thread"),
    ("a tapped hole given a diameter too", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], kind="tapped", thread="M3",
        dia_mm=3), "not dia_mm"),
    ("a counterbore narrower than the hole", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=6, kind="counterbore",
        cbore_dia_mm=4, cbore_depth_mm=2), "wider than the hole"),
    ("a counterbore with no depth", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, kind="counterbore",
        cbore_dia_mm=8), "cbore_depth_mm"),
    ("a countersink narrower than the hole", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=6, kind="countersink",
        csk_dia_mm=4), "wider than the hole"),
    ("a countersink angle of 170", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, kind="countersink",
        csk_dia_mm=8, csk_angle_deg=170), "included angle"),
    ("a countersink slot on a simple hole", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, csk_dia_mm=8),
        "is for kind countersink"),
    ("a face that matches several", op(DR, "Blk", on_face='faces(kind="plane")',
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4), "6 faces"),
    ("a negative diameter", op(DR, "Blk", on_face=TOP, centers_u_mm=[20],
        centers_v_mm=[15], dia_mm=-4), "more than 0"),
    ("a thread on a simple hole", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, thread="M3"),
        "for kind tapped"),
    ("a countersink with no diameter", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, kind="countersink"),
        "csk_dia_mm"),
    ("a countersink deeper than the hole", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, kind="countersink",
        csk_dia_mm=20, depth_mm=2), "countersink is"),
    ("65 holes in one step", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[1] * 65, centers_v_mm=[1] * 65, dia_mm=0.1), "at most 64"),
    ("no positions at all", op(DR, "Blk", on_face=TOP, centers_u_mm=[],
        centers_v_mm=[], dia_mm=4), "one position"),
    ("a counterbore as deep as the hole", op(DR, "Blk", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, depth_mm=5,
        kind="counterbore", cbore_dia_mm=8, cbore_depth_mm=5),
        "less than the hole"),
    ("a negative depth", op(DR, "Blk", on_face=TOP, centers_u_mm=[20],
        centers_v_mm=[15], dia_mm=4, depth_mm=-1), "more than 0"),
    ("a body that is not there", op(DR, "Nope", on_face=TOP,
        centers_u_mm=[20], centers_v_mm=[15], dia_mm=4), "Nope"),
]
for label, script, word in DC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)
check("...and every refusal left the block as it was",
      before == run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"])
fresh()
ok(op("extrude_profile", "Cup", shape="outline", outline_mm="0,0; 40,0; 40,30; 0,30", distance_mm=10))
ok(op("shell_body", "Cup", 2, open_face="top"))
why = refused(op(DR, "Cup", on_face='faces(normal="+z", at="max z")',
                 centers_u_mm=[20], centers_v_mm=[15], dia_mm=4, depth_mm=5))
check("a hole aimed at a face that is only the rim of a cavity: refused "
      "(off the face, or into a cavity)", bool(why), why)

# ═════════════════════════════════════════════════════════════════════════════
section("mirror")
MR = "mirror"
fresh()
ok(op("extrude_profile", "Wing", shape="rect", length_mm=10, width_mm=6,
      distance_mm=4, center_u_mm=20, center_v_mm=3))
r = ok(op(MR, "Wing", plane="yz", result_name="Wing2"))
bb = box_of(r, "Wing2")
check("a copy mirrored in the yz plane: same 240 mm3, at x -25..-15",
      near(vol(r, "Wing2"), 240, .01) and near(bb["min"][0], -25, .01)
      and near(bb["max"][0], -15, .01), bb)
check("...and the original is untouched",
      near(box_of(r, "Wing")["min"][0], 15, .01))
fresh()
ok(op("extrude_profile", "Wing", shape="rect", length_mm=10, width_mm=6,
      distance_mm=4, center_u_mm=5, center_v_mm=3))
r = ok(op(MR, "Wing", plane="yz", operation="join"))
check("a wing against the plane joined to its reflection: one body, one "
      "piece, 480 mm3, x -10..10",
      near(vol(r, "Wing"), 480, .01) and lumps(r, "Wing") == 1
      and near(box_of(r, "Wing")["min"][0], -10, .01), vol(r, "Wing"))
fresh()
ok(op("extrude_profile", "Wing", shape="rect", length_mm=10, width_mm=6,
      distance_mm=4, center_u_mm=20, center_v_mm=3))
r = ok(op(MR, "Wing", plane="yz", offset_mm=10, operation="replace"))
check("replace flips the body (x 15..25) in the plane x = 10: x -5..5",
      near(box_of(r, "Wing")["min"][0], -5, .01)
      and near(box_of(r, "Wing")["max"][0], 5, .01), box_of(r, "Wing"))
fresh()
ok(op("extrude_profile", "Blk", shape="rect", length_mm=20, width_mm=10,
      distance_mm=5, center_u_mm=10, center_v_mm=5))
r = ok(op(MR, "Blk", on_face='faces(normal="+x")', result_name="Blk2"))
check("mirrored in one of its own faces (+x at x = 20): the copy at x 20..40",
      near(box_of(r, "Blk2")["min"][0], 20, .01)
      and near(box_of(r, "Blk2")["max"][0], 40, .01), box_of(r, "Blk2"))
fresh()
ok(op("extrude_profile", "Wing", shape="rect", length_mm=10, width_mm=6,
      distance_mm=4, center_u_mm=5, center_v_mm=3))
MC = [
    ("a copy with no name", op(MR, "Wing", plane="yz"), "result_name"),
    ("a join with a name", op(MR, "Wing", plane="yz", operation="join",
        result_name="X"), "result_name is for a copy"),
    ("an unknown operation", op(MR, "Wing", operation="fold"), "copy, join"),
    ("a copy that overlaps the original", op(MR, "Wing", plane="yz",
        offset_mm=5, result_name="X"), "overlap"),
    ("a join that touches nothing", op(MR, "Wing", plane="yz", offset_mm=-30,
        operation="join"), "do not touch"),
    ("a join of a body symmetric about the plane", op(MR, "Wing",
        plane="xz", offset_mm=-3, operation="join"), "symmetric"),
    ("a name that is taken", op(MR, "Wing", plane="yz", offset_mm=-20,
        result_name="Wing"), "already exists"),
    ("a body that is not there", op(MR, "Nope", result_name="X"), "Nope"),
]
for label, script, word in MC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("transform")
TR = "transform"
fresh()
plate()
r = ok(op(TR, "Plate", dx_mm=10, dy_mm=-5, dz_mm=2))
bb = box_of(r, "Plate")
check("a move of (10, -5, 2): the plate at x 10..50, y -5..15, z 2..12, "
      "8000 mm3", near(bb["min"][0], 10, .01) and near(bb["max"][0], 50, .01)
      and near(bb["min"][1], -5, .01) and near(bb["max"][2], 12, .01)
      and near(vol(r, "Plate"), 8000, .01), bb)
fresh()
plate()
r = ok(op(TR, "Plate", rotate_deg=90, axis="z"))
bb = box_of(r, "Plate")
check("90 degrees about z through the origin: x -20..0, y 0..40",
      near(bb["min"][0], -20, .01) and near(bb["max"][0], 0, .01)
      and near(bb["max"][1], 40, .01), bb)
fresh()
plate()
r = ok(op(TR, "Plate", rotate_deg=90, axis="x", about_y_mm=10, about_z_mm=5,
          dx_mm=100))
bb = box_of(r, "Plate")
check("90 about x through (y=10, z=5), then 100 along x: y 5..25, z -5..35 "
      "turned: x 100..140",
      near(bb["min"][0], 100, .01) and near(bb["max"][0], 140, .01)
      and near(bb["max"][1] - bb["min"][1], 10, .01)
      and near(bb["max"][2] - bb["min"][2], 20, .01), bb)
fresh()
plate()
r = ok(op(TR, "Plate", dx_mm=60, copy_as="Plate2"))
check("a copy moved 60: two bodies, the original where it was",
      len(r["state"]["bodies"]) == 2
      and near(box_of(r, "Plate")["min"][0], 0, .01)
      and near(box_of(r, "Plate2")["min"][0], 60, .01))
fresh()
plate()
ok(op("split", "Plate", plane="yz", offset_mm=15, other_name="Right"))
r = ok(op("transform", "Plate", dx_mm=-100, rotate_deg=90))
check("a body that came out of split can be moved and mirrored: a boolean's "
      "compound is a solid by then, and its centre of mass is readable",
      near(vol(r, "Plate"), 3000, .01), vol(r, "Plate"))
ok('add_body("Cmp", Part.makeCompound([Part.makeBox(10, 10, 10)]))')
r = ok(op("transform", "Cmp", dx_mm=50, rotate_deg=30))
r = ok(op("mirror", "Cmp", plane="yz", offset_mm=-5, result_name="Cmp2"))
check("a body held as a COMPOUND of one solid (what a boolean returns) is "
      "moved and mirrored: its centre of mass is the solid's",
      near(vol(r, "Cmp"), 1000, .01) and near(vol(r, "Cmp2"), 1000, .01))
r = ok(op("mirror", "Right", plane="yz", offset_mm=-50, result_name="Right2"))
check("...mirrored too", near(vol(r, "Right2"), 5000, .01), vol(r, "Right2"))
fresh()
plate()
TC = [
    ("nothing to do", op(TR, "Plate"), "moves nothing"),
    ("an unknown axis", op(TR, "Plate", rotate_deg=5, axis="w"), "axis is"),
    ("a copy on top of the original", op(TR, "Plate", dx_mm=5,
        copy_as="P2"), "overlaps it"),
    ("a copy under a taken name", op(TR, "Plate", dx_mm=100,
        copy_as="Plate"), "already exists"),
    ("a body that is not there", op(TR, "Nope", dx_mm=1), "Nope"),
]
for label, script, word in TC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("split")
SP = "split"
fresh()
plate()
r = ok(op(SP, "Plate", plane="yz", offset_mm=15, other_name="Right"))
check("a plate split at x = 15: 15 x 20 x 10 = 3000 below, 5000 above",
      near(vol(r, "Plate"), 3000, .01) and near(vol(r, "Right"), 5000, .01),
      (vol(r, "Plate"), vol(r, "Right")))
check("...each one piece", lumps(r, "Plate") == 1 and lumps(r, "Right") == 1)
fresh()
plate()
r = ok(op(SP, "Plate", plane="xy", offset_mm=4, keep="above"))
bb = box_of(r, "Plate")
check("keep above z = 4: 6 mm of plate, 4800, z 4..10",
      near(vol(r, "Plate"), 4800, .01) and near(bb["min"][2], 4, .01), bb)
fresh()
plate()
r = ok(op(SP, "Plate", plane="xz", offset_mm=-5, keep="below"))
check("keep below the xz plane moved -5 along its normal (-y): the plane is "
      "y = 5; its normal points to -y, so 'below' is y >= 5: 15 x 40 x 10",
      near(vol(r, "Plate"), 6000, .01) and near(box_of(r, "Plate")["min"][1], 5, .01),
      (vol(r, "Plate"), box_of(r, "Plate")))
fresh()
plate()
ok(op("extrude_profile", "Peg", shape="rect", length_mm=10, width_mm=10, distance_mm=30,
      plane="xy", offset_mm=0, center_u_mm=60, center_v_mm=0))
why = refused(op(SP, "Plate", on_face='faces(normal="+x")', face_body="Peg",
                 keep="below"))
check("a plane that misses the body is refused", "does not pass through" in why,
      why)
fresh()
plate()
SC = [
    ("keep both with no other_name", op(SP, "Plate", plane="yz",
        offset_mm=15), "other_name"),
    ("other_name with keep above", op(SP, "Plate", plane="yz", offset_mm=15,
        keep="above", other_name="X"), "keep=both"),
    ("an unknown keep", op(SP, "Plate", keep="left"), "keep is"),
    ("a name that is taken", op(SP, "Plate", plane="yz", offset_mm=15,
        other_name="Plate"), "already exists"),
]
for label, script, word in SC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)
fresh()
ok(op("extrude_profile", "U", shape="outline",
      outline_mm="0,0; 30,0; 30,20; 20,20; 20,5; 10,5; 10,20; 0,20",
      distance_mm=4))
why = refused(op(SP, "U", plane="xz", offset_mm=-12, keep="below"))
check("a U cut through its two arms, keeping the side with two arms: refused",
      "separate pieces" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("pattern_along")
PA = "pattern_along"
fresh()
ok(op("extrude_profile", "Pin", shape="circle", dia_mm=4, distance_mm=10))
r = ok(op(PA, "Pin", path_points_mm=[(0, 0, 0), (0, 40, 0)], count=5,
          path_style="polyline"))
names = sorted(b["name"] for b in r["state"]["bodies"])
ys = sorted(round(box_of(r, n)["min"][1] + 2, 1) for n in names)
check("five pins along a 40 mm line: Pin and Pin_2..Pin_5, 10 mm apart",
      names == ["Pin", "Pin_2", "Pin_3", "Pin_4", "Pin_5"]
      and ys == [0, 10, 20, 30, 40], (names, ys))
fresh()
ok(op("extrude_profile", "Pin", shape="circle", dia_mm=4, distance_mm=10))
r = ok(op(PA, "Pin", path_points_mm=[(0, 0, 0), (15, 0, 15), (30, 0, 0)],
          count=3, path_style="arc"))
xs = sorted(round(box_of(r, n)["min"][0] + 2, 1) for n in
            (b["name"] for b in r["state"]["bodies"]))
zs = sorted(round(box_of(r, n)["min"][2], 1) for n in
            (b["name"] for b in r["state"]["bodies"]))
check("three pins along a semicircle of radius 15: x 0, 15, 30 and z 0, 0, 15",
      xs == [0, 15, 30] and zs == [0, 0, 15], (xs, zs))
fresh()
ok(op("extrude_profile", "Pin", shape="rect", length_mm=2, width_mm=10,
      distance_mm=3, center_u_mm=0, center_v_mm=0))
r = ok(op(PA, "Pin", path_points_mm=[(0, 0, 0), (0, 40, 0)], count=2,
          path_style="polyline", align="yes"))
check("aligned to a path that starts along +y, a pin already along y "
      "stays the same size", near(vol(r, "Pin_2"), 60, .01))
fresh()
ok(op("extrude_profile", "Pin", shape="circle", dia_mm=4, distance_mm=10))
PC = [
    ("one copy", op(PA, "Pin", path_points_mm=[(0, 0, 0), (0, 40, 0)],
        count=1), "count"),
    ("copies that overlap", op(PA, "Pin", path_points_mm=[(0, 0, 0), (0, 8, 0)],
        count=5, path_style="polyline"), "overlap"),
    ("an unknown align", op(PA, "Pin", path_points_mm=[(0, 0, 0), (0, 40, 0)],
        count=3, align="tilted"), "align is"),
    ("a body that is not there", op(PA, "Nope", path_points_mm=[(0, 0, 0),
        (0, 40, 0)], count=3), "Nope"),
    ("a path of one point", op(PA, "Pin", path_points_mm=[(0, 0, 0)],
        count=3), "at least two"),
    ("too many copies", op(PA, "Pin", path_points_mm=[(0, 0, 0), (0, 4000, 0)],
        count=500), "count"),
]
for label, script, word in PC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("offset_body")
OB = "offset_body"
fresh()
plate()
r = ok(op(OB, "Plate", distance_mm=-2))
check("a 40 x 20 x 10 plate shrunk by 2 a side: 36 x 16 x 6 = 3456",
      near(vol(r, "Plate"), 3456, .5), vol(r, "Plate"))
bb = box_of(r, "Plate")
check("...x 2..38, y 2..18, z 2..8",
      near(bb["min"][0], 2, .01) and near(bb["max"][1], 18, .01)
      and near(bb["max"][2], 8, .01), bb)
fresh()
plate()
r = ok(op(OB, "Plate", distance_mm=1))
bb = box_of(r, "Plate")
check("grown by 1: x -1..41, y -1..21, z -1..11, and it weighs the box + "
      "its faces + a quarter cylinder on each edge + an eighth sphere on "
      "each corner: 8000 + 2800 + 280 pi/4 + 4 pi/3 = 11024",
      near(bb["min"][0], -1, .01) and near(bb["max"][0], 41, .01)
      and near(bb["max"][2], 11, .01)
      and near(vol(r, "Plate"), 8000 + 2800 + 280 * PI / 4 + 4 * PI / 3, 1),
      vol(r, "Plate"))
fresh()
plate()
before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
OC = [
    ("a distance of 0", op(OB, "Plate", distance_mm=0), "nothing moves"),
    ("a shrink that eats the thinnest direction", op(OB, "Plate",
        distance_mm=-5), "leaves nothing"),
    ("a body that is not there", op(OB, "Nope", distance_mm=1), "Nope"),
]
for label, script, word in OC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)
check("...and the plate is as it was",
      before == run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"])

# ═════════════════════════════════════════════════════════════════════════════
section("thicken")
TK = "thicken"
fresh()
plate()
r = ok(op(TK, "Plate", faces=TOP, thickness_mm=3))
check("3 mm on the top face of the plate: +40 x 20 x 3 = 2400, one piece, "
      "top at z 13", near(vol(r, "Plate"), 10400, .1) and lumps(r, "Plate") == 1
      and near(box_of(r, "Plate")["max"][2], 13, .01), vol(r, "Plate"))
fresh()
plate()
r = ok(op(TK, "Pad", faces='faces(normal="-z")', face_body="Plate",
          thickness_mm=2, operation="new"))
bb = box_of(r, "Pad")
check("a new 2 mm pad under the plate: 1600 mm3 at z -2..0, the plate "
      "unchanged", near(vol(r, "Pad"), 1600, .1) and near(bb["min"][2], -2, .01)
      and near(bb["max"][2], 0, .01) and near(vol(r, "Plate"), 8000, .01), bb)
fresh()
plate()
r = ok(op(TK, "Plate", faces='faces(normal="+z")|faces(normal="-z")',
          thickness_mm=1))
check("two faces at once, top and bottom, 1 mm: +2 x 800 = 1600",
      near(vol(r, "Plate"), 9600, .1), vol(r, "Plate"))
fresh()
plate()
before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
KC = [
    ("a thickness of 0", op(TK, "Plate", faces=TOP, thickness_mm=0),
        "more than 0"),
    ("an unknown direction", op(TK, "Plate", faces=TOP, thickness_mm=1,
        direction="up"), "out or in"),
    ("an unknown operation", op(TK, "Plate", faces=TOP, thickness_mm=1,
        operation="cut"), "join or new"),
    ("a layer inward joined to the body, which adds nothing",
        op(TK, "Plate", faces=TOP, thickness_mm=1, direction="in"),
        "added nothing"),
    ("a new layer named like the body", op(TK, "Plate", faces=TOP,
        thickness_mm=1, operation="new"), "name of its own"),
    ("faces that match nothing", op(TK, "Plate",
        faces='faces(normal="+z", at="min z")', thickness_mm=1),
        "matched no faces"),
    ("a new layer on two faces that do not touch", op(TK, "Pad",
        faces='faces(normal="+z")|faces(normal="-z")', face_body="Plate",
        thickness_mm=1, operation="new"), "separate pieces"),
]
for label, script, word in KC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)
check("...and the plate is as it was",
      before == run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"])

# ═════════════════════════════════════════════════════════════════════════════
section("draft")
DF = "draft"
fresh()
ok(op("extrude_profile", "Tower", shape="rect", length_mm=20, width_mm=20,
      distance_mm=30))
r = ok(op(DF, "Tower", faces='faces(normal="+x")', angle_deg=5))
want = 20 * 30 * 30 / 2 * math.tan(math.radians(5))
check("one 20 x 30 side of a 20 x 20 x 30 tower drafted 5 degrees: it loses "
      "a wedge of 20 x 30 x 30 x tan5 / 2 = 787",
      near(vol(r, "Tower"), 12000 - want, .5), vol(r, "Tower"))
bb = box_of(r, "Tower")
check("...the foot stays at x = 10 and the top leans in to "
      "10 - 30 tan 5 = 7.375",
      near(bb["max"][0], 10, .01)
      and near(float(run("""
f = [f for f in body("Tower").Faces if abs(f.CenterOfMass.z - 30) < 1e-6][0]
print("TOPX", f.BoundBox.XMax)""")["stdout"].split("TOPX")[1]),
              10 - 30 * math.tan(math.radians(5)), .01), bb)
fresh()
ok(op("extrude_profile", "Tower", shape="rect", length_mm=20, width_mm=20,
      distance_mm=30))
r = ok(op(DF, "Tower", faces='faces(normal="+x")|faces(normal="-x")|'
          'faces(normal="+y")|faces(normal="-y")', angle_deg=2))
b_top = 20 - 2 * 30 * math.tan(math.radians(2))
check("all four sides at 2 degrees: a square frustum, 20 square at the foot "
      "and 20 - 2 x 30 tan 2 at the top: 30/3 (a2 + ab + b2) = 10787",
      near(vol(r, "Tower"), 10 * (400 + 20 * b_top + b_top ** 2), 1.5),
      vol(r, "Tower"))
fresh()
ok(op("extrude_profile", "Tower", shape="rect", length_mm=20, width_mm=20,
      distance_mm=30))
before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
FC = [
    ("a face square to the pull", op(DF, "Tower", faces='faces(normal="+z")',
        angle_deg=5), "square to the pull"),
    ("a pull along the face", op(DF, "Tower", faces='faces(normal="+x")',
        angle_deg=5, pull="+x"), "square to the pull"),
    ("an angle of 0", op(DF, "Tower", faces='faces(normal="+x")',
        angle_deg=0), "over 0"),
    ("an angle of 60", op(DF, "Tower", faces='faces(normal="+x")',
        angle_deg=60), "at most 45"),
    ("an unknown pull", op(DF, "Tower", faces='faces(normal="+x")',
        angle_deg=5, pull="up"), "pull is"),
    ("a neutral plane above the foot of the face", op(DF, "Tower",
        faces='faces(normal="+x")', angle_deg=5, neutral_mm=10),
        "above the foot"),
    ("faces that match nothing", op(DF, "Tower",
        faces='faces(normal="+x", at="min x")', angle_deg=5),
        "matched no faces"),
]
for label, script, word in FC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)
check("...and the tower is as it was",
      before == run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"])
fresh()
ok(op("extrude_profile", "Cyl", shape="circle", dia_mm=20, distance_mm=30))
why = refused(op(DF, "Cyl", faces='faces(kind="cylinder")', angle_deg=3))
check("a round wall is refused (a cone is a revolve)", "flat faces" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("text_on_face")
TX = "text_on_face"
fresh()
ok(op("extrude_profile", "Blk", shape="rect", length_mm=60, width_mm=30,
      distance_mm=10, center_u_mm=30, center_v_mm=15))
r = ok(op(TX, "Blk", text="HI", on_face=TOP, cap_height_mm=5, depth_mm=1,
          center_u_mm=30, center_v_mm=15))
cut = 18000 - vol(r, "Blk")
check("'HI' engraved 1 mm deep on the top face: a few mm3 gone, "
      "and still one piece", 5 < cut < 40 and lumps(r, "Blk") == 1, cut)
fresh()
ok(op("extrude_profile", "Blk", shape="rect", length_mm=60, width_mm=30,
      distance_mm=10, center_u_mm=30, center_v_mm=15))
r = ok(op(TX, "Blk", text="HI", on_face=TOP, cap_height_mm=5, depth_mm=1,
          center_u_mm=30, center_v_mm=15, mode="raise"))
check("raised: the same few mm3 added, the top now at z 11",
      0 < vol(r, "Blk") - 18000 < 40 and near(box_of(r, "Blk")["max"][2], 11, .01),
      vol(r, "Blk") - 18000)
fresh()
ok(op("extrude_profile", "Blk", shape="rect", length_mm=60, width_mm=30,
      distance_mm=10, center_u_mm=30, center_v_mm=15))
r = ok(op(TX, "Blk", text="HI", on_face='faces(normal="+x")',
          cap_height_mm=5, depth_mm=1, center_u_mm=15, center_v_mm=5))
side = 18000 - vol(r, "Blk")
r2 = None
check("the same label on the +x face (square to x) engraves the same "
      "volume: the frame is the face's, not the top's", 5 < side < 40, side)
inside = run("""
b = body("Blk")
tool = [f for f in b.Faces if abs(f.CenterOfMass.x - 59) < 0.6 and f.Area < 10]
print("NFACES", len(tool))""")["stdout"]
check("...and its letters' floors are inside the +x face, at x 59",
      "NFACES 0" not in inside, inside)
fresh()
ok(op("extrude_profile", "Blk", shape="rect", length_mm=60, width_mm=30,
      distance_mm=10, center_u_mm=30, center_v_mm=15))
before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
XC = [
    ("a label off the face", op(TX, "Blk", text="HI", on_face=TOP,
        cap_height_mm=5, depth_mm=1, center_u_mm=200, center_v_mm=15),
        "off the edge"),
    ("an empty label", op(TX, "Blk", text="  ", on_face=TOP, cap_height_mm=5,
        depth_mm=1), "empty"),
    ("a label of 100 characters", op(TX, "Blk", text="A" * 100, on_face=TOP,
        cap_height_mm=5, depth_mm=1), "at most"),
    ("an unknown mode", op(TX, "Blk", text="HI", on_face=TOP,
        cap_height_mm=5, depth_mm=1, mode="burn"), "engrave or raise"),
    ("a cut as deep as the block", op(TX, "Blk", text="OO", on_face=TOP,
        cap_height_mm=8, depth_mm=10, center_u_mm=30, center_v_mm=15),
        "fallen out"),
    ("a zero cap height", op(TX, "Blk", text="HI", on_face=TOP,
        cap_height_mm=0, depth_mm=1), "more than 0"),
    ("a face that matches several", op(TX, "Blk", text="HI",
        on_face='faces(kind="plane")', cap_height_mm=5, depth_mm=1),
        "6 faces"),
]
for label, script, word in XC:
    why = refused(script)
    check(f"{label}: refused", word in why, why)
check("...and the block is as it was",
      before == run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"])

# ═════════════════════════════════════════════════════════════════════════════
section("The catalog")
NEW = (
    ("extrude_profile", "P", {"body_name": "P", "shape": "circle",
                              "dia_mm": 10, "distance_mm": 5,
                              "on_face": 'faces(normal="+z")',
                              "face_body": "Blk"}),
    ("revolve_section", "P", {"body_name": "P", "axis_mm": "0,0,0,1",
                              "outline_mm": "5,0; 9,0; 9,9"}),
    ("loft_sections", "P", {"body_name": "P", "distances_mm": "0,30",
                            "sizes_mm": "20,10"}),
    ("drill", "Blk", {"body_name": "Blk", "on_face": 'faces(normal="+z")',
                      "centers_u_mm": "0,10", "centers_v_mm": "0,10",
                      "dia_mm": 4}),
    ("mirror", "P", {"body_name": "Blk", "plane": "yz", "offset_mm": 30,
                     "result_name": "P"}),
    ("transform", "P", {"body_name": "Blk", "dx_mm": 100, "copy_as": "P"}),
    ("split", "P", {"body_name": "Blk", "plane": "yz", "other_name": "P"}),
    ("offset_body", "Blk", {"body_name": "Blk", "distance_mm": 1}),
    ("thicken", "Blk", {"body_name": "Blk", "faces": 'faces(normal="+z")',
                        "thickness_mm": 2}),
    ("draft", "Blk", {"body_name": "Blk", "faces": 'faces(normal="+x")',
                      "angle_deg": 3}),
    ("text_on_face", "Blk", {"body_name": "Blk", "text": "A",
                             "on_face": 'faces(normal="+z")',
                             "cap_height_mm": 4, "depth_mm": 1}),
    ("pattern_along", "Blk_2", {"body_name": "Blk",
                                "path_points_mm": "0,0,0; 100,0,0",
                                "count": 2}))
for aid, made, minimal in NEW:
    act = fusion_actions.get(aid)
    check(f"{aid} is a kernel-only action with no template",
          act is not None and act.kernel_only and not act.template
          and aid in fusion_actions.KERNEL_PORTED)
    call = fusion_actions.render(act, minimal)
    check(f"{aid} renders as one call into ops", call.startswith(f"ops.{aid}("),
          call)
    fresh()
    ok(op("extrude_profile", "Blk", shape="rect", length_mm=40, width_mm=40,
          distance_mm=10))
    reply = ok(call)
    check(f"the rendered {aid} runs and leaves {made!r}",
          reply["status"] == "success"
          and made in [b["name"] for b in reply["state"]["bodies"]],
          reply["error"])
try:
    fusion_actions.render(fusion_actions.get("loft_sections"),
                          {"body_name": "P", "distances_mm": "0,x",
                           "sizes_mm": "20,10"})
    got = "rendered"
except fusion_actions.ActionError as exc:
    got = str(exc)
check("a distance that is not a number is refused at the catalog",
      "NUMBERS" in got, got)
os.environ["AI_CAD_BACKEND"] = "fusion"
try:
    check("Fusion lists none of them",
          all(fusion_actions.get(a[0]) is None for a in NEW))
finally:
    os.environ["AI_CAD_BACKEND"] = "kernel"

check("nothing in this module ran slowly", not SLOW, SLOW)
raise SystemExit(report(min_checks=242))
