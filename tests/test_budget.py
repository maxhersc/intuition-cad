"""The run budget — the ceilings, and the fact that they are actually enforced.

Two halves, and the second is the one that matters. CLAUDE.md records four
mechanisms (the settled-row chip at `_settle`, the script panel, `format_history`
at `run_builder`, `revise`'s own call site) whose unit checks all carried on
passing after the mechanism was disconnected from the pipeline. A budget is
especially exposed to that: `budget.py` is pure arithmetic that will keep
returning the right answer forever while nothing asks it anything.

So the first half drives `budget.exceeded` directly, and the second half drives
the REAL `pipeline.get_agent_decision` and the REAL `run_pipeline` with only
the model and Fusion faked, and asserts on what happened — no call bought past
the ceiling, the run ending on `BudgetExhausted`, `summary.txt` saying so, and
the outcome being distinguishable from a user cancel.

The false-positive direction gets its own section, because it is the dangerous
one here in the same way it is for `design_checks`: a budget that fires early
stops work that was going fine, and unlike a wasted replan there is no way to
get the run back. Every check in that section demands SILENCE.
"""

import time

from _harness import check, report, section

import budget
import llm
import pipeline


def spend(seconds=0.0, tokens=0, calls=0, credited=0.0):
    """A meter reading as though the run had already spent that much."""
    s = budget.Spend()
    s.started -= seconds
    s.credited = credited
    s.tokens = tokens
    s.calls = calls
    return s


# ═══════════════════════════════════════════════════════════════════════════
section("the ceilings themselves")
# ═══════════════════════════════════════════════════════════════════════════

check("a run inside every ceiling is silent",
      budget.exceeded(spend(seconds=60, tokens=10, calls=3),
                      budget.Budget(seconds=600, tokens=100, calls=10)) is None)

check("the wall clock stops a run that has spent it",
      budget.exceeded(spend(seconds=601), budget.Budget(seconds=600)) is not None)
check("the token ceiling stops a run that has spent it",
      budget.exceeded(spend(tokens=101),
                      budget.Budget(seconds=None, tokens=100)) is not None)
check("the call ceiling stops a run that has spent it",
      budget.exceeded(spend(calls=11),
                      budget.Budget(seconds=None, calls=10)) is not None)

# Exactly ON the ceiling counts as spent. A budget of ten calls that permits an
# eleventh is not a budget of ten calls, and the off-by-one is invisible at any
# scale where anyone would notice it by watching.
check("landing exactly on a ceiling counts as spent",
      budget.exceeded(spend(calls=10), budget.Budget(seconds=None, calls=10))
      is not None)

# The reason is rendered into a note the user reads and into summary.txt, so it
# has to name the axis. "Run budget spent" on its own tells nobody which one.
reason = budget.exceeded(spend(seconds=5401), budget.Budget(seconds=5400))
check("the wall-clock reason says minutes and the ceiling",
      "min" in reason and "90" in reason, reason)
reason = budget.exceeded(spend(tokens=999), budget.Budget(seconds=None, tokens=500))
check("the token reason says tokens and the ceiling",
      "token" in reason and "500" in reason, reason)
reason = budget.exceeded(spend(calls=9), budget.Budget(seconds=None, calls=4))
check("the call reason says calls and the ceiling",
      "call" in reason and "4" in reason, reason)

# ═══════════════════════════════════════════════════════════════════════════
section("an unset ceiling is not a ceiling of zero")
# ═══════════════════════════════════════════════════════════════════════════
# The whole no-default argument in budget.py rests on this: tokens and calls
# are off unless someone sets them, and "off" must not read as "already spent".
# `0` is also how a user switches one off, so both spellings have to be inert.

check("an all-unset budget is unbounded",
      budget.Budget(seconds=None, tokens=None, calls=None).unbounded())
check("a budget with any ceiling is not unbounded",
      not budget.Budget(seconds=None, calls=1).unbounded())
