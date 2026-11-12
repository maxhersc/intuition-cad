"""The faces of a mesh: what lets a user point at one (CANVAS.md, face selection).

A selected face has to reach the pipeline as something it can act on, and the
kernel is the only thing that knows what a face IS. So `mesh.scene` carries one
descriptor per face and the run of triangles that is that face's.

The part under test is the one a sketch was drawn of in the first live canvas
run: an 80 x 40 x 3 plate with TWO identical 8 mm holes. That is the case
that can fail. Two faces that agree on kind, radius, area, axis and concavity
are separated by their position alone, and a descriptor that dropped position —
or a numbering that depended on anything but the solid — would pass every
check that did not look at the second hole.

SKIPS when no kernel is installed.
"""
import json
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before fusion_actions is imported

from _harness import check, report, section

import face_origin
import fusion_actions
import rewind_edit

from _kernel_harness import K, TMP, SLOW, fresh, ok  # noqa: E402


def scene():
    path = TMP / "faces.json"
    K.request("mesh", path=str(path))
    return json.loads(path.read_text())


def only_body(name="Bracket"):
    found = [b for b in scene()["bodies"] if b["name"] == name]
    return found[0] if found else None


# ═════════════════════════════════════════════════════════════════════════════
section("A plate with two identical holes")

fresh()
ok("ops.extrude_rectangle(body_name='Bracket', length_mm=80.0, width_mm=40.0, "
   "height_mm=3.0)")
ok("ops.hole(body_name='Bracket', center_x_mm=-25.0, center_y_mm=0.0, "
   "dia_mm=8.0, more_centers_mm='25,0')")
part = only_body()
faces = part["faces"]
planes = [f for f in faces if f["kind"] == "plane"]
holes = [f for f in faces if f["kind"] == "cylinder"]

check("every face of the solid has a descriptor: 2 flats, 4 sides, 2 holes",
      len(faces) == 8 and len(planes) == 6 and len(holes) == 2,
      [f["kind"] for f in faces])
check("every descriptor says what it is, where and how big",
      all(f.get("area_mm2", 0) > 0 and len(f.get("centroid_mm", [])) == 3
          and len(f.get("bbox_mm", [])) == 6 for f in faces))

# The numbering and the triangles ------------------------------------------
tri_total = len(part["triangles"]) // 3
runs = [(f["first_triangle"], f["triangle_count"]) for f in faces]
check("the triangle runs are in order, touch, and start at zero",
      runs[0][0] == 0 and all(runs[i][0] + runs[i][1] == runs[i + 1][0]
                              for i in range(len(runs) - 1)), runs)
check("together they are every triangle of the body, once",
      sum(count for _, count in runs) == tri_total and all(c > 0 for _, c in runs),
      (sum(count for _, count in runs), tri_total))


def vertex_normal(face):
    """The normal the mesh gives the first vertex of the face's first triangle."""
    first = part["triangles"][face["first_triangle"] * 3]
    return part["normals"][first * 3:first * 3 + 3]


top = next(f for f in planes if f["normal"] == [0.0, 0.0, 1.0])
check("a face's triangles are really that face's: the top's shade as the top",
      all(abs(a - b) < 1e-3 for a, b in zip(vertex_normal(top), [0, 0, 1])),
      vertex_normal(top))
check("  ...for every flat face, whichever way it points",
      all(sum(a * b for a, b in zip(vertex_normal(f), f["normal"])) > 0.999
          for f in planes))

# The flats and the sides ---------------------------------------------------
bottom = next(f for f in planes if f["normal"] == [0.0, 0.0, -1.0])
check("the top is at 3 mm and the bottom at 0, each 80 x 40 less the holes",
      abs(top["centroid_mm"][2] - 3.0) < 1e-3 and abs(bottom["centroid_mm"][2]) < 1e-3
      and abs(top["area_mm2"] - (3200 - 2 * math.pi * 16)) < 0.05
      and abs(top["area_mm2"] - bottom["area_mm2"]) < 1e-6,
      (top["area_mm2"], bottom["area_mm2"]))
