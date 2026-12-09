"""The arm-payload acceptance sheet: an arm that holds a weight, asked the way
a person asks, and the statics the scorer does itself.

`benchmark/briefs.py` holds the brief, `benchmark/sheets/arm-payload.json` the
sheet. Where the `robot-arm` sheets measure the machine's SHAPE, this one
measures what it can DO: the torque each horizontal joint holds with 50 g at
the tip (arithmetic in `benchmark/measure.py`: every body's weight at its exact
centre of mass, the lever to each joint's axis, `axis . sum(r x F)`), whether
the arm tips over (the centre of mass of everything against the base's
footprint) and whether the exported pose is straight out. Pinned, each check
broken on purpose:

* the sheet loads through the REAL scorer, asks for its nine items, and every
  number in it is the brief's or the sheet's own, named in `sources`; the brief
  has no coordinate and no internal dimension; it asks nothing about HOW the arm
  is built (2026-12-04: parallel axes, a servo on each axis and a 1.2 mm wall
  were dropped, none being in the brief), and its figures (weight, torque
  margin, tipping margin) are reported and judged by no limit;
* the pure helpers (the hull, the signed margin, the line through a box, the
  torque terms) need no FreeCAD and are checked first, against worked numbers;
* with FreeCAD (SKIPS otherwise): a hand-made arm (`_arm_payload_fixture.py`)
  passes all nine items, and the shoulder's torque and the centre of mass
  equal the figures worked here by hand from the fixture's own dimensions; each
  of 9 variants fails the item that names what was broken (inherent cascades
  are named below), and the four built another way (a rolling elbow, a
  shoulder off its servo, thin walls, a longer reach) pass every item; a sheet tightened on one number fails the good arm on that
  item only; an input that is missing, or a body whose weight would be left out,
  is `could_not_measure`, never a pass or a fail.
"""
import copy
import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

from benchmark import briefs, measure, scorer

SHEET_PATH = ROOT / "benchmark" / "sheets" / "arm-payload.json"

# ═════════════════════════════════════════════════════════════════════════════
section("The sheet loads through the real scorer")

sheet = scorer.load_sheet(SHEET_PATH)
items = sheet["items"]
IDS = [i["id"] for i in items]
ITEM = {i["id"]: i for i in items}
BRIEF = briefs.BRIEFS["arm-payload"]
check("the brief is named arm-payload, like the sheet's file and the brief's key",
      sheet["brief"] == "arm-payload" == SHEET_PATH.stem and "arm-payload" in briefs.BRIEFS)
check("nine items, up to 16 allowed, and the note and sources are written down",
      len(items) == 9 and sheet["max_items"] == 16 and sheet["note"]
      and set(sheet["sources"]) == {"brief", "servo", "reach", "straight-out", "sweeps"},
      len(items))
check("the items, in the order a person reads the brief",
      IDS == ["joint-chain", "base-turns", "reach", "straight-out", "servos",
              "no-collision", "holds-payload", "no-tipping", "no-overlap"], IDS)
check("each is scored as the plan says",
      [f"{i['kind']}/{i['of']}" for i in items]
      == ["count/joints", "position/joint_orientation",
          "size/reach_distance", "position/arm_level", "count/servos",
          "motion/sweep", "motion/static_torque",
          "position/balance", "interference/pairwise"])
check("nothing on the sheet asks HOW the arm is built: no parallel axes, no servo on an axis, "
      "no wall the brief does not state",
      not {"joint_axes_alike", "servo_on_axis", "min"} & {i["of"] for i in items}
      and "wall" not in {i["kind"] for i in items})
FIG = {f["name"]: f for f in sheet["figures"]}
check("three figures, each read off an item's measurement and judged by no limit: the weight "
      "(lower is better), the smallest torque margin and the tipping margin (higher)",
      list(FIG) == ["mass_g", "torque_margin_nm", "tip_margin_mm"]
      and [FIG[n]["better"] for n in FIG] == ["lower", "higher", "higher"]
      and FIG["torque_margin_nm"]["item"] == "holds-payload"
      and FIG["mass_g"]["item"] == FIG["tip_margin_mm"]["item"] == "no-tipping")
