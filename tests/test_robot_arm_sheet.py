"""The robot-arm acceptance sheet, and the scorer's joint-based measurements.

`benchmark/briefs.py` holds the brief, `benchmark/sheets/robot-arm.json` the
sheet, and a run folder's `joints.json` (with `state.json`, which finds each
body among the STEP's solids) is the new input the sheet's machine items read.
Three things are pinned, and each check was broken on purpose (the mutation is
named in the commit that added it):

* the sheet loads through the REAL scorer, names its brief, asks for its ten
  items in order, and every number in it is the brief's or the SG90's own
  (read off `parts/motion/towerpro-sg90.json`); the brief texts in
  `benchmark/briefs.py` still equal their sources;
* the pure helpers (body matching, the chain, the axis, the bed) and the
  validator's refusals need no FreeCAD and are checked first;
* with FreeCAD (SKIPS otherwise): a hand-made arm (`_robot_arm_fixture.py`)
  passes all ten items, and each of 11 variants, built to break one thing,
  fails the item that names it and no other (two cascades are inherent and
  named below). An item whose input is missing (no `joints.json`, no
  `state.json`, no joints, joints that are no chain) is `could_not_measure`
  with the reason and never a fail.
"""
import copy
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import baseline_run
from benchmark import briefs, measure, scorer

SHEET_PATH = ROOT / "benchmark" / "sheets" / "robot-arm.json"

# ═════════════════════════════════════════════════════════════════════════════
section("The sheet loads through the real scorer")

sheet = scorer.load_sheet(SHEET_PATH)
items = sheet["items"]
IDS = [i["id"] for i in items]
ITEM = {i["id"]: i for i in items}
check("the brief is named robot-arm, like the sheet's file and the brief's key",
      sheet["brief"] == "robot-arm" == SHEET_PATH.stem and "robot-arm" in briefs.BRIEFS)
check("ten items, up to 16 allowed, and the note and sources are written down",
      len(items) == 10 and sheet["max_items"] == 16
      and sheet["note"] and set(sheet["sources"]) >= {"servo", "shaft", "numbers"}, len(items))
check("the ten items, in the brief's order",
      IDS == ["joint-chain", "base-axis", "arm-axes", "reach", "servos",
              "servo-drives-joint", "no-collision", "rest-interference", "wall",
              "print-bed"], IDS)
check("each is scored as the plan says",
      [f"{i['kind']}/{i['of']}" for i in items]
      == ["count/joints", "position/joint_axis", "position/joint_axes_alike",
          "size/reach", "count/servos", "position/servo_axes", "motion/sweep",
          "interference/pairwise", "wall/min", "size/envelope"])
check("nothing is in a named frame: joints are in world coordinates",
      "frame" not in sheet and "bodies" not in sheet and "refs" not in sheet)
check("no item is blocked or visual (the brief gives every number)",
      all("blocked" not in i and i["kind"] != "visual" for i in items))

section("Every number is the brief's, or the SG90's own")
BRIEF = briefs.BRIEFS["robot-arm"]
sg90 = json.loads((ROOT / "parts" / "motion" / "towerpro-sg90.json").read_text())["params"]
length, width, height = (sg90[k]["value"] for k in
                         ("listed_length", "listed_width", "listed_height"))
check("the stand-in's block is the SG90's 23 x 12.2 x 29 mm",
      (length, width, height) == (23, 12.2, 29) and "23 × 12.2 × 29 mm" in BRIEF)
shaft_r, shaft_l = 5 / 2, 4
nominal = length * width * height + math.pi * shaft_r ** 2 * shaft_l
check("the servo item's box is the block plus the 4 mm shaft: 23 x 12.2 x 33",
      ITEM["servos"]["box_mm"] == [length, width, height + shaft_l])
check("...its volume is the block plus the shaft, to the 0.1 mm3 the sheet states",
      abs(ITEM["servos"]["volume_mm3"] - nominal) < 0.05, nominal)
check("the two servo items state the same stand-in",
      {k: ITEM["servos"][k] for k in ("box_mm", "tol_mm", "volume_mm3", "volume_tol")}
      == {k: ITEM["servo-drives-joint"][k] for k in
          ("box_mm", "tol_mm", "volume_mm3", "volume_tol")})
