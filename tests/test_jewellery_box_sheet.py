"""The jewellery-box acceptance sheet: a hinged box asked the way a person asks.

`benchmark/briefs.py` holds the brief (one sentence, one size, a material and
one behaviour), `benchmark/sheets/jewellery-box.json` the sheet. The sheet
scores what the box DOES: a lid that swings open at the back and closes flat,
on a pin that turns in a bore; it never reads where the pin sits in height
(the old `hinged-box` sheet's `hinge-axis` failed nearly every run because the
agents put the pin at the lid split). Five new kinds read the declared joint
(`BENCHMARK.md` 3.3). Pinned, each check broken on purpose:

* the sheet loads through the REAL scorer, asks for its eight items plus one
  for a person, and every number in it is the brief's or the sheet's own,
  named in `sources`; the brief has no coordinate and no internal dimension;
* the validator refuses a malformed new item;
* with FreeCAD (SKIPS otherwise): a hand-made box (`_jewellery_box_fixture.py`)
  passes all eight items; a box with a pin printed onto the lid (the brief's
  "or equivalent") passes too; each of ten variants fails the item that names
  what was broken and no other (one cascade is inherent: a lid sunk into the
  base is an overlap, which `closes` and `no-overlap` both measure); a sheet
  tightened on one number fails the good box on that item only; an input
  that is missing is `could_not_measure`, never a fail.
"""
import copy
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

from benchmark import briefs, scorer

SHEET_PATH = ROOT / "benchmark" / "sheets" / "jewellery-box.json"

# ═════════════════════════════════════════════════════════════════════════════
section("The sheet loads through the real scorer")

sheet = scorer.load_sheet(SHEET_PATH)
items = sheet["items"]
IDS = [i["id"] for i in items]
ITEM = {i["id"]: i for i in items}
BRIEF = briefs.BRIEFS["jewellery-box"]
check("the brief is named jewellery-box, like the sheet's file and the brief's key",
      sheet["brief"] == "jewellery-box" == SHEET_PATH.stem and "jewellery-box" in briefs.BRIEFS)
check("nine items (eight measured, one for a person), the note and sources written down",
      len(items) == 9 and sheet["note"]
      and set(sheet["sources"]) >= {"brief", "size", "wall", "pin", "hinge", "closes"}, len(items))
check("the items, in the order a person reads the brief",
      IDS == ["outside", "wall", "hinge-joint", "hinge-at-back", "pin-fit", "opens",
              "closes", "no-overlap", "looks-right"], IDS)
check("each is scored as the plan says",
      [f"{i['kind']}/{i.get('of')}" for i in items[:8]]
      == ["size/outside", "wall/min", "count/joints", "position/joint_at_edge",
          "interference/hinge_fit", "motion/sweep", "interference/joint_closed",
          "interference/pairwise"])
check("the last item is for a person and is not counted", items[8]["kind"] == "visual")
check("nothing is in a named frame: joints are in world coordinates, as built",
      "frame" not in sheet and "bodies" not in sheet and "refs" not in sheet)

section("The brief is a person's, and every number is the brief's or the sheet's own")
check("one sentence of the box and one of what the lid does, no coordinate, no axis, "
      "no wall, no pin or clearance, no joint",
      BRIEF == "A small hinged box for earrings, about 80 × 60 × 45 mm, 3D printed in "
               "PETG. The lid swings open at the back and closes flat."
      and not re.search(r"\b(x|y|z|axis|pin|wall|clearance|joint|coordinate)\b", BRIEF, re.I)
      and "\n" not in BRIEF, BRIEF)
check("the size is the brief's 80 x 60 x 45 mm, each within the sheet's 3 mm",
      ITEM["outside"]["mm"] == [80, 60, 45] and ITEM["outside"]["tol_mm"] == 3
      and "80 × 60 × 45 mm" in BRIEF)
check("the wall is the sheet's 1.2 mm (the brief states none)",
      ITEM["wall"]["min_mm"] == 1.2 and "wall" not in BRIEF)
check("one revolute joint in a chain", ITEM["hinge-joint"]["equals"] == 1
      and ITEM["hinge-joint"]["motion"] == "revolute" and ITEM["hinge-joint"]["chained"])
check("the hinge is AT an edge (30 %) and its height is not a field of the item",
      ITEM["hinge-at-back"]["within_fraction"] == 0.3
      and set(ITEM["hinge-at-back"]) == {"id", "says", "kind", "of", "joint", "within_fraction"})
