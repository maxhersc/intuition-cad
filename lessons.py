"""
lessons.py — what the last fifty runs learned, carried into the next one.

**Nothing in this system has ever survived a run.** `self_correction_logs/`
holds a numbered trail per run and the pipeline writes to it faithfully, and
then the next run opens on an empty document with an empty step list and an
agent that has never seen any of it. Every improvement this project has made
off that record was made by a PERSON reading it: `explain_fusion_error`'s three
cases, `_FUSION_PROPERTIES`, `_double_conversions`, `_list_for_object_collection`,
the never-true bottom-face guard, the `createByReal` sink check — each one is a
human who read a pile of logs, found a failure that repeated, and hand-wrote a
rule. That is a working process and an expensive one, and it runs at the speed
of someone having time to read.

The cost of not doing it is measured. **74 of the 217 logged Fusion failures
are the same error** — `RuntimeError: 3 : param name is not valid` — and one
run met it 31 times in a row. `20260728_224517` sent an identical
`pointOnEdge(0.5)` four times in one build. Those are within-run repeats, which
`_retry_block` now catches. What nothing catches is the ACROSS-run repeat: run
N+1 begins knowing exactly as little as run N did, so the fifth build to reach
for `face.normal` reaches for it as confidently as the first.

Prime Intellect's prime-agent is where the shape of the fix comes from. Its
continual harness keeps prompt notes, memories, skills and subagent specs as
durable state that `/refine` edits in small, evidence-backed steps, explicitly
so that "useful working context and reusable operating patterns can outlive a
single chat window". That is the missing tier here exactly.

**But its mechanism cannot be copied, and the reason is this project's oldest
lesson.** prime-agent's `/refine` asks a model to read the trajectory and
propose the edits; its own auto-refine gate is a second model deciding whether
the first one should run. This codebase has watched that arrangement fail in
the same shape three times over — the design gate approved 12 of 12 plans while
running the same weights that wrote them; a researcher asked for dimensions
answers from memory and cites a URL for it; 9 of 12 `design_intent` blocks were
transcriptions nobody caught. A model asked "what did we learn?" will answer,
fluently, whether or not anything was learned, and a false lesson here is worse
than none: it is a confident instruction to every future build, with no review
stage downstream.

So the adaptation is `web_facts.py`'s, one tier up. **There, the harness fetches
the page and checks the quote against it. Here, the harness does the reading
and there is no claim to check, because no model is asked.** A lesson is a
count over facts the harness itself recorded: Fusion's own error strings, and
`check_script`'s own objections, both written to the run log by this pipeline
at the moment they happened. Like `design_checks.py`, `revise.py` and
`filepicker.py`: no model and no Fusion.

Five properties this file is built around.

**Evidence is a run id, and the bar is two of them.** A signature seen in one
run is noise — that is prime-agent's auto-refine gate rejecting "one-off noise
and unsupported hypotheses", decided by counting instead of by asking. Counted
per RUN and never per step, because the 31-in-a-row and the four identical
`pointOnEdge` calls are one lesson with one run behind it, not 31 and 4; a
step-count threshold would promote a single bad afternoon into a standing
instruction. `MIN_RUNS` is 2 and the runs are named in the block, so any lesson
can be read back to the logs it came from.

**It teaches what the harness already knows, EARLIER.** The content of a lesson
is `llm.explain_fusion_error()` — the same push-knowledge the builder gets
today, except today it arrives strictly after the mistake, in `_retry_block`,
having already cost a step at 60–1000 s. CLAUDE.md's own argument for
preferring push over pull is that the answer is already on disk when the error
arrives; this observes that it is also already on disk BEFORE the error, and
the only thing missing was a reason to believe this build would hit it. Two
prior runs is that reason.

**Bounded hard, because context economy is the other measured killer.** The
history compaction work exists because a builder's prompt reached 73 171
characters and a step cost twelve minutes. A block that grew with the log
directory would spend that win back. `MAX_LESSONS` is 4 and the render is
capped in characters as well as in entries, so a hundred logged runs and three
produce the same size of prompt.

**Scoped to the agent that can act on it**, the rule `_build_outcome_block`
already follows — *"so the materials builder is never handed the geometry
build's revolve errors"*. Run logs name the agent in every step directory, so
the scoping is free.

**An enhancement, never a dependency.** No logs directory, an unreadable run, a
`response.json` that is not JSON, a log written by an older version with a
different shape: every one of those ends as a lesson not learned and a prompt
unchanged. This is the bargain `filepicker.py` and Pillow already make here,
and it is not optional politeness — `self_correction_logs/` is gitignored, so a
fresh checkout has no logs at all and that is the ORDINARY case, not the
degraded one.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import llm

__all__ = [
    "Lesson",
    "MIN_RUNS",
    "MAX_LESSONS",
    "enabled",
    "mine",
    "render",
    "signature",
]


#: How many DISTINCT runs a failure must appear in before it is a lesson. Two,
#: which is the smallest number that can mean "again". See the module docstring
#: on why this counts runs and not steps.
MIN_RUNS = 2

#: How many lessons may reach a prompt. Four, for context economy rather than
#: for taste: the block sits in the builder's prompt beside a history this
#: project measured at 49.5% of the whole thing before it was compacted.
MAX_LESSONS = 4

#: A hard ceiling on the rendered block, independent of the entry count. The
#: entry cap bounds how MANY lessons render; an `explain_fusion_error` note can
#: run to several hundred characters on its own, so without this the block's
#: size is still a function of which errors happened to recur.
MAX_RENDER_CHARS = 1800

#: How many run directories to read, newest first. The logs are named by
#: timestamp so a lexical sort is chronological. Bounded because this runs on
#: the path to a build and a user with a year of logs should not pay for all of
#: them; the recent ones are also the ones describing the current code.
MAX_RUNS_READ = 60

#: Longest a quoted error may be in the block.
ERROR_CHARS = 150


def enabled() -> bool:
    """Off with `AI_CAD_LESSONS=0`, the escape hatch every other mechanism here
    gives — `AI_CAD_FRESH_DOCUMENT`, `AI_CAD_FAST_EDIT`, `AI_CAD_RESEARCH_IMAGES`.
    Someone debugging a build wants to be able to say "show me what this model
    does with no help from the record"."""
    return os.environ.get("AI_CAD_LESSONS", "1").strip().lower() not in {
        "0", "off", "false", "no"}