check("the tolerances are the plan's: 0.6 mm box, 4 % volume, a 5 +- 0.2 mm shaft, "
      "0.6 mm axis",
      ITEM["servos"]["tol_mm"] == 0.6 and ITEM["servos"]["volume_tol"] == 0.04
      and ITEM["servo-drives-joint"]["shaft_mm"] == 5
      and ITEM["servo-drives-joint"]["shaft_tol_mm"] == 0.2
      and ITEM["servo-drives-joint"]["axis_tol_mm"] == 0.6)
check("three servos, one for each of the three joints",
      ITEM["servos"]["min"] == 3 and ITEM["joint-chain"]["equals"] == 3)
check("the base axis is x = 0, y = 0, vertical, within 2 mm",
      ITEM["base-axis"]["through_mm"] == [0, 0] and ITEM["base-axis"]["axis"] == "Z"
      and ITEM["base-axis"]["tol_mm"] == 2 and "x = 0, y = 0" in BRIEF)
check("the reach is 180 mm, within 10 deg of +X",
      ITEM["reach"]["min_mm"] == 180 and ITEM["reach"]["towards"] == [1, 0]
      and ITEM["reach"]["tol_deg"] == 10 and "at least 180 mm" in BRIEF)
sweeps = ITEM["no-collision"]
check("the base turns 90 deg each way, the others 90 from the start, in 5 deg "
      "steps, 1 mm3 of new overlap at most",
      sweeps["sweeps"] == [{"joint": 1, "both_ways_deg": 90},
                           {"joint": 2, "either_way_deg": 90},
                           {"joint": 3, "either_way_deg": 90}]
      and sweeps["combined"] == [{"joint": 2, "deg": 90}, {"joint": 3, "deg": 90}]
      and sweeps["step_deg"] == 5 and sweeps["max_mm3"] == 1)
check("2 mm walls, a 220 x 220 mm bed and 250 mm tall are the brief's",
      ITEM["wall"]["min_mm"] == 2 and ITEM["print-bed"]["bed_mm"] == [220, 220]
      and ITEM["print-bed"]["max_height_mm"] == 250
      and "220 × 220 mm print bed" in BRIEF and "at most 250 mm tall" in BRIEF)
check("rest-interference tolerates 1 mm3 (touching is not overlap)",
      ITEM["rest-interference"]["max_mm3"] == 1)

section("The brief texts agree with their sources")
check("hinged-box is baseline_run's word for word",
      briefs.BRIEFS["hinged-box"] == baseline_run.BRIEFS["hinged-box"])
TREE = (ROOT / "TREE_BRIEFS.md").read_text(encoding="utf-8")
quoted = TREE[TREE.index("> A 5-inch FPV"):TREE.index("separate.", TREE.index(
    "Export it as one STEP file")) + len("separate.")]
paras = ["\n".join(line[2:] for line in p.split("\n")) for p in quoted.split("\n>\n")]
check("quad-frame is TREE_BRIEFS.md section 1's quote, each paragraph joined into one line",
      briefs.BRIEFS["quad-frame"] == "\n\n".join(p.replace("\n", " ") for p in paras))
check("robot-arm is the exact text asked for: opening and closing words, one "
      "paragraph",
      BRIEF.startswith("A 3D-printed desktop robot arm with three joints, in PLA.")
      and BRIEF.endswith("and be at most 250 mm tall.") and "\n" not in BRIEF)
check("every sheet in benchmark/sheets that has a brief text here is named for it",
      all((ROOT / "benchmark" / "sheets" / f"{k}.json").is_file() for k in briefs.BRIEFS))

# ═════════════════════════════════════════════════════════════════════════════
section("The validator refuses a malformed machine item")


def broken(item_id, **change):
    s = copy.deepcopy(sheet)
    next(i for i in s["items"] if i["id"] == item_id).update(change)
    return scorer.validate(s)


