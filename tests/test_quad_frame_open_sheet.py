"""The quad-frame-open acceptance sheet: the same frame as `quad-frame`, with the
LAYOUT left to the agent, so no number in the sheet belongs to a layout.

`benchmark/briefs.py` holds the brief, `benchmark/sheets/quad-frame-open.json`
the sheet, `tests/_quad_frame_open_fixture.py` one hand-made frame (not the
brief's layout, not `quad-frame`'s) and one variant per way it can fail. Pinned:

* the sheet loads through the REAL scorer, is named for its brief, has the eight
  items its note describes (the wall the brief no longer states was taken out
  on 2026-12-04, `BENCHMARK_SPECS.md`; its measurement stays in the scorer), in the brief's order, and every number in it is
  found in the brief's own words; it names no layout (no plate, arm or stand-off
  size, no body by volume, no wheelbase), it reads the part as built, and it has
  no blocked item (quad-frame's props-over-frame has no equivalent here);
* with FreeCAD (SKIPS otherwise): the frame passes all eight items, and each of
  13 variants, built to break one thing, fails that item (motor holes on a
  19 mm square, discs 10 mm apart, stack holes in one plate, arms with no
  bolt holes, no strap slots, one slot, 14 mm slots, a bar across a slot,
  arms sunk 1 mm into the plate, 8 mm plates, two bodies); a 1.5 mm
  plate, which the brief no longer forbids, passes and
  no other, but for the one cascade named below;
* two things the sheet says it cannot do are shown, not hidden: a plate and a
  bored stand-off read as two plates (`open_stack_plate_and_post` passes
  stack-holes), and a strap slot's blocker is seen only because the item reads
  the other bodies (`clear_of`).
"""
import copy
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section
from _score_parallel import score_many

import kernel_client
from benchmark import briefs, scorer

SHEET_PATH = ROOT / "benchmark" / "sheets" / "quad-frame-open.json"

# ═════════════════════════════════════════════════════════════════════════════
section("The sheet loads through the real scorer")

sheet = scorer.load_sheet(SHEET_PATH)
items = sheet["items"]
IDS = [i["id"] for i in items]
ITEM = {i["id"]: i for i in items}
BRIEF = briefs.BRIEFS["quad-frame-open"]
check("the brief is named quad-frame-open, like the sheet's file and the brief's key",
      sheet["brief"] == "quad-frame-open" == SHEET_PATH.stem
      and "quad-frame-open" in briefs.BRIEFS)
check("eight items, and says so; a note and the sources are written down",
      len(items) == 8 and sheet["max_items"] == 8 and sheet["note"]
      and set(sheet["sources"]) >= {"motor", "stack", "bolts", "numbers"}, len(items))
check("ids are unique and the items are scored as the plan says",
      len(set(IDS)) == 8
      and [f"{i['kind']}/{i['of']}" for i in items]
      == ["count/bodies", "count/hole_patterns", "clearance/props_apart",
          "count/hole_patterns", "count/hole_patterns", "count/openings",
          "interference/pairwise", "size/volume"], IDS)
check("the items, in the brief's order",
      IDS == ["parts", "motor-holes", "props-apart", "stack-holes", "bolted",
              "strap-slots", "no-overlap", "volume"], IDS)
check("no item is blocked or visual, and there is no props-over-frame",
      all("blocked" not in i and i["kind"] != "visual" for i in items)
      and "props-over-frame" not in IDS and "plane_mm" not in json.dumps(items))
check("the part is read as built (Z is up in the brief), and a frame of longest, "
      "middle, shortest would have moved the slots' face",
      sheet["frame"] == "as_built")

section("It names no layout, and every number is the brief's")
check("the brief says the layout is the agent's and gives no plate, arm or wheelbase size",
      "You choose the layout" in BRIEF and "wheelbase" in BRIEF
      and not re.search(r"\b(100|158|223|190|125)\b", BRIEF) and "\n" not in BRIEF)
check("the only body named is the bottommost, by its lowest z: nothing by volume or size",
      sheet["bodies"] == {"bottom": {"by": "zmin", "rank": 1}})
check("the sheet's numbers are the only ones in the brief: 16 x 16, 30.5 x 30.5, 3.2 to "
      "3.6, 130, 15, 16 x 3, 5, 110 cm3, and no other length",
      all(t in BRIEF for t in ("16 × 16 mm", "30.5 × 30.5 mm", "3.2 to 3.6 mm",
                               "130 mm", "15 mm apart", "16 × 3 mm", "within 5 mm",
                               "110 cm³")))