check("nothing is in a named frame, and no item is blocked or for a person",
      "frame" not in sheet and "bodies" not in sheet
      and all("blocked" not in i and i["kind"] != "visual" for i in items))

section("The brief is a person's, and every number is the brief's or the sheet's own")
check("the brief states the reach, the payload, the servos' rating and weight and the "
      "PLA's density, and no coordinate, axis or direction",
      "at least 180 mm" in BRIEF and "50 g" in BRIEF and "90° each way" in BRIEF and "0.15 N·m" in BRIEF
      and "9 g" in BRIEF and "1.24 g/cm³" in BRIEF and "23 × 12.2 × 29 mm" in BRIEF
      and not re.search(r"\b(x|y|z|axis|axes|coordinate|origin|\+X)\b", BRIEF, re.I)
      and "\n" not in BRIEF and BRIEF.startswith("A desktop robot arm"), BRIEF)
check("the payload, density, servo weight and rating in the statics are the brief's "
      "(one value each, the same in the torque and the balance items)",
      ITEM["holds-payload"]["payload_g"] == ITEM["no-tipping"]["payload_g"] == 50
      and ITEM["holds-payload"]["density_g_cm3"] == ITEM["no-tipping"]["density_g_cm3"] == 1.24
      and ITEM["holds-payload"]["servo_g"] == ITEM["no-tipping"]["servo_g"] == 9
      and ITEM["holds-payload"]["rating_nm"] == 0.15)
SERVO = ("box_mm", "tol_mm", "volume_mm3", "volume_tol")
check("every item that finds a servo states the same stand-in",
      all({k: ITEM[i][k] for k in SERVO} == {k: ITEM["servos"][k] for k in SERVO}
          for i in ("holds-payload", "no-tipping")))
_want, _tol = sorted(ITEM["servos"]["box_mm"]), ITEM["servos"]["tol_mm"]
check("...and it is the SG90's 23 x 12.2 x 29 mm block, to a tolerance that also takes the "
      "shaft (29 + 4 = 33 mm): a plain block and one with a shaft both match, by box and volume",
      all(all(abs(a - b) <= _tol for a, b in zip(dims, _want)) and
          abs(vol - ITEM["servos"]["volume_mm3"]) <= ITEM["servos"]["volume_tol"] * ITEM["servos"]["volume_mm3"]
          for dims, vol in (((12.2, 23, 29), 23 * 12.2 * 29),
                            ((12.2, 23, 33), 23 * 12.2 * 29 + math.pi * 2.5 ** 2 * 4))))
sg90 = json.loads((ROOT / "parts" / "motion" / "towerpro-sg90.json").read_text())["params"]
check("the block is the part library's own SG90 dimensions",
      (sg90["listed_length"]["value"], sg90["listed_width"]["value"],
       sg90["listed_height"]["value"]) == (23, 12.2, 29))
check("reach at least 180 mm, with no maximum (the brief's), straight out within 10 degrees",
      ITEM["reach"]["min_mm"] == 180 and "max_mm" not in ITEM["reach"]
      and ITEM["straight-out"]["max_deg"] == 10)
check("the base turns 90 degrees each way, the shoulder and elbow 90 degrees each and "
      "together, in 5 degree steps (the brief's numbers)",
      ITEM["no-collision"]["sweeps"] == [{"joint": 1, "both_ways_deg": 90}]
      + [{"joint": n, "either_way_deg": 90} for n in (2, 3)]
      and ITEM["no-collision"]["combined"] == [{"joint": 2, "deg": 90}, {"joint": 3, "deg": 90}]
      and ITEM["no-collision"]["step_deg"] == 5)
check("the old robot-arm briefs and sheets are untouched",
      "TowerPro SG90 micro servo" in briefs.BRIEFS["robot-arm"]
      and scorer.load_sheet(ROOT / "benchmark" / "sheets" / "robot-arm.json")["max_items"] == 16)