check("the pin's clearance is the owner's 0.2 to 0.5 mm, from hinged-box",
      ITEM["pin-fit"]["diametral_mm"] == [0.2, 0.5]
      and json.loads((ROOT / "benchmark" / "sheets" / "hinged-box.json").read_text())
      ["items"][4]["diametral_mm"] == [0.2, 0.5])
check("the lid turns 90 degrees in either direction (the favourable one), in 5 degree steps",
      ITEM["opens"]["sweeps"] == [{"joint": 1, "either_way_deg": 90}]
      and ITEM["opens"]["step_deg"] == 5 and ITEM["opens"]["max_mm3"] == 1)
hb = {i["id"]: i for i in json.loads((ROOT / "benchmark" / "sheets" / "hinged-box.json")
                                    .read_text())["items"]}
check("closed means the owner's 0.5 mm gap and 1 mm3 of overlap, from hinged-box",
      ITEM["closes"]["max_gap_mm"] == hb["closes"]["max_gap_mm"] == 0.5
      and ITEM["closes"]["max_mm3"] == 1)
check("the old hinged-box sheet and its brief are untouched",
      briefs.BRIEFS["hinged-box"].endswith("3D printed in PETG.")
      and hb["hinge-axis"]["near_edge_mm"] == 6)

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
check("a fraction is above 0 and at most 1, and the item needs one",
      any("fraction" in p for p in broken("hinge-at-back", within_fraction=0))
      and any("fraction" in p for p in broken("hinge-at-back", within_fraction=1.5))
      and any("within_fraction" in p for p in without("hinge-at-back", "within_fraction")))
check("the fit needs a joint and a range",
      any("joint" in p for p in without("pin-fit", "joint"))
      and any("diametral_mm" in p for p in broken("pin-fit", diametral_mm=[0.5, 0.2])))
check("the closed item needs its gap",
      any("max_gap_mm" in p for p in without("closes", "max_gap_mm")))
check("the outside item needs three sizes and a tolerance",
      any("mm" in p for p in broken("outside", mm=[80, 60]))
      and any("tol_mm" in p for p in without("outside", "tol_mm")))
check("an item with an unknown field is refused",
      any("unknown fields" in p for p in broken("hinge-at-back", height_mm=30)))

# ═════════════════════════════════════════════════════════════════════════════
import kernel_client  # noqa: E402

FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with — " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=23))

TMP = Path(tempfile.mkdtemp(prefix="athena-jbox-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_jewellery_box_fixture.py")],
               env=env, capture_output=True, timeout=600, cwd=str(TMP))
RUNS = {p.name: p for p in FIX.iterdir() if (p / "part.step").is_file()}

section("The fixtures were built")
check("a good box, a box with an integral pin, and ten variants, each a run folder",
      len(RUNS) == 12 and {"box_good", "box_integral_pin"} <= set(RUNS)
      and all((p / "joints.json").is_file() and (p / "state.json").is_file()
              for p in RUNS.values()), sorted(RUNS))


def run_machine(name):
    return {"joints": RUNS[name] / "joints.json", "state": RUNS[name] / "state.json"}


section("The hand-made box passes all eight items")
good = scorer.score_run(sheet, RUNS["box_good"])
got = {r["id"]: r for r in good["items"]}
check("every measured item passes, the visual one is for a person, the sheet is a pass",
      good["pass"] and good["passed"] == 8 == good["measured_items"]
      and got["looks-right"]["result"] == "for_a_person", good["passed"])
check("the outside is 80 x 60 x 45 whichever way the faces are sorted (knuckles do not count)",
      got["outside"]["measured"]["sorted_mm"] == [45.0, 60.0, 80.0], got["outside"]["measured"])
check("the hinge is along X, 4 mm from the back of a box 67 mm deep with its knuckles: "
      "6 % of the way across",
      got["hinge-at-back"]["measured"]["axis"] == "x"
      and abs(got["hinge-at-back"]["measured"]["edge_mm"] - 3.5) < 0.01
      and got["hinge-at-back"]["measured"]["fraction"] < 0.06,
      got["hinge-at-back"]["measured"])
check("the pin and the bore are 0.3 mm apart on the diameter, in all three bores, and "
      "no bore is without a pin",
      got["pin-fit"]["measured"]["diametral_mm"] == [0.3]
      and got["pin-fit"]["measured"]["bores_without_pin"] == []
      and got["pin-fit"]["measured"]["bores"] == 3, got["pin-fit"]["measured"])
