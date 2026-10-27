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
section("The catalog")
for aid, minimal in (
        ("extrude_profile", {"body_name": "P", "shape": "circle",
                             "dia_mm": 10, "distance_mm": 5,
                             "on_face": 'faces(normal="+z")',
                             "face_body": "Blk"}),
        ("revolve_section", {"body_name": "P",
                             "axis_mm": "0,0,0,1",
                             "outline_mm": "5,0; 9,0; 9,9"}),
        ("loft_sections", {"body_name": "P", "distances_mm": "0,30",
                           "sizes_mm": "20,10"})):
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
    check(f"the rendered {aid} runs", reply["status"] == "success"
          and "P" in [b["name"] for b in reply["state"]["bodies"]], reply["error"])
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
          all(fusion_actions.get(a) is None for a in
              ("extrude_profile", "revolve_section", "loft_sections")))
finally:
    os.environ["AI_CAD_BACKEND"] = "kernel"

check("nothing in this module ran slowly", not SLOW, SLOW)
raise SystemExit(report(min_checks=95))
