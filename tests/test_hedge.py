"""Asking again when a short-answer call goes quiet.

20261007_232546: two design reviews took 176 s and 390 s to return a few
hundred tokens each, 565 s of a 1,267 s run, while the same 18,000-token prompt
answered in 5.2 s when replayed against that model. The delay was the request
waiting, not the model working — and the client's only remedy was a 300 s
timeout, which waits the stall out before it even tries again.

`llm.call_hedged` sends a second identical request once the first has been
quiet for a threshold, and returns whichever succeeds first. It never cuts a
slow call off. These checks drive it with calls whose timing the test controls
(thresholds of a few tenths of a second), because what matters is the
ARRANGEMENT — who wins, what is raised, how many requests are sent — and not
the real thresholds.

Every worker is released at the end: a stalled fake holds a pool thread, and
an unreleased one would hang the interpreter's exit.
"""

import threading
import time

from _harness import check, report, section

import llm

RELEASE = threading.Event()


def stall_then_answer(label="first"):
    """A fn whose FIRST caller stalls until released and whose later callers
    answer at once, returning (fn, calls)."""
    calls: list[int] = []
    lock = threading.Lock()

    def fn():
        with lock:
            calls.append(len(calls) + 1)
            n = calls[-1]
        if n == 1:
            RELEASE.wait(30)
            return f"{label}-stalled"
        return f"{label}-fresh"
    return fn, calls


section("a stalled request is raced by a fresh one")
fn, calls = stall_then_answer()
noted: list[str] = []
t = time.monotonic()
result = llm.call_hedged(fn, 0.3, lambda: noted.append("hedged"))
took = time.monotonic() - t
check("the fresh request's answer is returned", result == "first-fresh", result)
check("  ...without waiting for the stalled one", took < 5, f"{took:.2f} s")
check("  ...after exactly two requests", len(calls) == 2, calls)
check("  ...and the caller was told it hedged", noted == ["hedged"], noted)
RELEASE.set()

section("a request that answers in time is never repeated")
RELEASE.clear()
calls2: list[int] = []
noted2: list[str] = []


def quick():
    calls2.append(1)
    return "ok"


check("it returns the answer", llm.call_hedged(quick, 5.0, lambda: noted2.append("x")) == "ok")
check("  ...with one request and no notice", calls2 == [1] and not noted2,
      (calls2, noted2))

section("slow is not stalled: a slow success is still taken, never cut off")
RELEASE.clear()
slow_calls: list[int] = []


def slow_both():
    slow_calls.append(1)
    time.sleep(0.8)
    return f"answer-{len(slow_calls)}"


t = time.monotonic()
got = llm.call_hedged(slow_both, 0.2)
check("a call slower than the threshold still returns an answer",
      got.startswith("answer-"), got)
check("  ...and the call that would have answered was not abandoned early",
      time.monotonic() - t >= 0.7, f"{time.monotonic() - t:.2f} s")

section("failures")
RELEASE.clear()


class Boom(Exception):
    pass


def fail_fast():
    raise Boom("first request")


t = time.monotonic()
try:
    llm.call_hedged(fail_fast, 30.0)
    raised = None
except Boom as exc:
    raised = exc
check("a request that fails BEFORE the threshold raises at once, unhedged",
      isinstance(raised, Boom) and time.monotonic() - t < 3,
      f"{time.monotonic() - t:.2f} s")

n = {"c": 0}
lock = threading.Lock()


def first_fails_late_second_wins():
    with lock:
        n["c"] += 1
        me = n["c"]
    if me == 1:
        time.sleep(0.5)             # dies at 0.5 s, hedge starts at 0.2 s...
        raise Boom("the first request died")
    time.sleep(0.6)                 # ...and is still running until 0.8 s
    return "second-won"


check("the first request failing does not end a hedge still in flight",
      llm.call_hedged(first_fails_late_second_wins, 0.2) == "second-won")

m = {"c": 0}


def both_fail():
    with lock:
        m["c"] += 1
        me = m["c"]
    time.sleep(0.4)
    raise Boom(f"request {me}")


try:
    llm.call_hedged(both_fail, 0.2)
    raised = None
except Boom as exc:
    raised = exc
check("both failing raises the FIRST request's error, as with no hedge",
      raised is not None and str(raised) == "request 1", raised)