check("the sheet itself validates", scorer.validate(sheet) == [])
check("a sweep names both_ways or either_way, one of them",
      any("sweeps" in p for p in broken("no-collision", sweeps=[
          {"joint": 1, "both_ways_deg": 90, "either_way_deg": 90}]))
      and any("sweeps" in p for p in broken("no-collision", sweeps=[{"joint": 1}])))
check("...with an angle above zero and a joint number from 1",
      any("sweeps" in p for p in broken("no-collision", sweeps=[
          {"joint": 1, "both_ways_deg": 0}]))
      and any("sweeps" in p for p in broken("no-collision", sweeps=[
          {"joint": 0, "both_ways_deg": 90}]))
      and any("sweeps" in p for p in broken("no-collision", sweeps=[])))
check("a combined pose is {joint, deg} entries",
      any("combined" in p for p in broken("no-collision", combined=[{"joint": 2}]))
      and any("combined" in p for p in broken("no-collision", combined=[])))
check("the axes of a joint list are two or more joint numbers",
      any("joints" in p for p in broken("arm-axes", joints=[2])))


def without(item_id, *keys):
    s = copy.deepcopy(sheet)
    item = next(i for i in s["items"] if i["id"] == item_id)
    for k in keys:
        del item[k]
    return scorer.validate(s)


check("a joint count says equals, min or max, and a known motion",
      any("equals, min or max" in p for p in without("joint-chain", "equals"))
      and any("motion" in p for p in broken("joint-chain", motion="spinning")))
check("a servo item needs its box, volume and shaft",
      any("shaft_mm" in p for p in without("servo-drives-joint", "shaft_mm"))
      and any("box_mm" in p for p in without("servos", "box_mm"))
      and any("volume_mm3" in p for p in without("servos", "volume_mm3")))
check("an item with an unknown field is refused",
      any("unknown fields" in p for p in broken("reach", ceiling_mm=5)))
check("the bed is two sizes",
      any("bed_mm" in p for p in broken("print-bed", bed_mm=[220])))

# ═════════════════════════════════════════════════════════════════════════════
section("The pure helpers (no FreeCAD)")

infos = [(1000.0, (0, 0, 0), (10, 10, 10)), (1000.0, (50, 0, 0), (60, 10, 10)),
         (8216.0, (0, 0, 0), (23, 12.2, 33))]
bodies = [{"name": "A", "volume_cm3": 1.0, "bounding_box_mm": {"min": [50, 0, 0], "max": [60, 10, 10]}},
          {"name": "B", "volume_cm3": 1.0, "bounding_box_mm": {"min": [0, 0, 0], "max": [10, 10, 10]}},
          {"name": "S", "volume_cm3": 8.2159, "bounding_box_mm": {"min": [0, 0, 0], "max": [23, 12.2, 33]}}]
found, missing = measure.match_bodies(bodies, infos)
check("two equal bodies are told apart by their boxes, and a servo by its volume",
      found == {"A": 1, "B": 0, "S": 2} and missing == [], (found, missing))
bodies[1]["bounding_box_mm"]["min"] = [0.2, 0, 0]
found, missing = measure.match_bodies(bodies, infos)
check("a body whose box is 0.2 mm off matches nothing (and is named, not guessed)",
      missing == ["B"] and "B" not in found, (found, missing))
bodies[1]["bounding_box_mm"]["min"] = [0, 0, 0]
bodies[1]["volume_cm3"] = 1.002
check("...nor one whose volume is 2 mm3 off",
      measure.match_bodies(bodies, infos)[1] == ["B"])
twin = [{"name": "P", "volume_cm3": 1.0, "bounding_box_mm": {"min": [0, 0, 0], "max": [10, 10, 10]}},
        {"name": "Q", "volume_cm3": 1.0, "bounding_box_mm": {"min": [0, 0, 0], "max": [10, 10, 10]}}]
f2, m2 = measure.match_bodies(twin, [infos[0], infos[0]])
check("two identical, coincident bodies each take one solid (interchangeable: same "
      "geometry either way)", sorted(f2.values()) == [0, 1] and m2 == [])

J = [{"name": "j1", "part_one": "L1", "part_two": "Base"},
     {"name": "j2", "part_one": "L2", "part_two": "L1"},
     {"name": "j3", "part_one": "L3", "part_two": "L2"}]