sw = got["opens"]["measured"]["sweeps"][0]
check("the lid opens the way that is clear (a negative turn: a positive one drives it "
      "into the base), all 90 degrees",
      sw["chosen_sign"] == -1 and sw["clear_to_deg"]["-"] == 90.0
      and sw["clear_to_deg"]["+"] < 90.0, sw)
check("closed, the lid and the base touch: no overlap and no gap at the rim",
      got["closes"]["measured"]["overlap_mm3"] < 1
      and got["closes"]["measured"]["max_gap_mm"] < 0.1
      and got["closes"]["measured"]["base"] == "Base"
      and got["closes"]["measured"]["lid"] == "Lid", got["closes"]["measured"])

section("A pin printed onto the lid is a pin: the brief's 'or equivalent'")
res = scorer.score_run(sheet, RUNS["box_integral_pin"])
check("two bodies instead of three, no separate pin, and every item still passes",
      res["pass"] and res["passed"] == 8
      and {r["id"]: r for r in res["items"]}["pin-fit"]["measured"]["bosses"] >= 1, res["passed"])

section("Each variant fails the item that names what was broken")
#: variant -> the items it must fail, and no others. The one cascade is inherent:
#: a lid sunk into the base is an overlap that `closes` and `no-overlap` both measure.
BROKEN = {
    "box_big": ["outside"],
    "box_thin": ["wall"],
    "box_slider": ["hinge-joint"],
    "box_swivel": ["hinge-at-back"],
    "box_pin_loose": ["pin-fit"],
    "box_pin_tight": ["pin-fit"],
    "box_no_pin": ["pin-fit"],
    "box_stop": ["opens"],
    "box_gap": ["closes"],
    "box_sunk": ["closes", "no-overlap"],
}
scored = scorer.score_many([(sheet, RUNS[v] / "part.step", None, run_machine(v))
                            for v in BROKEN])
SCORED = dict(zip(BROKEN, scored))
for variant, ids in BROKEN.items():
    res = {r["id"]: r["result"] for r in SCORED[variant]["items"]}
    failed = sorted(k for k, v in res.items() if v == "fail")
    check(f"{variant}: fails {ids} and nothing else, and nothing is unmeasured",
          failed == sorted(ids) and "could_not_measure" not in res.values(), res)
    check(f"{variant}: the sheet is not a pass", SCORED[variant]["pass"] is False)


def item_of(variant, item_id):
    return next(r for r in SCORED[variant]["items"] if r["id"] == item_id)


check("a 100 mm box says 100 where 80 was asked",
      "100.0 where 80" in item_of("box_big", "outside")["why"])
check("a vertical pin turns the lid flat: it opens (nothing is hit) and fits, but the axis is Z",
      item_of("box_swivel", "opens")["result"] == "pass"
      and item_of("box_swivel", "pin-fit")["result"] == "pass"
      and "not horizontal" in item_of("box_swivel", "hinge-at-back")["why"])
check("a slider declared on a hinge leaves no revolute joint, though the lid still turns "
      "about its axis",
      item_of("box_slider", "hinge-joint")["why"] == "0, not 1"
      and item_of("box_slider", "opens")["result"] == "pass")
check("a loose pin is 1.0 mm on the diameter and a tight one 0.1, each said in the reason",
      item_of("box_pin_loose", "pin-fit")["measured"]["diametral_mm"] == [1.0]
      and item_of("box_pin_tight", "pin-fit")["measured"]["diametral_mm"] == [0.1])
check("a box with bored knuckles and no pin fails the fit saying the bores hold no pin, and "
      "its lid still turns (nothing stops it: the sheet reads the pin where it is)",
      "hold no pin" in item_of("box_no_pin", "pin-fit")["why"]
      and item_of("box_no_pin", "opens")["result"] == "pass")
hit = item_of("box_stop", "opens")["measured"]["first_collision"]
check("a buttress behind the hinge is hit by the lid turning open (and the other way is "
      "blocked by the base), and the report names the angle and the parts",
      hit["joint"] == "hinge" and -90 < hit["angle_deg"] < 0
      and sorted(hit["parts"]) == ["Base", "Lid"],
      hit)
check("a base 2 mm short leaves a 2.3 mm gap at the rim and nothing overlaps",
      item_of("box_gap", "closes")["measured"]["max_gap_mm"] > 2
      and item_of("box_gap", "no-overlap")["result"] == "pass")
