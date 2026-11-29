"""The run machinery: events, the run, sessions.

Moved out of `pipeline.py` (PIPELINE_REMOVAL.md, commit 1) under the same
names, so the one agent, the bridge and the terminal UI need none of the ten
agents to drive a turn. What is here:

* **events** — `emit`, `set_event_sink`, `set_ask_handler`, `ask_user`,
  `clean_options`, `quiet`; the one channel to a front end.
* **the run** — `_metered_run` (budget, log, ledger), `_check_budget`,
  `PipelineContext`, `BuildOutcome`, `LeadResult`, `STAGES`, `_write_outcome`,
  `_save_between_runs`.
* **sessions** — `get_session`, `_context_from_session`, `sync_session`,
  `start_in_clean_document`, `_close_session`, `use_project`, `_rules_block`,
  `_lead_faces_block`, `_board_block`.

`pipeline.py` re-exports every name, and assigning one there (`pipeline.emit =
fake`, as the tests do) assigns it here too; see the end of `pipeline.py`.
The run's state (`_spend`, `_event_sink`, `_ask_handler`, `_project_folder`,
`_chat_kind`) lives only here.
"""

import contextlib
import dataclasses
import json
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path


import budget as run_budget
import edit_record
import edit_stream
import face_origin
import faces as face_picks
import fusion_actions
import ledger
import llm
import board as board_mod
import project_rules
import workspace_tools
import session as design_session
# Imported by name as well as by module, because `PipelineContext.research`
# shadows the module inside its own annotation: in a class body the ASSIGNMENT
# is executed before the annotation is evaluated, so `research: research.X`
# looks the name up after `research` has already been bound to None and fails
# at import time with "NoneType has no attribute".
from research import Research
from llm import (
    PipelineCancelled,
    console,
    ensure_fusion_ready,
    format_state_for_prompt,
    get_fusion_state,
)



RENDER_PATH  = llm.RENDER_PATH


#: How long the lead's pre-turn read of the document may take. That read is a
#: convenience, not a stage: with the add-in stopped but its response file
#: still on disk, the full `RESPONSE_TIMEOUT_SECONDS` would hold a chat turn
#: for a minute and a half. A state export is well inside this — 1516 of the
#: 1527 scripts the add-in has logged here took 10 s or less, and a get_state
#: does less than any of them — and a read that misses it is `unknown`, which
#: the lead is told about and which refuses only review and materials.
SYNC_READ_SECONDS      = 12


@dataclass
class BuildOutcome:
    """How a build attempt actually ended.

    `run_builder` computed all of this and returned a one-line string that all
    three call sites threw away, so nothing downstream could tell a build that
    finished from one that ran out of steps half-done. The inspector then
    judged a truncated part as a finished attempt — reporting a missing handle
    as a design fault rather than as work the builder never reached — and the
    critic proposed fixes without knowing which operations had already been
    tried and had failed every time.
    """

    phase: str
    #: "done"    — the builder called done;
    #: "cap"     — it ran out of steps still working;
    #: "stalled" — the harness stopped it, because it had stopped making
    #:             progress. The builder cannot reach this conclusion itself
    #:             (its instructions push it to keep trying, correctly, for the
    #:             first retry or two) and before _stall_reason existed nothing
    #:             else could either, so a dead operation consumed every
    #:             remaining step in the build.
    #: "clock"   — the harness stopped it to leave the run enough wall clock to
    #:             REVIEW what was built. Deliberately a fourth word rather than
    #:             a kind of "cap", for `budget.py`'s reason: reaching a limit
    #:             is not a verdict, and this build was neither going in circles
    #:             nor out of steps. It was working, and it was late. Telling it
    #:             apart matters downstream — a stalled build must not be
    #:             rebuilt, while this one would build fine given a clock, so
    #:             the two deserve different things said about them.
    ended: str
    summary: str = ""          #: the builder's own words, when it declared done
    #: Why the harness stopped it, when `ended` is "stalled".
    stall_reason: str = ""
    steps_used: int = 0
    scripts_run: int = 0
    failures: int = 0
    #: Catalog actions executed, and the turns that ran more than one. These
    #: are the ADOPTION facts — how much of a build went through the catalog
    #: rather than through hand-written Fusion code, and whether the builder
    #: batched at all. Both savings this system now has (the recipe/topic trim
    #: and `run_actions`) wait on marker adoption, and until these were
    #: recorded the record could not say whether it had happened.
    actions_run: int = 0
    batched_turns: int = 0
    #: Numbered plan steps no script ever claimed, 1-based, in order. Empty
    #: when the builder labelled nothing — with no labels there is no evidence
    #: either way, and reading that as "it built none of them" would report
    #: every build in this project's history as having skipped its whole plan.
    #: Empty too when the plan really was worked through, which is the point.
    unreached: list[int] = field(default_factory=list)
    #: Plan steps no script claimed that sit BEFORE a step one did claim. Not
    #: "never reached": the build went past them, and 20260923_190310's builder
    #: had built them under another step's label — it filed all four parts in
    #: one batch labelled step 4, so steps 6, 8 and 10 carried no label. Called
    #: "never reached", that became the inspector's "the build stopped after
    #: script 13" about a finished, working gear train, and a critique that
    #: rebuilt it. The state, not this list, says whether they exist.
    unlabelled: list[int] = field(default_factory=list)
    #: How many of the scripts carried a `plan_step` at all, against how many
    #: were sent. The adoption pair, the way `actions_run`/`batched_turns`
    #: already are for markers: a mechanism with no run behind it has to be
    #: answerable for whether it is being used at all before anything is
    #: concluded from its silence.
    labelled_scripts: int = 0
    #: (condensed error, times seen) for signatures seen more than once, worst
    #: first. Deliberately "recurred", not "unresolved": a repeat that was later
    #: fixed is indistinguishable from one that was not without tracking which
    #: operation each script attempted, and overclaiming here would send the
    #: critic away from a fix that does work.
    recurring: list[tuple[str, int]] = field(default_factory=list)
    #: The error the build ended on, if its last script failed.
    final_error: str = ""
    #: Set when `ended` is "unknown_action": what the plan asked for that the
    #: catalog does not have. The builder cannot invent an action and must not
    #: improvise around one, so this goes back to the PLANNER — which is the
    #: only participant that can choose a different operation.
    missing_action: str = ""
    missing_action_why: str = ""
    #: (plan step, why) for each step the harness set aside so the rest of the
    #: plan could be built — see `MAX_SKIPPED_PLAN_STEPS`. A part missing one
    #: of these was not designed without it; the build could not make it.
    skipped: list[tuple[int, str]] = field(default_factory=list)


#: What a user-supplied reference image can be. `photo` is what `/image` always
#: attached; the others come from the Mac app's canvas (CANVAS.md) and board
#: (CANVAS_BOARD.md: the whiteboard composed into one picture, with its notes
#: and lines sent as text, `board.digest`).
IMAGE_KINDS = ("photo", "sketch", "annotation", "board")