sq = lambda h: [[-h, -h], [h, -h], [h, h], [-h, h]]                      # noqa: E731
check("the motor pattern is a 16 mm square, the stack's a 30.5 mm square",
      ITEM["motor-holes"]["pattern_mm"] == sq(8) and ITEM["props-apart"]["pattern_mm"] == sq(8)
      and ITEM["stack-holes"]["pattern_mm"] == sq(15.25))
check("every hole is 3.2 to 3.6 mm, 0.3 mm position tolerance, as in quad-frame, and "
      "the parts library's ISO 273 M3 clearance range",
      all(ITEM[k]["diameter_mm"] == [3.2, 3.6] and ITEM[k]["tol_mm"] == 0.3
          for k in ("motor-holes", "props-apart", "stack-holes", "bolted")))
m3 = json.loads((ROOT / "parts" / "fastener" / "iso-273-m3-holes.json")
                .read_text(encoding="utf-8"))["params"]
check("...which is the library's own range",
      ITEM["motor-holes"]["diameter_mm"] == [m3["clearance_fine"]["value"],
                                             m3["clearance_coarse"]["value"]])
check("four motors, 130 mm discs (the brief's number, not 5.1 x 25.4), 15 mm apart",
      ITEM["motor-holes"]["equals"] == 4 and ITEM["props-apart"]["motors"] == 4
      and ITEM["props-apart"]["prop_diameter_mm"] == 130
      and ITEM["props-apart"]["min_gap_mm"] == 15)
turns = list(range(90))
check("the motor and stack squares are looked for at every whole degree 0 to 89 "
      "(the layout may turn them)",
      all(ITEM[k]["rotations_deg"] == turns
          for k in ("motor-holes", "props-apart", "stack-holes")))
check("the stack goes through at least two bodies, and exactly one such square",
      ITEM["stack-holes"]["in_bodies_min"] == 2 and ITEM["stack-holes"]["equals"] == 1)
check("bolted is a pattern of ONE hole through two bodies, at least 6 of them "
      "(the stack's four and two more), and the note says what it cannot tell",
      ITEM["bolted"]["pattern_mm"] == [[0, 0]] and ITEM["bolted"]["in_bodies_min"] == 2
      and ITEM["bolted"]["min"] == 6 and "cannot tell which pair" in sheet["note"])
check("two slots of 16 x 3 on the bottommost body's -Z face, within 5 mm (the kind's "
      "default depth), the other bodies counted as blockers",
      ITEM["strap-slots"]["face"] == "-Z" and ITEM["strap-slots"]["body"] == "bottom"
      and ITEM["strap-slots"]["min_mm"] == [16, 3] and ITEM["strap-slots"]["equals"] == 2
      and "depth_mm" not in ITEM["strap-slots"] and ITEM["strap-slots"]["clear_of"] == "all")
check("no overlap, 0.5 mm3 as in quad-frame; 110 000 mm3 (110 cm3); five bodies at least; "
      "no wall item, and the brief no longer names one",
      ITEM["no-overlap"]["max_mm3"] == 0.5 and "wall" not in ITEM
      and "thinner" not in BRIEF
      and ITEM["volume"]["max_mm3"] == 110000 and ITEM["parts"]["min"] == 5)
check("quad-frame's items that this sheet reuses are the same but for the numbers "
      "the brief changed",
      all({k: v for k, v in ITEM[i].items()
           if k not in ("says", "rotations_deg", "prop_diameter_mm", "min_gap_mm",
                        "in_bodies_min", "equals", "body", "clear_of", "max_mm3", "min")}
          == {k: v for k, v in qf.items() if k not in
              ("says", "rotations_deg", "prop_diameter_mm", "min_gap_mm",
               "in_bodies_min", "equals", "body", "clear_of", "max_mm3", "min")}
          for i, qf in [(i["id"], i) for i in
                        scorer.load_sheet(ROOT / "benchmark" / "sheets"
                                          / "quad-frame.json")["items"]
                        if i["id"] in ("motor-holes", "props-apart")]))

section("The validator takes the new option and refuses a bad one")


def broken(item_id, **change):
    s = copy.deepcopy(sheet)
    next(i for i in s["items"] if i["id"] == item_id).update(change)
    return scorer.validate(s)


check("the sheet itself validates", scorer.validate(sheet) == [])
check("clear_of is 'all' or nothing",
      any("clear_of" in p for p in broken("strap-slots", clear_of="some")))