check("a lid sunk 1.5 mm into the base shares 816 mm3 with it",
      abs(item_of("box_sunk", "closes")["measured"]["overlap_mm3"] - 816.0) < 1)

section("The numbers that are the sheet's own do bite")
alone = {k: v for k, v in sheet.items() if k != "items"}
STEP = RUNS["box_good"] / "part.step"


def one_item(change_item, **change):
    s = dict(alone, items=[dict(ITEM[change_item], **change)])
    return scorer.score(s, STEP, **run_machine("box_good"))["items"][0]


edge = one_item("hinge-at-back", within_fraction=0.04)
check("a hinge must be within 4 % of the way across: the good box is 5 % in and fails, "
      "saying so", edge["result"] == "fail" and "5 %" in edge["why"], edge["why"])
check("the hinge height is not read: a joint raised to the box's top (z 45) still passes",
      scorer.score(dict(alone, items=[ITEM["hinge-at-back"]]), STEP,
                   joints=dict(json.loads((RUNS["box_good"] / "joints.json").read_text()),
                               joints=[dict(j, origin=[0.0, 34.0, 45.0]) for j in
                                       json.loads((RUNS["box_good"] / "joints.json")
                                                  .read_text())["joints"]]),
                   state=RUNS["box_good"] / "state.json")["items"][0]["result"] == "pass")
check("...but a joint above the box is refused for it",
      scorer.score(dict(alone, items=[ITEM["hinge-at-back"]]), STEP,
                   joints=dict(json.loads((RUNS["box_good"] / "joints.json").read_text()),
                               joints=[dict(j, origin=[0.0, 34.0, 80.0]) for j in
                                       json.loads((RUNS["box_good"] / "joints.json")
                                                  .read_text())["joints"]]),
                   state=RUNS["box_good"] / "state.json")["items"][0]["result"] == "fail")
tight = one_item("pin-fit", diametral_mm=[0.35, 0.5])
check("a clearance range of 0.35 to 0.5 fails the 0.3 mm pin", tight["result"] == "fail")
sized = one_item("outside", mm=[80, 60, 40])
check("a 40 mm tall request fails the 45 mm box and says which size",
      sized["result"] == "fail" and "45.0 where 40" in sized["why"], sized["why"])
# "About 80 x 60 outside" reads two ways (exp3, 2026-11-27: every agent sized
# the whole part, hinge included). The good box's body is 60 deep and, with its
# knuckles, 67.5: either reading passes, and the result says which.
whole = one_item("outside", mm=[80, 67.5, 45])
check("a size the WHOLE part meets (knuckles included) passes, saying so",
      whole["result"] == "pass"
      and whole["measured"]["passed_as"] == "the whole part, hinge included", whole["measured"])
neither = one_item("outside", mm=[80, 64, 45])
check("a size neither reading meets fails, giving both",
      neither["result"] == "fail" and "the box body" in neither["why"]
      and "the whole part" in neither["why"], neither["why"])

section("A missing input is could_not_measure, never a fail")
JOINT_ITEMS = ["hinge-joint", "hinge-at-back", "pin-fit", "opens", "closes"]
r = scorer.score(sheet, STEP)
v = {i["id"]: i["result"] for i in r["items"]}
check("with no joints.json the five items that read the joint are could_not_measure, "
      "with the reason, and the three that need none are scored as before",
      all(v[k] == "could_not_measure" for k in JOINT_ITEMS)
      and all(v[k] == "pass" for k in ("outside", "wall", "no-overlap"))
      and all("no joints.json was given" in i["why"] for i in r["items"]
              if i["id"] in JOINT_ITEMS), v)
check("...so the sheet is not a pass, and nothing was called a fail",
      r["pass"] is False and "fail" not in v.values() and r["could_not_measure"] == 5)
v = {i["id"]: i["result"] for i in scorer.score(
    sheet, STEP, joints=RUNS["box_good"] / "joints.json")["items"]}
check("joints without a state.json: the items that name the parts cannot be measured "
      "(the lid and the base are found by it), and none is a fail",
      v["closes"] == "could_not_measure" and v["opens"] == "could_not_measure"
      and "fail" not in v.values(), v)
sheet_framed = dict(sheet, frame=["longest", "middle", "shortest"])
r = scorer.score(sheet_framed, STEP, **run_machine("box_good"))
check("a sheet that turns the part into a frame cannot read world-coordinate joints",
      {i["id"]: i["result"] for i in r["items"]}["hinge-at-back"] == "could_not_measure")

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=66))
