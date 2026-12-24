"""The print check's acceptance kinds (PRINT_CHECK.md section 4), with no kernel: a
fake `measure` returns the shape of answer `simulate print` gives
(`kernel/athena_kernel/print_check.py`; `test_kernel_print.py` holds the real one to
it), and what is checked is what the HARNESS decides from it.

* PASS needs every layer read. A setting or a limit that is the caller's own
  estimate (`guess`) is judged both ways on the numbers and named in the verdict
  (SOURCES_INFORM.md).
* Every figure only grows with what is read, so a slice cut short can FAIL an item it
  already breaks and never pass it.
* A setting nobody stated, or a check that was not made, is NOT MEASURED.
* With no `bridge_mm`, an overhang over its limit only by what bridges is NOT
  MEASURED, naming the setting.
"""
from _harness import check, report, section

import acceptance as A
import agent_tools
import one_agent

BRIEF = "brief: the person asked"


def item(**kw):
    got, problems = A.normalise_item(kw)
    assert got is not None, problems
    return got


def refused(**kw):
    got, problems = A.normalise_item(kw)
    return "; ".join(problems) if got is None else ""


def answer(unprinted=0.0, unsupported=0.0, islands=0, complete=True, guessed=(),
           gaps=(), missing=("bridge_mm", "nozzle_mm"), bridged=0.0):
    """What `simulate print` returns for one made body, in the parts an item reads."""
    figures = {"unprinted": {"volume_mm3": unprinted},
               "overhang": {"area_mm2": unsupported, "unsupported_mm2": unsupported,
                            "within_bridge_mm2": 0.0},
               "islands": {"count": islands, "area_mm2": 4.0 * islands}}
    answers = {}
    for question, figure in figures.items():
        if question in gaps:
            answers[question] = {"measured": False,
                                 "why": f"NOT MEASURED: {question} needs line_width_mm, "
                                        f"which was not stated"}
        else:
            answers[question] = {"measured": True, "complete": complete,
                                 "guessed": list(guessed), **figure}
    body = {"body": "Case", "complete": complete,
            "unprinted": {"volume_mm3": unprinted, "places": [
                {"at_mm": [1, 2, 3], "volume_mm3": 0.5},
                {"at_mm": [10, 0, 4.1], "volume_mm3": unprinted}] if unprinted else []},
            "overhang": {"places": [{"at_mm": [5, 6, 7], "area_mm2": unsupported}]
                         if unsupported else []},
            "islands": {"places": [{"at_mm": [8, 9, 10], "area_mm2": 4.0}] if islands else []},
            "bridges": {"area_mm2": bridged}}
    return {"measured": True, "summary": "print check", "settings": {}, "missing": list(missing),
            "bodies": [body], "answers": answers, "complete": complete,
            **({} if complete else {"incomplete": ["Case"]})}


class Kernel:
    def __init__(self, got):
        self.got, self.calls = got, []

    def __call__(self, query, **args):
        self.calls.append((query, args))
        if isinstance(self.got, Exception):
            raise self.got
        return self.got


def result(it, got):
    return A.evaluate([it], {"bodies": [{"name": "Case", "volume_cm3": 1.0}]},
                      measure=Kernel(got))[0]


THIN = item(id="thin", says="nothing is too thin to print", kind="print_unprinted",
            max_mm3=2, limit_source=BRIEF)
HANG = item(id="hang", says="prints without support", kind="print_overhang",
            max_mm2=10, limit_source=BRIEF)
AIR = item(id="air", says="nothing starts in mid-air", kind="print_islands",
           limit_source=BRIEF)

# ═════════════════════════════════════════════════════════════════════════════
section("Declaring")

KINDS = ("print_unprinted", "print_overhang", "print_islands")
check("the three kinds are offered, measured by the kernel",
      all(k in A.KINDS and k in A.DEEP and k in A.MACHINE for k in KINDS))
check("an islands item with no `max` allows none", AIR["hi"] == 0.0, AIR)
check("the other two need their figure",
      "`max_mm3`" in refused(id="a", says="s", kind="print_unprinted", limit_source=BRIEF)
      and "`max_mm2`" in refused(id="a", says="s", kind="print_overhang", limit_source=BRIEF))
check("a figure below 0 is no limit",
      "0 or more" in refused(id="a", says="s", kind="print_overhang", max_mm2=-1,
                             limit_source=BRIEF)
      and "0 or more" in refused(id="a", says="s", kind="print_islands", max=-1,
                                 limit_source=BRIEF))