check("None ceilings never fire, however much was spent",
      budget.exceeded(spend(seconds=99999, tokens=10**9, calls=10**6),
                      budget.Budget(seconds=None, tokens=None, calls=None))
      is None)
check("a ceiling of 0 never fires either",
      budget.exceeded(spend(seconds=99999, tokens=10**9, calls=10**6),
                      budget.Budget(seconds=0, tokens=0, calls=0)) is None)

# ═══════════════════════════════════════════════════════════════════════════
section("time spent waiting on the user is not spent")
# ═══════════════════════════════════════════════════════════════════════════
# The false-positive direction. A user taking four minutes over a clarifying
# question is engaged, and a budget that charged them for thinking would stop a
# live run mid-answer.

s = spend(seconds=700)
check("without the credit, 700 s is past a 600 s ceiling",
      budget.exceeded(s, budget.Budget(seconds=600)) is not None)
s.credited = 200
check("crediting the wait brings the same run back inside it",
      budget.exceeded(s, budget.Budget(seconds=600)) is None)

s = spend(seconds=100)
with s.paused():
    time.sleep(0.05)
check("paused() credits the time spent inside it", s.credited >= 0.04, f"{s.credited}")

s = spend(seconds=100)
try:
    with s.paused():
        raise KeyboardInterrupt("stopped while the question was on screen")
except KeyboardInterrupt:
    pass
check("paused() credits even when the block raises", s.credited >= 0.0
      and s.elapsed() <= 100.1)

# elapsed() must never run backwards: a credit longer than the wall clock (a
# clock adjustment, a paused() opened before the meter) would otherwise report
# a negative age, which reads as a fresh run and resets nothing.
s = spend(seconds=1, credited=500)
check("elapsed() floors at zero rather than going negative", s.elapsed() == 0.0)

# ═══════════════════════════════════════════════════════════════════════════
section("what the run has spent is read from the meter the run already keeps")
# ═══════════════════════════════════════════════════════════════════════════

llm.reset_tokens()
with llm.usage_scope("geometryAgent"):
    pass
llm._bucket("geometryAgent")["calls"] = 3
llm._bucket("geometryAgent")["tokens"] = 1200
llm._bucket("designPlannerAgent")["calls"] = 2
llm._bucket("designPlannerAgent")["tokens"] = 800
s = budget.Spend()
s.observe(llm.usage_by_agent())
check("observe() totals calls across every agent", s.calls == 5, f"{s.calls}")
check("observe() totals tokens across every agent", s.tokens == 2000, f"{s.tokens}")
# Including the rows this module never sees. UNATTRIBUTED exists so a cost
# table cannot silently omit calls, and a budget reading that table must not
# reintroduce the omission one level up.
llm._bucket(llm.UNATTRIBUTED)["calls"] = 4
s.observe(llm.usage_by_agent())
check("observe() counts UNATTRIBUTED calls too", s.calls == 9, f"{s.calls}")
check("observe() ignores an empty table rather than zeroing the meter",
      (lambda t: (t.observe({}), t.calls)[1])(s) == 9)

# ═══════════════════════════════════════════════════════════════════════════
section("configuration")
# ═══════════════════════════════════════════════════════════════════════════

check("the wall clock is on by default",
      budget.Budget().seconds == budget.DEFAULT_RUN_SECONDS)
check("the default is past every run in the record (89 min)",
      budget.DEFAULT_RUN_SECONDS >= 89 * 60)
check("tokens and calls are off by default",
      budget.Budget().tokens is None and budget.Budget().calls is None)

check("a configured ceiling is read", budget._limit("120", None) == 120)
check("an unset ceiling falls back to the default", budget._limit("", 42) == 42)
check("a whitespace-only ceiling falls back too", budget._limit("   ", 42) == 42)
# A typo in an .env must not take down a run that has nothing to do with it.
check("an unparseable ceiling falls back rather than raising",
      budget._limit("ninety minutes", 42) == 42)