@dataclass
class PipelineContext:
    brief: str
    requirements: dict | None = None
    plan: dict | None = None
    materials_plan: dict | None = None
    # What the researchAgent found out about the real object, already graded by
    # `research.verify`. None when the stage never ran, which is the ordinary
    # case: a generic brief has nothing to look up.
    research: Research | None = None
    #: A research pass running beside requirements (`stage_research`'s
    #: background path), taken by `_join_research` before the plan.
    research_bg: object = field(default=None, repr=False, compare=False)
    #: The materials plan asked for in the background while the geometry is
    #: reviewed, as (prompt, `_Background`). Used only when the prompt it was
    #: asked with is still the prompt; a rebuild changes the geometry state,
    #: so a stale one is discarded and asked again.
    materials_prefetch: object = field(default=None, repr=False, compare=False)
    #: Whether `build_and_review` may start that prefetch. Only a full run
    #: (`run_pipeline`) goes on to plan materials, so only it sets this.
    prefetch_materials: bool = False
    #: Every targeted research request a stage made this run, as
    #: (question, outcome). RECORDED EVEN WHEN NOTHING CAME BACK, and that is
    #: the half that matters: a stage whose request found nothing sees only an
    #: unchanged research block, asks the identical question again, and spends
    #: the cap learning the same thing twice. It is rendered into every
    #: downstream prompt for the same reason — the gate reading "the planner
    #: asked for the roll's core diameter and no page stated one" knows
    #: something about the plan's numbers that the numbers cannot say.
    research_requests: list[tuple[str, str]] = field(default_factory=list)
    #: Requests that actually RAN, which is what the budget counts. Kept apart
    #: from the list above because a refused request is still recorded there —
    #: an agent has to be able to see that it asked and was turned down, or it
    #: asks again — and counting the record would then let one refusal spend a
    #: slot it never used.
    research_spent: int = 0
    #: World-fact questions the harness answered with "estimate it" because
    #: research was spent (`ESTIMATE_INSTEAD`). Asked again, they go to the
    #: user: the stage has said twice that it cannot proceed without one.
    estimated: list[str] = field(default_factory=list)
    state: dict = field(default_factory=dict)
    state_text: str = "(no state read yet)"
    reference_image: Path | None = None
    #: True when `reference_image` was fetched off a web page by the research
    #: stage rather than attached by the user. The prompts have to say which,
    #: because the two are different claims: the user's photo says "this is
    #: what I want", a fetched one says "this is what that object looks like".
    photo_is_researched: bool = False
    #: What `reference_image` IS, when the user supplied it: a `photo` of the
    #: object, a `sketch` they drew, or an `annotation` — the part's own render
    #: with marks drawn on it. Three different claims, and the prompts have to
    #: make the right one (see `_photo_origin`). Read only for a user-supplied
    #: image; a fetched one is `photo_is_researched`.
    image_kind: str = "photo"
    #: The user's whiteboard (`board.normalize`), when the app sent one. Its
    #: words reach every stage that reads the brief (`_board_block`); the
    #: picture of it is `reference_image` with `image_kind` "board".
    board: dict | None = None
    # Design-gate findings that survived the replan budget — carried to the
    # builder so an unresolved defect is never silently dropped.
    design_notes: list[str] = field(default_factory=list)
    #: The acceptance list the one agent holds for this design (`acceptance.py`)
    #: and, once `done` has been decided, how the run ends if not "completed"
    #: and the tally of the items (`acceptance.tally`). Empty on the pipeline.
    acceptance: list = field(default_factory=list)
    ended_word: str = ""
    acceptance_tally: dict = field(default_factory=dict)
    #: Worker jobs the lead handed out this run (`delegate.py`, condition B2)
    #: and the model they ran on; recorded in the ledger row.
    delegated: int = 0
    worker_model: str = ""
    #: The agent tree's shape and spend (`agent_tree.Tree.stats`, condition T).
    tree_stats: dict = field(default_factory=dict)
    #: Every change the design reviewer has asked for in THIS run, across
    #: every gate it ran. A gate after a builder bounce starts with no memory
    #: of the one before it, and 20261002_145745's first gate asked for a
    #: lip and groove that its second gate then asked to have removed.
    gate_requests: list[str] = field(default_factory=list)
    #: Planner calls this run has made in answer to an objection. See
    #: `MAX_RUN_REPLANS`: it is the one count every loop that replans shares.
    replans: int = 0
    #: One line per decision that sent the design round again (a gate round, a
    #: replan, a rebuild, a bounce), with the run clock beside it. `summary.txt`
    #: prints it. The per-agent cost table says how long a run took and not
    #: WHICH loop took it, and "it kept redesigning" was only answerable by
    #: reading the numbered step folders backwards.
    trail: list[str] = field(default_factory=list)
    # How the last build attempt ended. Read by the reviewers, and by the next
    # build attempt — run_builder starts each call with an empty step history,
    # so without this a rebuild re-learns the previous attempt's dead ends.
    build_outcome: BuildOutcome | None = None
    #: Where the design stood just before each plan step was first built:
    #: plan step -> (timeline length, parameter names). What `rewind` goes
    #: back to. Kept on the context rather than in `run_builder`, because a
    #: rebuild after a critique starts a new step list and still has to be
    #: able to go back into the attempt before it. Cleared when a phase's
    #: FIRST build starts, which is a fresh document.
    rewind_points: dict = field(default_factory=dict)
    #: The plan steps this build may build, when it is an AMENDMENT's build
    #: (`build_amendment`): every other step is the part as built, or is
    #: replayed by the harness after these. None for an ordinary build, which
    #: behaves exactly as it always has.
    build_scope: set | None = None
    #: What an amendment's builder is told about the change: the user's ask,
    #: their words, and any kept step that failed to replay after it.
    amend_context: list = field(default_factory=list)
    #: The build as a RECIPE: every catalog action that stuck, in order, as
    #: {"seq", "action", "args", "timeline_before", "params_before"} — the
    #: args as the builder WROTE them, parameter names and all, so the
    #: parametric fast path can replay the build from any point with a
    #: parameter changed (see `_replay_edit`). Same lifetime as
    #: `rewind_points`, and kept on the session so it outlives the run.
    recipe: list = field(default_factory=list)
    #: Running count of actions recorded into `recipe` this phase. A batch
    #: undo and a rewind forget everything recorded from a point on BY THIS
    #: NUMBER: a [user_parameters] adds no timeline feature, so it shares its
    #: timeline position with the action after it, and forgetting by position
    #: dropped it with the batch it preceded.
    build_seq: int = 0
    # The stage the run is in, and every build attempt it has made. Neither is
    # read by an agent: they exist so the run log can say how a run ENDED, for
    # the runs that do not reach the end. See `_write_outcome`.
    stage: str = "starting"
    attempts: list[BuildOutcome] = field(default_factory=list)
    #: Phases whose review loop ended WITHOUT a pass, and was accepted anyway
    #: (the user said so, or answered nothing that changed it): phase ->
    #: {"issues": [...], "reason": str}. Read by `_finish_summary`, so that a
    #: run which shipped half a part does not announce a whole one.
    unpassed: dict = field(default_factory=dict)
    # What this run has spent, for the same reason: `summary.txt` could say a
    # run took 19 steps and not one second of the hour it took to take them.
    # None outside a metered run. See `budget.py`.
    spend: run_budget.Spend | None = None
    #: `_plan_substance` of the plan the design gate last ran on. A session
    #: carries it between runs so a later build can tell the gated plan from a
    #: plan that has changed since, and gate the second before building it.
    gated: str | None = None
    #: Decisions the user agreed with the lead outside a run. Rendered beside
    #: the brief, because they are the user's words about the design just as
    #: the brief is. Empty for every run nobody talked about first.
    notes: list[str] = field(default_factory=list)
    #: The stage this run was started at, and what it was told. A full run
    #: starts at the first stage with no instruction; the lead agent can start
    #: one part-way (`run_from`). Recorded in `summary.txt` and the ledger, and
    #: read by nothing else — every stage that takes an instruction takes it
    #: as an argument, so a replan inside a geometry run is not handed the
    #: instruction meant for the build.
    entry: str = "research"
    instruction: str = ""
    #: Whether this run moved to a clean document before its first stage. A
    #: run that did has replaced the design in the session's eyes, so it resets
    #: the sync; one that reviewed or finished the part as it stood did not.
    clean_start: bool = False

    def ref_photo(self) -> Path | None:
        """The user's reference photo, if one was attached and still exists."""
        if self.reference_image and Path(self.reference_image).exists():
            return Path(self.reference_image)
        return None

    def wanted_photo(self) -> Path | None:
        """The reference as the reviewers' WANTED cell, which is "what the user
        asked for" and nothing else. An annotation is the part as it ALREADY
        stands with marks on it, so putting it there would tell a reviewer to
        compare the built part with its own old render. A board is the user's
        notes and pictures about the part, not the part: a reviewer comparing
        the build with a whiteboard would be comparing it with a layout."""
        if self.image_kind in ("annotation", "board") and not self.photo_is_researched:
            return None
        return self.ref_photo()

    def has_reference_evidence(self) -> bool:
        """Has anything in this run actually LOOKED at the object being copied?

        What `design_intent.fidelity: replica` is allowed to outrank — the
        family proportion bands — it may outrank only on evidence, never on the
        word. A plan can assert it is reproducing a real object; nothing about
        the assertion makes it true, and a mode a plan could simply declare
        would be a free escape from every proportion rule in `design_checks`.

        So this reports what the HARNESS holds rather than what the plan says:
        a research fact checked against the page text the harness fetched
        itself, a claim read off a photograph it downloaded and decoded in this
        run, or an image the user attached. That is `research.py`'s discipline
        one tier up — VERIFIED and OBSERVED are the two statuses the harness
        can stand behind, and RECALLED is deliberately not among them, because
        a remembered number carrying a URL is worse than an admitted guess.
        """
        if self.ref_photo() is not None:
            return True
        found = self.research
        if found is None:
            return False
        return bool(found.verified() or found.observed())

    def refresh_state(self):
        """Pull the current Fusion design state into the context."""
        response = get_fusion_state()
        self.state = response.get("state", {})
        self.state_text = format_state_for_prompt(self.state)
        return response


