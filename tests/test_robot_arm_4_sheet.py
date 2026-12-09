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
* since 2026-12-04 (`BENCHMARK_SPECS.md`) the brief is a specification (20 g
  held straight out at 230 mm or more, no tipping) and no item asks how the arm
  is built (parallel axes, a joint on its servo's shaft, a 2 mm wall were
  dropped);
* with FreeCAD (SKIPS otherwise): a hand-made four-joint arm
  (`_robot_arm_4_fixture.py`) passes all eleven items, and each of 9 variants,
  built to break one thing, fails that item and no other (one cascade is
  inherent and named: a 420 mm arm is also too heavy to lift its 20 g and
  tips), while three built another way (a wrist off its shaft, a rolling wrist,
  a 1.5 mm link) pass every item. The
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
      and sheet["note"] and set(sheet["sources"]) == {"servo", "numbers"}, len(items))
check("the eleven items, in robot-arm's order and the footprint last",
      IDS == ["joint-chain", "base-axis", "reach", "straight-out", "servos",
              "no-collision", "holds-payload", "no-tipping", "rest-interference",
              "print-bed", "base-footprint"], IDS)
check("each is scored as the plan says, only the footprint being a new kind",
      [f"{i['kind']}/{i['of']}" for i in items]
      == ["count/joints", "position/joint_axis", "size/reach", "position/arm_level",
          "count/servos", "motion/sweep", "motion/static_torque", "position/balance",
          "interference/pairwise", "size/envelope", "size/footprint"])
check("nothing on the sheet asks HOW the arm is built",
      not {"joint_axes_alike", "servo_axes", "servo_on_axis"} & {i["of"] for i in items}
      and "wall" not in {i["kind"] for i in items} and "parallel" not in BRIEF
      and "thinner" not in BRIEF)
check("the lift is the brief's: 20 g at the tip, straight out, not tipping",
      ITEM["holds-payload"]["payload_g"] == ITEM["no-tipping"]["payload_g"] == 20
      and ITEM["holds-payload"]["rating_nm"] == 0.15 and "20 g" in BRIEF
      and "must not tip over" in BRIEF and ITEM["straight-out"]["to_joint"] == 4)
check("nothing is in a named frame (joints are world coordinates), and no item is "
      "blocked or visual",
      "frame" not in sheet and "bodies" not in sheet and "refs" not in sheet
      and all("blocked" not in i and i["kind"] != "visual" for i in items))

