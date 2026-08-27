"""
budget.py — the run stops itself, instead of the user stopping it.

Every budget in this system counts STEPS. `MAX_PHASE_BUILDER_STEPS` is 90, the
builder loop caps at 60, `MAX_DESIGN_REVISIONS` and `MAX_REVIEW_ITERATIONS` and
`MAX_ACTION_BOUNCES` and `MAX_RESEARCH_STEPS` all count rounds. Not one of them
counts a second, and seconds are what actually ends these runs.

The record is unambiguous about that. CLAUDE.md measures a 9-step build at 36
minutes and a 10-step build at 61; `20260728_224517` was abandoned at step 19
after 89 minutes, having spent twelve of them on a single call. Of 58 logged
runs, `analysisAgent` was reached ONCE and the materials stage never — not
because the steps ran out, but because the person watching gave up first.
`llm.format_usage_table` even sorts its rows by seconds and says why in its own
docstring: *"seconds are what actually ends these runs: the record is full of
builds abandoned by the user, not builds that ran out of tokens."*

So the measurement was already here and nothing acted on it. `llm.usage_scope`
records calls, tokens and wall clock per agent, `_write_outcome` prints the
table — and no code path anywhere reads a number back and decides to stop. The
run kept buying 60–1000 s calls until a human killed the terminal, and a run
killed that way writes nothing: `_write_outcome` runs on `PipelineCancelled`,
on an exception and on success, and a closed terminal is none of the three.
**The most expensive runs in the whole record are the ones that left no record.**

Prime Intellect's prime-agent is where the shape of the fix comes from. Its
autonomous mode carries four simultaneous ceilings — `maxTurns`, `maxTokens`,
`timeoutMs`, `maxContinuations` — rather than one, and pairs them with a piece
of epistemics this project already believes in every other context: *"reaching
a limit does not imply task success."* A budget is not a verdict. That is the
same distinction `_stall_reason` draws between `"cap"` and `"stalled"`, and it
is why the outcome below is a third word rather than either of those.

Five properties this file is built around.

**No model and no Fusion**, like `design_checks.py`, `revise.py` and
`research.py`'s verifier. Deciding whether a run has spent its budget is
arithmetic over three integers. Asking a model would spend the very thing
being rationed.

**The check is BEFORE the call, never after.** This is the one design point
that decides whether the module works. A call here costs a measured 60–1000 s,
and the planner's own prompt has been measured at 138–700 s — so a budget
tested after the call returns overshoots its ceiling by up to twelve minutes,
on the single slowest call of the run, which is precisely the stretch the user
would have spent staring at a spinner and reaching for Ctrl-C. Checking first
costs nothing and cannot overshoot. It is also why the check lives in
`get_agent_decision` rather than in a loop body: that function is the one
funnel every agent call in `pipeline.py` passes through, and it already opens
`llm.usage_scope`, so the meter and the ceiling read the same numbers.

**Time blocked on the user is not spent.** `elapsed()` subtracts it. The budget
exists to stop a run nobody is watching any more, and a user taking four
minutes over a clarifying question is the opposite of that — they are engaged,
and stopping their run mid-answer would be the false positive this codebase
treats as the failure that matters most (see `_spec_conflict_findings`,
`TAPER_SLACK_DEG`, `_fillet_findings`: every threshold here is set to avoid
reporting a fault in correct work). `pipeline.ask_user` is the only place a run
blocks on a human, which makes `paused()` a one-line wrap at a single site.

**Only the ceiling with evidence behind it is on by default.** Wall clock is
defaulted because the record measures it — 36, 61, 89 minutes, all abandoned.
Tokens and calls default to unbounded, because no logged run has ever ended for
want of either and CLAUDE.md is explicit that `STALL_NO_PROGRESS_SCRIPTS` is
the weakest guard in the system precisely for being reasoned rather than
derived. A number invented here would stop good runs on a hypothesis. Both are
still implemented and still enforced the moment someone sets them, which is the
point: this file makes the experiment reachable without pre-judging it.

**Stopping is an outcome, not a failure, and it must not read as success.**
`BudgetExhausted` subclasses `PipelineCancelled` so that every `except
PipelineCancelled` already in the pipeline — the two that re-raise rather than
degrade, in `call_vision_model` and `stage_research` — treats it exactly as it
treats a stop request, which is the behaviour those two guards were written
for. `run_pipeline` catches the subclass first and records `ended="budget
(...)"`, distinct from `cancelled` and from `failed`, so the log says which of
the three happened. What the run had built is still in the document and its
`summary.txt` still gets written; that trade — an unfinished part with a
readable record over an unfinished part with none — is the whole return on
this file.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field, replace

from llm import PipelineCancelled

__all__ = [
    "Budget",
    "BudgetExhausted",
    "Spend",
    "DEFAULT_RUN_SECONDS",
    "exceeded",
    "remaining",
    "from_env",
    "format_budget",
]


#: 90 minutes. Set from the record rather than chosen: the longest logged run
#: was abandoned at 89 minutes, and the two the file measures end to end took
#: 36 and 61. So a run that is working is never touched by this, and the one
#: shape it does catch is the shape that has actually happened — a build past
#: the point where every observed user had already given up. It is deliberately
#: NOT tuned to "a reasonable wait": the cost of stopping a live run is a lost
#: part, and the cost of running 20 minutes too long is 20 minutes.
DEFAULT_RUN_SECONDS = 90 * 60


class BudgetExhausted(PipelineCancelled):
    """Raised when a run has spent a ceiling it was given.

    Subclasses `PipelineCancelled` on purpose. Both of the pipeline's existing
    handlers for that exception re-raise it rather than degrading — *"a stop
    request is not a vision failure"*, *"a stop request is not a research
    failure"* — and a budget stop wants exactly that treatment: it is not a
    failure of the stage it happens to land in, and unwinding it as one would
    file the run under the wrong cause. Everything else in the pipeline that
    knows how to end a run cleanly already knows how to end this one.

    It is a distinct type all the same, because `run_pipeline` has to tell the
    two apart to record which happened, and because "the user stopped this" and
    "the clock stopped this" are different facts about a run.
    """

    def __init__(self, reason: str):
        super().__init__(f"Run budget spent: {reason}")
        self.reason = reason


@dataclass(frozen=True)
class Budget:
    """The ceilings for one run. Zero or None means unbounded on that axis.

    Three axes rather than one, following prime-agent's autonomous limits: a
    run can be cheap in wall clock and pathological in calls (the builder
    answering `get_state` forty times), or cheap in calls and ruinous in
    seconds (one 700 s planner call). A single ceiling catches one of those.
    """

    seconds: float | None = DEFAULT_RUN_SECONDS
    tokens: int | None = None
    calls: int | None = None

    def unbounded(self) -> bool:
        return not any((self.seconds, self.tokens, self.calls))


@dataclass
class Spend:
    """What a run has spent so far, and the clock it is spending against.

    Mutable and long-lived — one per run, held by `PipelineContext` — because
    the wall clock has to be measured from a start the run remembers. Tokens
    and calls are read back out of `llm.usage_by_agent()` instead of counted
    here: that table is the one the run already keeps and already prints, and a
    second counter beside it is a second thing to drift.
    """

    started: float = field(default_factory=time.monotonic)
    #: Seconds spent blocked on a human. Subtracted from the wall clock; see
    #: the module docstring on why an engaged user must not burn the budget.
    credited: float = 0.0
    calls: int = 0
    tokens: int = 0

    def elapsed(self, now: float | None = None) -> float:
        """Wall-clock seconds this run has spent working, excluding pauses."""
        now = time.monotonic() if now is None else now
        return max(0.0, (now - self.started) - self.credited)

    def paused(self):
        """Context manager crediting back the time spent inside it.

        Wraps `pipeline.ask_user`, the only place a run waits on a person.
        Exception-safe by construction: a run cancelled while the question is
        on screen still has its waiting time credited on the way out, which
        matters because the cancel path writes a summary that reports elapsed.
        """
        return _Pause(self)

    def observe(self, usage: dict[str, dict[str, float]] | None) -> None:
        """Refresh calls and tokens from `llm.usage_by_agent()`.

        Read rather than incremented so the two can never disagree: that table
        is written by `note_usage` on the real response, including the calls
        this module never sees — the repair pass, the single-agent loop's own
        `UNATTRIBUTED` row — and a budget that missed those would under-report
        the run's true cost, which is the failure `UNATTRIBUTED` itself exists
        to prevent one level down.
        """
        if not usage:
            return
        self.calls = sum(int(row.get("calls", 0)) for row in usage.values())
        self.tokens = sum(int(row.get("tokens", 0)) for row in usage.values())


class _Pause:
    __slots__ = ("_spend", "_started")

    def __init__(self, spend: Spend):
        self._spend = spend

    def __enter__(self):
        self._started = time.monotonic()
        return self

    def __exit__(self, *exc):
        self._spend.credited += time.monotonic() - self._started
        return False


def exceeded(spend: Spend, budget: Budget,
             now: float | None = None) -> str | None:
    """The ceiling this run has spent, worded for a person, or None.

    Pure: no clock of its own beyond the one it is handed, no model, no
    Fusion, no side effect. That is what lets the whole mechanism be tested
    without a key and without an add-in, the same bargain `design_checks.py`
    makes.

    Reports the FIRST ceiling crossed in a fixed order rather than all of
    them, because the caller renders this into one line and a run that blew
    through two at once is not two facts a reader needs.
    """
    if budget.seconds:
        elapsed = spend.elapsed(now)
        if elapsed >= budget.seconds:
            return (f"{_minutes(elapsed)} of a {_minutes(budget.seconds)} "
                    f"wall-clock budget")
    if budget.tokens and spend.tokens >= budget.tokens:
        return f"{spend.tokens:,} of {budget.tokens:,} tokens"
    if budget.calls and spend.calls >= budget.calls:
        return f"{spend.calls} of {budget.calls} agent calls"
    return None


def remaining(spend: Spend, budget: Budget,
              now: float | None = None) -> float | None:
    """Wall-clock seconds this run has left, or None when it is unbounded.

    The counterpart to `exceeded`, and the reason it exists separately is that
    the two answer different questions. `exceeded` answers *has the run spent
    its budget* — a verdict, at the moment of stopping. This answers *how much
    is left*, which is what a caller needs to decide something BEFORE the
    ceiling is reached: `pipeline._clock_reason` uses it to stop the builder
    while there is still clock for the stages that judge the part.

    Pure, like everything else here. `None` means the wall clock is off (the
    `AI_CAD_MAX_RUN_SECONDS=0` escape hatch), and every caller has to read that
    as "no reason to hold anything back" rather than as zero — a run with no
    ceiling must behave exactly as it did before this existed. Clamped at zero
    rather than going negative, because a run past its ceiling has nothing
    left rather than a debt, and a negative number here would compare wrongly
    against any reserve.
    """
    if not budget.seconds:
        return None
    return max(0.0, budget.seconds - spend.elapsed(now))


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.0f} min"


def format_budget(budget: Budget) -> str:
    """The configured ceilings on one line, for the run log."""
    parts = []
    if budget.seconds:
        parts.append(_minutes(budget.seconds))
    if budget.tokens:
        parts.append(f"{budget.tokens:,} tokens")
    if budget.calls:
        parts.append(f"{budget.calls} calls")
    return ", ".join(parts) if parts else "unbounded"


def _limit(raw: str, default: float | None) -> float | None:
    """One ceiling parsed from its configured string. Unparseable reads as unset.

    A malformed number must not raise: this is read at import time on a path
    that has nothing to do with what the user asked for, and taking a run down
    over a typo in an `.env` would be a worse bug than the one being
    configured. `0` is how a ceiling is switched off, which is why it is
    normalised to None rather than left as a falsy number that later reads as
    "spent everything".

    Takes the string rather than the variable name so that `from_env` below
    spells each name as a literal. That is not a style point: `test_contracts`
    finds every environment variable this project reads by scanning the source
    for an environment read with a quoted name in it, so a name assembled or
    passed in through a parameter is invisible to the check that it has been
    documented — these three ceilings were, until the scan was given something
    to see, undocumented with nothing anywhere saying so.
    """
    raw = (raw or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else None


def from_env() -> Budget:
    """The run budget as configured, following the `AI_CAD_*` convention.

    `AI_CAD_MAX_RUN_SECONDS=0` turns the wall clock off, the same escape hatch
    `AI_CAD_FRESH_DOCUMENT=0` and `AI_CAD_FAST_EDIT=0` give the mechanisms they
    govern. Tokens and calls are off unless set; see the module docstring on
    why a number nobody has measured is not a default.
    """
    seconds = _limit(os.environ.get("AI_CAD_MAX_RUN_SECONDS", ""),
                     DEFAULT_RUN_SECONDS)
    tokens = _limit(os.environ.get("AI_CAD_MAX_RUN_TOKENS", ""), None)
    calls = _limit(os.environ.get("AI_CAD_MAX_RUN_CALLS", ""), None)
    return Budget(seconds=seconds,
                  tokens=int(tokens) if tokens else None,
                  calls=int(calls) if calls else None)


def without_wall_clock(budget: Budget) -> Budget:
    """*budget* with the wall clock removed. Used by the tests, and by
    `model_bench`, which times calls deliberately and must never be stopped for
    taking too long doing it."""
    return replace(budget, seconds=None)