#: What the active run has spent, or None when no run is in force — chat, the
#: parametric fast path, `llm.py`'s own single-agent loop and `model_bench` all
#: call through here without one, and must be unaffected. Module-level for the
#: same reason `_event_sink` is: `get_agent_decision`
#: is reached from a dozen call sites that have no business carrying harness
#: state, and only one run is ever active at a time (`llm`'s own cancel flag
#: makes the same assumption, and says so).
_spend: run_budget.Spend | None = None


#: The ceilings, read once at import. See `budget.from_env`.
BUDGET = run_budget.from_env()


def start_budget() -> run_budget.Spend:
    """Begin metering a run. Returns the meter, which the caller keeps."""
    global _spend
    _spend = run_budget.Spend()
    return _spend


def clear_budget() -> None:
    """Stop metering. Anything calling an agent after this is unbudgeted."""
    global _spend
    _spend = None


def _credit_pause(seconds: float) -> None:
    """Credit time spent held by `/pause` back to the run's wall-clock budget.

    The same trade `run_budget.Spend.paused()` already makes for `ask_user`:
    a run on hold at the user's own request is engaged, not abandoned, and
    charging that time against the budget meant to catch a run nobody is
    watching any more would make `/pause` itself the reason a resumed run
    gets stopped. Registered once, at import, the same way `llm.raise_if_cancelled`
    is the one funnel every checkpoint in this file already calls through.
    """
    if _spend is not None:
        _spend.credited += seconds


llm.set_pause_credit_hook(_credit_pause)


def _gateway_retry_note(text: str) -> bool:
    """Put a gateway-retry notice in front of the user, as a `note` event.

    Returns False when no front end is listening, so `llm` prints it instead:
    a run that goes quiet for ninety seconds must say why wherever it runs,
    and this file emits rather than draws.
    """
    if _event_sink is None:
        return False
    emit("note", text=text)
    return True


def _gateway_retry_remaining() -> float | None:
    """The run's remaining wall clock, for `llm.call_with_gateway_retry`.

    None outside a metered run, which the retry layer reads as "no reason to
    hold back" — the parametric fast path, `model_bench` and the single-agent
    loop keep their retries.
    """
    if _spend is None:
        return None
    return run_budget.remaining(_spend, BUDGET)


llm.set_gateway_retry_hooks(note=_gateway_retry_note,
                            remaining=_gateway_retry_remaining)


def _check_budget(agent_name: str) -> None:
    """Stop the run if it has spent a ceiling — BEFORE buying another call.

    The ordering is the whole point and is argued in `budget.py`: a call here
    costs a measured 60–1000 s, so a ceiling tested after the call returns can
    overshoot it by twelve minutes, spent on the slowest call of the run. That
    is the exact stretch the user would otherwise spend deciding to give up.

    Silent while the run is inside its budget, which is every step of every run
    that finishes — this must be invisible until the moment it is not.
    """
    if _spend is None or BUDGET.unbounded():
        return
    _spend.observe(llm.usage_by_agent())
    reason = run_budget.exceeded(_spend, BUDGET)
    if reason is None:
        return
    emit("note", text=f"Run budget spent ({reason}) — stopping before the "
                      f"next {agent_name} call.")
    raise run_budget.BudgetExhausted(reason)


_event_sink = None    # callable(dict) -> None


_ask_handler = None   # callable(question: str) -> str


def set_event_sink(fn) -> None:
    """Register a callback that receives every pipeline event as a dict."""
    global _event_sink
    _event_sink = fn


def set_ask_handler(fn) -> None:
    """Register a handler that answers pauses in place of console input."""
    global _ask_handler
    _ask_handler = fn


#: One event at a time reaches the sink. Some agent calls now run on a
#: background thread (see `_Background`), and a front end's sink is not written
#: to be re-entered: the TUI appends to a transcript and the bridge writes a
#: line of JSON, and two writers interleaved there corrupt the line.
_emit_lock = threading.Lock()


#: One question on screen at a time. There is exactly one input box, and two
#: threads blocked on it would race for whichever answer arrived first.
_ask_lock = threading.Lock()


#: Per-thread: the `_Background` task this thread is running, if any. Its
#: events are BUFFERED rather than sent, and replayed on the main thread when
#: the result is taken, because the front ends draw one stage row at a time off
#: `stage` events: a worker's "source fetched" arriving in the middle of the
#: Requirements row would be drawn as part of it.
_bg_local = threading.local()


def _send(event: dict) -> None:
    if _event_sink is not None:
        with _emit_lock:
            try:
                _event_sink(event)
            except Exception:  # noqa: BLE001 — UI plumbing must never break the run
                pass