check("0 switches a ceiling off rather than reading as spent",
      budget._limit("0", 42) is None)
check("a negative ceiling switches off rather than firing instantly",
      budget._limit("-5", 42) is None)

check("format_budget names the configured axes",
      "min" in budget.format_budget(budget.Budget(seconds=600)))
check("format_budget says so when nothing is bounded",
      budget.format_budget(budget.Budget(seconds=None)) == "unbounded")

# ═══════════════════════════════════════════════════════════════════════════
section("BudgetExhausted unwinds exactly like a user stop")
# ═══════════════════════════════════════════════════════════════════════════
# It subclasses PipelineCancelled so the two guards that re-raise that
# exception rather than degrading — "a stop request is not a vision failure",
# "a stop request is not a research failure" — treat a budget stop the same
# way. If it were a plain Exception, `stage_research` would swallow it and the
# run would carry on spending.

exc = budget.BudgetExhausted("4 of 4 agent calls")
check("BudgetExhausted is a PipelineCancelled",
      isinstance(exc, llm.PipelineCancelled))
check("it carries the reason for the log", exc.reason == "4 of 4 agent calls")
check("its message names the reason", "4 of 4 agent calls" in str(exc))
check("stage_research would NOT swallow it",
      not isinstance(exc, (ValueError, TypeError))
      and isinstance(exc, llm.PipelineCancelled))


# ═══════════════════════════════════════════════════════════════════════════
section("it is enforced at the real call site, before the call is bought")
# ═══════════════════════════════════════════════════════════════════════════
# Everything above this line passes with the budget disconnected from the
# pipeline entirely — which is the failure CLAUDE.md records four times over.
# So this drives the REAL `pipeline.get_agent_decision`, mocking one level
# below it at `call_vision_model` (mocking `get_agent_decision` itself would
# remove the very code under test), and asserts on whether a call happened.

MODEL_CALLS: list[str] = []


def fake_vision(prompt, image_path=None, text_model=None):
    MODEL_CALLS.append(text_model or "?")
    return '{"thought": "t", "tool": "done", "summary": "s"}'


_saved_vision = pipeline.call_vision_model
_saved_text = llm.call_text_model
_saved_budget = pipeline.BUDGET
pipeline.call_vision_model = fake_vision
# The repair pass is the one call that does NOT go through `call_vision_model`,
# and leaving it live would send a real request to NVIDIA from the test suite
# on any machine that happens to have a key configured. It is mocked to the
# same canned answer, so the repair fails deterministically and the run ends on
# a PipelineError instead of on whatever the network felt like.
llm.call_text_model = lambda prompt, model=None: fake_vision(prompt)

# — inside the budget: the call goes through —
pipeline.BUDGET = budget.Budget(seconds=None, calls=4)
pipeline.start_budget()
llm.reset_tokens()
MODEL_CALLS.clear()
pipeline.get_agent_decision("geometryAgent", "prompt")
check("a run inside its budget still calls the model", len(MODEL_CALLS) == 1,
      f"{MODEL_CALLS}")

# — past the budget: no call is bought at all —
llm._bucket("geometryAgent")["calls"] = 4
MODEL_CALLS.clear()
stopped = None
try:
    pipeline.get_agent_decision("geometryAgent", "prompt")
except budget.BudgetExhausted as exc:
    stopped = exc
check("a spent budget raises BudgetExhausted", stopped is not None)
# The assertion the whole ordering argument rests on. A budget checked AFTER
# the call would also raise here — and would have spent 60-1000 s doing it.
check("NO model call is bought once the budget is spent", not MODEL_CALLS,
      f"{MODEL_CALLS}")
check("the raised reason names the axis", stopped and "call" in stopped.reason,
      f"{stopped}")