PARTS = [{"name": "Base", "is_grounded": True}, {"name": "L1", "is_grounded": False}]
ordered, problems = measure.order_chain(list(reversed(J)), PARTS)
check("a chain is ordered from its grounded part, whatever order the file lists it in",
      [j["name"] for j in ordered] == ["j1", "j2", "j3"] and problems == [], problems)
check("a first part that is not grounded is a problem",
      any("not grounded" in p for p in measure.order_chain(J, [{"name": "Base",
                                                                  "is_grounded": False}])[1]))
branch = J + [{"name": "j4", "part_one": "L4", "part_two": "L1"}]
check("a part carrying two joints is a branch, not a chain",
      any("branch" in p for p in measure.order_chain(branch, PARTS)[1]))
loop = [{"name": "a", "part_one": "X", "part_two": "Y"},
        {"name": "b", "part_one": "Y", "part_two": "X"}]
check("a closed loop has no starting part",
      measure.order_chain(loop, [])[0] == []
      and any("fixed starting parts" in p for p in measure.order_chain(loop, [])[1]))
two_roots = J + [{"name": "j9", "part_one": "M2", "part_two": "M1"}]
check("two separate chains are not one chain",
      any("fixed starting parts" in p for p in measure.order_chain(two_roots, PARTS)[1]))

check("a joint's axis letter is read, in either case, with a sign",
      measure.axis_of({"axis": "Z"}) == ([0.0, 0.0, 1.0], "z")
      and measure.axis_of({"axis": "-y"}) == ([0.0, -1.0, 0.0], "y"))
check("a vector along an axis is read as its letter, and a slanted one has none",
      measure.axis_of({"axis": [0, 0, 2]}) == ([0.0, 0.0, 1.0], "z")
      and measure.axis_of({"axis": [1, 1, 0]})[1] is None)
try:
    measure.axis_of({"name": "j", "axis": None})
    unread = False
except measure.CouldNotMeasure:
    unread = True
check("an axis it cannot read is could-not-measure, not a guess", unread)

check("a body 300 long fits no way up; 230 long stands on its end; 220 x 220 x 250 fits",
      measure.fits_bed([300, 50, 32], [220, 220], 250) is None
      and measure.fits_bed([230, 50, 32], [220, 220], 250) == 0
      and measure.fits_bed([220, 220, 250], [220, 220], 250) == 2
      and measure.fits_bed([221, 221, 251], [220, 220], 250) is None)
check("a body 240 x 240 x 20 fits nowhere (it cannot stand: 240 > 220)",
      measure.fits_bed([240, 240, 20], [220, 220], 250) is None)
check("distance to a line, and parallel within a tolerance",
      abs(measure.line_distance((3, 4, 9), (0, 0, 0), (0, 0, 1)) - 5) < 1e-9
      and measure.parallel_within((0, 0, 1), (0, 0, -1), 2)
      and not measure.parallel_within((0, 0, 1), (0, math.sin(math.radians(3)),
                                                  math.cos(math.radians(3))), 2))
check("a sweep is equal steps of at most the step, ending exactly on the angle",
      measure.sweep_angles(90, 5)[-1] == 90 and len(measure.sweep_angles(90, 5)) == 18
      and max(b - a for a, b in zip([0] + measure.sweep_angles(90, 7),
                                    measure.sweep_angles(90, 7))) <= 7
      and measure.sweep_angles(90, 7)[-1] == 90)

# ═════════════════════════════════════════════════════════════════════════════
import kernel_client  # noqa: E402

FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with — " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=46))

TMP = Path(tempfile.mkdtemp(prefix="athena-arm-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_robot_arm_fixture.py")],
               env=env, capture_output=True, timeout=600, cwd=str(TMP))
RUNS = {p.name: p for p in FIX.iterdir() if (p / "part.step").is_file()}

section("The fixtures were built")
check("a good arm and 11 variants, each a run folder",
      len(RUNS) == 12 and "arm_good" in RUNS
      and all((p / "joints.json").is_file() and (p / "state.json").is_file()
              for p in RUNS.values()), sorted(RUNS))
