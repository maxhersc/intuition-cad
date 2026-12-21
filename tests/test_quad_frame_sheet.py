"""The quad-frame acceptance sheet (a large brief for the agent tree) and the
five assembly measurements it needed in the scorer.

`TREE_BRIEFS.md` brief 6 is the text; `benchmark/sheets/quad-frame.json` is the
sheet. Three things are pinned, and each was broken on purpose (the mutation
is named beside it in the PR):

* the sheet loads through the REAL scorer, is named for its brief, asks for
  the 14 items its note's table lists, in that order, scored as that table's
  `Scored as` column says; a sheet over the default 8 items says so itself
  (`max_items`) and is refused without it;
* the one blocked item is the one the note says, with a reason, and is
  reported `could_not_measure` with that reason and never as a pass, and it
  stops the sheet passing; and every external number in the sheet is in the
  note beside a source that was fetched (a URL and the retrieval date);
* with FreeCAD (SKIPS otherwise): a hand-made frame passes every measured
  item, and each of 12 variants, built to break one thing, fails the item
  that names that thing (arm bolts 2 mm out, the motor pattern at 19 mm, the
  stack holes in one plate, a stand-off 1.5 mm off, overlapping arms, props
  5.5 mm over each other, a thin plate, a heavy frame, no strap slots, no
  camera mount, a big plate, a top plate in the prop plane).

The pure helpers (`pattern_occurrences`) need no FreeCAD and are checked first.
"""
import copy
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

from benchmark import measure, scorer

SHEET_PATH = ROOT / "benchmark" / "sheets" / "quad-frame.json"
NOTE = (ROOT / "docs" / "design" / "TREE_BRIEFS.md").read_text(encoding="utf-8")

# ═════════════════════════════════════════════════════════════════════════════
section("The sheet loads through the real scorer")

sheet = scorer.load_sheet(SHEET_PATH)
items = sheet["items"]
IDS = [i["id"] for i in items]
check("the brief is named quad-frame, like the sheet's file",
      sheet["brief"] == "quad-frame" == SHEET_PATH.stem, sheet["brief"])
check("it has 14 items and says so", len(items) == 14 and sheet["max_items"] == 14,
      len(items))
check("ids are unique", len(set(IDS)) == len(IDS), IDS)
check("exactly one visual item, and it is last",
      [i["id"] for i in items if i["kind"] == "visual"] == ["looks"]
      and items[-1]["id"] == "looks")

wide = copy.deepcopy(sheet)
del wide["max_items"]
problems = scorer.validate(wide)
check("without max_items a 14-item sheet is refused (the default stays 8)",
      any("4-8 items" in p for p in problems), problems)
too_many = copy.deepcopy(sheet)
too_many["max_items"] = 17
check("max_items above the ceiling is refused",
      any("max_items" in p for p in scorer.validate(too_many)))
too_many["max_items"] = "14"
check("max_items must be a whole number",
      any("max_items" in p for p in scorer.validate(too_many)))
short = copy.deepcopy(sheet)
short["max_items"] = 13
check("a sheet with more items than its own max_items is refused",
      any("4-13 items" in p for p in scorer.validate(short)),
      scorer.validate(short))

# The note's table: `| # | Id | Kind | Pass when | Scored as |`
rows = []
start = NOTE.index("## 2. The acceptance sheet")
for line in NOTE[start:NOTE.index("\n## 3.")].splitlines():
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if len(cells) == 5 and cells[0].isdigit():
        rows.append((int(cells[0]), cells[1].strip("`"), cells[2], cells[4]))
check("the note's table has one row per item, in the sheet's order",
      [r[1] for r in rows] == IDS, [r[1] for r in rows])
check("...numbered 1 to 14", [r[0] for r in rows] == list(range(1, 15)))
for (n, rid, kind, scored), it in zip(rows, items):
    m = re.search(r"`([a-z]+)/([a-z_]+)`", scored)
    got = f"{it['kind']}/{it.get('of')}"
    check(f"row {n} {rid}: kind and scored-as agree with the sheet",
          kind == it["kind"] and (m.group(0).strip("`") == got if m
                                  else it["kind"] == "visual"), (kind, scored, got))

section("The blocked item")
blocked = [i["id"] for i in items if "blocked" in i]
check("exactly props-over-frame is blocked", blocked == ["props-over-frame"],
      blocked)
b = next(i for i in items if i["id"] == "props-over-frame")
check("it says what is missing and who decides",
      "plane_mm" in b["blocked"] and "margin_mm" in b["blocked"]
      and "owner" in b["blocked"] and len(b["blocked"]) > 100)
check("it leaves out the two blank values and keeps the rest",
      "plane_mm" not in b and "margin_mm" not in b
      and b["prop_diameter_mm"] == 129.54 and b["motors"] == 4)
res = scorer._blocked(b)
check("a blocked item reports could_not_measure, with the reason",
      res["result"] == "could_not_measure"
      and res["why"].startswith("blocked, not measured: ")
      and b["blocked"] in res["why"], res)
