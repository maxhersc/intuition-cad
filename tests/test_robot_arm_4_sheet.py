"""The robot-arm-4 acceptance sheet: a harder, open machine brief (four joints,
230 mm of reach, a 120 x 120 mm base, no layout given) and the one kind it
needed, `size/footprint`.

`benchmark/briefs.py` holds the brief, `benchmark/sheets/robot-arm-4.json` the
sheet. Everything the sheet shares with `robot-arm` (the joint kinds, the sweep,
the servo stand-in) is pinned by `test_robot_arm_sheet`; this module pins:

* the sheet loads through the REAL scorer, is named for its brief, asks for its
  eleven items in order, and every number in it is the brief's (found in the
  brief's own words) or the SG90's own;
* the new kind's validation and its pure behaviour (no FreeCAD needed to refuse
  a malformed one);
* with FreeCAD (SKIPS otherwise): a hand-made four-joint arm
  (`_robot_arm_4_fixture.py`) passes all eleven items, and each of 11 variants,
  built to break one thing, fails that item and no other (one cascade is
  inherent and named: a missing servo is also a joint with no servo). The
  footprint check was broken on purpose (see the commit): comparing y with the
  x limit twice, or measuring every part, fails the checks below.
  An input that is missing is `could_not_measure` with the reason, never a fail.
"""
import copy
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client
from benchmark import briefs, scorer

SHEET_PATH = ROOT / "benchmark" / "sheets" / "robot-arm-4.json"

# ═════════════════════════════════════════════════════════════════════════════
section("The sheet loads through the real scorer")

sheet = scorer.load_sheet(SHEET_PATH)
items = sheet["items"]
IDS = [i["id"] for i in items]
ITEM = {i["id"]: i for i in items}
BRIEF = briefs.BRIEFS["robot-arm-4"]
check("the brief is named robot-arm-4, like the sheet's file and the brief's key",
      sheet["brief"] == "robot-arm-4" == SHEET_PATH.stem and "robot-arm-4" in briefs.BRIEFS)
check("eleven items, up to 16 allowed, and the note and sources are written down",
      len(items) == 11 and sheet["max_items"] == 16
      and sheet["note"] and set(sheet["sources"]) >= {"servo", "shaft", "numbers"}, len(items))
check("the eleven items, in robot-arm's order and the footprint last",
      IDS == ["joint-chain", "base-axis", "arm-axes", "reach", "servos",
              "servo-drives-joint", "no-collision", "rest-interference", "wall",
              "print-bed", "base-footprint"], IDS)
check("each is scored as the plan says, only the footprint being a new kind",
      [f"{i['kind']}/{i['of']}" for i in items]
      == ["count/joints", "position/joint_axis", "position/joint_axes_alike",
          "size/reach", "count/servos", "position/servo_axes", "motion/sweep",
          "interference/pairwise", "wall/min", "size/envelope", "size/footprint"])
check("nothing is in a named frame (joints are world coordinates), and no item is "
      "blocked or visual",
      "frame" not in sheet and "bodies" not in sheet and "refs" not in sheet
      and all("blocked" not in i and i["kind"] != "visual" for i in items))

section("Every number is the brief's, or the SG90's own")
check("the brief is one paragraph, opening and closing as given",
      BRIEF.startswith("A 3D-printed desktop robot arm with four joints, in PLA.")
      and BRIEF.endswith("and be at most 250 mm tall.") and "\n" not in BRIEF)
check("it differs from robot-arm's brief in the four joints, the base square, "
      "the wrist, 230 mm and the three-together pose",
      all(t in BRIEF for t in ("four joints", "120 × 120 mm square", "(the wrist)",
                               "at least 230 mm", "also all three together",
                               "declare the four joints"))
      and "three joints" not in BRIEF)
sg90 = json.loads((ROOT / "parts" / "motion" / "towerpro-sg90.json").read_text())["params"]
length, width, height = (sg90[k]["value"] for k in
                         ("listed_length", "listed_width", "listed_height"))
check("the stand-in's block is the SG90's 23 x 12.2 x 29 mm, as in the brief",
      (length, width, height) == (23, 12.2, 29) and "23 × 12.2 × 29 mm" in BRIEF)