check("a limit with no source, or an untagged one, is kept as a guess (nothing refused)",
      all(refused(id="a", says="s", kind=k, **{A.PRINT_KINDS[k][2]: 1}) == "" for k in KINDS)
      and refused(id="a", says="s", kind="print_islands", limit_source="I reckon") == ""
      and A.normalise_item({"id": "a", "says": "s", "kind": "print_islands",
                            "limit_source": "I reckon"})[0]["limit_source"].startswith("guess"))
check("a field that is not the query's is refused",
      "no field 'infill'" in refused(id="a", says="s", kind="print_islands", infill=20,
                                     limit_source=BRIEF))
FULL = item(id="full", says="s", kind="print_overhang", max_mm2=5, limit_source=BRIEF,
            body="Case", layer_mm=0.2, layer_source="brief: 0.2", overhang_deg=45,
            overhang_source="guess", bridge_mm=8, line_width_mm=0.45, perimeters=2,
            nozzle_mm=0.4, source="datasheet: x", bed_z=0, time_limit_s=60)
kernel = Kernel(answer())
A.evaluate([FULL], {"bodies": [{"name": "Case", "volume_cm3": 1.0}]}, measure=kernel)
check("the item's own settings are what `print` is asked, and its limit is not one of them",
      kernel.calls == [("print", {
          "body": "Case", "layer_mm": 0.2, "layer_source": "brief: 0.2", "overhang_deg": 45,
          "overhang_source": "guess", "bridge_mm": 8, "line_width_mm": 0.45,
          "perimeters": 2, "nozzle_mm": 0.4, "source": "datasheet: x", "bed_z": 0,
          "time_limit_s": 60})], kernel.calls)
said = A.describe(FULL)
check("the item reads as what it limits, and says where the limit came from",
      "print of Case: at most 5 mm2 of unsupported overhang" in said and BRIEF in said, said)

# ═════════════════════════════════════════════════════════════════════════════
section("Passing and failing")

for it, good, bad, figure in (
        (THIN, answer(unprinted=2.0), answer(unprinted=15.0), "15 mm3 would not print"),
        (HANG, answer(unsupported=10.0), answer(unsupported=96.0),
         "96 mm2 of unsupported overhang"),
        (AIR, answer(), answer(islands=1), "1 island(s)")):
    r = result(it, good)
    check(f"{it['kind']}: at or under the limit, read whole and sourced, passes",
          r.status == A.PASS, r.as_dict())
    r = result(it, bad)
    check(f"{it['kind']}: over it fails with the number and the limit's source",
          r.status == A.FAIL and figure in r.measured and BRIEF in r.measured, r.as_dict())

r = result(THIN, answer(unprinted=15.0))
check("the failure names the body and the LARGEST place",
      "largest on Case at [10, 0, 4.1]" in r.measured, r.measured)
check("  ...and a place of an overhang and of an island likewise",
      "on Case at [5, 6, 7]" in result(HANG, answer(unsupported=96.0)).measured
      and "on Case at [8, 9, 10]" in result(AIR, answer(islands=1)).measured)
left = dict(answer(), skipped_kind=[{"body": "Servo", "kind": "bought"}],
            skipped_not_solid=["Shell"])
check("what was not sliced is named beside a pass",
      "not sliced: Servo (bought), Shell (not a solid)" in result(THIN, left).measured,
      result(THIN, left).measured)

# ═════════════════════════════════════════════════════════════════════════════
section("A guessed setting is judged both ways; a cut slice can fail and never pass")

r = result(THIN, answer(guessed=("line_width_mm",)))
check("under the limit on a guessed setting PASSES, naming the estimate",
      r.status == A.PASS and "own estimate of line_width_mm" in r.measured, r.as_dict())
r = result(THIN, answer(unprinted=15.0, guessed=("line_width_mm",)))
check("over the limit on a guessed setting fails, and names the estimate",
      r.status == A.FAIL and "own estimate of line_width_mm" in r.measured, r.as_dict())
for it, under, over in ((THIN, answer(complete=False), answer(unprinted=15.0, complete=False)),
                        (HANG, answer(complete=False),
                         answer(unsupported=96.0, complete=False)),
                        (AIR, answer(complete=False), answer(islands=2, complete=False))):
    r = result(it, under)
    check(f"{it['kind']}: under the limit with layers unread is NOT MEASURED, naming the body",
          r.status == A.UNMEASURED and "not every layer of Case" in r.measured, r.as_dict())
    r = result(it, over)
    check("  ...and over it there already is a failure, as a lower bound",
          r.status == A.FAIL and "at least this" in r.measured, r.as_dict())

# ═════════════════════════════════════════════════════════════════════════════
section("What was not measured")

r = result(THIN, answer(gaps=("unprinted",)))
check("a setting the question needs and nobody stated: NOT MEASURED with the reason",
      r.status == A.UNMEASURED and "needs line_width_mm" in r.measured, r.as_dict())