@dataclass
class Lesson:
    """One failure that has happened in more than one run.

    `runs` is the evidence and is carried rather than summarised to a count:
    a lesson that cannot be traced back to the logs behind it is a claim, and
    this whole file exists to avoid making claims.
    """

    signature: str
    #: The most readable real instance of this failure, quoted for the agent.
    example: str
    #: Run ids, oldest first.
    runs: list[str] = field(default_factory=list)
    #: True when the failure was `check_script`'s objection rather than
    #: Fusion's. Kept distinct because the two mean different things: one is
    #: the harness refusing to send a script, the other is Fusion refusing to
    #: run it.
    preflight: bool = False

    @property
    def count(self) -> int:
        return len(self.runs)


_DIGITS = re.compile(r"\d+")
_WHITESPACE = re.compile(r"\s+")
#: An absolute path, POSIX or Windows. These carry a username and an install
#: location, so two machines meeting the same error would otherwise never
#: agree on its signature.
_PATHS = re.compile(r"(?:[A-Za-z]:)?[/\\][^\s\"']{4,}")


def signature(error: str) -> str:
    """A stable key for "this is the same failure as that one".

    Built on `llm._condense_error`, which already reduces a Fusion traceback to
    the part that carries meaning — the frames in the agent's own script plus
    the final exception line. Everything below it is about making two runs'
    versions of one failure compare equal:

    * **digits collapse to `#`**, so `3 : param name is not valid` and
      `7 : param name is not valid` are one lesson, and so are two runs dying
      on different line numbers of different scripts.
    * **absolute paths are dropped**, since they name a machine.
    * **case and whitespace are normalised**, because the same message reaches
      the log wrapped differently depending on which of the six log sites
      recorded it.

    Quoted identifiers are deliberately KEPT. It is tempting to normalise them
    with the digits, and it would be wrong in both directions: `'Point3D'
    object is not callable` and `'Matrix3D' object is not callable` are the
    same mistake with different receivers and should merge, but
    `VisualStyles has no attribute 'ShadedWithEdgesVisualStyle'` and
    `... has no attribute 'deleteMe'` are different mistakes with different
    answers and must not. Merging them would produce a lesson whose quoted
    example contradicts the runs behind it, and the safe direction here is to
    under-merge: an over-merged lesson teaches the wrong fix, while an
    under-merged one just fails to reach `MIN_RUNS` and stays quiet.
    """
    condensed = llm._condense_error(error or "")
    if not condensed:
        return ""
    text = _PATHS.sub(" ", condensed)
    text = _DIGITS.sub("#", text)
    text = _WHITESPACE.sub(" ", text).strip().lower()
    return text


def _runs(log_dir: Path) -> list[Path]:
    """Run directories, newest last. Silent on anything unreadable."""
    try:
        dirs = [p for p in log_dir.iterdir() if p.is_dir()]
    except OSError:
        return []
    dirs.sort(key=lambda p: p.name)
    return dirs[-MAX_RUNS_READ:]