def emit(kind: str, _now: bool = False, **data) -> None:
    """Send a structured event to the registered sink, if any.

    On a `_Background` worker the event is held until the main thread takes
    the worker's result (`_Background.replay`), unless *_now*: a question the
    user has to answer cannot wait for that.
    """
    task = getattr(_bg_local, "task", None)
    if task is not None and not _now:
        task.events.append({"kind": kind, **data})
        return
    _send({"kind": kind, **data})


def _raise_if_abandoned() -> None:
    """Stop a background task whose run has moved on without it."""
    task = getattr(_bg_local, "task", None)
    if task is not None and task.abandoned:
        raise PipelineCancelled("background task abandoned by its run")


class _Muted:
    """Stands in for a `_Background` task to swallow this thread's events:
    `emit` holds them in `events`, and nobody ever replays them."""
    abandoned = False

    def __init__(self) -> None:
        self.events: list = []

    def flush(self) -> None:
        self.events.clear()


class quiet:
    """`with pipeline.quiet():` — nothing this thread emits reaches the sink.
    For work that is not a turn's, such as drawing a past version of a part
    for the Project page (`git_bridge.py`): its replay must not land in a chat."""

    def __enter__(self):
        self._before = getattr(_bg_local, "task", None)
        _bg_local.task = _Muted()
        return self

    def __exit__(self, *exc):
        _bg_local.task = self._before
        return False


#: The folder of the project the current turn belongs to, or None: where
#: `ATHENA.md` and the remembered answers are read from (`project_rules.py`).
#: Set by the front end at the start of every turn (`use_project`); a caller
#: that never sets it, as the terminal UI does not, has no rules and no
#: remembered answers, which is today's behaviour.
_project_folder: str | None = None


#: Rules lines already reported as ignored this turn, so the several prompts
#: a turn builds report each once.
_rules_reported: set[str] = set()


def use_project(folder: str | None) -> None:
    """Point the rules and remembered answers at *folder* (None for none)."""
    global _project_folder
    _project_folder = folder or None
    _rules_reported.clear()


#: What the chat on turn is for: "component" for a chat that designs a part
#: the user uses (PROJECT_WORKSPACE.md, 3), else None. Set by the front end
#: each turn, like the project.
_chat_kind: str | None = None


def use_chat_kind(kind: str | None) -> None:
    global _chat_kind
    _chat_kind = kind if kind in workspace_tools.CHAT_KINDS else None


def _component_export(sess, path, bodies):
    """Write the design's solid as BREP for a component; its overall size."""
    reply = llm.export_part(path, bodies, design=getattr(sess, "id", None))
    size = reply.get("size_mm")
    return tuple(float(v) for v in size) if isinstance(size, list) and len(size) == 3 else None


def _rules_block() -> str:
    """The user's project preferences as a prompt block; "" when there are none.

    Read from the file on every call, so an edit is live on the next step.
    A line the harness will not apply (it contradicts a table, or asks to
    switch a check off) is left out of the block and reported once to the
    user, as a note, with the reason. See `project_rules`.
    """
    if not _project_folder:
        return ""
    text, ignored = project_rules.block(_project_folder)
    for line, why in ignored:
        if line not in _rules_reported:
            _rules_reported.add(line)
            emit("note", text=f"Ignored a line of {project_rules.RULES_FILE}: "
                              f"\u201c{line}\u201d \u2014 {why}.")
    return text


def clean_options(options) -> list[str]:
    """The choices offered with a question: at most six short, distinct, non-empty
    strings. Anything else is no choice at all, and the question is asked open."""
    if not isinstance(options, (list, tuple)):
        return []
    seen: list[str] = []
    for o in options:
        text = " ".join(str(o).split())[:80]
        if text and text not in seen:
            seen.append(text)
    return seen[:6] if len(seen) >= 2 else []


def ask_user(question: str, options=None) -> str:
    """Surface an agent's question to the user, verbatim.

    `options` are choices to offer (buttons in the app, numbers in the terminal);
    the answer is still free text, so a typed answer always works.

    The question itself is DISPLAYED by the renderer, off the `pause` event —
    this only collects the answer. Printing it here as well is the split that
    `tui.py` exists to close, and it would also draw over the live region,
    which the renderer stops on `pause` for exactly that reason.

    This was the ONLY place a run blocked on a human until `/pause` — a
    hold the user asks for themselves rather than a question an agent asks
    them — added a second, at `llm.raise_if_cancelled`'s own checkpoints. Both
    credit the wait back to the run budget for the same reason: a user taking
    four minutes over a question, or holding the run on purpose, is engaged,
    not absent, and a budget that charged them for either would stop a live
    run out from under them — the false-positive direction this codebase
    treats as the failure that matters most.
    """
    _raise_if_abandoned()
    earlier = project_rules.remembered(_project_folder, question) if _project_folder else None
    if earlier is not None:
        emit("note", text=f"Not asking again: you answered this before in this "
                          f"project ({earlier}). Change it in "
                          f"{project_rules.ANSWERS_FILE}.", _now=True)
        return earlier
    task = getattr(_bg_local, "task", None)
    with _ask_lock:
        # A worker asks in its own voice: what it has done so far goes out
        # first, then the question, both sent rather than buffered, because
        # the user has to see the question now to answer it.
        if task is not None:
            task.flush()
        choices = clean_options(options)
        emit("pause", question=question, _now=True, **({"options": choices} if choices else {}))
        with (_spend.paused() if _spend is not None else contextlib.nullcontext()):
            if _ask_handler is not None:
                answer = (_ask_handler(question) or "").strip()
            else:
                try:
                    answer = console.input("  [bold bright_white]›[/] ").strip()
                except (EOFError, KeyboardInterrupt):
                    answer = ""
        if choices and answer.isdigit() and 1 <= int(answer) <= len(choices):
            answer = choices[int(answer) - 1]       # "2" in the terminal means option 2
        given = bool(answer)
        answer = answer or "(no answer given — use your best engineering judgement)"
        emit("pause_answered", answer=answer, _now=True)
        if given and _project_folder:
            project_rules.remember(_project_folder, question, answer)
    return answer


def _hr(title: str) -> str:
    return "\n" + "═" * 60 + f"\n{title}\n" + "═" * 60


def _board_block(board: dict | None) -> str:
    """The user's whiteboard in words, for the stages that read the brief; ""
    when they sent none (CANVAS_BOARD.md section 6.2). Sits with the brief and
    the notes because it is the same kind of thing: the user's words about the
    design, which never override the spec and never silence a check."""
    if not board:
        return ""
    text = board_mod.digest(board, _project_folder, LEAD_BOARD_BLOCK_CHARS)
    return (_hr("THE USER'S BOARD") + "\n" + text) if text else ""


def _using_reference_note(ctx: PipelineContext) -> str:
    """The transcript's one line saying the run has the user's image — and which
    kind it is, because the first live run from a sketch said "photo"."""
    return {"sketch": "Using the attached sketch.",
            "annotation": "Using the marked-up render.",
            "board": "Using the attached board."
            }.get(ctx.image_kind, "Using the attached reference photo.")