check("a single-point pattern is a pattern", broken("bolted", pattern_mm=[[0, 0]]) == [])

# ═════════════════════════════════════════════════════════════════════════════
FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with — " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=22))

TMP = Path(tempfile.mkdtemp(prefix="athena-quadopen-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_quad_frame_open_fixture.py")],
               env=env, capture_output=True, timeout=600, cwd=str(TMP))
STEP = {p.stem: str(p) for p in FIX.glob("*.step")}

section("The fixtures were built")
check("a good frame and 16 variants", len(STEP) == 17 and "open_good" in STEP, sorted(STEP))

#: The frames scored against the whole sheet as it is, measured together.
WHOLE = ["open_nurbs_arms", "open_slots_y", "open_good", "open_thin"]
AS_IS = dict(zip(WHOLE, score_many([(sheet, STEP[v], None) for v in WHOLE])))

section("Two frames as good as the good one, made differently, pass too (exp2)")
for v in ("open_nurbs_arms", "open_slots_y"):
    r = AS_IS[v]
    check(f"{v}: every item passes", r["pass"],
          {x["id"]: x["result"] for x in r["items"]})

section("The hand-made frame passes the sheet")
good = AS_IS["open_good"]
by_id = {r["id"]: r for r in good["items"]}
check("every item passes and the sheet is a pass",
      good["pass"] and good["passed"] == 8 == good["measured_items"],
      {k: r["result"] for k, r in by_id.items()})
check("ten bodies; four motors on a 150 mm square at 45 degrees, found by "
      "the whole-degree search",
      by_id["parts"]["measured"]["count"] == 10
      and by_id["motor-holes"]["measured"]["count"] == 4
      and sorted(map(tuple, by_id["motor-holes"]["measured"]["centres_mm"]))
      == [(-75.0, -75.0), (-75.0, 75.0), (75.0, -75.0), (75.0, 75.0)])
check("the discs are 20 mm apart (150 - 130)",
      abs(by_id["props-apart"]["measured"]["least_tip_gap_mm"] - 20.0) < 0.05,
      by_id["props-apart"]["measured"])
check("the stack goes through three bodies (plate, stand-off, plate)",
      by_id["stack-holes"]["measured"]["bodies_per_occurrence"] == [3])
check("12 sites go through two or more bodies: the stack's four and the arms' eight",
      by_id["bolted"]["measured"]["count"] == 12, by_id["bolted"]["measured"]["count"])
check("two slots of 18 x 4 mm",
      by_id["strap-slots"]["measured"]["sizes_mm"] == [[18.0, 4.0], [18.0, 4.0]])
check("no overlap at all, 83 cm3 (under 110)",
      by_id["no-overlap"]["measured"]["worst_overlap_mm3"] == 0.0
      and 70000 < by_id["volume"]["measured"]["volume_mm3"] < 110000,
      by_id["volume"]["measured"])
check("the figure material_mm3 is the volume item's own number, compared and not judged",
      good["figures"] == {"material_mm3": by_id["volume"]["measured"]["volume_mm3"]},
      good["figures"])

section("Each variant fails the item that names what was broken")
#: variant -> the items it must fail, and no others once everything is scored.
#: A motor pattern that is not found cannot place the discs, so props-apart is
#: could_not_measure there, never a fail.
BROKEN = {
    "open_motor_19": ["motor-holes"],
    "open_props_close": ["props-apart"],
    "open_stack_one_plate": ["stack-holes"],
    "open_unbolted": ["bolted"],
    "open_no_slots": ["strap-slots"],
    "open_one_slot": ["strap-slots"],
    "open_small_slots": ["strap-slots"],
    "open_slot_blocked": ["strap-slots"],
    "open_overlap": ["no-overlap"],
    "open_heavy": ["volume"],
    "open_monolith": ["parts"],
}
scored = score_many([(sheet, STEP[v], None) for v in BROKEN])
SCORED = dict(zip(BROKEN, scored))
for variant, ids in BROKEN.items():
    res = {r["id"]: r["result"] for r in SCORED[variant]["items"]}
    failed = sorted(k for k, v in res.items() if v == "fail")
    unmeasured = sorted(k for k, v in res.items() if v == "could_not_measure")
    check(f"{variant}: fails {ids} and nothing else",
          failed == sorted(ids), res)
    check(f"{variant}: the sheet is not a pass, and the only thing unmeasured is "
          "props-apart, for want of motors",
          SCORED[variant]["pass"] is False
          and unmeasured == (["props-apart"] if variant == "open_motor_19" else []),
          unmeasured)