unblocked = copy.deepcopy(sheet)
for i in unblocked["items"]:
    i.pop("blocked", None)
check("take the blocked word off and the two blank values are required again",
      any("plane_mm" in p for p in scorer.validate(unblocked)),
      scorer.validate(unblocked))
summary = scorer._summarise(sheet, [
    {"id": "a", "result": "pass"}, scorer._blocked(b),
    scorer._visual(next(i for i in items if i["id"] == "looks"))])
check("a sheet with a blocked item cannot pass, whatever else does",
      summary["pass"] is False and summary["could_not_measure"] == 1
      and summary["measured_items"] == 2 and summary["passed"] == 1, summary)

section("Every external number is sourced in the note")
check("the sources table names S1 to S6 and L1",
      all(f"| {s} |" in NOTE for s in ("S1", "S2", "S3", "S4", "S5", "S6", "L1")))
for sid in ("S1", "S2", "S3", "S4", "S5", "S6"):
    line = next(x for x in NOTE.splitlines() if x.startswith(f"| {sid} |"))
    check(f"{sid} has a URL and a recorded hash of the fetched text",
          "https://" in line and re.search(r"`[0-9a-f]{16}`", line), line[:80])
check("the retrieval date is recorded", "**2026-11-04**" in NOTE)
for number, why in (("129.54", "the prop diameter, 5.1 in"),
                    ("16 × 16", "the motor pattern"),
                    ("30.5", "the stack pattern"), ("3.2–3.6", "the bolt holes")):
    check(f"{number} ({why}) is in the note", number in NOTE)
check("the sheet's prop diameter is 5.1 in x 25.4",
      abs(b["prop_diameter_mm"] - 5.1 * 25.4) < 1e-9)
check("the motor pattern in the sheet is 16 mm square",
      sorted({abs(x) for p in items[3]["pattern_mm"] for x in p}) == [8]
      and len(items[3]["pattern_mm"]) == 4)
check("the stack pattern in the sheet is 30.5 mm square",
      sorted({abs(x) for p in items[4]["pattern_mm"] for x in p}) == [15.25])
m3 = json.loads((ROOT / "parts" / "fastener" / "iso-273-m3-holes.json")
                .read_text(encoding="utf-8"))["params"]
check("the bolt-hole range is the parts library's ISO 273 M3 clearance range",
      items[3]["diameter_mm"] == [m3["clearance_fine"]["value"],
                                  m3["clearance_coarse"]["value"]],
      (items[3]["diameter_mm"], m3["clearance_fine"]["value"]))

section("The pattern finder (no FreeCAD)")


def sites(*pts):
    return [{"uv": p, "solids": {0}} for p in pts]


SQ = [(-8, -8), (8, -8), (8, 8), (-8, 8)]
sq_at = lambda cx, cy: [(cx + x, cy + y) for x, y in SQ]            # noqa: E731
occ = measure.pattern_occurrences(sites(*sq_at(10, 20)), SQ, [0, 90], 0.3)
check("a square of holes is one occurrence, found from each corner and turn",
      len(occ) == 1 and occ[0]["centre"] == (10, 20), occ)
occ = measure.pattern_occurrences(sites(*sq_at(0, 0), *sq_at(100, 0)), SQ, [0], 0.3)
check("two squares are two occurrences", len(occ) == 2, occ)
moved = sq_at(0, 0)
moved[2] = (8.5, 8.5)
check("a hole 0.7 mm out of place breaks the pattern at 0.3 mm tolerance",
      measure.pattern_occurrences(sites(*moved), SQ, [0], 0.3) == [])
check("...and not at 1 mm",
      len(measure.pattern_occurrences(sites(*moved), SQ, [0], 1.0)) == 1)
diamond = [(0, 11.3137), (11.3137, 0), (0, -11.3137), (-11.3137, 0)]
check("a square turned 45 degrees is found only when 45 is a turn allowed",
      measure.pattern_occurrences(sites(*diamond), SQ, [0, 90], 0.3) == []
      and len(measure.pattern_occurrences(sites(*diamond), SQ, [0, 45], 0.3)) == 1)
rect = [(-12, -36), (12, -36), (12, 36), (-12, 36)]
check("a rectangle is found turned a quarter turn",
      len(measure.pattern_occurrences(
          sites(*[(y, x) for x, y in rect]), rect, [0, 90, 180, 270], 0.3)) == 1)
two = [{"uv": p, "solids": s} for p, s in zip(SQ, ({0, 1}, {0, 1}, {0, 1}, {0}))]
check("an occurrence's bodies are the fewest any of its holes go through",
      measure.pattern_occurrences(two, SQ, [0], 0.3)[0]["bodies"] == 1)
check("one site is never used twice in one occurrence",
      measure.pattern_occurrences(sites((0, 0)), [(0, 0), (0.1, 0.1)],
                                  [0], 0.3) == [])

# ═════════════════════════════════════════════════════════════════════════════
import kernel_client  # noqa: E402

FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with — " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=40))