# — an unbudgeted caller is untouched. `llm.py`'s own single-agent loop,
#   `model_bench` and chat all reach this function with no run in force, and a
#   leftover meter from a previous run must not stop them.
pipeline.clear_budget()
MODEL_CALLS.clear()
pipeline.get_agent_decision("geometryAgent", "prompt")
check("with no run in force the budget never fires", len(MODEL_CALLS) == 1)

# — and an unbounded budget is inert even with a meter running.
pipeline.BUDGET = budget.Budget(seconds=None, tokens=None, calls=None)
pipeline.start_budget()
llm._bucket("geometryAgent")["calls"] = 10**6
MODEL_CALLS.clear()
pipeline.get_agent_decision("geometryAgent", "prompt")
check("an unbounded budget never fires", len(MODEL_CALLS) == 1)
pipeline.clear_budget()


# ═══════════════════════════════════════════════════════════════════════════
section("a whole run stops, and says which of the three endings it was")
# ═══════════════════════════════════════════════════════════════════════════
# The wall clock is the axis driven here rather than calls, deliberately: it is
# the ceiling that is on by DEFAULT, and it is the only one that does not
# depend on `note_usage` having fired, so it measures the mechanism a real run
# would actually meet.

import tempfile      # noqa: E402 — local to this section
from pathlib import Path      # noqa: E402

STATE = {"design_name": "T", "bodies": [], "sketches": [], "parameters": [],
         "timeline": []}

pipeline.ensure_fusion_ready = lambda: None
pipeline.get_fusion_state = lambda: {"state": STATE, "render_updated": False}
pipeline.run_script_in_fusion = lambda script: {
    "status": "success", "stdout": "", "state": STATE, "render_updated": False}


def run_once(seconds):
    """One real `run_pipeline` under *seconds* of wall clock. Returns
    (exception or None, summary.txt text)."""
    where = Path(tempfile.mkdtemp(prefix="ai_cad_budget_"))
    llm.create_run_log_dir = lambda brief: where
    pipeline.BUDGET = budget.Budget(seconds=seconds, tokens=None, calls=None)
    llm.reset_tokens()
    raised = None
    try:
        pipeline.run_pipeline("a standard coffee mug")
    except Exception as exc:      # noqa: BLE001 — the outcome is the assertion
        raised = exc
    summary = where / "summary.txt"
    return raised, (summary.read_text(encoding="utf-8") if summary.exists() else "")


# A ceiling already spent by the time the first stage asks for a decision.
#
# NEGATIVE, and it has to be. This was `0.0001` — a 100-microsecond ceiling,
# which made the assertion a race against the machine rather than a statement
# about the budget: `run_pipeline` calls `start_budget()` itself, so the clock
# restarts inside the run and the only thing between it and the first
# `_check_budget` is a handful of faked calls. Measured here at 0.3-1.7 us, so
# the ceiling was NOT spent and the run went on to fail on its own canned
# answer instead — the positive control's ending, reported by the test that
# exists to tell the two apart. It passed for as long as the fakes happened to
# be slower than 100 us and started failing when they were not, with nothing
# about the budget having changed.
#
# 0 cannot be used: `Budget.unbounded()` is `not any(...)`, so a zero ceiling
# is how `AI_CAD_MAX_RUN_SECONDS=0` removes the budget entirely. A negative one
# is bounded and `elapsed >= budget.seconds` is true at any elapsed at all,
# which is what "already spent" means with no clock to lose to.
raised, summary = run_once(-1.0)
check("a run past its wall clock ends on BudgetExhausted",
      isinstance(raised, budget.BudgetExhausted), f"{type(raised).__name__}: {raised}")
check("the run still writes its summary.txt", bool(summary))
check("the summary records the ending as 'budget'",
      summary.splitlines()[0].startswith("ended:  budget"),
      summary.splitlines()[0] if summary else "(no summary)")
# The distinction the subclassing exists to preserve. "cancelled" is the user;
# this is the clock, and a log that conflated them would lose the one fact this
# run has to report.
check("a budget stop is NOT recorded as a user cancellation",
      "ended:  cancelled" not in summary)