# ═════════════════════════════════════════════════════════════════════════════
section("The validator refuses a malformed new item")


def broken(item_id, **change):
    s = copy.deepcopy(sheet)
    next(i for i in s["items"] if i["id"] == item_id).update(change)
    return scorer.validate(s)


def without(item_id, *keys):
    s = copy.deepcopy(sheet)
    item = next(i for i in s["items"] if i["id"] == item_id)
    for k in keys:
        del item[k]
    return scorer.validate(s)


check("the sheet itself validates", scorer.validate(sheet) == [])
check("the torque item needs a payload, a density, a servo weight and a rating",
      all(any(k in p for p in without("holds-payload", k))
          for k in ("payload_g", "density_g_cm3", "servo_g", "rating_nm")))
check("a base axis is Z or horizontal, nothing else",
      any("axis" in p for p in broken("base-turns", axis="X"))
      and not broken("base-turns", axis="horizontal"))
check("the level item needs its three joints and an angle",
      all(any(k in p for p in without("straight-out", k))
          for k in ("base_joint", "shoulder_joint", "to_joint", "max_deg")))
check("a joint list of the torque item is two or more joint numbers",
      any("joints" in p for p in broken("holds-payload", joints=[2]))
      and not broken("holds-payload", joints=[2, 3]))
check("the balance item takes a margin and a foot band, as numbers",
      any("min_margin_mm" in p for p in broken("no-tipping", min_margin_mm="0"))
      and any("foot_band_mm" in p for p in broken("no-tipping", foot_band_mm=[1])))
check("an item with an unknown field is refused",
      any("unknown fields" in p for p in broken("reach", ceiling_mm=5)))


def bad_figure(**change):
    s = copy.deepcopy(sheet)
    s["figures"][0].update(change)
    return scorer.validate(s)


check("a figure must read an item the sheet has, say which way is better, and say what it is",
      any("lacks" in p for p in bad_figure(item="wall"))
      and any("better" in p for p in bad_figure(better="more"))
      and any("says" in p for p in bad_figure(says=""))
      and any("reduce" in p for p in bad_figure(reduce="mean"))
      and any("unknown fields" in p for p in bad_figure(limit=5)))
check("the figures are read without FreeCAD: a path into a list takes its smallest, a missing "
      "measurement is None, never 0",
      scorer.figures(sheet, [
          {"id": "no-tipping", "measured": {"total_g": 270.6, "margin_mm": 39.4}},
          {"id": "holds-payload", "measured": {"joints": [{"margin_nm": 0.056}, {"margin_nm": 0.116}]}}])
      == {"mass_g": 270.6, "torque_margin_nm": 0.056, "tip_margin_mm": 39.4}
      and scorer.figures(sheet, [{"id": "no-tipping", "measured": {}}])
      == {"mass_g": None, "torque_margin_nm": None, "tip_margin_mm": None})

# ═════════════════════════════════════════════════════════════════════════════
section("The pure helpers (no FreeCAD), against worked numbers")

square = [(0, 0), (10, 0), (10, 10), (0, 10), (5, 5), (3, 7), (10, 5)]
hull = measure.convex_hull(square)
check("the hull of a square with points inside and on its edge is its four corners, "
      "counter-clockwise", sorted(hull) == [(0, 0), (0, 10), (10, 0), (10, 10)]
      and len(hull) == 4 and hull[0] == (0, 0) and hull[1] == (10, 0), hull)
check("the margin is the distance to the nearest edge: 5 from the middle, 2 from near a side",
      abs(measure.hull_margin((5, 5), hull) - 5.0) < 1e-9
      and abs(measure.hull_margin((8, 5), hull) - 2.0) < 1e-9)
check("a point outside has a negative margin, and one on the edge is zero",
      measure.hull_margin((13, 5), hull) < -2.9 and measure.hull_margin((10, 5), hull) == 0.0
      and measure.hull_margin((5, -4), hull) < 0)