#: Set to 0 to build into whatever document is already open — for adding a part
#: to an existing assembly by hand. Everything below is why the default is on.
FRESH_DOCUMENT = os.environ.get(
    "AI_CAD_FRESH_DOCUMENT", "1").strip().lower() not in {"0", "false", "no", "off"}


def start_in_clean_document(ctx: PipelineContext) -> str:
    """Move the run into an empty Fusion document if the open one is not empty.

    NOTHING IN THIS SYSTEM EVER CLEARED THE DOCUMENT BETWEEN RUNS, and every
    consequence below was measured off the logged runs rather than reasoned
    about:

      * `userParameters.add()` on a name a previous run already defined fails
        with `RuntimeError: 3 : param name is not valid` — 74 of the 217 logged
        Fusion failures, the largest single class by a factor of two, and one
        run met it 31 times in a row. The message names neither the parameter
        nor the collision, so there is nothing in it to act on.
      * Where a builder guards with `if itemByName(x) is None`, the add is
        skipped instead and the PLAN'S NUMBER NEVER LANDS: 20260728_224517
        planned an 80 mm body and built on the previous run's `body_dia = 87`,
        which is then what the state table shows every reviewer.
      * Fusion silently disambiguates a name that is taken, so that run's
        `b.name = 'MugBody'` became `MugBody (1)`, and the next step's
        `itemByName('MugBody')` shelled THE PREVIOUS RUN'S BODY. Every measured
        check after that — bbox_fill, base_footprint_mm2, the envelope, genus,
        the overhang — was computed over a chimera of two runs' geometry, and
        all of them passed it.

    A NEW document, never a cleared one. Fusion's only way to empty a design is
    to delete its timeline, and a design tool does not get to destroy whatever
    the user had open; the old document stays open in its own tab. Returns a
    note for the user, or "" when nothing was done.
    """
    if not FRESH_DOCUMENT:
        return ""
    leftovers = llm.document_leftovers(ctx.state)
    # The kernel has no startup document to inherit and no design intent
    # to switch: a new design is one request, and it cannot fail to become
    # the active one.
    if not leftovers:
        return ""
    llm.send_request_to_fusion("new_document")
    ctx.refresh_state()
    return (f"Started a new design: the open one already held "
            f"{', '.join(leftovers)}.")


#: Stages in order, so a run log can say how far a run got rather than leaving
#: the reader to infer it from which step directories happen to exist.
STAGES = ("research", "requirements", "plan", "design gate", "geometry",
          "materials plan", "materials", "finished")


def _write_outcome(run_dir: Path, ctx: PipelineContext, ended: str,
                   summary: str = "", error: str = "") -> None:
    """Record how this run ended, in the run's own log directory.

    CLAUDE.md calls `self_correction_logs/` the primary debugging tool, and
    says in the same breath that **no run has ever written a summary.txt**.
    Both were true, and they were the same fact: the write sat at the bottom of
    `run_pipeline`, after the materials review, so it happened only on the one
    path this project's whole record says almost never runs. The runs that
    matter — cancelled at step 19, dead on a PipelineError, abandoned after an
    hour — left a numbered pile of decision/response pairs with no verdict on
    it at all, and reconstructing "where did this get to, and why did it stop"
    meant reading the pile backwards.

    So it is written on EVERY exit, and says the three things that pile cannot:
    how the run ended, how far it got, and what each build attempt did. Nothing
    reads this but a person; it is deliberately plain text for that reason.

    Best-effort by construction: a run already ending badly must not end worse
    because its epitaph could not be written.
    """
    lines = [f"ended:  {ended}", f"reached: {ctx.stage}", f"brief:  {ctx.brief}"]
    if ctx.entry != STAGES[0] or ctx.instruction:
        lines.append(f"entered at: {ctx.entry}")
        if ctx.instruction:
            lines.append(f"instruction: {ctx.instruction}")
    if summary:
        lines.append(f"summary: {summary}")
    if error:
        lines.append(f"error:  {error}")
    if ctx.requirements:
        lines.append(f"part:   {ctx.requirements.get('part', '?')}")
    if ctx.acceptance_tally:
        t = ctx.acceptance_tally
        lines.append(f"acceptance: {t.get('items', 0)} items, {t.get('passed', 0)} "
                     f"passed, {t.get('failed', 0)} failed, "
                     f"{t.get('given_up', 0)} given up, "
                     f"{t.get('unmeasured', 0)} not measured")
    if ctx.materials_plan:
        lines.append(f"material: {ctx.materials_plan.get('material', '?')}")

    # What was looked up, and — the part that matters when a dimension turns
    # out wrong — whether it was actually READ or merely recalled. Without the
    # per-fact status this section would be indistinguishable from the model
    # having made the numbers up, which is precisely the failure the check
    # exists to make visible.
    if ctx.research is not None:
        good, bad = ctx.research.verified(), ctx.research.unverified()
        lines.append("")
        lines.append(f"research: {ctx.research.subject or '(no subject named)'}"
                     f" — {len(good)} verified, {len(bad)} unverified")
        if ctx.research.skipped:
            lines.append(f"  skipped: {ctx.research.skipped}")
        for source in ctx.research.sources:
            state = (f"{len(source.text)} chars" if source.ok
                     else f"DROPPED: {source.dropped}" if source.dropped
                     else f"FAILED: {source.error}")
            lines.append(f"  read {source.final_url or source.url}  ({state})")
        for fact in ctx.research.facts:
            lines.append(f"  [{fact.status}] {fact.field} = {fact.value}"
                         + (f"  ({fact.note})" if fact.note else "")
                         + (f"  <- {fact.tier}: {fact.best_source}"
                            if fact.tier and fact.verified() else ""))

    if ctx.attempts:
        lines.append("")
        lines.append("build attempts:")
        for i, a in enumerate(ctx.attempts, 1):
            note = f" — {a.stall_reason}" if a.stall_reason else ""
            lines.append(
                f"  {i}. {a.phase:<9} {a.ended:<8} "
                f"{a.steps_used} step(s), {a.scripts_run} script(s), "
                f"{a.failures} failure(s){note}")
            if a.final_error:
                lines.append(f"       last error: {a.final_error.splitlines()[0][:120]}")
            for which, _ in a.skipped:
                lines.append(f"       set aside: plan step {which} (could not be "
                             f"built; the rest of the plan was)")

    if ctx.trail:
        lines.append("")
        lines.append("loop trail (run clock, decision):")
        lines.extend(f"  {t}" for t in ctx.trail)

    # What the run SPENT, per agent. The step/script/failure counts above say
    # how much work happened; they say nothing about what it cost, and cost is
    # the thing this project's record cannot currently answer. Every run in
    # `self_correction_logs/` was abandoned on wall clock, and not one of them
    # recorded a second of it — so "the default model is too slow" has stayed a
    # claim backed by hand-timed benches rather than by any run's own log.
    usage = llm.format_usage_table()
    if usage:
        lines.append("")
        lines.append("cost by agent:")
        lines.extend(usage)

    # The wall clock the per-agent table cannot show: it sums only the seconds
    # spent inside `usage_scope`, so the Fusion round-trips, the preflight and
    # the time this run sat waiting on the user are all missing from it. What
    # ended these runs was the number a person watching sees, which is this one.
    if ctx.spend is not None:
        lines.append("")
        lines.append(f"wall clock: {ctx.spend.elapsed():.0f}s working"
                     + (f", {ctx.spend.credited:.0f}s waiting on the user"
                        if ctx.spend.credited else "")
                     + f"  (budget: {run_budget.format_budget(BUDGET)})")
        if ended.startswith("budget"):
            # Stated outright because the alternative reading is the dangerous
            # one, and prime-agent states it in the same words: reaching a
            # limit is not a verdict on the design. What is in the document is
            # whatever the run had built when the clock ran out.
            lines.append("  NOTE: a spent budget is not a failed design and "
                         "not a finished one — the run was stopped, not judged.")

    lines.append("")
    bodies = len(ctx.state.get("bodies") or [])
    lines.append(f"bodies at exit: {bodies}")
    try:
        (run_dir / "summary.txt").write_text("\n".join(lines) + "\n",
                                             encoding="utf-8")
    except OSError as exc:      # noqa: BLE001 — an epitaph is never worth raising over
        emit("note", detail=True, text=f"could not write the run summary: {exc}")

    # The same facts as one row in a file that can be grouped. `summary.txt`
    # answers "what happened in this run" and is addressed to a person; nothing
    # answered "what happens across runs", which is the question every open
    # decision in this project turns on — see `ledger.py`. It goes here rather
    # than at the four call sites because this function is already the funnel
    # every exit passes through, and it is written after the summary so a
    # failure to write one cannot cost the other.
    # Adoption is summed over every attempt like the rest, and the PLANNER's
    # half is read off the last plan this run held. That is a limit worth
    # stating: a run that replanned records the marker count of the plan it
    # ended with, not of each one it tried. The alternative is a per-plan
    # column nothing across runs could group, and the question these two
    # numbers exist to answer — is the planner marking at all — is answered
    # either way.
    plan_steps = [s for s in ((ctx.plan or {}).get("steps") or [])
                  if isinstance(s, str)]
    ledger.record(ledger.row(
        run_dir.name,
        brief=ctx.brief,
        ended=ended,
        stage=ctx.stage,
        steps=sum(a.steps_used for a in ctx.attempts),
        scripts=sum(a.scripts_run for a in ctx.attempts),
        failures=sum(a.failures for a in ctx.attempts),
        bodies=bodies,
        marked=sum(1 for s in plan_steps if fusion_actions.actions_named(s)),
        plan_steps=len(plan_steps),
        actions=sum(a.actions_run for a in ctx.attempts),
        batches=sum(a.batched_turns for a in ctx.attempts),
        labelled=sum(a.labelled_scripts for a in ctx.attempts),
        seconds=ctx.spend.elapsed() if ctx.spend is not None else 0.0,
        entry=ctx.entry,
        instruction=ctx.instruction,
        items=ctx.acceptance_tally.get("items", 0),
        items_passed=ctx.acceptance_tally.get("passed", 0),
        items_given_up=(ctx.acceptance_tally.get("given_up", 0)
                        + ctx.acceptance_tally.get("failed", 0)),
        delegated=ctx.delegated, worker_model=ctx.worker_model,
        tree=ctx.tree_stats,
    ), log_dir=run_dir.parent)