check("the summary reports the wall clock it spent", "wall clock:" in summary,
      summary)
# prime-agent states this in the same words, and it is the reading that matters
# most: a limit is not a verdict on the design.
check("the summary says outright that a spent budget is not a verdict",
      "not a failed design" in summary and "not a finished one" in summary)

# The positive control, without which none of the above distinguishes "the
# budget fired" from "the fake pipeline was broken all along". The identical
# run with the ceiling removed has to end some OTHER way — here on the canned
# answer failing its shape check, which is a real ending reached by really
# running, and the only ending this fake can produce on its own.
raised, summary = run_once(None)
check("the same run under no wall clock does NOT stop on budget",
      not isinstance(raised, budget.BudgetExhausted),
      f"{type(raised).__name__}: {raised}")
check("...it ends on its own merits instead",
      summary.splitlines()[0].startswith("ended:  failed"),
      summary.splitlines()[0] if summary else "(no summary)")
check("...and no run in this section reached the network",
      llm.call_text_model is not _saved_text)

# The meter must not outlive the run: a leftover clock would meter the next
# chat message, and at a 90-minute default an idle session would eventually
# refuse to answer at all.
check("the meter is disarmed when the run ends", pipeline._spend is None)

pipeline.call_vision_model = _saved_vision
llm.call_text_model = _saved_text
pipeline.BUDGET = _saved_budget


# ═══════════════════════════════════════════════════════════════════════════
section("the reserve: seconds left, and what they are held back for")
# ═══════════════════════════════════════════════════════════════════════════
# `remaining` is the pure half. It answers a different question from
# `exceeded` — how much is LEFT, not whether it is gone — because the reserve
# has to act before the ceiling arrives, not at it.

def near(value, want, slack=1.0):
    """`remaining` reads a live monotonic clock, so exact equality cannot hold."""
    return value is not None and abs(value - want) < slack


check("remaining reports the clock left",
      near(budget.remaining(spend(seconds=100), budget.Budget(seconds=600)), 500))
check("remaining credits paused time back like elapsed does",
      near(budget.remaining(spend(seconds=300, credited=200),
                            budget.Budget(seconds=600)), 500))

# None, never zero. A run with the wall clock switched off must read as "no
# reason to hold anything back"; reading it as zero would make every builder
# stop on its first step, which is the false-positive direction this whole
# module is most careful about.
check("an unbounded wall clock has no remaining, rather than none left",
      budget.remaining(spend(seconds=100), budget.Budget(seconds=None)) is None)
check("a run past its ceiling has zero left, never a negative",
      budget.remaining(spend(seconds=900), budget.Budget(seconds=600)) == 0.0)


# ═══════════════════════════════════════════════════════════════════════════
section("the reserve is measured off the run's own pace")
# ═══════════════════════════════════════════════════════════════════════════
# Counted in CALLS and converted with the run's observed seconds-per-call,
# because this file measures the free tier at a 24x latency spread: a reserve
# fixed in seconds is wrong by that factor on one evening or the other.

llm.reset_tokens()
check("with no call recorded the run cannot state a pace",
      pipeline._observed_seconds_per_call() is None,
      "a run that has bought nothing has nothing to measure itself by")

llm._bucket("geometryAgent").update({"calls": 4, "seconds": 200.0})
check("the pace is the run's own seconds per call",
      pipeline._observed_seconds_per_call() == 50.0)

llm._bucket("designPlannerAgent").update({"calls": 1, "seconds": 150.0})
check("the pace averages across every agent, not just the builder",
      pipeline._observed_seconds_per_call() == 350.0 / 5)

# A row that recorded calls but no seconds (a call that 504'd and returned no
# usage) must not read as an infinitely fast run.
llm.reset_tokens()
llm._bucket("geometryAgent").update({"calls": 3, "seconds": 0.0})
check("calls with no seconds recorded state no pace",
      pipeline._observed_seconds_per_call() is None)