try:
    measure.hull_margin((0, 0), [(0, 0), (1, 1)])
    refused = False
except measure.CouldNotMeasure:
    refused = True
check("a footprint of two points is could-not-measure, not a margin", refused)
check("a line through a box: along Y through its middle meets it, 3 mm to one side "
      "only with a pad",
      measure.line_crosses_box((5, -50, 5), (0, 1, 0), (0, 0, 0), (10, 10, 10))
      and not measure.line_crosses_box((13, -50, 5), (0, 1, 0), (0, 0, 0), (10, 10, 10))
      and measure.line_crosses_box((13, -50, 5), (0, 1, 0), (0, 0, 0), (10, 10, 10), pad=3.5)
      and not measure.line_crosses_box((5, -50, 14), (0, 1, 0), (0, 0, 0), (10, 10, 10), pad=3.5))
check("a slanted line through a box corner",
      measure.line_crosses_box((-5, -5, 5), (1, 1, 0), (0, 0, 0), (10, 10, 10))
      and not measure.line_crosses_box((-5, 20, 5), (1, 1, 0), (0, 0, 0), (10, 10, 10)))
terms, total = measure.static_terms(
    (25, 0, 55), (0, 1, 0), [("a", 5.0, (73, 8, 55)), ("b", 9.0, (118.5, 15, 63))],
    ("payload", 50.0, (185, 24, 63)))
hand = 9.81e-3 * (5.0 * 0.048 + 9.0 * 0.0935 + 50.0 * 0.160)
check("the torque about a horizontal Y axis is each weight x g x its horizontal lever in X: "
      "(5 g at 48 mm + 9 g at 93.5 + 50 g at 160) x 9.81e-3 = 0.0932 N.m, with each term kept",
      abs(total - hand) < 1e-9 and [t["lever_mm"] for t in terms] == [48.0, 93.5, 160.0]
      and abs(terms[2]["torque_nm"] - 0.07848) < 1e-9, (total, hand))
t_x, tot_x = measure.static_terms((0, 30, 0), (1, 0, 0), [("m", 10.0, (5, 80, 9))])
check("about an X axis the lever is the offset in Y, and its sign is the other way "
      "round: a weight in front (+Y) turns it the opposite way from one behind",
      abs(tot_x + 10.0 * 1e-3 * 9.81 * 0.050) < 1e-12 and t_x[0]["lever_mm"] == -50.0)
check("a weight straight above the axis holds nothing, and one on the other side "
      "cancels its twin",
      measure.static_terms((0, 0, 0), (0, 1, 0), [("m", 9.0, (0, 5, 99))])[1] == 0.0
      and abs(measure.static_terms((0, 0, 0), (0, 1, 0), [("l", 5.0, (-30, 0, 0)),
                                                          ("r", 5.0, (30, 0, 0))])[1]) < 1e-12)

# ═════════════════════════════════════════════════════════════════════════════
import kernel_client  # noqa: E402

FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with — " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=29))

TMP = Path(tempfile.mkdtemp(prefix="athena-payload-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_arm_payload_fixture.py")],
               env=env, capture_output=True, timeout=600, cwd=str(TMP))
RUNS = {p.name: p for p in FIX.iterdir() if (p / "part.step").is_file()}


def run_machine(name):
    return {"joints": RUNS[name] / "joints.json", "state": RUNS[name] / "state.json"}


section("The fixtures were built")
check("a good arm and 13 variants, each a run folder",
      len(RUNS) == 14 and "arm_good" in RUNS
      and all((p / "joints.json").is_file() and (p / "state.json").is_file()
              for p in RUNS.values()), sorted(RUNS))

section("The hand-made arm passes all nine items")
good = scorer.score_run(sheet, RUNS["arm_good"])
got = {r["id"]: r for r in good["items"]}
check("every item passes and the sheet is a pass",
      good["pass"] and good["passed"] == 9 == good["measured_items"], good["passed"])