#: Every session this process has touched, by the front end's session id. One
#: `gui_bridge` serves every design in the Mac app's sidebar, so a single
#: module-level record — what `_last_requirements` was — carried one design's
#: spec into the next. Loaded from disk on first use; see `get_session`.
_sessions: dict[str, "design_session.DesignSession"] = {}


#: The id a caller that names no session gets: one per process. So a front end
#: that has not been taught about sessions starts every launch clean, which is
#: what it always did, and never picks up another process's design.
_PROCESS_SESSION = f"process-{os.getpid()}-{int(time.time())}"


def get_session(session_id: str | None = None) -> "design_session.DesignSession":
    """The session *session_id*, loaded from disk the first time it is asked for.

    Never raises: a session with no saved file, or one that cannot be read, is
    a new conversation with no design, which is the ordinary case.
    """
    sid = str(session_id or _PROCESS_SESSION)
    found = _sessions.get(sid)
    if found is None:
        found = (design_session.load(sid, llm.LOG_DIR)
                 or design_session.DesignSession(id=sid))
        _sessions[sid] = found
    return found


def _direct_kernel_at(sess: "design_session.DesignSession | None") -> None:
    """Point the kernel at *sess*'s design before anything is asked of it.

    The kernel holds several designs open, so which part a request reads or
    changes is a fact about the request. Called wherever a turn for a session
    begins; a caller with no session leaves the kernel on what it was using.
    """
    if sess is not None:
        llm.use_design(sess.id)


def _context_from_session(sess: "design_session.DesignSession",
                          brief: str | None = None,
                          reference_image: Path | None = None) -> PipelineContext:
    """A fresh run's context, carrying the session's design.

    What a DESIGN is carries over: the brief, the spec, the plan, the research
    and the requests made for it, the photo, the last build's outcome, and the
    plan the gate last ran on with the findings it left. What a RUN is starts
    fresh: the stage, the attempts, the meter, the research budget. So
    `summary.txt` and the ledger still describe exactly one run.
    """
    photo = reference_image
    if photo is None and sess.reference_image:
        photo = Path(sess.reference_image)
    ctx = PipelineContext(
        brief=(brief or sess.brief or ""),
        requirements=sess.requirements,
        plan=sess.plan,
        materials_plan=sess.materials_plan,
        research=design_session.research_from_dict(sess.research),
        research_requests=[tuple(r) for r in (sess.research_requests or [])
                           if isinstance(r, (list, tuple)) and len(r) == 2],
        reference_image=photo,
        photo_is_researched=(sess.photo_is_researched
                             if reference_image is None
                             or str(reference_image) == str(sess.reference_image)
                             else False),
        image_kind=sess.image_kind,
        board=sess.board,
        design_notes=list(sess.design_notes or []),
        acceptance=[dict(i) for i in (sess.acceptance or []) if isinstance(i, dict)],
        gated=sess.gated,
        notes=sess.note_texts(),
        recipe=list(sess.recipe or []),
    )
    if isinstance(sess.build_outcome, dict):
        known = set(BuildOutcome.__dataclass_fields__)
        try:
            outcome = BuildOutcome(**{k: v for k, v in sess.build_outcome.items()
                                      if k in known})
            outcome.recurring = [tuple(r) for r in outcome.recurring
                                 if isinstance(r, (list, tuple)) and len(r) == 2]
            ctx.build_outcome = outcome
        except TypeError:
            pass
    return ctx