nominal = length * width * height + math.pi * 2.5 ** 2 * 4
check("the servo item's box and volume are the block plus the 4 mm shaft, and the "
      "two servo items state the same stand-in",
      ITEM["servos"]["box_mm"] == [length, width, height + 4]
      and abs(ITEM["servos"]["volume_mm3"] - nominal) < 0.05
      and {k: ITEM["servos"][k] for k in ("box_mm", "tol_mm", "volume_mm3", "volume_tol")}
      == {k: ITEM["servo-drives-joint"][k] for k in
          ("box_mm", "tol_mm", "volume_mm3", "volume_tol")})
check("four joints and at least four servos, one for each joint",
      ITEM["joint-chain"]["equals"] == 4 and ITEM["joint-chain"]["motion"] == "revolute"
      and ITEM["servos"]["min"] == 4)
check("the base axis is x = 0, y = 0, vertical, within 2 mm",
      ITEM["base-axis"]["through_mm"] == [0, 0] and ITEM["base-axis"]["axis"] == "Z"
      and ITEM["base-axis"]["tol_mm"] == 2 and "x = 0, y = 0" in BRIEF)
check("the shoulder, the elbow and the wrist (joints 2 to 4) turn about one "
      "horizontal axis",
      ITEM["arm-axes"]["joints"] == [2, 3, 4] and ITEM["arm-axes"]["horizontal"] is True)
check("the reach is from joint 1 to joint 4, at least 230 mm, within 10 deg of +X",
      ITEM["reach"]["from_joint"] == 1 and ITEM["reach"]["to_joint"] == 4
      and ITEM["reach"]["min_mm"] == 230 and ITEM["reach"]["towards"] == [1, 0]
      and ITEM["reach"]["tol_deg"] == 10 and "at least 230 mm" in BRIEF)
sw = ITEM["no-collision"]
check("the base turns 90 deg each way, joints 2 to 4 90 from the start in either "
      "sign, and all three together at 90, in 5 deg steps",
      sw["sweeps"] == [{"joint": 1, "both_ways_deg": 90},
                       {"joint": 2, "either_way_deg": 90},
                       {"joint": 3, "either_way_deg": 90},
                       {"joint": 4, "either_way_deg": 90}]
      and sw["combined"] == [{"joint": 2, "deg": 90}, {"joint": 3, "deg": 90},
                             {"joint": 4, "deg": 90}]
      and sw["step_deg"] == 5 and sw["max_mm3"] == 1)
check("2 mm walls, a 220 x 220 mm bed and 250 mm tall are the brief's",
      ITEM["wall"]["min_mm"] == 2 and ITEM["print-bed"]["bed_mm"] == [220, 220]
      and ITEM["print-bed"]["max_height_mm"] == 250
      and "220 × 220 mm print bed" in BRIEF and "at most 250 mm tall" in BRIEF)
check("the base footprint is the brief's 120 x 120 mm",
      ITEM["base-footprint"]["max_mm"] == [120, 120] and "120 × 120 mm" in BRIEF)
check("the note says why the base is picked by what joints.json grounds, and what "
      "is not scored",
      "grounded" in sheet["note"] and "size/footprint" in sheet["note"]
      and "not scored" in sheet["note"])
arm3 = {i["id"]: i for i in scorer.load_sheet(ROOT / "benchmark" / "sheets" / "robot-arm.json")["items"]}
same = ("base-axis", "servos", "servo-drives-joint", "rest-interference", "wall", "print-bed")
check("...and the items it shares with robot-arm are the same but for what the "
      "brief changed (servo count)",
      all({k: v for k, v in ITEM[i].items() if k not in ("min", "says")}
          == {k: v for k, v in arm3[i].items() if k not in ("min", "says")} for i in same))

# ═════════════════════════════════════════════════════════════════════════════
section("The new kind is validated")


def broken(item_id, **change):
    s = copy.deepcopy(sheet)
    next(i for i in s["items"] if i["id"] == item_id).update(change)
    return scorer.validate(s)


def without(item_id, field):
    s = copy.deepcopy(sheet)
    del next(i for i in s["items"] if i["id"] == item_id)[field]
    return scorer.validate(s)