TMP = Path(tempfile.mkdtemp(prefix="athena-quad-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_quad_frame_fixture.py")],
               env=env, capture_output=True, timeout=600, cwd=str(TMP))
STEP = {p.stem: str(p) for p in FIX.glob("*.step")}

section("The fixtures were built")
check("a good frame and 12 variants", len(STEP) == 13 and "quad_good" in STEP,
      sorted(STEP))

section("The hand-made frame passes the sheet")
good = scorer.score(sheet, STEP["quad_good"])
by_id = {r["id"]: r for r in good["items"]}
check("every measured item passes except the blocked one",
      [k for k, r in by_id.items() if r["result"] == "fail"] == []
      and good["passed"] == 12 and good["measured_items"] == 13, good["passed"])
check("the blocked item is could_not_measure with its reason, and so the sheet "
      "is not a pass",
      by_id["props-over-frame"]["result"] == "could_not_measure"
      and "blocked, not measured" in by_id["props-over-frame"]["why"]
      and good["pass"] is False and good["could_not_measure"] == 1)
check("the visual item is carried for a person",
      by_id["looks"]["result"] == "for_a_person")
check("four motors, 4 arms, the stack in 2 bodies, the standoffs in 3",
      by_id["motor-holes"]["measured"]["count"] == 4
      and by_id["arm-bolts"]["measured"]["bodies_per_occurrence"] == [2, 2, 2, 2]
      and by_id["stack-holes"]["measured"]["bodies_per_occurrence"] == [2]
      and by_id["standoff-holes"]["measured"]["bodies_per_occurrence"] == [3],
      {k: by_id[k]["measured"] for k in ("motor-holes", "arm-bolts")})
check("the discs are 28.5 mm apart (158 - 129.54)",
      abs(by_id["props-apart"]["measured"]["least_tip_gap_mm"] - 28.46) < 0.05,
      by_id["props-apart"]["measured"])
check("the frame is 112 600 mm3, under the 125 000 limit",
      100000 < by_id["volume"]["measured"]["volume_mm3"] < 125000)

section("Each variant fails the item that names what was broken")
PROPS_FRAME = dict(next(i for i in items if i["id"] == "props-over-frame"),
                   plane_mm=[14, 16], margin_mm=5)
PROPS_FRAME.pop("blocked")
ITEM = {i["id"]: i for i in items}
ITEM["props-over-frame"] = PROPS_FRAME
#: variant -> the item ids it must fail (each scored alone, so a run is short)
BROKEN = {
    "quad_arm_bolts_off": ["arm-bolts"],
    "quad_motor_19": ["motor-holes"],
    "quad_stack_one_plate": ["stack-holes"],
    "quad_standoff_off": ["standoff-holes"],
    "quad_overlap": ["no-overlap"],
    "quad_props_close": ["props-apart", "overall-size"],
    "quad_thin": ["wall"],
    "quad_heavy": ["volume"],
    "quad_no_slots": ["strap-slots"],
    "quad_no_camera": ["parts"],
    "quad_big_plate": ["plate-size"],
    "quad_in_plane": ["props-over-frame"],
}


def alone(ids):
    s = {k: v for k, v in sheet.items() if k != "items"}
    s["items"] = [ITEM[i] for i in ids]
    return s


pairs = []
for variant, ids in BROKEN.items():
    pairs.append((alone(ids), STEP[variant], None))
# ...and the same items on the good frame, so a failure is the variant's.
good_ids = sorted({i for ids in BROKEN.values() for i in ids})
pairs.append((alone(good_ids), STEP["quad_good"], None))
scored = scorer.score_many(pairs)
for (variant, ids), result in zip(BROKEN.items(), scored):
    got = {r["id"]: r["result"] for r in result["items"]}
    check(f"{variant}: fails {ids}", all(got[i] == "fail" for i in ids), got)
on_good = {r["id"]: r["result"] for r in scored[-1]["items"]}
check("the same items all pass on the good frame (props-over-frame included, "
      "with the plane at 14-16 mm and a 5 mm margin)",
      all(v == "pass" for v in on_good.values()), on_good)
motor19 = {r["id"]: r for r in scored[list(BROKEN).index("quad_motor_19")]["items"]}
check("a motor pattern that is not found is a fail, not a crash",
      motor19["motor-holes"]["measured"]["count"] == 0)
arm = {r["id"]: r for r in scored[list(BROKEN).index("quad_arm_bolts_off")]["items"]}
check("the 2 mm shift is read as holes that do not line up across bodies",
      "do not line up" in arm["arm-bolts"]["why"], arm["arm-bolts"]["why"])

section("An assembly measurement that cannot place its motors is not a fail")
no_motors = alone(["props-apart"])
no_motors["items"] = [dict(ITEM["props-apart"], motors=6)]
r = scorer.score(no_motors, STEP["quad_good"])["items"][0]
check("six motors wanted, four found: could_not_measure with the count",
      r["result"] == "could_not_measure" and "found 4" in r["why"], r)

raise SystemExit(report(min_checks=75))