good_joints = json.loads((RUNS["arm_good"] / "joints.json").read_text())
check("joints.json has the shapes run_output.py writes",
      set(good_joints) == {"joints", "parts", "loose_bodies"}
      and all(set(j) == {"name", "motion", "part_one", "part_two", "origin", "axis",
                         "value", "min", "max", "is_suppressed"}
              for j in good_joints["joints"])
      and all(set(p) == {"name", "bodies", "body_count", "origin_mm", "is_grounded"}
              for p in good_joints["parts"]))

section("The hand-made arm passes all ten items")
good = scorer.score_run(sheet, RUNS["arm_good"])
got = {r["id"]: r for r in good["items"]}
check("every item passes and the sheet is a pass",
      good["pass"] and good["passed"] == 10 == good["measured_items"], good["passed"])
check("the chain is base, link 1, link 2, link 3",
      got["joint-chain"]["measured"]["chain"]
      == ["Base -> Link1", "Link1 -> Link2", "Link2 -> Link3"])
check("the tip is 205.8 mm from the axis, 5 deg off +X",
      abs(got["reach"]["measured"]["reach_mm"] - 205.79) < 0.1
      and abs(got["reach"]["measured"]["off_deg"] - 5.02) < 0.1, got["reach"]["measured"])
check("three servos, each on a joint of its own",
      got["servos"]["measured"]["servos"] == 3
      and got["servo-drives-joint"]["measured"]["servos_on_axis"]
      == {"base": 1, "shoulder": 1, "elbow": 1})
sw = {s["joint"]: s for s in got["no-collision"]["measured"]["sweeps"]}
check("the base turns 90 deg both ways clear",
      sw["base"]["clear_to_deg"] == {"+": 90.0, "-": 90.0})
check("a positive shoulder drops the arm into the base (clear to 45 deg); the sign "
      "chosen is the one that stays clear",
      sw["shoulder"]["clear_to_deg"]["+"] == 45.0 and sw["shoulder"]["clear_to_deg"]["-"] == 90.0
      and sw["shoulder"]["chosen_sign"] == -1)
check("the elbow is clear both ways, a tie going to +, and the combined pose "
      "is shoulder -90, elbow +90 and clear",
      sw["elbow"]["chosen_sign"] == 1
      and got["no-collision"]["measured"]["combined"] == {
          "turns": [["shoulder", -90.0], ["elbow", 90.0]], "collides": False})
check("seven bodies, none overlapping; the thinnest wall is 2.5 mm; the largest "
      "body is 144 mm",
      got["rest-interference"]["measured"] == {"bodies": 7, "fasteners_left_out": 0, "worst_overlap_mm3": 0.0}
      and abs(got["wall"]["measured"]["min_mm"] - 2.5) < 0.01
      and max(max(e) for e in got["print-bed"]["measured"]["extents_mm"]) == 144.0)

section("Each variant fails the item that names what was broken")
#: variant -> the items it must fail, and no others. Two cascades are inherent:
#: a missing servo is also a joint with no servo, and a servo count is also
#: what servo-drives-joint is measured against.
BROKEN = {
    "arm_short": ["reach"],
    "arm_two_servos": ["servos", "servo-drives-joint"],
    "arm_axis_off": ["servo-drives-joint"],
    "arm_slider": ["joint-chain"],
    "arm_base_off": ["base-axis"],
    "arm_roll": ["arm-axes"],
    "arm_fin": ["no-collision"],
    "arm_claw": ["no-collision"],
    "arm_disc": ["rest-interference"],
    "arm_thin": ["wall"],
    "arm_big_base": ["print-bed"],
}
scored = scorer.score_many([(sheet, RUNS[v] / "part.step", None,
                             {"joints": RUNS[v] / "joints.json",
                              "state": RUNS[v] / "state.json"}) for v in BROKEN])