def _failures(run_dir: Path, agent: str | None) -> list[tuple[str, bool]]:
    """Every recorded failure in one run, as (error text, was_preflight).

    Reads the response side of each logged step, which is where the pipeline
    writes what actually came back — Fusion's own error string, or the
    preflight's objection. The decision side is the agent's claim about what it
    meant to do, and is deliberately not read: this file's whole premise is
    that only the harness's own record counts as evidence.
    """
    out: list[tuple[str, bool]] = []
    try:
        steps = sorted(run_dir.iterdir())
    except OSError:
        return out
    for step in steps:
        if not step.is_dir():
            continue
        # Step directories are named `NN_agentName`. A step whose name does not
        # carry the agent is from an older log layout and is skipped rather
        # than guessed at.
        _, _, step_agent = step.name.partition("_")
        if agent and step_agent != agent:
            continue
        try:
            data = json.loads((step / "response.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        # A whitelist, not a list of statuses to skip. The difference is not
        # style: an exclusion list mines every status nobody thought to
        # exclude, so a status added to the pipeline later starts being read as
        # a failure by a module nobody edited. These two are the only ones the
        # pipeline records a real failure under, and a step that SUCCEEDED must
        # never become a lesson even when it logged a warning alongside.
        if str(data.get("status", "")) not in {"failure", "preflight_rejected"}:
            continue
        status = str(data.get("status", ""))
        error = data.get("error")
        if not isinstance(error, str) or not error.strip():
            continue
        out.append((error, status == "preflight_rejected"
                    or llm.PREFLIGHT_BULLET in error))
    return out


def mine(agent: str | None = None, log_dir: Path | None = None) -> list[Lesson]:
    """The failures that have recurred across runs, worst first.

    Pure over the filesystem: no model, no Fusion, no network, and no writes.
    Returns `[]` for anything it cannot read, which is the ordinary case on a
    fresh checkout — `self_correction_logs/` is gitignored.
    """
    root = Path(log_dir) if log_dir is not None else llm.LOG_DIR
    try:
        if not root.is_dir():
            return []
    except OSError:
        return []

    found: dict[str, Lesson] = {}
    for run_dir in _runs(root):
        # Per run, not per step: a run that met one error 31 times is one
        # piece of evidence. `seen` is what enforces that.
        seen: set[str] = set()
        for error, preflight in _failures(run_dir, agent):
            key = signature(error)
            if not key or key in seen:
                continue
            seen.add(key)
            lesson = found.get(key)
            if lesson is None:
                lesson = found[key] = Lesson(signature=key,
                                             example=_example(error),
                                             preflight=preflight)
            lesson.runs.append(run_dir.name)
            # The newest instance is kept as the example: an error's wording
            # tracks the code that raised it, and a two-year-old phrasing of a
            # live failure would be quoted at an agent that will never see it.
            lesson.example = _example(error)

    recurring = [x for x in found.values() if x.count >= MIN_RUNS]
    # Most-repeated first, then most-recent among equals: with a flat tail of
    # two-run lessons, the ones from this week describe this code. Two stable
    # sorts rather than one compound key, because the tie-break is a run id
    # sorting DESCENDING and a string cannot be negated inside a tuple key.
    recurring.sort(key=lambda x: x.runs[-1], reverse=True)
    recurring.sort(key=lambda x: x.count, reverse=True)
    return recurring


def _example(error: str) -> str:
    """One readable line of a real instance, for quoting at the agent."""
    text = llm._condense_error(error or "")
    text = _WHITESPACE.sub(" ", text).strip()
    if len(text) > ERROR_CHARS:
        text = text[:ERROR_CHARS - 1].rstrip() + "…"
    return text


def render(lessons: list[Lesson], state: dict | None = None) -> str:
    """The block that reaches the builder, or "" when there is nothing to say.

    Empty is the common and correct output: a fresh checkout has no logs, and
    a run of runs with no repeated failure has learned nothing worth a line of
    anyone's prompt. Everything about the sizing here is defensive — see the
    module docstring on why a block that grows with the log directory would
    spend back the context-economy win it sits next to.

    Worded as history rather than as instruction. These are things that HAVE
    gone wrong, not things that will, and the builder is mid-plan with its own
    reasons for what it is about to write; an imperative here would be a fifth
    voice arguing with the plan, the critique and the retry block. `_retry_block`
    already owns the imperative for a failure that has actually happened in
    THIS run.
    """
    out: list[str] = []
    for lesson in lessons[:MAX_LESSONS]:
        source = "preflight rejected" if lesson.preflight else "Fusion failed"
        head = (f"- {source} in {lesson.count} previous runs "
                f"({', '.join(lesson.runs[-3:])}): {lesson.example}")
        # The explanation the harness already has for this error, delivered
        # before the mistake rather than after it. Silent when it has none,
        # which is most errors — a plain message needs no gloss.
        note = ""
        try:
            note = llm.explain_fusion_error(lesson.example, state=state)
        except Exception:      # noqa: BLE001 — a lesson is never worth a run
            note = ""
        if note:
            first = note.strip().splitlines()[0]
            head += f"\n    {first}"
        candidate = "\n".join(out + [head])
        if len(candidate) > MAX_RENDER_CHARS:
            break
        out.append(head)
    if not out:
        return ""
    return ("These failures have happened in more than one previous run of this "
            "system. They are history, not predictions — the plan in front of "
            "you is what decides your script:\n" + "\n".join(out))


def block(agent: str | None = None, state: dict | None = None,
          log_dir: Path | None = None) -> str:
    """`mine` + `render`, and the env switch. The one call site's entry point.

    Wrapped in a blanket except for the reason the module docstring gives: a
    build must never fail because the record of previous builds could not be
    read. `stage_research` makes the same bargain and `test_contracts` pins the
    shape of its except clause for the same reason.
    """
    if not enabled():
        return ""
    try:
        return render(mine(agent=agent, log_dir=log_dir), state=state)
    except Exception:          # noqa: BLE001 — an enhancement, never a dependency
        return ""