check("  ...while a question that does not need it is judged",
      result(AIR, answer(gaps=("unprinted",))).status == A.PASS)
r = result(THIN, {"measured": False, "summary": "no made body to slice"})
check("a check that was not made is NOT MEASURED with its summary",
      r.status == A.UNMEASURED and "no made body" in r.measured, r.as_dict())
guess = item(id="g", says="s", kind="print_unprinted", max_mm3=2, limit_source="guess")
check("a limit that is a guess is judged both ways, and said to be an estimate",
      result(guess, answer()).status == A.PASS
      and result(guess, answer(unprinted=15.0)).status == A.FAIL
      and "own estimate of the limit" in result(guess, answer()).measured)
A.AGENT_FIGURES_PASS = False
check("  ...with AGENT_FIGURES_PASS off a guess under the limit is NOT MEASURED, over it still FAILS",
      result(guess, answer()).status == A.UNMEASURED
      and result(guess, answer(unprinted=15.0)).status == A.FAIL
      and result(THIN, answer(guessed=("line_width_mm",))).status == A.UNMEASURED)
A.AGENT_FIGURES_PASS = True
check("a kernel that cannot answer is NOT MEASURED",
      result(THIN, A.Unavailable("no kernel here")).status == A.UNMEASURED)

# ═════════════════════════════════════════════════════════════════════════════
section("Bridges with no bridge length stated")

r = result(HANG, answer(unsupported=96.0, bridged=96.0))
check("over the limit only by bridges, with no `bridge_mm`, is NOT MEASURED naming it",
      r.status == A.UNMEASURED and "state `bridge_mm`" in r.measured
      and "96 of it bridges" in r.measured, r.as_dict())
r = result(HANG, answer(unsupported=120.0, bridged=96.0))
check("over it without the bridges too is a failure, saying how much is bridges",
      r.status == A.FAIL and "96 of it bridges" in r.measured, r.as_dict())
r = result(HANG, answer(unsupported=96.0, bridged=96.0, missing=("nozzle_mm",)))
check("with `bridge_mm` stated what is left unsupported is judged as it is",
      r.status == A.FAIL and "bridges" not in r.measured, r.as_dict())
check("under the limit passes whatever bridges there are: the count included them",
      result(HANG, answer(unsupported=8.0, bridged=8.0)).status == A.PASS)
check("an unprinted item takes no notice of bridges",
      result(THIN, answer(unprinted=15.0, bridged=500.0)).status == A.FAIL)

# ═════════════════════════════════════════════════════════════════════════════
section("What the agent is told")

check("`simulate` offers `print`, with its settings, its fallback and its kinds",
      "print" in one_agent.SIMULATE_QUERIES
      and " print (" in one_agent.SIMULATE_HELP        # its full arguments are what `help` answers
      and all(word in one_agent.SIMULATE_DETAIL["print"] for word in (
          "layer_mm", "line_width_mm", "perimeters", "overhang_deg", "bridge_mm",
          "[print]", "orientations", "NOT MEASURED") + KINDS))
spec = next(t for t in one_agent.tools() if t["name"] == "simulate")
check("  ...in the tool's own query list",
      "print" in spec["input_schema"]["properties"]["query"]["enum"], spec["input_schema"])
long = {"measured": True, "settings": {}, "missing": [],
        "summary": "\n".join(f"body {i}: would not print 1 mm3 at z 0-1" for i in range(60)),
        "bodies": [{"body": f"B{i}", "filler": "x" * 50} for i in range(60)]}
text = one_agent.simulate_text(long)
check("a print answer is WHOLE from its handler: every body's line and every number "
      "(FULL_ANSWERS.md §1; it was cut to PRINT_CHARS before the agent read it)",
      len(text) > one_agent.PRINT_CHARS and "body 59:" in text and '"B59"' in text
      and "(numbers cut)" not in text, len(text))
app = one_agent.simulate_text(long, one_agent.PRINT_CHARS)
check("  ...and the app's loop, the caller, sizes it: room for a line per body, still "
      "inside the print limit",
      one_agent.SIMULATE_CHARS < len(app) <= one_agent.PRINT_CHARS + 60
      and "body 59:" in app and "(numbers cut)" in app, len(app))
check("  ...and `simulate`'s result limit does not clip the front off it",
      agent_tools.RESULT_CHARS["simulate"] >= one_agent.PRINT_CHARS + 60)
other = {"summary": "s " * 3000}
check("every other query is whole from its handler and keeps its old length in the app",
      len(one_agent.simulate_text(other)) > 6000
      and len(one_agent.simulate_text(
          other, one_agent.SIMULATE_CHARS)) <= one_agent.SIMULATE_CHARS + 60)

raise SystemExit(report(min_checks=35))