# ═══════════════════════════════════════════════════════════════════════════
section("the reserve fires only when the clock is nearly gone")
# ═══════════════════════════════════════════════════════════════════════════

_saved_spend = pipeline._spend


def arm(elapsed_s, seconds=600.0, calls=4, spent=200.0):
    """A metered run that has spent `elapsed_s` of a `seconds` budget."""
    llm.reset_tokens()
    if calls:
        llm._bucket("geometryAgent").update({"calls": calls, "seconds": spent})
    pipeline.BUDGET = budget.Budget(seconds=seconds)
    meter = pipeline.start_budget()
    meter.started -= elapsed_s
    return meter


# Pace is 50 s/call, so the reserve is REVIEW_RESERVE_CALLS x 50 = 100 s.
arm(elapsed_s=100)          # 500 s left, far past the reserve
check("a run with plenty of clock says nothing", pipeline._clock_reason() == "")
check("...and warns the builder about nothing", pipeline._clock_block() == "")

arm(elapsed_s=550)          # 50 s left, inside the 100 s reserve
check("a run inside the reserve stops the build",
      pipeline._clock_reason() != "")
check("...and names the reserve in the reason",
      "review" in pipeline._clock_reason())

# The vacuity trap this mechanism was built with, and it is total rather than
# partial: `_clock_reason` is tested BEFORE the prompt is composed, so a
# warning sharing its exact condition would only ever be built on steps that
# never happen. The block has to fire one call EARLIER than the stop.
arm(elapsed_s=470)          # 130 s left: past the 100 s reserve, inside +1 call
check("the warning reaches the builder one call BEFORE the stop",
      pipeline._clock_block() != "" and pipeline._clock_reason() == "",
      "a block sharing _clock_reason's condition is never composed at all")
check("...and it asks for a landing rather than a different approach",
      "done" in pipeline._clock_block()
      and "NEARLY OUT OF TIME" in pipeline._clock_block())


# ═══════════════════════════════════════════════════════════════════════════
section("the reserve is silent wherever the question does not apply")
# ═══════════════════════════════════════════════════════════════════════════
# Three ways of not knowing, and all three mean "hold nothing back". Reading
# any of them as "no time left" would stop every build on its first step.

arm(elapsed_s=550, seconds=None)
check("an unbounded wall clock never reserves anything",
      pipeline._clock_reason() == "" and pipeline._clock_block() == "")

arm(elapsed_s=550, calls=0)
check("a run with no measured pace never reserves anything",
      pipeline._clock_reason() == "" and pipeline._clock_block() == "")

pipeline.BUDGET = budget.Budget(seconds=600)
pipeline.clear_budget()
llm._bucket("geometryAgent").update({"calls": 4, "seconds": 200.0})
check("with no run in force the reserve never fires",
      pipeline._clock_reason() == "" and pipeline._clock_block() == "")


# ═══════════════════════════════════════════════════════════════════════════
section("the reserve is enforced in the REAL builder loop")
# ═══════════════════════════════════════════════════════════════════════════
# Every check above this line passes with the reserve disconnected from
# `run_builder` entirely — the miss CLAUDE.md records for the settled-row chip
# at `_settle` and `format_history` at `run_builder`, arriving for a fifth
# mechanism. So this drives the REAL builder loop, mocking one level below it
# at `call_vision_model`, and asserts on how the build ENDED.

import json as _json

BUILD_STATE = {
    "design_name": "T",
    "bodies": [{"name": "MugBody", "volume_cm3": 90.0, "is_solid": True,
                "bounding_box_mm": {"min": [0, 0, 0], "max": [84, 84, 95]}}],
    "sketches": [], "parameters": [],
    "timeline": [{"index": 0, "name": "S1", "entity_type": "Sketch"}],
}
BUILDER_PROMPTS: list[str] = []