check("the chain is base, link 1, link 2, link 3, and the tip is 186.7 mm out and level",
      got["joint-chain"]["measured"]["chain"] == ["Base -> Link1", "Link1 -> Link2", "Link2 -> Link3"]
      and abs(got["reach"]["measured"]["reach_mm"] - math.hypot(185, 24.8)) < 0.01
      and abs(got["straight-out"]["measured"]["slope_deg"]) < 1.0, got["reach"]["measured"])
check("three servo blocks", got["servos"]["measured"]["servos"] == 3)

section("The statics equal the figures worked by hand from the fixture's dimensions")
RHO, G = 1.24, 9.81
# volumes in mm3 from the fixture's boxes, weights in g (1 cm3 = 1000 mm3)
w_link2 = 114 * 3 * 12 / 1000 * RHO          # x 16..130, y 6.3..9.3, z 49..61
w_link3 = 77 * 3 * 13 / 1000 * RHO           # x 108..185, y 21.8..24.8, z 57..70
w_link1 = 60 * 28 * 3 / 1000 * RHO
w_base = 200 * 90 * 8 / 1000 * RHO
shoulder = G * 1e-6 * (w_link2 * (73 - 25) + 9 * (118.5 - 25) + w_link3 * (146.5 - 25)
                       + 50 * (185 - 25))
elbow = G * 1e-6 * (w_link3 * (146.5 - 118.5) + 50 * (185 - 118.5))
joints_rep = {j["joint"]: j for j in got["holds-payload"]["measured"]["joints"]}
check("the shoulder holds 0.0936 N.m: Link2 5.09 g at 48 mm, servo C 9 g at 93.5, "
      "Link3 3.72 g at 121.5, 50 g at 160",
      abs(joints_rep["shoulder"]["torque_nm"] - shoulder) < 2e-5 and 0.0935 < shoulder < 0.0937,
      (joints_rep["shoulder"]["torque_nm"], shoulder))
check("the elbow holds 0.0336 N.m: Link3 at 28 mm, 50 g at 66.5",
      abs(joints_rep["elbow"]["torque_nm"] - elbow) < 2e-5, (joints_rep["elbow"], elbow))
terms = {t["body"]: t for t in joints_rep["shoulder"]["terms"]}
check("every term is listed with its weight, its lever and how it was weighed: the "
      "servo at the brief's 9 g, the printed parts at volume x density, the payload",
      set(terms) == {"Link2Body", "ServoElbow", "Link3Body", "payload"}
      and terms["ServoElbow"]["grams"] == 9 and terms["ServoElbow"]["how"] == "servo"
      and abs(terms["Link2Body"]["grams"] - w_link2) < 1e-3
      and terms["Link2Body"]["how"] == "volume x density"
      and terms["payload"]["lever_mm"] == 160.0 and terms["Link3Body"]["lever_mm"] == 121.5,
      terms)
check("the margin is what is left of 0.15: 0.056 at the shoulder",
      abs(joints_rep["shoulder"]["margin_nm"] - (0.15 - shoulder)) < 2e-5
      and joints_rep["shoulder"]["rating_nm"] == 0.15)
masses = [(w_base, 40.0), (9, 5.5), (w_link1, 16.0), (9, 25.5), (w_link2, 73.0), (9, 118.5),
          (w_link3, 146.5), (50, 185.0)]
com_x = sum(m * x for m, x in masses) / sum(m for m, _ in masses)
bal = got["no-tipping"]["measured"]
check("the centre of mass is 69.3 mm out, in a 270.6 g machine, inside the plate by "
      "its shortest edge (the 70 mm to its -60 side / the 70.7 mm to its +140 side)",
      abs(bal["com_mm"][0] - com_x) < 0.06 and abs(bal["total_g"] - sum(m for m, _ in masses)) < 0.1
      and bal["foot_corners"] == 4 and 39.0 < bal["margin_mm"] < 39.6, (bal, com_x))