check("the sheet itself validates", scorer.validate(sheet) == [])
check("a footprint needs its two sizes", any("max_mm" in p for p in without("base-footprint", "max_mm")))
check("...two of them, numbers",
      any("max_mm" in p for p in broken("base-footprint", max_mm=[120]))
      and any("max_mm" in p for p in broken("base-footprint", max_mm="120")))
check("a footprint takes no other field (a body is not picked: the grounded part is)",
      any("body" in p for p in broken("base-footprint", body="all")))
check("size/footprint has a measuring function",
      "size/footprint" in scorer.SPEC)

# ═════════════════════════════════════════════════════════════════════════════
FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with — " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=23))

TMP = Path(tempfile.mkdtemp(prefix="athena-arm4-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_robot_arm_4_fixture.py")],
               env=env, capture_output=True, timeout=600, cwd=str(TMP))
RUNS = {p.name: p for p in FIX.iterdir() if (p / "part.step").is_file()}

section("The fixtures were built")
check("a good arm and 11 variants, each a run folder",
      len(RUNS) == 12 and "arm4_good" in RUNS
      and all((p / "joints.json").is_file() and (p / "state.json").is_file()
              for p in RUNS.values()), sorted(RUNS))
good_joints = json.loads((RUNS["arm4_good"] / "joints.json").read_text())
check("four joints, five parts, the base grounded",
      len(good_joints["joints"]) == 4 and len(good_joints["parts"]) == 5
      and [p["name"] for p in good_joints["parts"] if p["is_grounded"]] == ["Base"])

section("The hand-made arm passes all eleven items")
good = scorer.score_run(sheet, RUNS["arm4_good"])
got = {r["id"]: r for r in good["items"]}
check("every item passes and the sheet is a pass",
      good["pass"] and good["passed"] == 11 == good["measured_items"], good["passed"])
check("the chain is base, link 1, link 2, link 3, link 4",
      got["joint-chain"]["measured"]["chain"]
      == ["Base -> Link1", "Link1 -> Link2", "Link2 -> Link3", "Link3 -> Link4"])
check("the tip is 251 mm from the axis, 5.5 deg off +X (the plate's far corner)",
      abs(got["reach"]["measured"]["reach_mm"] - 251.17) < 0.1
      and abs(got["reach"]["measured"]["off_deg"] - 5.53) < 0.1, got["reach"]["measured"])
check("four servos, each on a joint of its own",
      got["servos"]["measured"]["servos"] == 4
      and got["servo-drives-joint"]["measured"]["servos_on_axis"]
      == {"base": 1, "shoulder": 1, "elbow": 1, "wrist": 1})
swept = {s["joint"]: s for s in got["no-collision"]["measured"]["sweeps"]}
check("all four joints are swept, the base clear both ways, the shoulder only "
      "upwards (a positive turn drops the arm into the base), the wrist both ways",
      list(swept) == ["base", "shoulder", "elbow", "wrist"]
      and swept["base"]["clear_to_deg"] == {"+": 90.0, "-": 90.0}
      and swept["shoulder"]["clear_to_deg"] == {"+": 45.0, "-": 90.0}
      and swept["wrist"]["clear_to_deg"] == {"+": 90.0, "-": 90.0})
check("the combined pose is the three horizontal joints, each in its chosen sign "
      "(shoulder -90, elbow +90, wrist +90), and clear",
      got["no-collision"]["measured"]["combined"]
      == {"turns": [["shoulder", -90.0], ["elbow", 90.0], ["wrist", 90.0]],
          "collides": False})
check("nine bodies, none overlapping; the thinnest wall is 2.0 mm and above; the "
      "longest body is 144 mm",
      got["rest-interference"]["measured"] == {"bodies": 9, "fasteners_left_out": 0, "worst_overlap_mm3": 0.0}
      and got["wall"]["measured"]["min_mm"] >= 2.0
      and max(max(e) for e in got["print-bed"]["measured"]["extents_mm"]) == 144.0)
check("the base is the grounded part, 60 x 50 mm in plan, on the table",
      got["base-footprint"]["measured"]["parts"] == ["Base"]
      and got["base-footprint"]["measured"]["extent_mm"] == [60.0, 50.0]
      and abs(got["base-footprint"]["measured"]["lowest_mm"]) < 0.01,
      got["base-footprint"]["measured"])