def _absorb(sess: "design_session.DesignSession", ctx: PipelineContext,
            ended: str) -> None:
    """Fold what a run ended with back into its session. Pure bookkeeping."""
    sess.brief = ctx.brief
    sess.requirements = ctx.requirements
    sess.plan = ctx.plan
    sess.materials_plan = ctx.materials_plan
    sess.research = design_session.research_to_dict(ctx.research)
    sess.research_requests = [list(r) for r in ctx.research_requests]
    sess.reference_image = (str(ctx.reference_image)
                            if ctx.reference_image else None)
    sess.photo_is_researched = ctx.photo_is_researched
    sess.image_kind = ctx.image_kind
    sess.build_outcome = (dataclasses.asdict(ctx.build_outcome)
                          if ctx.build_outcome is not None else None)
    sess.gated = ctx.gated
    sess.design_notes = list(ctx.design_notes)
    sess.acceptance = [dict(i) for i in ctx.acceptance]
    sess.stage = ctx.stage
    sess.ended = ended
    # The state the run ended in is what the document is now. A run that
    # BUILDS is the one thing allowed to replace the design, so it resets the
    # sync; one that only reviewed or finished the part leaves a hand-made
    # change exactly as flagged as it found it.
    if ctx.state:
        sess.snapshot = design_session.snapshot(ctx.state)
    # Only a run that BUILT replaces the recipe: one that only reviewed, or
    # stopped before the builder, leaves the last build's recipe standing.
    if ctx.recipe or ctx.clean_start:
        sess.recipe = list(ctx.recipe)
    if ctx.clean_start:
        sess.sync, sess.sync_detail = design_session.MATCH, ""
        # A design built from scratch is not the change `undo` would take back,
        # nor one the editor could put the old part back from.
        sess.previous = None
        _was = edit_stream.statuses(sess.edits)
        edit_record.supersede_all(sess.edits)
        edit_stream.log_changes(sess, _was)


def _close_session(sess, ctx: PipelineContext, run_dir: Path, ended: str) -> None:
    """Absorb and save a run's session on its way out. Never raises.

    Called on every exit, beside `_write_outcome`, for that function's reason:
    the runs most worth resuming — cancelled at step 19, stopped by the clock —
    are the ones that do not reach the bottom.
    """
    if sess is None:
        return
    try:
        _absorb(sess, ctx, ended)
        if not design_session.save(sess, run_dir):
            emit("note", detail=True, text="could not save the design session")
    except Exception as exc:    # noqa: BLE001 — a session is never worth a raise
        emit("note", detail=True, text=f"could not save the design session: {exc}")


def _quick_state() -> dict | None:
    """The document's state for a read that must not hold the user up, or None.

    Bounded by `SYNC_READ_SECONDS` rather than the full bridge timeout. Any
    failure is None: "cannot tell", never a raise, except a cancel.
    """
    try:
        ensure_fusion_ready()
        return get_fusion_state(timeout=SYNC_READ_SECONDS).get("state")
    except PipelineCancelled:
        raise
    except Exception:           # noqa: BLE001 — no bridge is "cannot tell"
        return None


def sync_session(sess: "design_session.DesignSession") -> "design_session.Verdict":
    """Bring *sess* up to date with the open document. The document wins.

    Runs before the lead on every turn that reaches it, and so after a restart
    too. Best-effort and CHEAP: a session with no design reads nothing, and a
    machine with no add-in answers `unknown` at once rather than failing a
    chat message — the same bargain `try_parametric_edit` makes, for the same
    reason (`test_image_attach` caught the version that did not).

    What each verdict does is LEAD_AGENT.md section 5a. The two that matter:

      * EDITED — a parameter moved outside a run. Its value is written into the
        plan, which is then no longer the gated plan, so a later rebuild CARRIES
        the user's change (and gates it) instead of reverting it.
      * DIVERGED / FOREIGN are STICKY. A hand-made feature does not stop being
        one because the next turn's snapshot agrees with this one, and a
        rebuild that would throw it away has to be refused until the user says
        so. Only a run resets them, in `_absorb`.
    """
    _direct_kernel_at(sess)
    if not sess.has_design():
        return design_session.Verdict(design_session.MATCH, "")
    state = _quick_state()
    verdict = design_session.compare(sess.snapshot, state)
    if verdict.kind == design_session.UNKNOWN:
        sess.document = ""
        return verdict
    sess.document = llm.state_digest(state)
    if verdict.parameters:
        sess.plan, lines = design_session.fold_parameters(sess.plan,
                                                          verdict.parameters)
        for line in lines:
            sess.add_note(line)
    if verdict.kind != design_session.FOREIGN:
        # The session's design is in this document, so this document is now
        # what the session is measured against. A foreign one is not: taking
        # its snapshot would make the real design read as foreign when the
        # user switches back to its tab.
        sess.snapshot = design_session.snapshot(state)
    sticky = (design_session.DIVERGED, design_session.FOREIGN)
    if verdict.kind in sticky or sess.sync not in sticky:
        sess.sync, sess.sync_detail = verdict.kind, verdict.detail
    elif sess.sync == design_session.FOREIGN and verdict.kind != design_session.FOREIGN:
        sess.sync, sess.sync_detail = verdict.kind, verdict.detail
    return verdict


def adopt_session(sess: "design_session.DesignSession") -> None:
    """Make *sess* the session for its id, and keep it: a design opened from a
    file is this process's design from then on."""
    _sessions[sess.id] = sess
    design_session.save_current(sess, llm.LOG_DIR)


class MeteredRun:
    """What `_metered_run` hands the stages it wraps.

    *summary* is the one thing the body gives back: set it on the way out of a
    run that completed, and the epilogue records it and reports it. A body that
    raises never sets it, and every exception path records its own outcome.
    """

    def __init__(self, ctx: PipelineContext, run_dir: Path, log):
        self.ctx = ctx
        self.run_dir = run_dir
        self.log = log
        self.summary = ""