section("a stop is honoured while waiting")
RELEASE.clear()
llm._cancel_flag.clear()


def stalls_forever():
    RELEASE.wait(30)
    return "never"


threading.Timer(0.5, llm.request_cancel).start()
t = time.monotonic()
try:
    llm.call_hedged(stalls_forever, 30.0)
    cancelled = False
except llm.PipelineCancelled:
    cancelled = True
check("PipelineCancelled is raised, promptly", cancelled
      and time.monotonic() - t < 5, f"{time.monotonic() - t:.2f} s")
llm._cancel_flag.clear()
RELEASE.set()

section("which agents are hedged")
os_env = llm.os.environ
saved_env = os_env.pop(llm.HEDGE_ENV, None)
check("the design reviewer is", llm.hedge_after_for("designReviewAgent") == 45.0)
check("  ...and so are the other short-answer agents",
      all(llm.hedge_after_for(a) for a in
          ("analysisAgent", "critiqueAgent", "materialsPlanningAgent")))
check("the builders and the planner are not: their answers are long",
      all(llm.hedge_after_for(a) is None for a in
          ("geometryAgent", "materialsAgent", "designPlannerAgent",
           "researchAgent", "")))
check("every hedged agent is one that really exists",
      all(a in llm.HEDGE_AFTER_SECONDS and a for a in llm.HEDGE_AFTER_SECONDS)
      and len(llm.HEDGE_AFTER_SECONDS) >= 4)
os_env[llm.HEDGE_ENV] = "off"
check("AI_CAD_HEDGE_AFTER=off turns it off",
      llm.hedge_after_for("designReviewAgent") is None)
os_env[llm.HEDGE_ENV] = "20"
check("  ...a number moves every threshold to it",
      llm.hedge_after_for("designReviewAgent") == 20.0
      and llm.hedge_after_for("geometryAgent") is None)
os_env[llm.HEDGE_ENV] = "soon"
check("  ...a typo keeps the default rather than switching it off",
      llm.hedge_after_for("designReviewAgent") == 45.0)
os_env.pop(llm.HEDGE_ENV, None)

real = llm.ACTIVE
llm.ACTIVE = type("P", (), {"gateway_retry_waits": (), "host": "Ollama"})()
check("a provider with no retry layer (the local one) is never hedged",
      llm.hedge_after_for("designReviewAgent") is None)
llm.ACTIVE = real
check("the cloud provider has the retry layer this relies on",
      bool(real.gateway_retry_waits))

section("wired into the real call path")
saved_table = dict(llm.HEDGE_AFTER_SECONDS)
llm.HEDGE_AFTER_SECONDS.update({"designReviewAgent": 0.3})
RELEASE.clear()
notices: list[str] = []
llm._retry_note_hook = lambda text: notices.append(text)


def through_retry(agent):
    fn, calls = stall_then_answer(agent)
    with llm.usage_scope(agent):
        t = time.monotonic()
        got = llm.call_with_gateway_retry(fn)
    return got, len(calls), time.monotonic() - t


got, sent, took = through_retry("designReviewAgent")
check("a stalled design review is answered by the second request",
      got == "designReviewAgent-fresh" and sent == 2 and took < 5,
      (got, sent, f"{took:.2f} s"))
check("  ...and the user is told it was asked again",
      any("asking again" in x and "designReviewAgent" in x for x in notices),
      notices)
RELEASE.set()
RELEASE.clear()
notices.clear()


def geometry_stalls_briefly():
    time.sleep(0.8)
    return "geometry-answer"


with llm.usage_scope("geometryAgent"):
    seen = {"n": 0}

    def counted():
        seen["n"] += 1
        return geometry_stalls_briefly()
    got = llm.call_with_gateway_retry(counted)
check("a builder's slow call is NOT hedged, even past the threshold",
      got == "geometry-answer" and seen["n"] == 1 and not notices,
      (got, seen, notices))
check("the pool can hold a hedge's loser without starving the next call",
      llm._cancel_executor._max_workers >= 8)

llm.HEDGE_AFTER_SECONDS.clear()
llm.HEDGE_AFTER_SECONDS.update(saved_table)
llm._retry_note_hook = None
if saved_env is not None:
    os_env[llm.HEDGE_ENV] = saved_env
RELEASE.set()

raise SystemExit(report(min_checks=25))
