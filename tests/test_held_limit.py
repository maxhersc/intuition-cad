"""`held`'s one time limit, with no kernel: the caller waits longer than the
kernel's own limit, and a part answer is never read as a pass.

The fault (2026-12-23): on an 85-body robot dog `check` came back NOT MEASURED
"after 60s waiting for the CAD kernel", because the caller's wait was shorter
than the take-apart's 120 s limit, so what had been measured was lost and the
kernel stayed busy.
"""
import re
from pathlib import Path

from _harness import check, report, section

import acceptance as A
import llm
import ranges

ROOT = Path(__file__).resolve().parent.parent

section("the caller waits longer than the kernel's limit")
held_py = (ROOT / "kernel/athena_kernel/held.py").read_text()
constant = lambda name: float(re.search(rf"^{name} = ([0-9.]+)", held_py, re.M).group(1))  # noqa: E731
check("the kernel and the caller state the same default limit",
      constant("HELD_SECONDS") == llm.HELD_SECONDS)
check("  ...and the same largest", constant("MOST_SECONDS") == llm.HELD_MOST_SECONDS)

sent = []
real = llm.send_request_to_fusion
llm.send_request_to_fusion = lambda kind, script=None, **kw: (
    sent.append(kw), {"status": "success", "measurement": {"ok": True}})[1]
try:
    for given, limit in ((None, llm.HELD_SECONDS), (5, 5.0), (400, 400.0),
                         (9000, llm.HELD_MOST_SECONDS)):
        sent.clear()
        llm.measure("held", **({} if given is None else {"time_limit_s": given}))
        got = sent[0]
        check(f"time_limit_s={given}: the wait is past the limit by the margin or more",
              got["timeout"] >= limit + llm.HELD_MARGIN_SECONDS, got["timeout"])
        check("  ...and the limit is sent to the kernel",
              got["args"]["time_limit_s"] == (llm.HELD_SECONDS if given is None else given))
    sent.clear()
    llm.measure("held", time_limit_s="soon")
    check("a limit that is not a number goes to the kernel to be refused in words",
          sent[0]["args"]["time_limit_s"] == "soon")
finally:
    llm.send_request_to_fusion = real

section("what a part answer says in the acceptance list")
ITEM = {"id": "held", "kind": "held", "sim": {}, "says": "everything is held"}
APART = {"ok": None, "order": [], "sealed": [], "text": "the take-apart stopped"}
DONE = {"ok": True, "order": [], "sealed": [], "text": ""}


def results(**got):
    base = {"pieces": [], "joints": [], "loose": [], "not_measured": [],
            "apart": DONE, "summary": "s"}
    base.update(got)
    return {r.id: (r.status, r.measured)
            for r in A.evaluate([ITEM], {"bodies": []}, measure=lambda q, **a: base)}


missed = [{"id": "Block", "what": "body", "text": "Block in part Base was not tested"}]
got = results(ok=None, not_measured=missed)
check("a piece not tested: the item is NOT MEASURED and names it",
      got["held"][0] == A.UNMEASURED and "Block" in got["held"][1], got)
check("  ...and nothing passes", all(s != A.PASS for s, _ in got.values()), got)
got = results(ok=None, apart=APART,
              not_measured=missed + [{"id": "apart", "what": "apart", "text": "x"}])
check("neither half finished: both NOT MEASURED",
      [s for s, _ in got.values()] == [A.UNMEASURED, A.UNMEASURED], got)
got = results(ok=None, apart=APART,
              not_measured=[{"id": "apart", "what": "apart", "text": "x"}])
check("only the take-apart unfinished: the slide tests, all made, pass",
      got["held"][0] == A.PASS, got)
check("  ...and the take-apart is NOT MEASURED", got["held:apart"][0] == A.UNMEASURED, got)
got = results(ok=False, not_measured=missed,
              loose=[{"id": "Lid", "what": "body", "text": "Lid can slide out +z"}])
check("what was found loose still fails", got["held:lid"][0] == A.FAIL, got)
check("  ...and what was not tested is named beside it",
      got["held:not_measured"][0] == A.UNMEASURED and "Block" in got["held:not_measured"][1], got)
got = results(ok=None, not_measured=missed, untested=["A", "B"])
check("cut short with bodies in no part: NOT MEASURED, never a pass",
      got["held"][0] == A.UNMEASURED, got)

section("a study of numbers")
check("an unfinished held is not read as `held`",
      ranges._parts("held", {"ok": None, "loose": []}) == ["not finished"])
check("  ...and judges nothing", ranges.verdict_of("held", {"ok": None, "loose": []}) is None)

raise SystemExit(report(min_checks=17))