SCORED = dict(zip(BROKEN, scored))
for variant, ids in BROKEN.items():
    res = {r["id"]: r["result"] for r in SCORED[variant]["items"]}
    failed = sorted(k for k, v in res.items() if v == "fail")
    check(f"{variant}: fails {ids} and nothing else, and nothing is unmeasured",
          failed == sorted(ids) and "could_not_measure" not in res.values(), res)
    check(f"{variant}: the sheet is not a pass", SCORED[variant]["pass"] is False)


def item_of(variant, item_id):
    return next(r for r in SCORED[variant]["items"] if r["id"] == item_id)


check("the 170 mm arm reaches 167 mm and says so",
      abs(item_of("arm_short", "reach")["measured"]["reach_mm"] - 167.0) < 0.5
      and "under 180" in item_of("arm_short", "reach")["why"])
check("two servos: the count is 2",
      item_of("arm_two_servos", "servos")["measured"]["servos"] == 2)
check("an elbow axis 3 mm off its shaft is the servo item's, and the sweeps "
      "still hold (the shaft hole is bigger than that)",
      "elbow" in item_of("arm_axis_off", "servo-drives-joint")["why"]
      and item_of("arm_axis_off", "no-collision")["result"] == "pass")
check("a slider elbow leaves two revolute joints in a chain of three",
      item_of("arm_slider", "joint-chain")["why"] == "2, not 3")
check("a base axis 4 mm out says by how much, and its servo is still on it",
      abs(item_of("arm_base_off", "base-axis")["measured"]["off_mm"] - 4.0) < 1e-6
      and item_of("arm_base_off", "servo-drives-joint")["result"] == "pass")
check("a rolling elbow is about X, the shoulder about Y, and its servo is on it",
      item_of("arm_roll", "arm-axes")["measured"]["axes"] == {"shoulder": "y", "elbow": "x"}
      and item_of("arm_roll", "servo-drives-joint")["result"] == "pass"
      and item_of("arm_roll", "no-collision")["result"] == "pass")
hit = item_of("arm_fin", "no-collision")["measured"]["first_collision"]
check("a post on the base is hit by Link1 turning the base joint negative, "
      "between 30 and 60 deg, and the report names the joint, the angle, the "
      "parts and the volume",
      hit["joint"] == "base" and -60 <= hit["angle_deg"] <= -30
      and sorted(hit["parts"]) == ["Base", "Link1"] and hit["overlap_mm3"] > 1,
      hit)
check("...and the same arm is clear the other way, which is why both ways are swept",
      item_of("arm_fin", "no-collision")["measured"]["sweeps"][0]["clear_to_deg"]["+"]
      == 90.0)
hit = item_of("arm_claw", "no-collision")["measured"]["first_collision"]
check("a claw on Link3 is met only in the folded pose: every sweep is clear, the "
      "combined pose is not, and it names the turns",
      hit["joint"] == "combined" and hit["angle_deg"] == [-90.0, 90.0]
      and sorted(hit["parts"]) == ["Link1", "Link3"]
      and all(s["clear_to_deg"][("+" if s.get("chosen_sign", 1) > 0 else "-")] == 90.0
              for s in item_of("arm_claw", "no-collision")["measured"]["sweeps"][1:])
      and "combined" in item_of("arm_claw", "no-collision")["why"], hit)
rest = item_of("arm_disc", "rest-interference")["measured"]["worst_overlap_mm3"]
check("a boss sunk into the base overlaps at rest by 600+ mm3, and that alone "
      "fails rest-interference: no-collision counts only NEW overlap, so it "
      "passes (the pair's overlap does not change as the base joint turns)",
      rest > 600 and item_of("arm_disc", "no-collision")["result"] == "pass", rest)
check("a 1.5 mm Link3 is a wall of 1.5 mm",
      abs(item_of("arm_thin", "wall")["measured"]["min_mm"] - 1.5) < 0.01)
check("a base 300 mm long fits no way up on the bed, and it is the only body that does not",
      "300.0" in item_of("arm_big_base", "print-bed")["why"]
      and item_of("arm_big_base", "print-bed")["why"].count("fits no way up") == 1)

section("The sweep's own rules, on the good arm")
alone = {k: v for k, v in sheet.items() if k != "items"}
BOTH = dict(ITEM["no-collision"], sweeps=[{"joint": 1, "both_ways_deg": 90},
                                          {"joint": 2, "both_ways_deg": 90},
                                          {"joint": 3, "both_ways_deg": 90}])