section("Every number is the brief's, or the SG90's own")
check("the brief is one paragraph, opening and closing as given",
      BRIEF.startswith("A 3D-printed desktop robot arm with four joints, in PLA at 1.24 g/cm³.")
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
SERVO = ("box_mm", "tol_mm", "volume_mm3", "volume_tol")
check("the servo item's box and volume are the block plus the 4 mm shaft, and every "
      "item that finds a servo states the same stand-in",
      ITEM["servos"]["box_mm"] == [length, width, height + 4]
      and abs(ITEM["servos"]["volume_mm3"] - nominal) < 0.05
      and all({k: ITEM[i][k] for k in SERVO} == {k: ITEM["servos"][k] for k in SERVO}
              for i in ("holds-payload", "no-tipping")))
check("four joints and at least four servos, one for each joint",
      ITEM["joint-chain"]["equals"] == 4 and ITEM["joint-chain"]["motion"] == "revolute"
      and ITEM["servos"]["min"] == 4)
check("the base axis is x = 0, y = 0, vertical, within 2 mm",
      ITEM["base-axis"]["through_mm"] == [0, 0] and ITEM["base-axis"]["axis"] == "Z"
      and ITEM["base-axis"]["tol_mm"] == 2 and "x = 0, y = 0" in BRIEF)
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
check("a 220 x 220 mm bed and 250 mm tall are the brief's",
      ITEM["print-bed"]["bed_mm"] == [220, 220]
      and ITEM["print-bed"]["max_height_mm"] == 250
      and "220 × 220 mm print bed" in BRIEF and "at most 250 mm tall" in BRIEF)
check("the base footprint is the brief's 120 x 120 mm",
      ITEM["base-footprint"]["max_mm"] == [120, 120] and "120 × 120 mm" in BRIEF)
check("the note says why the base is picked by what joints.json grounds, and what "
      "is not scored",
      "grounded" in sheet["note"] and "size/footprint" in sheet["note"]
      and "not scored" in sheet["note"])
arm3 = {i["id"]: i for i in scorer.load_sheet(ROOT / "benchmark" / "sheets" / "robot-arm.json")["items"]}
same = ("base-axis", "servos", "rest-interference", "print-bed", "holds-payload", "no-tipping")
check("...and the items it shares with robot-arm are the same but for what the "
      "brief changed (servo count, the payload)",
      all({k: v for k, v in ITEM[i].items() if k not in ("min", "says", "payload_g")}
          == {k: v for k, v in arm3[i].items() if k not in ("min", "says", "payload_g")} for i in same))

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
check("the tip is 241 mm from the axis, 5.3 deg off +X (the plate's far corner)",
      abs(got["reach"]["measured"]["reach_mm"] - 241.02) < 0.1
      and abs(got["reach"]["measured"]["off_deg"] - 5.28) < 0.1, got["reach"]["measured"])
check("four servos", got["servos"]["measured"]["servos"] == 4)
TQ = {j["joint"]: j["torque_nm"] for j in got["holds-payload"]["measured"]["joints"]}
check("with 20 g at the tip the shoulder holds 0.1259 N.m, the elbow 0.0266 and the wrist "
      "0.0145, all under 0.15; the 423.6 g machine stands 5.9 mm inside its footprint",
      abs(TQ["shoulder"] - 0.12594) < 2e-5 and abs(TQ["elbow"] - 0.02664) < 2e-5
      and abs(TQ["wrist"] - 0.01454) < 2e-5
      and abs(got["no-tipping"]["measured"]["margin_mm"] - 5.9) < 0.2, TQ)
swept = {s["joint"]: s for s in got["no-collision"]["measured"]["sweeps"]}
check("all four joints are swept, the base clear both ways, the shoulder only "
      "upwards (a positive turn drops the arm into the base), the wrist both ways",
      list(swept) == ["base", "shoulder", "elbow", "wrist"]
      and swept["base"]["clear_to_deg"] == {"+": 90.0, "-": 90.0}
      and swept["shoulder"]["clear_to_deg"] == {"+": 60.0, "-": 90.0}
      and swept["wrist"]["clear_to_deg"] == {"+": 90.0, "-": 90.0})
check("the combined pose is the three horizontal joints, each in its chosen sign "
      "(shoulder -90, elbow +90, wrist +90), and clear",
      got["no-collision"]["measured"]["combined"]
      == {"turns": [["shoulder", -90.0], ["elbow", 90.0], ["wrist", 90.0]],
          "collides": False})
check("nine bodies, none overlapping; the longest body is 144 mm",
      got["rest-interference"]["measured"] == {"bodies": 9, "fasteners_left_out": 0, "worst_overlap_mm3": 0.0}
      and max(max(e) for e in got["print-bed"]["measured"]["extents_mm"]) == 144.0)
check("the base is the grounded part, 120 x 50 mm in plan, on the table",
      got["base-footprint"]["measured"]["parts"] == ["Base"]
      and got["base-footprint"]["measured"]["extent_mm"] == [120.0, 50.0]
      and abs(got["base-footprint"]["measured"]["lowest_mm"]) < 0.01,
      got["base-footprint"]["measured"])

section("Each variant fails the item that names what was broken")
#: variant -> the items it must fail, and no others. One cascade is inherent: a
#: 420 mm arm is also too heavy at the end to lift its 20 g, and tips.
BROKEN = {
    "arm4_short": ["reach"],
    "arm4_three_servos": ["servos"],
    "arm4_slider": ["joint-chain"],
    "arm4_base_off": ["base-axis"],
    "arm4_fin": ["no-collision"],
    "arm4_disc": ["rest-interference"],
    "arm4_long": ["print-bed", "holds-payload", "no-tipping"],
    "arm4_big_base": ["base-footprint"],
}
#: Built another way than the dropped items asked: a wrist axis 3 mm off its
#: servo's shaft, a wrist that rolls about X, a 1.5 mm Link4.
ANOTHER_WAY = ["arm4_axis_off", "arm4_roll", "arm4_thin"]
scored = scorer.score_many([(sheet, RUNS[v] / "part.step", None,
                             {"joints": RUNS[v] / "joints.json",
                              "state": RUNS[v] / "state.json"}) for v in [*BROKEN, *ANOTHER_WAY]])
SCORED = dict(zip([*BROKEN, *ANOTHER_WAY], scored))
for variant, ids in BROKEN.items():
    res = {r["id"]: r["result"] for r in SCORED[variant]["items"]}
    failed = sorted(k for k, v in res.items() if v == "fail")
    check(f"{variant}: fails {ids} and nothing else, and nothing is unmeasured",
          failed == sorted(ids) and "could_not_measure" not in res.values(), res)
    check(f"{variant}: the sheet is not a pass", SCORED[variant]["pass"] is False)
for variant in ANOTHER_WAY:
    check(f"{variant}: built another way, it passes every item",
          SCORED[variant]["pass"] is True and SCORED[variant]["passed"] == 11,
          {r["id"]: r["result"] for r in SCORED[variant]["items"]})
covered = {i for ids in BROKEN.values() for i in ids}
check("every item of the sheet but the level pose is failed by some variant",
      covered == set(IDS) - {"straight-out"}, set(IDS) - covered)


def item_of(variant, item_id):
    return next(r for r in SCORED[variant]["items"] if r["id"] == item_id)


check("a 215 mm arm reaches 216 mm and says so",
      abs(item_of("arm4_short", "reach")["measured"]["reach_mm"] - 216.14) < 0.5
      and "under 230" in item_of("arm4_short", "reach")["why"],
      item_of("arm4_short", "reach")["measured"])
check("a slider wrist leaves three revolute joints in a chain of four",
      item_of("arm4_slider", "joint-chain")["why"] == "3, not 4")
check("a rolling wrist still turns clear and holds its 20 g (0.0211 N.m to spare)",
      item_of("arm4_roll", "no-collision")["result"] == "pass"
      and item_of("arm4_roll", "holds-payload")["result"] == "pass")
hit = item_of("arm4_fin", "no-collision")["measured"]["first_collision"]
check("a post on the base is hit by Link1 turning the base joint negative, between "
      "30 and 60 deg",
      hit["joint"] == "base" and -60 <= hit["angle_deg"] <= -30
      and sorted(hit["parts"]) == ["Base", "Link1"], hit)
check("a base 130 mm long says it is 130.0 x 50.0 over 120 x 120, and is the only "
      "item that minds",
      "130.0 x 50.0" in item_of("arm4_big_base", "base-footprint")["why"]
      and item_of("arm4_big_base", "print-bed")["result"] == "pass")
check("a 257 mm wrist link fits no way up on the bed, the only body that does not; the "
      "arm reaches, but cannot lift 20 g that far out",
      item_of("arm4_long", "print-bed")["why"].count("fits no way up") == 1
      and item_of("arm4_long", "reach")["result"] == "pass"
      and "shoulder must hold" in item_of("arm4_long", "holds-payload")["why"])

section("The sweep reads the fourth joint")
alone = {k: v for k, v in sheet.items() if k not in ("items", "figures")}
GOOD = RUNS["arm4_good"]
check("the good arm's figures are its weight, its shoulder's margin and its tipping margin",
      good["figures"]["mass_g"] == got["no-tipping"]["measured"]["total_g"]
      and abs(good["figures"]["torque_margin_nm"] - (0.15 - TQ["shoulder"])) < 2e-5
      and good["figures"]["tip_margin_mm"] == got["no-tipping"]["measured"]["margin_mm"], good["figures"])
tight = scorer.score(dict(alone, items=[dict(ITEM["holds-payload"], rating_nm=0.12)]), GOOD / "part.step",
                     joints=GOOD / "joints.json", state=GOOD / "state.json")["items"][0]
check("a servo rated 0.12 N.m fails the shoulder (0.1259) and not the elbow or the wrist",
      tight["result"] == "fail" and "shoulder must hold" in tight["why"]
      and "elbow" not in tight["why"] and "wrist" not in tight["why"], tight["why"])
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


check("120 x 50 fits 120 x 120, and a 120 x 50 limit exactly (nothing to spare)",
      footprint("arm4_good")["result"] == "pass"
      and footprint("arm4_good", max_mm=[120, 50])["result"] == "pass")
check("a limit a hair under either side of the base fails, however it is written",
      footprint("arm4_good", max_mm=[120, 49.9])["result"] == "fail"
      and footprint("arm4_good", max_mm=[49.9, 120])["result"] == "fail"
      and footprint("arm4_good", max_mm=[119.9, 119.9])["result"] == "fail")
check("a 120 x 50 base fits a 50 x 120 limit turned (the square is read in either order)",
      footprint("arm4_good", max_mm=[50, 120])["result"] == "pass")
check("the base AND its servo are the grounded part: its footprint is the union "
      "of its two bodies, not of the lowest body alone",
      footprint("arm4_good")["measured"]["parts"] == ["Base"])
big = footprint("arm4_big_base")
check("a 130 mm base: 130 x 50 mm, a fail naming both sizes",
      big["result"] == "fail" and big["measured"]["extent_mm"] == [130.0, 50.0]
      and "130.0 x 50.0 mm in plan, over 120 x 120" in big["why"], big)
check("the links, which reach past the base, are not read: the extent is the "
      "base's 120 x 50 even though the arm is 240 mm out",
      footprint("arm4_good", max_mm=[120, 50])["measured"]["extent_mm"] == [120.0, 50.0])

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