ends = [f for f in planes if abs(f["normal"][0]) == 1.0]
check("the two short ends are equal in size and told apart by which way they face",
      len(ends) == 2 and abs(ends[0]["area_mm2"] - ends[1]["area_mm2"]) < 1e-6
      and sorted(f["normal"][0] for f in ends) == [-1.0, 1.0]
      and sorted(round(f["centroid_mm"][0]) for f in ends) == [-40, 40])
check("the face areas add up to the solid's surface: 2 flats, 4 sides, 2 bores",
      abs(sum(f["area_mm2"] for f in faces)
          - (2 * (3200 - 2 * math.pi * 16) + 2 * 80 * 3 + 2 * 40 * 3
             + 2 * (2 * math.pi * 4 * 3))) < 0.05,
      sum(f["area_mm2"] for f in faces))

# THE SYMMETRIC CASE --------------------------------------------------------
one, two = sorted(holes, key=lambda f: f["centroid_mm"][0])
check("the two holes agree on everything but where they are: kind, radius, "
      "area, axis, concavity",
      one["radius_mm"] == two["radius_mm"] == 4.0
      and abs(one["area_mm2"] - two["area_mm2"]) < 1e-6
      and one["axis"] == two["axis"] and abs(one["axis"][2]) == 1.0
      and one["concave"] is True and two["concave"] is True,
      (one, two))
check("  ...and POSITION tells them apart: one at x = -25, the other at +25",
      abs(one["centroid_mm"][0] + 25) < 1e-3 and abs(two["centroid_mm"][0] - 25) < 1e-3
      and abs(one["centroid_mm"][1]) < 1e-3 and abs(two["centroid_mm"][1]) < 1e-3,
      (one["centroid_mm"], two["centroid_mm"]))
check("  ...down to the box each lies in, so an app can point at the right one",
      abs(one["bbox_mm"][0] + 29) < 0.01 and abs(one["bbox_mm"][3] + 21) < 0.01
      and abs(two["bbox_mm"][0] - 21) < 0.01 and abs(two["bbox_mm"][3] - 29) < 0.01,
      (one["bbox_mm"], two["bbox_mm"]))
check("each hole's axis passes through its centre, as a person would say it",
      abs(one["axis_point_mm"][0] + 25) < 1e-3 and abs(two["axis_point_mm"][0] - 25) < 1e-3)

check("only a flat face has a normal: a curved one has a new one at every point",
      all("normal" in f for f in planes) and not any("normal" in f for f in holes))
check("no coordinate is a negative zero",
      "-0.0" not in json.dumps(faces))

# Stable, so a selection survives a re-read of the same part ------------------
again = only_body()["faces"]
check("the same part gives the same faces in the same order, every time",
      again == faces)

# THE EDGES ------------------------------------------------------------------
section("Edges carry their own measurements")

lines_ = part["edges"]
infos = part["edge_info"]
check("every drawn edge has a descriptor, in the same order",
      len(infos) == len(lines_) and len(infos) > 0, (len(infos), len(lines_)))
kinds = [i["kind"] for i in infos]
circles = [i for i in infos if i["kind"] == "circle"]
straight = [i for i in infos if i["kind"] == "line"]
check("the plate has 12 straight edges and 4 circles (a rim top and bottom, "
      "for each hole)",
      len(straight) == 12 and len(circles) == 4, kinds)
check("a circle says its diameter's half exactly, not from the polyline",
      all(c["radius_mm"] == 4.0 and abs(c["length_mm"] - 2 * math.pi * 4) < 0.01
          for c in circles), circles)
check("  ...and where it is and which way it faces",
      sorted(round(c["centre_mm"][0]) for c in circles) == [-25, -25, 25, 25]
      and all(abs(c["axis"][2]) == 1.0 for c in circles), circles)