no_combined = {k: v for k, v in ITEM["no-collision"].items() if k != "combined"}
shoulder_down = scorer.score(dict(alone, items=[BOTH]), RUNS["arm_good"] / "part.step",
                             joints=RUNS["arm_good"] / "joints.json",
                             state=RUNS["arm_good"] / "state.json")["items"][0]
hit = shoulder_down["measured"]["first_collision"]
check("if both ways must be clear the shoulder fails: it drops into the base at "
      "+50 deg (clear at 45, the 5 deg step after it is not)",
      shoulder_down["result"] == "fail" and hit["joint"] == "shoulder"
      and hit["angle_deg"] == 50.0 and "Base" in hit["parts"], hit)
claw_plain = scorer.score(dict(alone, items=[no_combined]), RUNS["arm_claw"] / "part.step",
                          joints=RUNS["arm_claw"] / "joints.json",
                          state=RUNS["arm_claw"] / "state.json")["items"][0]
check("without the combined pose the claw arm passes, so the combined pose is what "
      "catches it", claw_plain["result"] == "pass", claw_plain["why"])
coarse = dict(ITEM["no-collision"], step_deg=45)
fin_coarse = scorer.score(dict(alone, items=[coarse]), RUNS["arm_fin"] / "part.step",
                          joints=RUNS["arm_fin"] / "joints.json",
                          state=RUNS["arm_fin"] / "state.json")["items"][0]
check("a 45 deg step reads the fin arm's -45 deg collision too, and still not "
      "at -40 (a coarser step can only miss a collision, which is why the sheet "
      "says 5)", fin_coarse["result"] == "fail"
      and fin_coarse["measured"]["first_collision"]["angle_deg"] == -45.0)

askew = scorer.score(dict(alone, items=[dict(ITEM["reach"], tol_deg=3)]),
                     RUNS["arm_good"] / "part.step", joints=RUNS["arm_good"] / "joints.json",
                     state=RUNS["arm_good"] / "state.json")["items"][0]
check("the direction counts: a tip 5 deg off +X fails a 3 deg tolerance, though it "
      "reaches 205 mm", askew["result"] == "fail" and "off the wanted direction" in askew["why"]
      and askew["measured"]["reach_mm"] > 205, askew["why"])

section("A missing input is could_not_measure, never a fail")
STEP = RUNS["arm_good"] / "part.step"
GJ, GS = RUNS["arm_good"] / "joints.json", RUNS["arm_good"] / "state.json"
JOINT_ITEMS = ["joint-chain", "base-axis", "arm-axes", "reach", "servo-drives-joint",
               "no-collision"]
LOOSE = ["servos", "rest-interference", "wall", "print-bed"]


def verdicts(**inputs):
    r = scorer.score(sheet, STEP, **inputs)
    return {i["id"]: i["result"] for i in r["items"]}, {i["id"]: i for i in r["items"]}, r


v, full, r = verdicts()
check("with no joints.json every joint item is could_not_measure, with the reason, "
      "and the four that need none are scored as before",
      all(v[k] == "could_not_measure" for k in JOINT_ITEMS)
      and all(v[k] == "pass" for k in LOOSE)
      and all("no joints.json was given" in full[k]["why"] for k in JOINT_ITEMS), v)
check("...so the sheet is not a pass, and nothing was called a fail",
      r["pass"] is False and "fail" not in v.values() and r["could_not_measure"] == 6)
v, full, _ = verdicts(joints=GJ)
check("joints without a state.json: only the items that name bodies cannot be "
      "measured (reach, no-collision), and they say why",
      {k for k, x in v.items() if x == "could_not_measure"} == {"reach", "no-collision"}
      and "state.json" in full["reach"]["why"] and "fail" not in v.values(), v)
v, full, _ = verdicts(joints={"joints": [], "parts": [], "loose_bodies": []}, state=GS)
check("a joints.json with no joints is could_not_measure, with the reason",
      all(v[k] == "could_not_measure" for k in JOINT_ITEMS)
      and "lists no joints" in full["joint-chain"]["why"], v)
