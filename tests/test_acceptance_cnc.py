"""The CNC check's acceptance kinds with no kernel: a fake `measure` returns the shape
of answer `simulate cnc` gives (`test_kernel_cnc.py` holds the real one to it), and
what is checked is what the HARNESS decides from it. A check cut short leaves an upper
bound, which may pass and never fail; a body not read leaves a lower bound, which may
fail and never pass; a guessed figure is judged and named."""
from _harness import check, report, section

import acceptance as A
import one_agent

BRIEF = "brief: the person asked"


def item(kind="cnc_leftover", **kw):
    got, problems = A.normalise_item({"id": "m", "says": "millable", "kind": kind, "max_mm3": 10,
                                      "limit_source": BRIEF, **kw})
    assert got is not None, problems
    return got


def answer(value=0.0, complete=True, guessed=(), not_read=(), measured=True, why="", cut=None):
    entry = ({"measured": True, "volume_mm3": value, "complete": complete,
              "guessed": list(guessed)} if measured else {"measured": False, "why": why})
    row = {"body": "Plate", "places": {"cutter": [{"volume_mm3": value, "at_mm": [1, 2, 3]}],
                                       "past_flute": [{"volume_mm3": 99, "at_mm": [7, 7, 7]}]}}
    # a body whose tool runs were cut; without one, only `not_read` is incomplete
    row["complete"] = not (cut if cut is not None else not complete and not not_read)
    return {"measured": True, "bodies": [row], "not_read": list(not_read),
            "answers": {q: entry for q in ("unreached", "leftover", "past_flute")}}


def judge(it, got):
    asked = []

    def measure(query, **args):
        asked.append((query, args))
        return got
    result = A.evaluate([it], {"bodies": [{"name": "Plate", "volume_cm3": 1.0}]},
                        measure=measure)[0]
    return result, asked


section("Declared")
got, problems = A.normalise_item({"id": "m", "says": "x", "kind": "cnc_unreached", "setups": ["+z"]})
check("a limit is required", got is None or got.get("kind") == "stated", problems)
r, asked = judge(item(setups=["+z"], tools=[{"type": "flat", "diameter_mm": 6}]), answer(4))
check("the item's own arguments reach `cnc`", asked[0][0] == "cnc"
      and asked[0][1]["setups"] == ["+z"] and asked[0][1]["tools"], asked)

section("Judged")
check("under the limit passes", r.status == A.PASS, r.measured)
r, _ = judge(item(), answer(25))
check("over it fails, naming the largest place that counts", r.status == A.FAIL
      and "[1, 2, 3]" in r.measured, r.measured)
r, _ = judge(item(), answer(25, complete=False))
check("cut short, over: an upper bound cannot fail", r.status == A.UNMEASURED, r.measured)
r, _ = judge(item(), answer(2, complete=False))
check("cut short, under: the upper bound passes", r.status == A.PASS, r.measured)
r, _ = judge(item(), answer(2, complete=False, not_read=["Big"]))
check("a body not read cannot pass", r.status == A.UNMEASURED and "Big" in r.measured,
      r.measured)
r, _ = judge(item(), answer(25, complete=False, not_read=["Big"]))
check("...but what was read already fails it", r.status == A.FAIL, r.measured)
r, _ = judge(item(), answer(25, complete=False, not_read=["Big"], cut=True))
check("...unless it was cut short itself: an upper bound and a body not read prove nothing",
      r.status == A.UNMEASURED, r.measured)
r, _ = judge(item("cnc_past_flute"), answer(2, complete=False))
check("cut short, the past-flute figure is no bound, so it cannot pass",
      r.status == A.UNMEASURED and "no bound" in r.measured, r.measured)
r, _ = judge(item("cnc_unreached"), answer(25, complete=False))
check("an undercut needs no tool, so a cut check still fails it", r.status == A.FAIL, r.measured)
r, _ = judge(item(), answer(measured=False, why="NOT MEASURED: needs `tools`"))
check("a missing figure is NOT MEASURED", r.status == A.UNMEASURED and "tools" in r.measured,
      r.measured)
r, _ = judge(item("cnc_past_flute"), answer(2, guessed=["T1 flute_mm"]))
check("a guessed figure is judged and named", r.status == A.PASS and "T1 flute_mm" in r.measured,
      r.measured)

section("Offered")
check("every kind is deep and described", all(k in A.DEEP and k in A.KINDS
                                              and k in A.kinds_text() for k in A.CNC_KINDS),
      list(A.CNC_KINDS))
check("every kind is named in the `accept` text", all(k in A.kinds_text() for k in A.KINDS))
check("`simulate` names cnc and answers its arguments", "cnc" in one_agent.SIMULATE_QUERIES
      and "cnc" in one_agent.SIMULATE_HELP and "tools" in one_agent.SIMULATE_DETAIL["cnc"])

raise SystemExit(report(min_checks=16))
