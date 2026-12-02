"""The `held` sheet: the benchmark's own reading of "would it fall apart".

`benchmark/sheets/held.json` is a STANDING sheet, scored beside any machine
brief's own sheet: every exp3 arm (17 runs, 2026-11-27) passed its brief's
sheet with servos that lift out of open cradles and links that only touch,
so the brief sheets' numbers said nothing about it. Its one item,
`interference/held`, is `measure.m_held_parts`, written apart from the
kernel's `held` (the scorer shares nothing with Intuition CAD's judgement).

The hand-made folders of `_held_fixture.py` have answers known by hand:

    cradle            a block in an open pocket: fails, it lifts out +z (the
                      plate rests on the table z = 0, so it cannot drop -z)
    screwed           the block screwed down by a library-marked M3: passes
    hand_screw        the same screw, unmarked: fails, the screw backs out
    stacked           a joint whose links only touch: fails
    pinned            a headed pin through both: passes
    bolted            a marked bolt and nut through both: passes
    bolted_unmarked   the same, unmarked: fails on the bolt and nut
    rail              a carriage round its rail (slider): passes
    perched           a carriage sitting on the rail: fails, +y -y +z

and the table, the plane z = 0 (Z up): a body or group whose lowest point is
within 0.05 mm of it rests on it and cannot be slid down (the step 9 arm's base
read as able to slide out -z, 2026-12-01). `lifted` (5 mm above it), `sunk`
(5 mm below it) and `hover` (0.2 mm above it) are not held up by it, `hair`
(0.04 mm above it) is; a joint's moving side resting on it cannot drop either
(`stacked_flip`). `apart` does NOT treat the table as a wall (`cavity_down`,
see `measure.py`).

and its second item, `interference/apart` (`measure.m_apart`), whether it
can be put together at all, fasteners out, one solid at a time:

    sealed            a servo in a closed cavity: holds, but sealed in
    lidded            under a lid held by two marked M3s: holds and comes
                      apart, lid +z then servo +z
    pinned            the headed pin is moulded onto B: a rivet, sealed
    bolted            bolt and nut out, A and B come apart

A brief sheet's `interference/pairwise` and `wall/min` leave out a body the
state marks as a library fastener (a bought screw is not printed, and with no
thread modelled it must overlap its hole): `screwed` has no overlap,
`hand_screw` has one.

and a folder with no state.json is `could_not_measure`, never a fail.
SKIPS the FreeCAD half when no kernel is installed.
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

from benchmark import scorer

SHEET = ROOT / "benchmark" / "sheets" / "held.json"

section("The sheet loads through the real scorer")
sheet = scorer.load_sheet(SHEET)
check("a standing sheet of two items, interference/held and interference/apart",
      sheet["kind"] == "standing" and [(i["kind"], i["of"]) for i in sheet["items"]]
      == [("interference", "held"), ("interference", "apart")], sheet["items"])
check("its note says what is not scored",
      "twist" in sheet["note"] and "press fit" in sheet["note"])
bad = dict(sheet, items=sheet["items"] * 3)
check("a standing sheet of more than four items is refused",
      any("standing sheet has 1-4" in p for p in scorer.validate(bad)))
check("...and a new sheet of one item still is",
      any("4-" in p for p in scorer.validate(dict(sheet, kind="new"))))

import kernel_client  # noqa: E402

FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with — " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=4))

TMP = Path(tempfile.mkdtemp(prefix="athena-held-sheet-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
done = subprocess.run([str(FREECAD), str(ROOT / "tests" / "_held_fixture.py")],
                      env=env, capture_output=True, text=True, timeout=600, cwd=str(TMP))
RUNS = {p.name: p for p in FIX.iterdir() if (p / "part.step").is_file()}
section("The fixtures were built")
check("seventeen run folders", len(RUNS) == 17, (sorted(RUNS), done.stdout[-400:], done.stderr[-400:]))


def score(name, item="held"):
    r = scorer.score_run(sheet, RUNS[name])
    return next(i for i in r["items"] if i["id"] == item)


section("Bodies in a part")
r = score("cradle")
check("a block in an open pocket fails: it lifts out +z; the plate rests on the table",
      r["result"] == "fail" and r["measured"]["bodies"] == {"Plate": [], "Block": ["+z"]}, r)
check("  ...and the answer lists the plate as on the table, not the block",
      r["measured"]["on_table"] == ["Plate"], r)
r = score("screwed")
check("screwed down by a library-marked screw it passes, the screw a fastener",
      r["result"] == "pass" and r["measured"]["fasteners"] == ["Screw"]
      and r["measured"]["bodies"] == {"Plate": [], "Block": []}, r)
r = score("hand_screw")
check("the same screw unmarked backs out +z, and holds nothing",
      r["result"] == "fail" and r["measured"]["bodies"]["Screw"] == ["+z"]
      and r["measured"]["bodies"]["Plate"] == [], r)

section("The table, the plane z = 0")
r = score("lifted")
check("the same two bodies lifted 5 mm off the table: the plate drops -z, nothing is on the table",
      r["result"] == "fail" and r["measured"]["bodies"] == {"Plate": ["-z"], "Block": ["+z"]}
      and r["measured"]["on_table"] == [], r)
r = score("sunk")
check("sunk 5 mm below it the table holds nothing up either: the plate is flagged -z",
      r["result"] == "fail" and r["measured"]["bodies"] == {"Plate": ["-z"], "Block": ["+z"]}
      and r["measured"]["on_table"] == [], r)
r = score("hair")
check("0.04 mm off the table still rests on it (within 0.05 mm): the plate is not flagged",
      r["measured"]["bodies"]["Plate"] == [] and r["measured"]["on_table"] == ["Plate"], r)
r = score("hover")
check("0.2 mm off it does not: the plate is flagged -z",
      r["measured"]["bodies"]["Plate"] == ["-z"] and r["measured"]["on_table"] == [], r)
r = score("stacked_flip")
check("a joint's moving side resting on the table cannot drop -z, and +z is the fixed link",
      sorted(r["measured"]["joints"]["pivot"]) == sorted(["+x", "-x", "+y", "-y"])
      and r["measured"]["on_table"] == ["B"], r)
r, a = score("cavity_down"), score("cavity_down", "apart")
check("an insert in a cavity open downwards, on the table: it cannot drop; the housing lifts off it",
      r["measured"]["on_table"] == ["Housing", "Insert"]
      and r["measured"]["bodies"] == {"Housing": ["+z"], "Insert": []}, r)
check("  ...and apart still takes it out downwards: the table is no wall for putting it together",
      a["result"] == "pass" and a["measured"]["taken_out"] == ["Insert -z"], a)

section("Joints")
r = score("stacked")
check("links that only touch come apart every way but into each other (A rests on the table)",
      r["result"] == "fail"
      and sorted(r["measured"]["joints"]["pivot"]) == sorted(["+x", "-x", "+y", "-y", "+z"]), r)
r = score("pinned")
check("a headed pin through both holds", r["result"] == "pass"
      and r["measured"]["joints"] == {"pivot": []}, r)
r = score("bolted")
check("a marked bolt and nut through both hold, and are no part's loose bodies",
      r["result"] == "pass" and r["measured"]["fasteners"] == ["Bolt", "Nut"]
      and r["measured"]["bodies"] == {}, r)
r = score("bolted_unmarked")
check("unmarked, the bolt backs out and the nut drops off",
      r["result"] == "fail" and "+z" in r["measured"]["bodies"]["Bolt"]
      and "-z" in r["measured"]["bodies"]["Nut"], r)
r = score("rail")
check("a carriage round its rail holds; the slide is not asked",
      r["result"] == "pass" and r["measured"]["joints"] == {"slide": []}, r)
r = score("perched")
check("a carriage sitting on the rail lifts off and slides off sideways",
      r["result"] == "fail" and sorted(r["measured"]["joints"]["slide"]) == ["+y", "+z", "-y"], r)

section("Taken apart with the fasteners out")
r, a = score("sealed"), score("sealed", "apart")
check("a servo in a closed cavity holds, but is sealed in: it cannot be put together",
      r["result"] == "pass" and a["result"] == "fail"
      and a["measured"]["sealed"] == ["Housing", "Servo"], (r, a))
r, a = score("lidded"), score("lidded", "apart")
check("under a lid held by two marked M3s it holds and comes apart: lid +z, then servo +z",
      r["result"] == "pass" and a["result"] == "pass"
      and a["measured"]["taken_out"] == ["Lid +z", "Servo +z"]
      and a["measured"]["fasteners_out"] == ["Screw0", "Screw1"], (r, a))
a = score("pinned", "apart")
check("a headed pin moulded onto one link is a rivet: sealed",
      a["result"] == "fail" and a["measured"]["sealed"] == ["A", "B"], a)
a = score("bolted", "apart")
check("bolt and nut out, the two links come apart",
      a["result"] == "pass" and a["measured"]["sealed"] == [], a)
a = score("cradle", "apart")
check("a block in an open pocket lifts out", a["result"] == "pass"
      and a["measured"]["taken_out"] == ["Block +z"], a)

section("A brief sheet leaves a marked fastener out of its overlap and wall items")
# exp5 (2026-11-28): every gearbox's 1.5 mm "wall" was an M3's hex socket and
# the arms' overlaps were their M2s' threads in the servos.
both = dict(sheet, items=[
    {"id": "no-overlap", "says": "no two bodies overlap", "kind": "interference",
     "of": "pairwise", "max_mm3": 1},
    {"id": "wall", "says": "nothing thinner than 1.2 mm", "kind": "wall", "of": "min",
     "min_mm": 1.2}])
check("the two-item sheet is a valid standing sheet", scorer.validate(both) == [],
      scorer.validate(both))


def brief(name, item):
    r = scorer.score_run(both, RUNS[name])
    return next(i for i in r["items"] if i["id"] == item)


r = brief("screwed", "no-overlap")
check("a marked screw threaded into the block and plate is no overlap",
      r["result"] == "pass" and r["measured"]["fasteners_left_out"] == 1, r)
r = brief("hand_screw", "no-overlap")
check("  ...the same screw unmarked is one", r["result"] == "fail"
      and r["measured"]["fasteners_left_out"] == 0, r)
r = brief("lidded", "no-overlap")
check("  ...and the lid's two marked M3s in the housing are none",
      r["result"] == "pass" and r["measured"]["fasteners_left_out"] == 2, r)

section("A missing input is not a fail")
lone = TMP / "no_state"
shutil.copytree(RUNS["cradle"], lone)
(lone / "state.json").unlink()
r = scorer.score_run(sheet, lone)["items"][0]
check("no state.json: could_not_measure, with the reason",
      r["result"] == "could_not_measure" and "state.json" in (r.get("why") or ""), r)
check("the exp3 and exp4 findings are in the sheet's note",
      "exp3" in json.loads(SHEET.read_text())["note"]
      and "exp4" in json.loads(SHEET.read_text())["note"])

raise SystemExit(report(min_checks=33))