check("its figures are those same numbers: the weight with the payload, what is left of 0.15 "
      "at the shoulder, and the tipping margin",
      good["figures"] == {"mass_g": bal["total_g"],
                          "torque_margin_nm": joints_rep["shoulder"]["margin_nm"],
                          "tip_margin_mm": bal["margin_mm"]}, good["figures"])

section("Each variant fails the item that names what was broken")
#: variant -> the items it must fail. Two cascades are inherent: a missing
#: servo is also a joint with no servo, and a base joint turned about a
#: horizontal axis is also a base that collides turning (and the four items that
#: measure from a vertical base axis then cannot be measured: checked below).
BROKEN = {
    "arm_short": ["reach"],
    "arm_two_servos": ["servos"],
    "arm_slider": ["joint-chain"],
    "arm_base_horizontal": ["base-turns", "no-collision"],
    "arm_heavy": ["holds-payload"],
    "arm_tips": ["no-tipping"],
    "arm_bent": ["straight-out", "reach"],
    "arm_posts": ["no-collision"],
    "arm_boss": ["no-overlap"],
}
#: Built another way than the dropped items asked (2026-12-04): an elbow that
#: rolls about X instead of turning parallel to the shoulder, a shoulder axis
#: 20 mm off its servo, 0.8 mm walls. Each still does what the brief asks.
ANOTHER_WAY = ["arm_roll", "arm_axis_off", "arm_thin", "arm_long"]
scored = scorer.score_many([(sheet, RUNS[v] / "part.step", None, run_machine(v))
                            for v in [*BROKEN, *ANOTHER_WAY]])
SCORED = dict(zip([*BROKEN, *ANOTHER_WAY], scored))
for variant, ids in BROKEN.items():
    res = {r["id"]: r["result"] for r in SCORED[variant]["items"]}
    failed = sorted(k for k, v in res.items() if v == "fail")
    unmeasured = sorted(k for k, v in res.items() if v == "could_not_measure")
    want_unmeasured = (["holds-payload", "no-tipping", "reach", "straight-out"]
                       if variant == "arm_base_horizontal" else [])
    check(f"{variant}: fails {ids} and nothing else"
          + (f", and {want_unmeasured} cannot be measured" if want_unmeasured else
             ", and nothing is unmeasured"),
          failed == sorted(ids) and unmeasured == want_unmeasured, res)
    check(f"{variant}: the sheet is not a pass", SCORED[variant]["pass"] is False)
for variant in ANOTHER_WAY:
    check(f"{variant}: built another way, it passes every item",
          SCORED[variant]["pass"] is True and SCORED[variant]["passed"] == 9,
          {r["id"]: r["result"] for r in SCORED[variant]["items"]})


def item_of(variant, item_id):
    return next(r for r in SCORED[variant]["items"] if r["id"] == item_id)


check("a 155 mm arm reaches 157, said with the limit; a 215 mm one reaches 216.4, which the "
      "brief allows (at least 180)",
      "157.0 mm" in item_of("arm_short", "reach")["why"] and "under 180" in item_of("arm_short", "reach")["why"]
      and abs(item_of("arm_long", "reach")["measured"]["reach_mm"] - 216.4) < 0.1)
check("the long arm still holds the weight and does not tip",
      item_of("arm_long", "holds-payload")["result"] == "pass"
      and item_of("arm_long", "no-tipping")["result"] == "pass"
      and item_of("arm_short", "holds-payload")["result"] == "pass")
heavy = item_of("arm_heavy", "holds-payload")
check("a 45 mm slab on the end puts 0.1557 N.m on the shoulder, over the 0.15, and the "
      "report names the joint; the elbow still holds",
      "shoulder must hold 0.1557" in heavy["why"]
      and [j["joint"] for j in heavy["measured"]["joints"] if j["margin_nm"] < 0] == ["shoulder"],
      heavy["why"])
