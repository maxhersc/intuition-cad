"""The `held` sheet: the benchmark's own reading of "would it fall apart".

`benchmark/sheets/held.json` is a STANDING sheet, scored beside any machine
brief's own sheet: every exp3 arm (17 runs, 2026-11-27) passed its brief's
sheet with servos that lift out of open cradles and links that only touch,
so the brief sheets' numbers said nothing about it. Its one item,
`interference/held`, is `measure.m_held_parts`, written apart from the
kernel's `held` (the scorer shares nothing with Intuition CAD's judgement).

The hand-made folders of `_held_fixture.py` have answers known by hand:

    cradle            a block in an open pocket: fails, it lifts out +z
    screwed           the block screwed down by a library-marked M3: passes
    hand_screw        the same screw, unmarked: fails, the screw backs out
    stacked           a joint whose links only touch: fails
    pinned            a headed pin through both: passes
    bolted            a marked bolt and nut through both: passes
    bolted_unmarked   the same, unmarked: fails on the bolt and nut
    rail              a carriage round its rail (slider): passes
    perched           a carriage sitting on the rail: fails, +y -y +z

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
check("eleven run folders", len(RUNS) == 11, (sorted(RUNS), done.stdout[-400:], done.stderr[-400:]))


def score(name, item="held"):
    r = scorer.score_run(sheet, RUNS[name])
    return next(i for i in r["items"] if i["id"] == item)


section("Bodies in a part")
r = score("cradle")
check("a block in an open pocket fails: it lifts out +z, the plate drops -z",
      r["result"] == "fail" and r["measured"]["bodies"] == {"Plate": ["-z"], "Block": ["+z"]}, r)
r = score("screwed")
check("screwed down by a library-marked screw it passes, the screw a fastener",
      r["result"] == "pass" and r["measured"]["fasteners"] == ["Screw"]
      and r["measured"]["bodies"] == {"Plate": [], "Block": []}, r)
r = score("hand_screw")
check("the same screw unmarked backs out +z, and holds nothing",
      r["result"] == "fail" and r["measured"]["bodies"]["Screw"] == ["+z"]
      and r["measured"]["bodies"]["Plate"] == ["-z"], r)

section("Joints")
r = score("stacked")
check("links that only touch come apart every way but into each other",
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

raise SystemExit(report(min_checks=25))