covered = {i for ids in BROKEN.values() for i in ids}
check("every item of the sheet is failed by some variant", covered == set(IDS),
      set(IDS) - covered)


def item_of(variant, item_id):
    return next(r for r in SCORED[variant]["items"] if r["id"] == item_id)


check("a motor pattern that is not found is a fail with a count of 0, not a crash",
      item_of("open_motor_19", "motor-holes")["measured"]["count"] == 0)
check("discs 10 mm apart say so",
      abs(item_of("open_props_close", "props-apart")["measured"]["least_tip_gap_mm"]
          - 10.0) < 0.05 and "least_tip_gap_mm" in item_of("open_props_close",
                                                           "props-apart")["measured"])
check("solid stand-offs and a plain top plate leave the stack in one body, and "
      "that is the only thing wrong (arms are still bolted)",
      item_of("open_stack_one_plate", "stack-holes")["measured"]["bodies_per_occurrence"] == [1]
      and item_of("open_stack_one_plate", "bolted")["result"] == "pass")
check("arms without bolt holes leave only the stack's 4 holes through two bodies, "
      "and the stack is still right",
      item_of("open_unbolted", "bolted")["measured"]["count"] == 4
      and item_of("open_unbolted", "stack-holes")["result"] == "pass")
check("no slots, one slot and 14 mm slots count 0, 1 and 0 openings",
      [item_of(v, "strap-slots")["measured"]["-Z"]["count"]
       for v in ("open_no_slots", "open_one_slot", "open_small_slots")] == [0, 1, 0])
check("a bar across one slot leaves one open (the other)",
      item_of("open_slot_blocked", "strap-slots")["measured"]["-Z"]["count"] == 1)
check("arms 1 mm into the plate overlap it by 100 mm3 or more",
      item_of("open_overlap", "no-overlap")["measured"]["worst_overlap_mm3"] > 100)
thin = AS_IS["open_thin"]
check("a 1.5 mm plate passes every item: the brief states no wall",
      thin["pass"], {x["id"]: x["result"] for x in thin["items"]})
check("...and weighs less, which the figure shows",
      thin["figures"]["material_mm3"] < good["figures"]["material_mm3"],
      (thin["figures"], good["figures"]))
WALL = {"id": "wall", "kind": "wall", "of": "min", "min_mm": 2.0,
        "says": "the dropped item, kept as a measurement of the scorer"}
dropped = scorer.score(dict({k: v for k, v in sheet.items() if k not in ("items", "figures")},
                            items=[WALL]), STEP["open_thin"])
check("the wall measurement stays in the scorer: it still reads the 1.5 mm plate",
      abs(dropped["items"][0]["measured"]["min_mm"] - 1.5) < 0.05,
      dropped["items"][0]["measured"])
check("8 mm plates are over 110 000 mm3",
      item_of("open_heavy", "volume")["measured"]["volume_mm3"] > 110000)
check("a plate, arms and stand-offs in one body is two bodies",
      item_of("open_monolith", "parts")["measured"]["count"] == 2
      and item_of("open_monolith", "bolted")["result"] == "pass")

section("What the sheet says it cannot do, shown")
approx = scorer.score(dict({k: v for k, v in sheet.items() if k not in ("items", "figures")},
                           items=[ITEM["stack-holes"]]), STEP["open_stack_plate_and_post"])
check("a bored stand-off under a top plate with no holes is read as the stack going "
      "through two bodies: the approximation in the sheet's note, not a bug",
      approx["items"][0]["result"] == "pass"
      and approx["items"][0]["measured"]["bodies_per_occurrence"] == [2]
      and "plate and a bored stand-off" in sheet["note"])
without_clear = dict(ITEM["strap-slots"])
del without_clear["clear_of"]
r = scorer.score(dict({k: v for k, v in sheet.items() if k not in ("items", "figures")},
                      items=[without_clear]), STEP["open_slot_blocked"])["items"][0]
check("without clear_of a bar across the slot is not seen (the openings kind reads "
      "the slotted body alone), which is why the sheet asks for it",
      r["result"] == "pass" and r["measured"]["count"] == 2)
level = scorer.score(dict({k: v for k, v in sheet.items() if k not in ("items", "figures")},
                          items=[ITEM["strap-slots"]]), STEP["open_level_arms"])["items"][0]
check("arms level with the plate, listed before it: the bottommost body is the "
      "larger of the tie, the plate, so its two slots are found",
      level["result"] == "pass" and level["measured"]["count"] == 2, level)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=68))