section("Each variant fails the item that names what was broken")
#: variant -> the items it must fail, and no others. One cascade is inherent:
#: a missing servo is also a joint with no servo.
BROKEN = {
    "arm4_short": ["reach"],
    "arm4_three_servos": ["servos", "servo-drives-joint"],
    "arm4_axis_off": ["servo-drives-joint"],
    "arm4_slider": ["joint-chain"],
    "arm4_base_off": ["base-axis"],
    "arm4_roll": ["arm-axes"],
    "arm4_fin": ["no-collision"],
    "arm4_disc": ["rest-interference"],
    "arm4_thin": ["wall"],
    "arm4_long": ["print-bed"],
    "arm4_big_base": ["base-footprint"],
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
covered = {i for ids in BROKEN.values() for i in ids}
check("every item of the sheet is failed by some variant", covered == set(IDS),
      set(IDS) - covered)


def item_of(variant, item_id):
    return next(r for r in SCORED[variant]["items"] if r["id"] == item_id)


check("a 215 mm arm reaches 215 mm and says so",
      abs(item_of("arm4_short", "reach")["measured"]["reach_mm"] - 216.3) < 1.5
      and "under 230" in item_of("arm4_short", "reach")["why"],
      item_of("arm4_short", "reach")["measured"])
check("a slider wrist leaves three revolute joints in a chain of four",
      item_of("arm4_slider", "joint-chain")["why"] == "3, not 4")
check("a wrist axis 3 mm off its servo's shaft is the servo item's alone: the "
      "sweeps still hold, and the item names the wrist",
      "wrist" in item_of("arm4_axis_off", "servo-drives-joint")["why"]
      and item_of("arm4_axis_off", "no-collision")["result"] == "pass")
check("a rolling wrist is about X, the shoulder and the elbow about Y, and its "
      "servo is on it",
      item_of("arm4_roll", "arm-axes")["measured"]["axes"]
      == {"shoulder": "y", "elbow": "y", "wrist": "x"}
      and item_of("arm4_roll", "servo-drives-joint")["result"] == "pass"
      and item_of("arm4_roll", "no-collision")["result"] == "pass")
hit = item_of("arm4_fin", "no-collision")["measured"]["first_collision"]
check("a post on the base is hit by Link1 turning the base joint negative, between "
      "30 and 60 deg",
      hit["joint"] == "base" and -60 <= hit["angle_deg"] <= -30
      and sorted(hit["parts"]) == ["Base", "Link1"], hit)
check("a base 130 mm long says it is 130.0 x 50.0 over 120 x 120, and is the only "
      "item that minds",
      "130.0 x 50.0" in item_of("arm4_big_base", "base-footprint")["why"]
      and item_of("arm4_big_base", "print-bed")["result"] == "pass")
check("a 257 mm wrist link fits no way up on the bed, the only body that does not",
      item_of("arm4_long", "print-bed")["why"].count("fits no way up") == 1
      and item_of("arm4_long", "reach")["result"] == "pass")

section("The sweep reads the fourth joint")
alone = {k: v for k, v in sheet.items() if k != "items"}
GOOD = RUNS["arm4_good"]
no_wrist = copy.deepcopy(ITEM["no-collision"])
no_wrist["sweeps"] = no_wrist["sweeps"][:3]
no_wrist["combined"] = no_wrist["combined"][:2]
r = scorer.score(dict(alone, items=[no_wrist]), GOOD / "part.step",
                 joints=GOOD / "joints.json", state=GOOD / "state.json")["items"][0]
check("without joint 4 in the sweeps and the pose only three joints are turned "
      "(so the sheet's wrist entries are what turn the wrist)",
      r["result"] == "pass" and len(r["measured"]["sweeps"]) == 3
      and len(r["measured"]["combined"]["turns"]) == 2)
five = copy.deepcopy(ITEM["no-collision"])
five["sweeps"] = five["sweeps"] + [{"joint": 5, "either_way_deg": 90}]
r = scorer.score(dict(alone, items=[five]), GOOD / "part.step",
                 joints=GOOD / "joints.json", state=GOOD / "state.json")["items"][0]
check("a joint 5 on a four-joint arm is could_not_measure, never a pass or a fail",
      r["result"] == "could_not_measure" and "not 5" in r["why"], r)

section("The footprint: its own rules")


def footprint(run, **over):
    fp = dict(ITEM["base-footprint"], **over)
    r = scorer.score(dict(alone, items=[fp]), RUNS[run] / "part.step",
                     joints=RUNS[run] / "joints.json", state=RUNS[run] / "state.json")
    return r["items"][0]


check("60 x 50 fits 120 x 120, and a 60 x 50 limit exactly (nothing to spare)",
      footprint("arm4_good")["result"] == "pass"
      and footprint("arm4_good", max_mm=[60, 50])["result"] == "pass")
check("a limit a hair under the base's short side fails, however it is written",
      footprint("arm4_good", max_mm=[120, 49.9])["result"] == "fail"
      and footprint("arm4_good", max_mm=[49.9, 120])["result"] == "fail"
      and footprint("arm4_good", max_mm=[59.9, 59.9])["result"] == "fail")
check("a 60 x 50 base fits a 50 x 60 limit turned (the square is read in either order)",
      footprint("arm4_good", max_mm=[50, 60])["result"] == "pass")
check("the base AND its servo are the grounded part: its footprint is the union "
      "of its two bodies, not of the lowest body alone",
      footprint("arm4_good")["measured"]["parts"] == ["Base"])
big = footprint("arm4_big_base")
check("a 130 mm base: 130 x 50 mm, a fail naming both sizes",
      big["result"] == "fail" and big["measured"]["extent_mm"] == [130.0, 50.0]
      and "130.0 x 50.0 mm in plan, over 120 x 120" in big["why"], big)
check("the links, which are longer than the base, are not read: the extent is the "
      "base's 60 x 50 even though the arm is 250 mm out",
      footprint("arm4_good", max_mm=[60, 50])["measured"]["extent_mm"] == [60.0, 50.0])

section("A missing input is could_not_measure, never a fail")
STEP = GOOD / "part.step"
GJ, GS = GOOD / "joints.json", GOOD / "state.json"


def verdict(**inputs):
    r = scorer.score(sheet, STEP, **inputs)
    return {i["id"]: i for i in r["items"]}


v = verdict()
check("with no joints.json the footprint is could_not_measure, with the reason, "
      "like every other joint item",
      v["base-footprint"]["result"] == "could_not_measure"
      and "no joints.json was given" in v["base-footprint"]["why"])
v = verdict(joints=GJ)
check("joints without a state.json: the footprint cannot find the base's bodies, "
      "and says so",
      v["base-footprint"]["result"] == "could_not_measure"
      and "state.json" in v["base-footprint"]["why"])
nobody = copy.deepcopy(good_joints)
for p in nobody["parts"]:
    p["is_grounded"] = False
v = verdict(joints=nobody, state=GS)
check("no part marked grounded: the chain's first part is the base, and the "
      "footprint reads it all the same (a part that is NOT grounded fails the "
      "chain item, which is that item's business)",
      v["base-footprint"]["result"] == "pass"
      and v["base-footprint"]["measured"]["parts"] == ["Base"])
no_chain = copy.deepcopy(nobody)
no_chain["joints"][3]["part_two"] = "Ghost"
v = verdict(joints=no_chain, state=GS)
check("no part grounded and two starting parts (no chain): could_not_measure, naming why",
      v["base-footprint"]["result"] == "could_not_measure"
      and "no base to measure" in v["base-footprint"]["why"], v["base-footprint"])
sheet_framed = dict(sheet, frame=["longest", "middle", "shortest"])
r = scorer.score(sheet_framed, STEP, joints=GJ, state=GS)
check("a sheet that turns the part into a frame cannot read world-coordinate joints",
      {i["id"]: i["result"] for i in r["items"]}["base-footprint"] == "could_not_measure")

section("The command line scores the new sheet")
p = subprocess.run([os.sys.executable, "-m", "benchmark.scorer", str(SHEET_PATH),
                    "--run", str(RUNS["arm4_big_base"]), "--json"],
                   capture_output=True, text=True, cwd=str(ROOT), timeout=600)
out = json.loads(p.stdout)
check("--run scores the folder: a 130 mm base fails base-footprint alone, exit 1",
      p.returncode == 1 and out["passed"] == 10
      and [i["id"] for i in out["items"] if i["result"] == "fail"] == ["base-footprint"])

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=77))