def builder_vision(prompt, image_path=None, text_model=None):
    BUILDER_PROMPTS.append(prompt)
    return _json.dumps({"thought": "t", "tool": "run_action",
                        "action": "user_parameters",
                        "args": {"names": "w", "values_mm": "10"}})


def builder_script(script):
    # A growing timeline, so the no-progress guard cannot be what stops this
    # build — test_pipeline_flow records that a fake holding it still IS a
    # stall, which would make every check below vacuous.
    BUILD_STATE["timeline"] = BUILD_STATE["timeline"] + [
        {"index": len(BUILD_STATE["timeline"]), "name": "F",
         "entity_type": "ExtrudeFeature"}]
    return {"status": "success", "stdout": "ok", "state": BUILD_STATE,
            "render_updated": False}


_saved_run_script = pipeline.run_script_in_fusion
_saved_get_state = pipeline.get_fusion_state
pipeline.call_vision_model = builder_vision
pipeline.run_script_in_fusion = builder_script
pipeline.get_fusion_state = lambda: {"state": BUILD_STATE, "render_updated": False}


def build_with(elapsed_s, seconds=600.0):
    """Drive the real run_builder on a run that has spent `elapsed_s`."""
    BUILDER_PROMPTS.clear()
    arm(elapsed_s=elapsed_s, seconds=seconds)
    ctx = pipeline.PipelineContext(brief="a mug")
    ctx.requirements = {"part": "mug", "process": "3d_print"}
    ctx.plan = {"parameters": [], "steps": ["1. base", "2. shell"],
                "design_intent": {"archetype": "Mug"}}
    ctx.refresh_state()
    return pipeline.run_builder("geometryAgent", ctx, "geometry", None,
                                lambda *a, **k: None, max_steps=12)


# — the control first, so a failure below cannot be the fake being broken.
#   Pace is 50 s/call and the reserve is 100 s; 500 s left is far past it, so
#   this build must spend its whole cap exactly as it always did.
control = build_with(elapsed_s=100)
check("with plenty of clock the build is untouched by the reserve",
      control.ended == "cap" and control.scripts_run == 12,
      f"ended={control.ended} scripts={control.scripts_run}")
check("...and nothing warns it about time",
      not any("NEARLY OUT OF TIME" in p for p in BUILDER_PROMPTS))

# — inside the reserve: the loop stops itself, and says which of the four
#   endings it was. 40 s left against a 100 s reserve, and still INSIDE the
#   600 s ceiling — so this is the reserve acting, not `exceeded` firing.
out_of_time = build_with(elapsed_s=560)
check("a build inside the reserve is stopped by the real loop",
      out_of_time.ended == "clock",
      f"ended={out_of_time.ended} — reverting the _clock_reason call in "
      f"run_builder passes every check above this section")
check("...before it spends the reserve on another script",
      out_of_time.scripts_run == 0, f"{out_of_time.scripts_run} scripts")
check("...and it records WHY, for the reviewer and the next attempt",
      "review" in out_of_time.stall_reason, out_of_time.stall_reason)

# "clock" is a fourth outcome word, not a kind of stall. The distinction is
# load-bearing downstream: a stalled build must never be rebuilt, while this
# one would build fine given a clock, so `_build_outcome_block` has to say
# something different about it.
check("a clock stop is NOT reported as going in circles",
      out_of_time.ended != "stalled")
ctx_note = pipeline.PipelineContext(brief="a mug")
ctx_note.build_outcome = out_of_time
block = pipeline._build_outcome_block(ctx_note, "reviewer", "geometry")
check("the reviewer is told the build ran out of clock, not out of ideas",
      "time left to REVIEW" in block and "going nowhere" not in block,
      block[:200])

pipeline.call_vision_model = _saved_vision
pipeline.run_script_in_fusion = _saved_run_script
pipeline.get_fusion_state = _saved_get_state
pipeline._spend = _saved_spend
pipeline.BUDGET = _saved_budget

raise SystemExit(report(min_checks=60))