lengths = sorted(i["length_mm"] for i in straight)
check("the straight edges are the plate's own: 4 of 80, 4 of 40, 4 of 3",
      lengths == [3.0] * 4 + [40.0] * 4 + [80.0] * 4, lengths)
long = next(i for i in straight if i["length_mm"] == 80.0)
check("a straight edge says its two ends, in millimetres",
      len(long["start_mm"]) == 3 and len(long["end_mm"]) == 3
      and abs(abs(long["start_mm"][0] - long["end_mm"][0]) - 80.0) < 1e-3, long)
check("no edge descriptor holds a negative zero", "-0.0" not in json.dumps(infos))
check("the same part gives the same edges in the same order",
      only_body()["edge_info"] == infos)

# ═════════════════════════════════════════════════════════════════════════════
section("A bore and a corner round are told apart")

fresh()
ok("ops.extrude_rectangle(body_name='Block', length_mm=40.0, width_mm=30.0, "
   "height_mm=10.0, corner_r_mm=5.0)")
block = only_body("Block")["faces"]
corners = [f for f in block if f["kind"] == "cylinder"]
check("four rounded corners are four cylinders, none of them concave",
      len(corners) == 4 and all(f["concave"] is False and f["radius_mm"] == 5.0
                                for f in corners),
      [(f["kind"], f.get("concave")) for f in block])
check("  ...and each is at its own corner",
      sorted((round(f["centroid_mm"][0]), round(f["centroid_mm"][1]))
             for f in corners) in (
          [(-18, -13), (-18, 13), (18, -13), (18, 13)],
          [(-17, -12), (-17, 12), (17, -12), (17, 12)]),
      sorted(tuple(round(c) for c in f["centroid_mm"][:2]) for f in corners))

# ═════════════════════════════════════════════════════════════════════════════
section("Two bodies keep their own faces")

fresh()
ok("ops.extrude_rectangle(body_name='Left', length_mm=20.0, width_mm=20.0, "
   "height_mm=10.0, center_x_mm=-30.0)")
ok("ops.extrude_rectangle(body_name='Right', length_mm=20.0, width_mm=20.0, "
   "height_mm=10.0, center_x_mm=30.0)")
bodies = {b["name"]: b for b in scene()["bodies"]}
check("each body lists its own six faces, numbered from zero in its own list",
      all(len(bodies[n]["faces"]) == 6 and bodies[n]["faces"][0]["first_triangle"] == 0
          for n in ("Left", "Right")))
check("  ...the same face of each is the same size and apart by position",
      bodies["Left"]["faces"][0]["area_mm2"] == bodies["Right"]["faces"][0]["area_mm2"]
      and bodies["Left"]["faces"][0]["centroid_mm"][0]
      < bodies["Right"]["faces"][0]["centroid_mm"][0])

# ═════════════════════════════════════════════════════════════════════════════
section("Which action made each face — against the real kernel")

PLAN = {"parameters": [], "steps": ["1. [extrude_rectangle] 'P' 80 x 40 x 10, R4 corners",
                                    "2. [hole] 'P' two Ø8 holes at (-25, 0) and (25, 0)",
                                    "3. [cut_pocket] 'P' 20 x 10 x 4 at (0, 10)",
                                    "4. [extrude_rectangle] cut a 10 x 6 opening at (0, -10)"]}
RECIPE = [
    {"action": "extrude_rectangle", "plan_step": 1,
     "args": {"body_name": "P", "length_mm": 80, "width_mm": 40, "height_mm": 10,
              "corner_r_mm": 4}},
    {"action": "hole", "plan_step": 2,
     "args": {"body_name": "P", "center_x_mm": -25, "center_y_mm": 0, "dia_mm": 8,
              "more_centers_mm": "25,0"}},
    {"action": "cut_pocket", "plan_step": 3,
     "args": {"body_name": "P", "center_x_mm": 0, "center_y_mm": 10, "length_mm": 20,
              "width_mm": 10, "depth_mm": 4}},
    {"action": "extrude_rectangle", "plan_step": 4,
     "args": {"body_name": "P", "length_mm": 10, "width_mm": 6, "height_mm": 20,
              "center_y_mm": -10, "operation": "cut", "base_z_mm": -5}},
]


