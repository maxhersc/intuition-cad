"""Measurements on the real kernel: distance, clearance, interference, wall
thickness and section (MAX-43).

Each is checked against a shape whose answer is known without the kernel:

* a hollow box with 2 mm walls (wall 2), a 10 mm cube (10), a tube Ø20 x Ø16
  (2, on a CURVED wall), a plate with an Ø8 hole 5 mm from its edge (a
  1 mm ligament that a grid of sample points cannot land on: only the walk
  downhill finds it), a stepped plate whose thin part is outside a region;
* two Ø10 cylinders 14 apart (gap 4), a pin Ø10 in a Ø12 hole (gap 1), two
  boxes face to face (touching), two boxes sharing 5 x 5 x 5 (125 mm3);
* a Ø20 sphere cut at z = 3 (pi x (100 - 9) = 285.885 mm2), a tube cut across
  (an annulus: one outer loop and one hole), a cube cut on the diagonal
  (10 x 10 root 2).

What the tests exist to keep true:

* THEY CHANGE NOTHING. The design's fingerprint, its log and its history are
  the same after a battery of measurements as before.
* THEY ARE NOT ABOUT ANY KIND OF PART. Every body here is a box, a cylinder,
  a sphere or a boolean of them; none is a case, a mug or a gear.
* A wall reads thicker than it is when it cannot be found, never thinner
  (a measurement that reports a wall that is not there sends a builder to
  fix a part that is fine).

Every check was broken on purpose; the list is in the PR.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

import kernel_client
import llm

from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402


def ask(query, **args):
    """The measurement, or the refusal's last line when there is none."""
    reply = K.request("measure", query=query, args=args, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def near(a, b, tol=1e-3):
    return a is not None and abs(a - b) <= tol


def near_pt(p, q, tol=1e-3):
    return p is not None and all(abs(x - y) <= tol for x, y in zip(p, q))


def fingerprint():
    reply = run("import json\nprint(json.dumps({k: str(v) for k, v in "
                "model.fingerprint().items()}, sort_keys=True))")
    return reply["stdout"]


def solids(script):
    return ok(script)


C17, S17 = math.cos(math.radians(17)), math.sin(math.radians(17))
EDGE = (20 - 20 * C17, 115 - 20 * S17)          # the middle of the plate's near edge
ALONG = (-S17 * 2.4, C17 * 2.4)                 # 2.4 mm along it: off every sample of the edge's face
HOLE = (EDGE[0] + 5 * C17 + ALONG[0], EDGE[1] + 5 * S17 + ALONG[1])   # 5 mm in from it


# ═════════════════════════════════════════════════════════════════════════════
section("Wall thickness: the thinnest wall, and where it is")

fresh()
solids(f"""
add_body('Cube', Part.makeBox(10, 10, 10))
add_body('Box', Part.makeBox(40, 30, 20).cut(Part.makeBox(36, 26, 18, V(2, 2, 2))))
add_body('Tube', Part.makeCylinder(10, 30).cut(Part.makeCylinder(8, 30)))
# (The plate is built below, turned 17 degrees, with its hole cut AFTER the
# turn: the hole's seam is on the world's axes, so the ligament points 17
# degrees off any sample.)
_plate = Part.makeBox(40, 30, 10, V(0, 100, 0))
_plate.rotate(V(20, 115, 0), V(0, 0, 1), 17)
_plate = _plate.cut(Part.makeCylinder(4, 10, V({HOLE[0]!r}, {HOLE[1]!r}, 0)))
add_body('Plate', _plate)
add_body('Sheet', Part.makeBox(10, 10, 10, V(0, 300, 0)).Shells[0])
add_body('Stepped', Part.makeBox(40, 40, 4, V(0, 200, 0)).fuse(
    Part.makeBox(20, 20, 6, V(10, 210, 4))).removeSplitter())
""")

cube, _ = ask("wall_thickness", body="Cube")
check("a 10 mm cube is 10 mm thick", cube and near(cube["min_mm"], 10.0),
      cube and cube["min_mm"])
box, _ = ask("wall_thickness", body="Box")
check("a hollow box with 2 mm walls: the wall is 2 mm",
      box and near(box["min_mm"], 2.0), box and box["min_mm"])
check("  ...it says where: the middle of a wall, so inside the box's outline",
      box and 0 <= box["at_mm"][0] <= 40 and 0 <= box["at_mm"][1] <= 30
      and 0 <= box["at_mm"][2] <= 20, box and box["at_mm"])
check("  ...and the two faces the wall runs between, as faces of the body",
      box and box["thinnest"][0]["face"] != box["thinnest"][0]["through_to_face"]
      and box["thinnest"][0]["through_to_face"] is not None
      and len(box["thinnest"][0]["from_mm"]) == 3, box and box["thinnest"][0])
check("  ...and says it is a sample, and how much was looked at",
      box and box["sampled"] is True and box["rays_cast"] > 100
      and box["complete"] is True, box and (box["sampled"], box["rays_cast"]))

tube, _ = ask("wall_thickness", body="Tube")
check("a curved wall (a tube, outer R10 and inner R8): 2 mm",
      tube and near(tube["min_mm"], 2.0), tube and tube["min_mm"])
check("  ...found on the cylinder, not on the rim's flat end (30 mm of tube behind it)",
      tube and tube["thinnest"][0]["face_kind"] == "cylinder"
      and any(e["face_kind"] == "plane" and e["thickness_mm"] > 10
              for e in tube["thinnest"]),
      tube and [(e["face_kind"], e["thickness_mm"]) for e in tube["thinnest"]])

# The ligament between an R4 hole and the plate's edge is 5 - 4 = 1 mm, and it
# lies in one direction only. The plate is turned 17 degrees so that direction
# is between the grid's: a grid of points round the hole's wall reads 1.046
# there, and walking the best of them downhill is what reaches 1.
plate, _ = ask("wall_thickness", body="Plate")
check("a hole R4 whose centre is 5 mm from the edge leaves a 1 mm ligament, found",
      plate and near(plate["min_mm"], 1.0, 5e-3), plate and plate["min_mm"])
check("  ...at the ligament, between the hole and the edge",
      plate and near_pt(plate["at_mm"][:2], [EDGE[0] + ALONG[0] + 0.5 * C17, EDGE[1] + ALONG[1] + 0.5 * S17], 0.15),
      plate and plate["at_mm"])
check("  ...and it is the cylinder face that found it",
      plate and plate["thinnest"][0]["face_kind"] in ("cylinder", "plane"),
      plate and plate["thinnest"][0]["face_kind"])

stepped, _ = ask("wall_thickness", body="Stepped")
check("a 4 mm base under a boss: 4 mm",
      stepped and near(stepped["min_mm"], 4.0), stepped and stepped["min_mm"])
over_boss, _ = ask("wall_thickness", body="Stepped",
                   region=[10, 210, 8, 30, 230, 10])
check("a REGION counts only the walls that start inside it: the boss top, 10 mm",
      over_boss and near(over_boss["min_mm"], 10.0), over_boss and over_boss["min_mm"])
away, _ = ask("wall_thickness", body="Stepped", region=[1000, 1000, 1000, 1001, 1001, 1001])
check("  ...and a region with no body in it finds no wall, rather than 0",
      away and away["min_mm"] is None and away["thinnest"] == [], away)

verdict, _ = ask("wall_thickness", body="Box", min_mm=2.5)
passes, _ = ask("wall_thickness", body="Box", min_mm=1.5)
check("min_mm turns it into a verdict: 2 mm fails a 2.5 mm rule, passes 1.5",
      verdict and passes and verdict["meets"] is False and passes["meets"] is True,
      (verdict and verdict.get("meets"), passes and passes.get("meets")))

whole, _ = ask("wall_thickness")
check("with no body named, every solid body is measured (the sheet is named and passed over) and the thinnest wins: the Plate's 1 mm",
      whole and near(whole["min_mm"], 1.0, 5e-3) and whole["body"] == "Plate"
      and len(whole["bodies"]) == 5 and whole["skipped_not_solid"] == ["Sheet"], whole and (whole["min_mm"], whole.get("body")))

# A body's finished wall is kept by its exact BREP (exp7, 2026-11-28: every
# gearbox check sampled every body again for its full 20 s).
again, _ = ask("wall_thickness")
check("asked again about the same design, every body's wall is KEPT and the answer is the same",
      again and all(w.get("kept") for w in again["bodies"])
      and again["min_mm"] == whole["min_mm"] and again["body"] == whole["body"],
      again and [(w["body"], w.get("kept")) for w in again["bodies"]])
ok("model.get_body('Cube').Placement = App.Placement(V(0, 0, 1), App.Rotation())")
moved, _ = ask("wall_thickness")
check("  ...and a body that MOVED is measured afresh, the others kept",
      moved and [w["body"] for w in moved["bodies"] if not w.get("kept")] == ["Cube"],
      moved and [(w["body"], w.get("kept")) for w in moved["bodies"]])
check("  ...measured in order of fewest faces, so a time limit leaves the largest unmeasured",
      moved and [w["faces"] for w in moved["bodies"]]
      == sorted(w["faces"] for w in moved["bodies"]),
      moved and [w["faces"] for w in moved["bodies"]])
# A library fastener's walls are its standard's: a socket head is 1.3 mm
# round its hex, and an unnamed wall item failed on it in every exp5-7 gearbox.
ok("add_body('Washer', Part.makeBox(10, 10, 0.5, V(0, 400, 0)))\n"
   "model.stamp(model.get_body('Washer'), 'library', {'id': 'iso-7089-m3', 'category': 'fastener'})")
lib, _ = ask("wall_thickness")
check("with no body named, a LIBRARY part is passed over and named, and the thinnest is still the Plate's",
      lib and lib.get("skipped_library") == ["Washer"] and lib["body"] == "Plate"
      and "library parts not measured: Washer" in lib["summary"],
      lib and (lib.get("skipped_library"), lib.get("body"), lib.get("summary")))
named, _ = ask("wall_thickness", body="Washer")
check("  ...and measured when it is named: 0.5 mm", named and near(named["min_mm"], 0.5, 5e-3),
      named and named.get("min_mm"))

# A sheet (a shell with no inside) has no wall to measure.
_, e = ask("wall_thickness", body="Sheet")
check("a body that is not a solid has no walls: refused, not read as 0", "is not a solid" in e, e)

# A tapered, shelled mug. Its outer wall leans, so a ray from just below the
# rim goes inward AND upward and leaves through the rim 0.14 mm away: a corner,
# not a wall. The first live check read that as the mug's wall.
fresh()
ok("ops.revolve_outline(body_name='Mug', stations_mm='36,0; 39.25,47.5; 42.5,95')")
ok("ops.shell_body(body_name='Mug', wall_mm=3.5, open_face='top')")
mug, _ = ask("wall_thickness", body="Mug")
check("a tapered mug shelled to 3.5 mm reads 3.5, not the 0.14 mm of its rim's corner",
      mug and near(mug["min_mm"], 3.5, 5e-3), mug and (mug["min_mm"], mug["at_mm"]))
ring, _ = ask("section", plane="z=47.5")
check("  ...and cut at mid height it is a ring: one outer loop and one hole",
      ring and sorted(l["role"] for l in ring["loops"]) == ["hole", "outer"]
      and 800 < ring["area_mm2"] < 850, ring and ring["area_mm2"])

# A sphere has no flat face and a curved wall all round.
fresh()
solids("add_body('Ball', Part.makeSphere(10).cut(Part.makeSphere(7)))")
ball, _ = ask("wall_thickness", body="Ball")
check("a hollow sphere R10 / R7: 3 mm",
      ball and near(ball["min_mm"], 3.0, 5e-3), ball and ball["min_mm"])

# ═════════════════════════════════════════════════════════════════════════════
section("Distance: bodies, faces and points")

fresh()
solids("""
add_body('A', Part.makeCylinder(5, 20, V(0, 0, 0)))
add_body('B', Part.makeCylinder(5, 20, V(14, 0, 0)))
add_body('Slab', Part.makeBox(20, 20, 10, V(0, 50, 0)))
""")
d, _ = ask("distance", a="A", b="B")
check("two Ø10 cylinders 14 apart (centres) are 4 mm apart",
      d and near(d["distance_mm"], 4.0) and d["relation"] == "apart",
      d and d["distance_mm"])
check("  ...with the nearest point on each and the vector between them",
      d and near_pt(d["from_mm"][:2], [5.0, 0.0]) and near_pt(d["to_mm"][:2], [9.0, 0.0])
      and near_pt(d["delta_mm"], [4.0, 0.0, 0.0]), d and (d["from_mm"], d["to_mm"]))
d2, _ = ask("distance", a="B", b="A")
check("  ...and the order of the two does not change the number",
      d2 and near(d2["distance_mm"], 4.0))
alias, _ = ask("measure", a="A", b="B")
check("`measure` is the same question as `distance`",
      alias and near(alias["distance_mm"], 4.0))

top, _ = ask("distance", a={"body": "Slab", "face": "top"}, b=[10, 60, 35])
check("a face to a point: the top of a 10 mm slab to a point at z=35 is 25",
      top and near(top["distance_mm"], 25.0) and top["a"]["kind"] == "face",
      top and top["distance_mm"])
bottom, _ = ask("distance", a={"body": "Slab", "face": "bottom"}, b=[10, 60, 35])
check("  ...and the bottom of it is 35: the word picks the face that faces that way",
      bottom and near(bottom["distance_mm"], 35.0), bottom and bottom["distance_mm"])
byindex, _ = ask("distance", a={"body": "Slab", "face": top["a"]["face"]}, b=[10, 60, 35])
check("  ...and the same face by its number gives the same answer",
      byindex and near(byindex["distance_mm"], 25.0))
pt, _ = ask("distance", a=[0, 0, 0], b=[3, 4, 12])
check("two points: 3-4-12 is 13", pt and near(pt["distance_mm"], 13.0))
inside, _ = ask("distance", a=[10, 60, 5], b="Slab")
check("a point inside a body is `inside` it, at depth: 5 mm from the nearest face",
      inside and inside["relation"] == "inside" and near(inside["depth_mm"], 5.0)
      and inside["distance_mm"] == 0.0, inside)

solids("add_body('C', Part.makeBox(10, 10, 10, V(100, 0, 0)))\n"
       "add_body('D', Part.makeBox(10, 10, 10, V(110, 0, 0)))\n"
       "add_body('E', Part.makeBox(10, 10, 10, V(105, 5, 5)))")
touch, _ = ask("distance", a="C", b="D")
check("two boxes face to face TOUCH: distance 0 and no shared volume",
      touch and touch["relation"] == "touching" and touch["distance_mm"] == 0.0
      and "overlap_mm3" not in touch, touch)
over, _ = ask("distance", a="C", b="E")
check("two boxes that share material OVERLAP, and the volume is said",
      over and over["relation"] == "overlapping" and near(over["overlap_mm3"], 125.0),
      over)

# ═════════════════════════════════════════════════════════════════════════════
section("Clearance: the gap, with a verdict")

fresh()
solids("""
add_body('Pin', Part.makeCylinder(5, 20, V(0, 0, 0)))
add_body('Bore', Part.makeBox(30, 30, 20, V(-15, -15, 0)).cut(Part.makeCylinder(6, 20)))
add_body('Rod', Part.makeCylinder(5, 20, V(50, 0, 0)))
add_body('Rod2', Part.makeCylinder(5, 20, V(64, 0, 0)))
add_body('Left', Part.makeBox(10, 10, 10, V(100, 0, 0)))
add_body('Right', Part.makeBox(10, 10, 10, V(110, 0, 0)))
add_body('Over', Part.makeBox(10, 10, 10, V(105, 5, 5)))
""")
rods, _ = ask("clearance", a="Rod", b="Rod2")
check("two Ø10 cylinders with centres 14 apart: clearance 4 mm, clear",
      rods and rods["verdict"] == "clear" and near(rods["gap_mm"], 4.0), rods)
check("  ...at the midpoint of the gap",
      rods and near_pt(rods["at_mm"][:2], [57.0, 0.0]), rods and rods["at_mm"])
fit, _ = ask("clearance", a="Pin", b="Bore")
check("a Ø10 pin in a Ø12 hole: 1 mm all round",
      fit and fit["verdict"] == "clear" and near(fit["gap_mm"], 1.0), fit)
check("  ...and it names the tightest points it found, more than one round a hole",
      fit and len(fit["tightest_points"]) >= 2, fit and len(fit["tightest_points"]))
enough, _ = ask("clearance", a="Pin", b="Bore", required_mm=0.5)
short, _ = ask("clearance", a="Pin", b="Bore", required_mm=1.5)
check("required_mm: a 1 mm gap meets 0.5 and is short of 1.5",
      enough and short and enough["meets"] is True and short["meets"] is False,
      (enough and enough.get("meets"), short and short.get("meets")))
flush, _ = ask("clearance", a="Left", b="Right")
check("boxes face to face TOUCH: no clearance, no interference",
      flush and flush["verdict"] == "touching" and flush["gap_mm"] == 0.0, flush)
bad, _ = ask("clearance", a="Left", b="Over", required_mm=1.0)
check("boxes that share material INTERFERE, with the volume, and do not meet a rule",
      bad and bad["verdict"] == "interfering" and near(bad["overlap_mm3"], 125.0)
      and bad["gap_mm"] == 0.0 and bad["meets"] is False, bad)
nearest, _ = ask("clearance", a="Rod")
check("with one body named, the answer is its nearest neighbour: Rod2 at 4 mm",
      nearest and nearest["b"]["body"] == "Rod2" and near(nearest["gap_mm"], 4.0)
      and nearest["nearest_bodies"][0]["body"] == "Rod2", nearest)
check("  ...and the others are listed in order of distance",
      nearest and [n["gap_mm"] for n in nearest["nearest_bodies"]]
      == sorted(n["gap_mm"] for n in nearest["nearest_bodies"]), nearest)

# ═════════════════════════════════════════════════════════════════════════════
section("Interference: the volume bodies share")

fresh()
solids("""
add_body('Box1', Part.makeBox(10, 10, 10))
add_body('Box2', Part.makeBox(10, 10, 10, V(5, 5, 5)))
add_body('Block', Part.makeBox(10, 10, 10, V(100, 0, 0)))
add_body('Dowel', Part.makeCylinder(2, 20, V(105, 5, -5)))
add_body('Far', Part.makeBox(5, 5, 5, V(500, 500, 500)))
add_body('Flush', Part.makeBox(10, 10, 10, V(-10, 0, 0)))
""")
two, _ = ask("interference", a="Box1", b="Box2")
check("two 10 mm boxes offset by 5 on each axis share 5 x 5 x 5 = 125 mm3",
      two and near(two["volume_mm3"], 125.0) and two["interfering"] is True, two)
check("  ...where: the box of the shared region and its centre",
      two and near_pt(two["pairs"][0]["bbox_mm"], [5, 5, 5, 10, 10, 10])
      and near_pt(two["pairs"][0]["centroid_mm"], [7.5, 7.5, 7.5]), two and two["pairs"][0])
dowel, _ = ask("interference", a="Block", b="Dowel")
check("a Ø4 dowel through a 10 mm block: pi x 4 x 10 = 125.66 mm3, on a curved boundary",
      dowel and near(dowel["volume_mm3"], math.pi * 4 * 10, 0.01), dowel and dowel["volume_mm3"])
flush, _ = ask("interference", a="Box1", b="Flush")
check("boxes that only touch share nothing: not listed, volume 0",
      flush and flush["interfering"] is False and flush["pairs"] == []
      and flush["volume_mm3"] == 0.0, flush)
every, _ = ask("interference")
check("with no bodies named, every pair is looked at: exactly the two real overlaps",
      every and sorted((p["a"], p["b"]) for p in every["pairs"])
      == [("Block", "Dowel"), ("Box1", "Box2")], every and [(p["a"], p["b"]) for p in every["pairs"]])
check("  ...largest first, with a total",
      every and every["pairs"][0]["volume_mm3"] >= every["pairs"][1]["volume_mm3"]
      and near(every["total_volume_mm3"], 125.0 + math.pi * 40, 0.01), every)
check("  ...and pairs whose boxes cannot meet are skipped, not intersected",
      every and every["pairs_skipped_far_apart"] >= 8
      and every["pairs_checked"] + every["pairs_skipped_far_apart"] == 15, every)
one, _ = ask("interference", a="Box2")
check("one body named: it against all the others, and only its own overlaps",
      one and [(p["a"], p["b"]) for p in one["pairs"]] == [("Box2", "Box1")], one)

# ═════════════════════════════════════════════════════════════════════════════
section("Section: area and outline at a plane")

fresh()
solids("""
add_body('Ball', Part.makeSphere(10))
add_body('Pipe', Part.makeCylinder(10, 30, V(100, 0, 0)).cut(Part.makeCylinder(8, 30, V(100, 0, 0))))
add_body('Cube', Part.makeBox(10, 10, 10, V(-5, 200, -5)))
""")
cut, _ = ask("section", plane="z=3", bodies="Ball")
check("a Ø20 sphere cut at z = 3: area pi x (100 - 9) = 285.885 mm2",
      cut and near(cut["area_mm2"], math.pi * 91, 5e-3), cut and cut["area_mm2"])
check("  ...one outer loop, with the length of its circle and a centroid on the axis",
      cut and len(cut["loops"]) == 1 and cut["loops"][0]["role"] == "outer"
      and near(cut["loops"][0]["length_mm"], 2 * math.pi * math.sqrt(91), 5e-3)
      and near_pt(cut["centroid_mm"], [0, 0, 3]), cut and cut["loops"])
points = cut["loops"][0]["points_mm"] if cut else []
check("  ...and an outline: a polygon of points that all lie on the sphere and the plane",
      len(points) >= 12 and all(abs(math.dist(p, (0, 0, 0)) - 10) < 0.01
                                and abs(p[2] - 3) < 1e-3 for p in points),
      len(points))
short, _ = ask("section", plane={"z": 3}, bodies="Ball")
check('the shorthand the tool describes, {"z": 3}, is the same cut as "z=3"',
      short and cut and short["area_mm2"] == cut["area_mm2"], short and short["area_mm2"])
equator, _ = ask("section", plane={"axis": "z", "at": 0}, bodies=["Ball"])
check("at the equator: pi x 100 = 314.159 mm2",
      equator and near(equator["area_mm2"], math.pi * 100, 5e-3))
miss, _ = ask("section", plane="z=11", bodies="Ball")
check("a plane above the sphere misses it: area 0, no loops, and it says so",
      miss and miss["area_mm2"] == 0.0 and miss["loops"] == [] and miss["cuts"] is False
      and "misses" in miss["summary"], miss)
pipe, _ = ask("section", plane="z=15", bodies="Pipe")
check("a pipe R10 / R8 cut across: the ring, pi x (100 - 64) = 113.1 mm2",
      pipe and near(pipe["area_mm2"], math.pi * 36, 5e-3), pipe and pipe["area_mm2"])
check("  ...as ONE outer loop and ONE hole, the hole being the bore",
      pipe and sorted(l["role"] for l in pipe["loops"]) == ["hole", "outer"]
      and near(next(l["area_mm2"] for l in pipe["loops"] if l["role"] == "hole"),
               math.pi * 64, 5e-3), pipe and [(l["role"], l["area_mm2"]) for l in pipe["loops"]])
along, _ = ask("section", plane={"point": [100, 0, 0], "normal": [1, 0, 0]}, bodies="Pipe")
check("cut along the pipe's length: two walls, each 2 x 30 = 60 mm2",
      along and near(along["area_mm2"], 120.0, 5e-3)
      and len(along["loops"]) == 2 and all(l["role"] == "outer" for l in along["loops"]),
      along and [(l["role"], l["area_mm2"]) for l in along["loops"]])
diagonal, _ = ask("section", plane={"point": [0, 205, 0], "normal": [1, 1, 0]}, bodies="Cube")
check("a plane at 45 degrees through a 10 mm cube: 10 x 10 root 2 = 141.42 mm2",
      diagonal and near(diagonal["area_mm2"], 100 * math.sqrt(2), 5e-3),
      diagonal and diagonal["area_mm2"])
check("  ...and the plane is reported with a unit normal, however long the one sent",
      diagonal and near_pt(diagonal["plane"]["normal"], [math.sqrt(0.5), math.sqrt(0.5), 0], 1e-3),
      diagonal and diagonal["plane"])
every_body, _ = ask("section", plane="y=0")
check("with no body named, every body is cut: the sphere and the pipe are cut, the cube is not",
      every_body and {s["body"] for s in every_body["sections"] if s["cuts"]} == {"Ball", "Pipe"}
      and len(every_body["sections"]) == 3, every_body and every_body["summary"])
check("  ...and the total is the sum of what was cut",
      every_body and near(every_body["total_area_mm2"],
                          sum(s["area_mm2"] for s in every_body["sections"]), 1e-2))
coarse, _ = ask("section", plane="z=3", bodies="Ball", deflection_mm=1.0)
check("a coarser deflection gives fewer outline points, and the same exact area",
      coarse and len(coarse["loops"][0]["points_mm"]) < len(points)
      and near(coarse["area_mm2"], cut["area_mm2"], 1e-6),
      coarse and len(coarse["loops"][0]["points_mm"]))

# ═════════════════════════════════════════════════════════════════════════════
section("They read, and change nothing")

before = fingerprint()
timeline_before = len(K.request("get_state")["state"]["timeline"])
for query, args in (
        ("wall_thickness", {"body": "Pipe"}), ("distance", {"a": "Ball", "b": "Pipe"}),
        ("clearance", {"a": "Ball"}), ("interference", {}),
        ("section", {"plane": "z=3"})):
    ask(query, **args)
check("a battery of every measurement leaves the design exactly as it was",
      fingerprint() == before and before != "")
check("  ...adds nothing to the operation log",
      len(K.request("get_state")["state"]["timeline"]) == timeline_before)
check("  ...and takes no step in the history a revert walks back through",
      K.request("revert", timeline_marker=timeline_before)["rollback"]["undone"] == 0)

# ═════════════════════════════════════════════════════════════════════════════
section("Refusals say what to send")

_, e = ask("wall_thickness", body="Nope")
check("an unknown body is refused with the bodies that exist",
      "no body named 'Nope'" in e and "Ball" in e, e)
_, e = ask("polish")
check("an unknown measurement is refused with the ones that exist",
      "no measurement called 'polish'" in e and "wall_thickness" in e
      and "section" in e, e)
_, e = ask("distance", a="Ball", c="Pipe")
check("a stray argument is refused with the arguments that exist",
      "no argument 'c'" in e and "a, b" in e, e)
_, e = ask("distance", a="Ball")
check("a missing argument is named", "needs b" in e, e)
_, e = ask("section", plane="up")
check("a plane that is not one says what a plane is", "axis" in e and "normal" in e, e)
_, e = ask("section", plane={"point": [0, 0, 0], "normal": [0, 0, 0]})
check("a plane with no direction is refused", "no length" in e, e)
_, e = ask("distance", a={"body": "Ball", "face": 99}, b="Pipe")
check("a face that does not exist is refused with the range that does",
      "faces 0 to" in e and "no face 99" in e, e)
_, e = ask("distance", a={"body": "Ball", "face": "+x"}, b="Pipe")
check("a sphere has no flat face facing +x: said, not guessed",
      "no flat face facing +x" in e, e)
_, e = ask("distance", a=[1, 2], b="Pipe")
check("a point needs three numbers", "three numbers" in e, e)
_, e = ask("wall_thickness", body="Cube", region=[0, 0, 0])
check("a region is a box of six numbers", "region is a box" in e, e)
_, e = ask("interference", a="Ball", b="Ball")
check("a body against itself is refused", "two different bodies" in e, e)
_, e = ask("wall_thickness", body="Cube", min_mm="thick")
check("a number that is not one is refused", "must be a number" in e, e)

# ═════════════════════════════════════════════════════════════════════════════
section("Reaching them: from a script, and from the pipeline's bridge")

scripted = ok("print(round(measure.wall_thickness('Pipe')['min_mm'], 3))\n"
              "print(round(measure.section('z=3', 'Ball')['area_mm2'], 3))\n"
              "print(measure.clearance('Ball', 'Pipe')['verdict'])")
check("a script can call them with no import, and they are read-only there too",
      scripted["status"] == "success"
      and scripted["stdout"].split() == ["2.0", "285.885", "clear"], scripted["stdout"])
described = K.request("describe")
check("the kernel lists `measure` among the names a script has",
      "measure" in described["globals"])
check("the harness's copy of that list agrees (a script calling it passes preflight)",
      "measure" in llm.KERNEL_SCRIPT_GLOBALS)

real_shared = kernel_client.shared
kernel_client.shared = lambda: K
try:
    answer = llm.measure("wall_thickness", body="Pipe")
    check("llm.measure: the bridge function returns the measurement itself",
          near(answer["min_mm"], 2.0) and "summary" in answer, answer.get("summary"))
    answer = llm.measure("clearance", a="Ball", b="Pipe", required_mm=3.0)
    check("  ...with its keyword arguments passed through",
          answer["verdict"] == "clear" and "meets" in answer, answer)
    try:
        llm.measure("wall_thickness", body="Nope")
        said = ""
    except llm.PipelineError as exc:
        said = str(exc)
    check("  ...and a refusal arrives as a PipelineError carrying the kernel's sentence",
          "no body named 'Nope'" in said and "KernelError" not in said, said)
finally:
    kernel_client.shared = real_shared

# ═════════════════════════════════════════════════════════════════════════════
section("A request names its design, as every other request does")

K.request("new_document", design="measure-one", label="one")
ok("add_body('Solo', Part.makeBox(10, 10, 10))", design="measure-one")
K.request("new_document", design="measure-two", label="two")
ok("add_body('Twin', Part.makeBox(30, 30, 30))", design="measure-two")


def ask_in(design, query, **args):
    reply = K.request("measure", query=query, args=args, design=design, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


one_seen, _ = ask_in("measure-one", "wall_thickness", body="Solo")
two_seen, _ = ask_in("measure-two", "wall_thickness", body="Twin")
check("a measurement is of the design it names: each reads its own part",
      one_seen and two_seen and near(one_seen["min_mm"], 10.0)
      and near(two_seen["min_mm"], 30.0), (one_seen and one_seen["min_mm"],
                                             two_seen and two_seen["min_mm"]))
_, e = ask_in("measure-two", "wall_thickness", body="Solo")
check("  ...and the other design's body is not there to be measured",
      "no body named 'Solo'" in e, e)

K.stop()
for took, script in SLOW:
    print(f"SLOW  {took:6.1f}s  {script}")
raise SystemExit(report(min_checks=88))