check("a 60 mm base puts the centre of mass 60.9 mm outside its footprint, and nothing "
      "else about the arm changes",
      "outside the base's footprint" in item_of("arm_tips", "no-tipping")["why"]
      and item_of("arm_tips", "no-tipping")["measured"]["margin_mm"] < -60
      and item_of("arm_tips", "holds-payload")["result"] == "pass")
check("an arm raised 35 degrees at the elbow is 15 degrees off level, its tip drawn in under "
      "the 180 mm (a cascade: bent, it reaches less), and it still holds (its tip is higher, "
      "so it is lighter at the shoulder)",
      "+15.0 deg" in item_of("arm_bent", "straight-out")["why"]
      and "under 180" in item_of("arm_bent", "reach")["why"]
      and item_of("arm_bent", "holds-payload")["result"] == "pass")
check("an elbow rolling about X hits nothing and holds",
      item_of("arm_roll", "no-collision")["result"] == "pass"
      and item_of("arm_roll", "holds-payload")["result"] == "pass")
hit = item_of("arm_posts", "no-collision")["measured"]["first_collision"]
check("two posts on the base stop the base joint at 25 degrees: the report names the joint, "
      "the angle and the parts",
      hit["joint"] == "base" and abs(hit["angle_deg"]) in (25.0, 30.0)
      and sorted(hit["parts"]) == ["Base", "Link1"], hit)
check("a boss through servo B is a 1740 mm3 overlap that is NOT a new collision "
      "(both turn together), so no-collision passes",
      "1740.0" in item_of("arm_boss", "no-overlap")["why"]
      and item_of("arm_boss", "no-collision")["result"] == "pass")
check("a base joint about a horizontal axis says so, and the items that measure from a "
      "vertical base axis say why they cannot",
      "not the vertical" in item_of("arm_base_horizontal", "base-turns")["why"]
      and "vertical axis" in item_of("arm_base_horizontal", "holds-payload")["why"])
check("a shoulder axis 20 mm above its servo does not change the torque (a lever is horizontal)",
      abs(item_of("arm_axis_off", "holds-payload")["measured"]["joints"][0]["torque_nm"]
              - shoulder) < 2e-5)

section("The numbers that are the sheet's own do bite")
alone = {k: v for k, v in sheet.items() if k not in ("items", "figures")}
STEP = RUNS["arm_good"] / "part.step"


def one_item(item_id, **change):
    s = dict(alone, items=[dict(ITEM[item_id], **change)])
    return scorer.score(s, STEP, **run_machine("arm_good"))["items"][0]


tight = one_item("holds-payload", rating_nm=0.09)
check("a servo given 0.09 N.m fails the shoulder (0.0936) and not the elbow (0.0336)",
      tight["result"] == "fail" and "shoulder must hold" in tight["why"]
      and "elbow must hold" not in tight["why"], tight["why"])
check("0.0937 holds it", one_item("holds-payload", rating_nm=0.0937)["result"] == "pass")
light = one_item("holds-payload", payload_g=0)
check("with no payload the shoulder holds 0.0151 N.m (the arm's own weight: the payload is "
      "the term that matters)",
      abs(light["measured"]["joints"][0]["torque_nm"] - (shoulder - G * 1e-6 * 50 * 160)) < 2e-5
      and light["measured"]["joints"][0]["torque_nm"] < 0.02, light["measured"]["joints"][0])
bare = one_item("holds-payload", servo_g=0)
check("a weightless servo drops 0.0083 N.m (servo C at 93.5 mm) off the shoulder",
      abs(bare["measured"]["joints"][0]["torque_nm"]
          - (shoulder - G * 1e-6 * 9 * 93.5)) < 2e-5)
dense = one_item("holds-payload", density_g_cm3=12.0)
check("a denser material is heavier: 12 g/cm3 puts the shoulder over the rating",
      dense["result"] == "fail")
only_elbow = one_item("holds-payload", joints=[3, 2])
check("a joint list picks the joints it names", [j["joint"] for j in
                                                only_elbow["measured"]["joints"]] == ["elbow", "shoulder"])