def replay(recipe):
    """Run *recipe*'s entries in a fresh kernel, as the harness replays them."""
    fresh()
    for entry in recipe:
        action = fusion_actions.get(entry["action"])
        reply = ok(fusion_actions.render(action, entry["args"]))
        assert reply["status"] == "success", (entry, reply["error"])


def pieces(body="P"):
    part = only_body(body)
    return [dict(f, body=body, index=i) for i, f in enumerate(part["faces"])]


replay(RECIPE)
every = pieces()
claimed = [(f, face_origin.origins(RECIPE, f)) for f in every]
check("every face of a part built from four actions is claimed by exactly one of them",
      len(every) == 21 and all(len(c) == 1 for _, c in claimed),
      [(f["kind"], [o.entry for o in c]) for f, c in claimed])
made = {}
for f, c in claimed:
    if c:
        made.setdefault(c[0].entry, []).append(f)
check("  ...1 made the block (4 corners, 4 sides, top, bottom), 2 the bores, 3 the pocket "
      "(floor and 4 walls), 4 the opening (4 walls)",
      {k: len(v) for k, v in made.items()} == {1: 10, 2: 2, 3: 5, 4: 4},
      {k: len(v) for k, v in made.items()})
bores = sorted(made.get(2, []), key=lambda f: f["centroid_mm"][0])
left, right = (face_origin.made_by(RECIPE, f) for f in bores)
check("THE TWO IDENTICAL BORES ARE ONE ACTION, AND EACH KNOWS WHICH CENTRE IT IS",
      left.entry == right.entry == 2 and (left.nth, right.nth) == (1, 2)
      and left.of == 2 and left.splittable, (left, right))

# THE WHOLE ROUTE: pick one bore, split it out, change its size, replay -----
rewound = rewind_edit.apply(RECIPE, PLAN, [
    {"change": "split", "entry": 2, "centre": right.nth, "set": {"dia_mm": 10}}])
check("the harness splits the picked centre out of the hole", not isinstance(rewound, str),
      rewound)
replay(rewound.recipe)
after = pieces()
holes = sorted((f for f in after if f["kind"] == "cylinder" and f.get("concave")
                and abs(f["axis"][2]) == 1.0 and f["bbox_mm"][2] < 0.01 and f["radius_mm"] < 6),
               key=lambda f: f["centroid_mm"][0])
check("replayed in the real kernel, ONLY the picked bore changed: -25 is still Ø8, +25 is Ø10",
      [(round(f["centroid_mm"][0]), f["radius_mm"] * 2) for f in holes]
      == [(-25, 8.0), (25, 10.0)], [(f["centroid_mm"][0], f["radius_mm"]) for f in holes])
check("  ...and the rest of the part is untouched: the same 21 faces, each still "
      "claimed by one action",
      len(after) == 21 and all(len(face_origin.origins(rewound.recipe, f)) == 1 for f in after),
      [(f["kind"], [o.entry for o in face_origin.origins(rewound.recipe, f)])
       for f in after if len(face_origin.origins(rewound.recipe, f)) != 1])
again = [face_origin.made_by(rewound.recipe, f) for f in holes]
check("  ...and after the split each bore is its own action, so a second pick is exact",
      all(again) and again[0].entry != again[1].entry and all(o.of == 1 for o in again), again)

K.stop()
for took, script in SLOW:
    print(f"SLOW  {took:6.1f}s  {script}")
raise SystemExit(report(min_checks=26))