@contextlib.contextmanager
def _metered_run(brief: str, reference_image: Path | None = None, *,
                 session: "design_session.DesignSession | None" = None,
                 ctx: PipelineContext | None = None,
                 clean_document: bool = True):
    """Everything a pipeline run does AROUND its stages, shared by every entry.

    The stage functions carry their own checks — preflight, the outcome guards
    and the stall and clock guards are inside `run_builder`, `check_geometry` is
    inside `stage_analysis`, `spec_findings` inside `stage_requirements` — but
    none of them can say that the add-in is current, open the run's log, arm
    the budget, move into a clean document, or record how the run ended. A
    stage called bare loses all of that, and the budget half is lost SILENTLY:
    with `_spend` None nothing stops the run, the gateway retry is unbounded,
    and `_clock_reason` reads "no budget" and holds back no review reserve.

    So the prologue and the epilogue live here, once, and `run_pipeline` is this
    plus its stage list. The order below is `run_pipeline`'s own and is
    load-bearing: the add-in is checked before any document is touched, the
    clean document is opened before the first `state` event (the GUI records
    its revert baseline from it), the outcome is written on EVERY exit, and the
    meter is disarmed in a `finally` that runs before a completed run's
    outcome is written — exactly as it did when all of this was inline.
    """
    _direct_kernel_at(session)
    ensure_fusion_ready()
    run_dir = llm.create_run_log_dir(brief)
    seq = {"n": 0}

    def log(agent_name: str, decision: dict, response: dict):
        seq["n"] += 1
        step_dir = run_dir / f"{seq['n']:02d}_{agent_name}"
        step_dir.mkdir(exist_ok=True)
        (step_dir / "decision.json").write_text(
            json.dumps(decision, indent=2, default=str), encoding="utf-8")
        (step_dir / "response.json").write_text(
            json.dumps(response, indent=2, default=str), encoding="utf-8")
        if response.get("render_updated") and RENDER_PATH.exists():
            shutil.copy2(RENDER_PATH, step_dir / "render.png")

    if ctx is not None and ctx.entry != STAGES[0]:
        emit("pipeline_start", brief=brief, entry=ctx.entry)
    else:
        emit("pipeline_start", brief=brief)
    if ctx is None:
        ctx = PipelineContext(brief=brief, reference_image=reference_image)
    # Metering starts before the first agent call and covers every stage. It is
    # deliberately not started in `handle_input`: the lead's own turn runs on
    # every chat message, and a run's clock must measure the run.
    ctx.spend = start_budget()
    run = MeteredRun(ctx, run_dir, log)

    # Every exit writes the run's outcome, not just the one that reaches the
    # bottom. See _write_outcome: the write used to sit after the materials
    # review, so the runs worth debugging — cancelled, failed, abandoned — were
    # exactly the ones that left no verdict in the log.
    #
    # The setup below is INSIDE the try for that same reason. A run that dies
    # reading the state or opening the clean document wrote no summary at all,
    # which is the one remaining instance of the gap the paragraph above
    # describes; it is also what leaves the budget meter armed after a failed
    # run, so the `finally` that disarms it has to cover this much.
    try:
        if reference_image is not None and Path(reference_image).exists():
            emit("note", text=_using_reference_note(ctx))
        ctx.refresh_state()
        # Before the first `state` event, deliberately: the GUI records its
        # revert baseline from that event, so it has to describe the document
        # this run will actually build in.
        # Only a run that BUILDS moves to a clean document; one that reviews or
        # finishes the part as it stands must stay on it. See LEAD_AGENT.md 5.
        ctx.clean_start = clean_document
        note = start_in_clean_document(ctx) if clean_document else ""
        if note:
            emit("note", text=note)
        emit("state", state=ctx.state, state_text=ctx.state_text)
        yield run
    # Before the PipelineCancelled arm, which it subclasses. The order is the
    # mechanism: a budget stop unwinds exactly like a user stop — that is why
    # it subclasses — but it is a different fact about the run, and filing it
    # as "cancelled" would lose the one thing this run has to report.
    except run_budget.BudgetExhausted as exc:
        _write_outcome(run_dir, ctx, f"budget ({exc.reason})", error=str(exc))
        _close_session(session, ctx, run_dir, f"budget ({exc.reason})")
        raise
    except PipelineCancelled as exc:
        _write_outcome(run_dir, ctx, "cancelled", error=str(exc))
        _close_session(session, ctx, run_dir, "cancelled")
        raise
    except KeyboardInterrupt:
        # Ctrl-C in the plain REPL, which is how an unattended run is driven
        # and how it is stopped. It is not an Exception, so it went past
        # every arm here: 20261002_095255 built a hinged box, was interrupted
        # two hours in, printed "Stopped.", and left no summary and no ledger
        # row. A stop is a stop whichever key delivered it.
        _write_outcome(run_dir, ctx, "cancelled",
                       error="interrupted from the keyboard")
        _close_session(session, ctx, run_dir, "cancelled")
        raise
    except Exception as exc:    # noqa: BLE001 — recorded, then re-raised as-is
        _write_outcome(run_dir, ctx, f"failed ({type(exc).__name__})",
                       error=str(exc))
        _close_session(session, ctx, run_dir, f"failed ({type(exc).__name__})")
        raise
    finally:
        clear_budget()

    # A run that handed in an acceptance list it did not meet (or never said
    # `done` after building) ends as what it was, not as "completed".
    ended = ctx.ended_word or "completed"
    _write_outcome(run_dir, ctx, ended, summary=run.summary)
    _close_session(session, ctx, run_dir, ended)
    emit("state", state=ctx.state, state_text=ctx.state_text)
    emit("pipeline_done", summary=run.summary, ended=ended)


@dataclass
class LeadResult:
    """What one lead turn did: a reply to show, or a run that happened."""

    kind: str               #: "chat" or "run"
    text: str
    tool: str = ""
    fallback: bool = False  #: True when the lead failed and the harness chose


def _save_between_runs(sess: "design_session.DesignSession") -> None:
    """Save a change made outside any run — a note, a synced edit.

    Into the session's own file (`session.save_current`), never into a run's
    `context.json`, which records that run and nothing after it.
    """
    design_session.save_current(sess, llm.LOG_DIR)


def _clip(text, limit: int) -> str:
    """*text* on one line, at most *limit* characters, marked when cut."""
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: max(0, limit - 1)] + "…"


#: Faces the lead is shown. Each is one line of at most `LEAD_FACE_LINE_CHARS`,
#: so the block is bounded without being cut off at its end.
LEAD_FACES_SHOWN = 8


#: A face in words (clipped to `LEAD_FACE_WORDS_CHARS`), then — when an action of
#: the recipe is found to have made it (`face_origin`) — which one, clipped to
#: `LEAD_FACE_ORIGIN_CHARS`.
LEAD_FACE_WORDS_CHARS = 260


LEAD_FACE_ORIGIN_CHARS = 300


#: The user's board as the lead (and every stage that reads the brief) is shown
#: it, `board.digest`'s `limit`. A section of its own, so `LEAD_DESIGN_BLOCK_CHARS`
#: is untouched; what does not fit is cut from the end and the cut is said.
LEAD_BOARD_BLOCK_CHARS = 6000


def _lead_faces_block(sess: "design_session.DesignSession") -> str:
    """What the user pointed at, for the lead, or "" when they pointed at nothing.

    Not part of `_lead_design_block`, whose budget every lead call pays: this is
    there only on a turn that has a selection. The faces are evidence of WHICH
    feature is meant — match them to the recipe's actions by position and size —
    and the user's words say what to do about them. Nothing here changes the
    part, and nothing starts a run.
    """
    body = _face_lines(sess)
    if not body:
        return ""
    return "\n".join([_hr("FACES THE USER SELECTED"),
                      "The user clicked these faces on the part as it stands now. Body, then what "
                      "the face is, where, and how big, in millimetres (Z is up, the front is -Y). "
                      "Their message says what to do with them: the faces say WHICH feature they "
                      "mean. Where two faces are alike, the position tells them apart. Where a line ends "
                      "with an action, the harness matched the face to that action's own "
                      "position and size, and the number is the one `recipe` shows."] + body)


def _face_lines(sess: "design_session.DesignSession") -> list[str]:
    """One clipped line per selected face, `LEAD_FACES_SHOWN` at most, then a count
    of the rest. Empty when nothing is selected.

    A line says what the face is and where, then — only when the harness has
    found it by arithmetic (`face_origin`) — which action of the recipe made it.
    Nothing here asks a model which action that is.
    """
    chosen = list(getattr(sess, "selected_faces", None) or [])[:LEAD_FACES_SHOWN]
    origins = face_origin.lines(sess.recipe, chosen, face_origin.parameter_table(sess.plan)) \
        if getattr(sess, "recipe", None) else [""] * len(chosen)
    lines = []
    for n, (face, origin) in enumerate(zip(chosen, origins), start=1):
        text = _clip(f"{n}. body '{face.get('body', '?')}': {face_picks.describe(face)}",
                     LEAD_FACE_WORDS_CHARS)
        if origin:
            text += " — " + _clip(origin, LEAD_FACE_ORIGIN_CHARS)
        lines.append(text)
    total = len(getattr(sess, "selected_faces", None) or [])
    if total > LEAD_FACES_SHOWN:
        lines.append(f"(+{total - LEAD_FACES_SHOWN} more)")
    return lines