safe = one_item("no-tipping", min_margin_mm=45)
check("a 45 mm margin fails the arm that is 39.4 mm inside the edge, and says so",
      safe["result"] == "fail" and "39." in safe["why"] and "under 45" in safe["why"], safe["why"])
level = one_item("straight-out", max_deg=0.5)
check("a 0.5 degree level fails a tip 0.7 degrees up", level["result"] == "fail")
short_run = one_item("reach", min_mm=190)
check("a 190 mm reach fails the 186.7 mm arm", short_run["result"] == "fail"
      and "186.7" in short_run["why"])

section("A missing input is could_not_measure, never a fail")
JOINT_ITEMS = ["joint-chain", "base-turns", "reach", "straight-out",
               "no-collision", "holds-payload", "no-tipping"]
r = scorer.score(sheet, STEP)
v = {i["id"]: i["result"] for i in r["items"]}
check("with no joints.json the seven items that read the joints are could_not_measure and "
      "the two that need none are scored as before",
      all(v[k] == "could_not_measure" for k in JOINT_ITEMS)
      and all(v[k] == "pass" for k in ("servos", "no-overlap")), v)
check("...so the sheet is not a pass and nothing was called a fail",
      r["pass"] is False and "fail" not in v.values() and r["could_not_measure"] == 7)
check("...and the figures they would give are None, not 0",
      r["figures"] == {"mass_g": None, "torque_margin_nm": None, "tip_margin_mm": None}, r["figures"])
v = {i["id"]: i["result"] for i in scorer.score(
    sheet, STEP, joints=RUNS["arm_good"] / "joints.json")["items"]}
check("joints without a state.json: the items that weigh or move bodies cannot be measured",
      v["holds-payload"] == v["no-tipping"] == v["no-collision"] == "could_not_measure"
      and "fail" not in v.values(), v)
state = json.loads((RUNS["arm_good"] / "state.json").read_text())
dropped = dict(state, bodies=[b for b in state["bodies"] if b["name"] != "Link3Body"])
r = scorer.score(sheet, STEP, joints=RUNS["arm_good"] / "joints.json", state=dropped)
by = {i["id"]: i for i in r["items"]}
check("a state that leaves a body out is could_not_measure for the weight, naming why: "
      "the STEP has seven solids and six are matched, so the arm is NOT scored lighter",
      by["holds-payload"]["result"] == by["no-tipping"]["result"] == "could_not_measure"
      and "left out" in by["holds-payload"]["why"], by["holds-payload"]["why"])
jd = json.loads((RUNS["arm_good"] / "joints.json").read_text())
jd["parts"][3]["bodies"] = []
r = scorer.score(sheet, STEP, joints=jd, state=RUNS["arm_good"] / "state.json")
by = {i["id"]: i for i in r["items"]}
check("a body that is in no part (so its weight cannot be placed) is could_not_measure too",
      by["holds-payload"]["result"] == "could_not_measure"
      and "no part" in by["holds-payload"]["why"], by["holds-payload"]["why"])
sheet_framed = dict(sheet, frame=["longest", "middle", "shortest"])
r = scorer.score(sheet_framed, STEP, **run_machine("arm_good"))
check("a sheet that turns the part into a frame cannot read world-coordinate joints",
      {i["id"]: i["result"] for i in r["items"]}["holds-payload"] == "could_not_measure")

section("The command line scores a run folder")
code = subprocess.run(["python3", "-m", "benchmark.scorer", str(SHEET_PATH), "--run",
                       str(RUNS["arm_heavy"])], capture_output=True, text=True,
                      cwd=str(ROOT), timeout=600)
check("--run DIR scores the heavy arm, exits 1 and names the item and the joint",
      code.returncode == 1 and "FAIL  holds-payload" in code.stdout
      and "shoulder must hold 0.1557" in code.stdout and "8/9" in code.stdout
      and "figures (compared, not judged)" in code.stdout, code.stdout[:300])

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=90))