suppressed = copy.deepcopy(good_joints)
for j in suppressed["joints"]:
    j["is_suppressed"] = True
v, full, _ = verdicts(joints=suppressed, state=GS)
check("joints that are all suppressed count as none",
      full["joint-chain"]["result"] == "could_not_measure"
      and "no joints" in full["joint-chain"]["why"], v)
one_suppressed = copy.deepcopy(good_joints)
one_suppressed["joints"][2]["is_suppressed"] = True
v, full, _ = verdicts(joints=one_suppressed, state=GS)
check("a suppressed joint is not one: two joints fail joint-chain (a fail, there ARE "
      "joints), and the third joint's items cannot be measured",
      v["joint-chain"] == "fail" and v["reach"] == "could_not_measure", v)
not_chain = copy.deepcopy(good_joints)
not_chain["joints"][2]["part_two"] = "Base"
v, full, _ = verdicts(joints=not_chain, state=GS)
check("joints that are no chain: joint-chain FAILS (it is the item about that), "
      "and the items that number the joints cannot be measured, naming why",
      v["joint-chain"] == "fail" and "branch" in full["joint-chain"]["why"]
      and v["base-axis"] == v["arm-axes"] == v["reach"] == v["no-collision"]
      == "could_not_measure" and "do not form a chain" in full["base-axis"]["why"], v)
ungrounded = copy.deepcopy(good_joints)
ungrounded["parts"][0]["is_grounded"] = False
v, full, _ = verdicts(joints=ungrounded, state=GS)
check("a chain whose first part is not grounded fails joint-chain",
      v["joint-chain"] == "fail" and "not grounded" in full["joint-chain"]["why"])
renamed = json.loads(GS.read_text())
renamed["bodies"][2]["volume_cm3"] += 5.0
v, full, _ = verdicts(joints=GJ, state=renamed)
check("a state whose body matches no solid is could_not_measure, naming the body",
      v["reach"] == v["no-collision"] == "could_not_measure"
      and "Link1Body" in full["no-collision"]["why"], full["no-collision"]["why"])
sheet_framed = dict(sheet, frame=["longest", "middle", "shortest"])
r = scorer.score(sheet_framed, STEP, joints=GJ, state=GS)
check("a sheet that turns the part into a frame cannot read world-coordinate joints",
      {i["id"]: i["result"] for i in r["items"]}["base-axis"] == "could_not_measure"
      and "as_built" in r["items"][1]["why"])
try:
    scorer.score(sheet, STEP, joints=TMP / "nope.json")
    refused = ""
except scorer.SheetError as exc:
    refused = str(exc)
check("a joints file that is not there is refused in words, not scored",
      "nope.json" in refused)

section("The command line takes a run folder, or the files one by one")


def cli(*args):
    p = subprocess.run([sys.executable, "-m", "benchmark.scorer", *map(str, args)],
                       capture_output=True, text=True, cwd=str(ROOT), timeout=600)
    return p.returncode, p.stdout, p.stderr


code, out, _ = cli(SHEET_PATH, "--run", RUNS["arm_good"])
check("--run DIR scores the folder and exits 0 for a pass",
      code == 0 and "10/10 measured items pass" in out, (code, out[:200]))
code, out, _ = cli(SHEET_PATH, RUNS["arm_short"] / "part.step",
                   "--joints", RUNS["arm_short"] / "joints.json",
                   "--state", RUNS["arm_short"] / "state.json", "--json")
check("--joints and --state with a STEP score it; a fail exits 1 and says which item",
      code == 1 and json.loads(out)["passed"] == 9
      and [i["id"] for i in json.loads(out)["items"] if i["result"] == "fail"] == ["reach"])
code, out, _ = cli(SHEET_PATH, RUNS["arm_short"] / "part.step")
check("a STEP alone scores without the machine items: could_not_measure, exit 1",
      code == 1 and "N/M" in out and "no joints.json was given" in out)
code, _, err = cli(SHEET_PATH)
check("neither a STEP nor --run is a usage error", code == 2 and "--run" in err)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=109))
