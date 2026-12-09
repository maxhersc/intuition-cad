"""One row per run, so a change to this system can be judged by more than memory.

`_write_outcome` records how **one** run ended. Nothing records how **runs**
end. The two are not the same file with a different scope: a `summary.txt` is
plain text addressed to a person reading one run, and CLAUDE.md says so in its
own docstring — *"Nothing reads this but a person; it is deliberately plain
text for that reason."* So the record of 58 runs is 58 folders of prose that no
tool can group, sort, or difference.

That is the whole reason the standing question in this repo has stayed open.
CLAUDE.md says the model default has to be settled **by a real run** and not by
`model_bench`, and it says the runs that would settle it measure 36, 61 and 89
minutes and were abandoned. Both are true, and together they describe a loop
that cannot close: a real run does now record what it cost (`format_usage_table`
in `summary.txt`), and it records it into a gitignored directory where the only
way to compare two configurations is to open two files and hold them in your
head. **Nothing in this system has ever been able to answer "did that change
help?"** — not because the measurement is missing, but because the measurements
were never written anywhere they could meet.

## Where this comes from

Meta-Harness (Lee et al., 2026) searches over harness code — the code around a
fixed model that decides what to store, retrieve and show. Its outer loop is an
agent that proposes harness edits; the loop is only possible because of the
file underneath it, `evolution_summary.jsonl`: one row per candidate carrying
the score, the hypothesis and the cost, so iteration N+1 starts from what
iteration N measured rather than from someone's recollection of it.

**The proposer is not the transferable part, and this file deliberately is not
one.** Meta-Harness's own onboarding screens a domain out when there is no
"measurable evaluation loop with a real success metric", and by that test this
system does not qualify yet: no logged run has reached the inspector, so a
proposed harness change has nothing to be scored against. Wiring a model up to
edit this repo against a metric that does not exist is precisely the
arrangement `lessons.py` refuses — a model asked "did that help?" will answer
whether or not it did. See `META_HARNESS.md` for the full mapping, including
what it would take to earn the outer loop later.

So this is the half that has to exist first, and it is the half that needs no
model at all: the harness writes down what it already measured, and reads it
back itself. Pure functions over a JSONL file; no model, no Fusion, and no
network, like `design_checks.py` and `lessons.py`.

## What is load-bearing

- **The configuration is recorded when the run ends, never when the table is
  read.** A reader that filled in a missing model from `llm.MODEL` would
  relabel every historical row with today's config, and the resulting table
  would not merely be wrong — it would read as evidence that the change made
  no difference, which is the one conclusion it is structurally incapable of
  detecting. This is the leakage direction Meta-Harness's onboarding warns
  about ("hidden dependence on the final test set") pointed at the axis this
  repo actually varies.

- **A configuration with one run is reported and never ranked.** CLAUDE.md
  already measured why: the same three briefs on the same model, two runs an
  hour apart, came back 17.3 / 7.9 / 10.6 s and then 105.2 / 39.4 / 261.7 s —
  a **24x** spread on one brief with nothing changed but the free tier's queue.
  A table that ranks two configurations on one run each ranks the queue.
  `MIN_RUNS_PER_CONFIG` is 2 for `lessons.MIN_RUNS`' reason: the smallest
  number that can mean "again".

- **The spread travels with the middle.** One number invites exactly the
  misreading above, and this file's whole purpose is to end an argument that
  has been running on single observations.

- **The score is how far the run got.** Not pass/fail: no logged run has ever
  completed, so a boolean would read 0/58 forever and could not tell an
  improvement from a regression. `reached` is the index into `pipeline.STAGES`,
  which is the number CLAUDE.md quotes by hand throughout — *"17 of the 17
  pipeline runs that reached geometryAgent died inside it"*.

- **`ended` is carried verbatim and never collapsed to success/failure.**
  `budget.py` is explicit that a spent budget is a third outcome word: reaching
  a limit is not a verdict on the design. Folding it into "failed" would file
  every stopped run as a bad one.

- **Best-effort, and an enhancement rather than a dependency.**
  `self_correction_logs/` is gitignored, so a fresh checkout has no ledger and
  that is the ordinary case; a missing file, a corrupt line or a row from an
  older schema each end as one row not read. JSONL rather than one JSON array
  for that last reason specifically: a half-written append costs its own line,
  where a truncated array costs every row ever recorded.

- **Which benchmark condition a row is, and which commit ran it.**
  `condition` (`FRONTIER.md` §4.3: A, K, B, B2, D, or the pipeline) is
  configuration, so it sits in `config` beside `model` and splits the grouped
  table. A row written before it existed reads as `unknown`, never as
  `pipeline`, although every such row was a pipeline run: MAX-40 asks for
  that, and it is the opposite of `PRE_PROVIDER`'s recovery on purpose.
  `commit` is an outcome field. Removing the object-specific tools (MAX-23)
  scores the same briefs before and after each step, and this is what tells
  those rows apart; in `config` it would split every group by commit, and no
  configuration would ever reach two runs.

`AI_CAD_LEDGER=0` turns it off.

2026-12-09: rows are written by the MCP server now (conditions `B`, `B-mcp`
and a research arm's); the pipeline's stages, the lead and the `B2` / `T`
conditions below are what older rows record (MCP_ONLY.md §6 item 4).
"""

from __future__ import annotations

import json
import os
import statistics
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import backend
import llm
import providers

__all__ = [
    "CONDITIONS",
    "Group",
    "MIN_RUNS_PER_CONFIG",
    "Row",
    "commit_now",
    "compare",
    "condition_of",
    "condition_now",
    "config_now",
    "describe",
    "enabled",
    "format_table",
    "labels",
    "read",
    "record",
    "row",
]


#: The ledger file, beside the run directories it summarises — gitignored with
#: them, for `lessons.py`'s reason: these logs describe one machine's runs.
LEDGER_NAME = "runs.jsonl"

#: How many runs a configuration needs before its numbers may be *compared*
#: with another's. Its numbers are printed either way; what this gates is the
#: claim that one configuration did better, which on a single run is a claim
#: about the queue. See the module docstring for the 24x measurement behind it.
MIN_RUNS_PER_CONFIG = 2

#: A brief is recorded so a row can be recognised, not so it can be read back
#: in full — the request itself is already in the run's own `request.txt`.
MAX_BRIEF_CHARS = 120

#: How many rows to read, newest last. Bounded for `lessons.MAX_RUNS_READ`'s
#: reason: the recent rows are the ones describing the current code.
MAX_ROWS_READ = 500


#: The benchmark's conditions (`FRONTIER.md` §4.3), and today's pipeline.
#: The usage-table agent name every `delegate` worker is metered under
#: (`worker:research`, `worker:variant`...), so its tokens are in the run's
#: budget and in `tokens`, and a row can still say which part was the workers'.
WORKER_AGENT_PREFIX = "worker:"

#: `B-mcp` is condition B reached over MCP by Claude Code (`benchmark_launch.py`):
#: Intuition CAD's tools under a client whose own harness (its system prompt,
#: tool descriptions, turn handling) is not the app's, so it is NOT the in-app
#: agent's `B` and is never grouped with it.
CONDITIONS = ("A", "K", "B", "B2", "T", "D", "B-mcp", "pipeline")

#: What a row with no condition, or one outside the set, reads as.
UNKNOWN_CONDITION = "unknown"


def enabled() -> bool:
    """Off with `AI_CAD_LEDGER=0`, the escape hatch `AI_CAD_LESSONS` and
    `AI_CAD_FAST_EDIT` already give. Someone running the same brief twenty
    times to exercise the UI should be able to keep that out of the record."""
    return os.environ.get("AI_CAD_LEDGER", "1").strip().lower() not in {
        "0", "off", "false", "no"}


def path(log_dir: Path | None = None) -> Path:
    return (Path(log_dir) if log_dir is not None else llm.LOG_DIR) / LEDGER_NAME


@dataclass
class Row:
    """One finished run, as the harness measured it.

    Every field is something already computed elsewhere — `_write_outcome`
    prints all of them into `summary.txt` today. Nothing here is a judgement,
    and deliberately so: the moment this file carries an opinion it stops being
    evidence and becomes another thing to argue with.
    """

    run: str = ""
    at: str = ""
    brief: str = ""
    #: Verbatim from `_write_outcome`: "completed", "cancelled",
    #: "budget (...)", "failed (PipelineError)". Never collapsed.
    ended: str = ""
    #: The stage the run was in when it stopped, and that stage's position in
    #: `pipeline.STAGES`. Both, because the name is what a person reads and the
    #: index is what can be sorted; -1 when the stage is not one of them.
    stage: str = ""
    reached: int = -1
    steps: int = 0
    scripts: int = 0
    failures: int = 0
    bodies: int = 0
    #: ADOPTION, which nothing here could answer before. Both savings this
    #: system has — the recipe/topic trim and `run_actions` — arrive only with
    #: marked plans, and CLAUDE.md asks for "a second marked run" in several
    #: places while having no column to read one from. `marked` and
    #: `plan_steps` are the planner's half (how much of the plan named an
    #: action), `actions` and `batches` the builder's (how many catalog actions
    #: it ran, and how many turns ran more than one).
    #:
    #: OUTCOME, not configuration, and the distinction is load-bearing: these
    #: are properties of what a run DID, and putting them in `config` would
    #: split every group by its own adoption and destroy the comparison the
    #: table exists for.
    marked: int = 0
    plan_steps: int = 0
    actions: int = 0
    batches: int = 0
    #: Scripts that said WHICH plan step they were building. The adoption half
    #: of the tick list, beside `actions`/`batches` for markers: a mechanism
    #: with no run behind it has to be answerable for whether it is used at
    #: all before its silence is read as anything.
    labelled: int = 0
    #: Wall clock the run spent working, from `budget.Spend` — which excludes
    #: time blocked on the user, because a user thinking is not a run running.
    seconds: float = 0.0
    tokens: int = 0
    #: Of `tokens`, how many the model spent reasoning, as the API reported
    #: them — None when no call reported a count (and on every row written
    #: before this field existed). OUTCOME, not configuration: the `no_think`
    #: switch in `config` says what was SENT, and on the default model that
    #: turn changes nothing, so this is the only record of whether a run
    #: reasoned and how much.
    reasoning_tokens: int | None = None
    calls: int = 0
    #: WHERE the run started and what it was told, when the lead agent chose a
    #: stage other than the first. OUTCOME, not configuration, for the same
    #: reason as the adoption fields: which stage a run entered at is a
    #: property of the run, and filing it under `config` would split every
    #: group. An old row has neither and reads as a full run, which is what it
    #: was. See `FULL_RUN_ENTRIES` for why the grouped table needs it.
    entry: str = ""
    instruction: str = ""
    #: The checkout that ran it: `git rev-parse --short HEAD`, with `+dirty`
    #: when the tree had uncommitted changes, "" when git could not be asked
    #: (and on every row written before this field). OUTCOME, for the reason
    #: in the module docstring.
    commit: str = ""
    #: The acceptance list (`acceptance.py`, MAX-44) at the end of the run: how
    #: many items it held, how many passed, and how many were not met (given up
    #: or still failing). 0/0/0 on the pipeline, which declares none, and on
    #: every row written before this field.
    items: int = 0
    items_passed: int = 0
    items_given_up: int = 0
    #: DELEGATION (condition B2, FRONTIER.md 6.6, `delegate.py`): how many worker
    #: jobs the lead handed out, the model they ran on, and the tokens and calls
    #: they spent. `tokens` and `calls` above INCLUDE the workers (one budget,
    #: one table); `tokens - worker_tokens` is the lead's. 0 / "" on every run
    #: that delegated nothing and on every row written before these fields.
    delegated: int = 0
    worker_model: str = ""
    worker_tokens: int = 0
    worker_calls: int = 0
    #: THE TREE (condition T, `agent_tree.py`): `{agents, depth, tokens_by_level,
    #: models, stopped, failed, over_budget, contract_version, requests}`. `tokens`
    #: above INCLUDES every agent in the tree. {} on every run without one and
    #: on every row written before this field.
    tree: dict = field(default_factory=dict)
    #: The folder a benchmark runner started this run in (`ATHENA_RUN_DIR`, the
    #: server's `--run-dir`): the join key between this row, the client's own
    #: record of the run (`claude_run.json`) and the part it wrote. OUTCOME, not
    #: configuration: in `config` it would make every run its own group. "" on
    #: every run that was not given one and on every row written before this.
    run_dir: str = ""
    #: The models and switches THIS run used. See the module docstring: this is
    #: filled at record time and never at read time.
    config: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)


def stage_ordinal(stage: str) -> int:
    """How far down the pipeline *stage* is, as an index into `pipeline.STAGES`.

    Imported lazily so this module can be read (and tested, and run as a CLI)
    without importing the pipeline, and so `pipeline` can import this one. The
    stage order stays defined exactly once, in `pipeline.STAGES`; duplicating
    it here is how the two would drift into disagreeing about what "further"
    means.

    -1 for a stage that is not one of them — a run that died before the first
    stage still gets a row, and a row from an older layout still reads.
    """
    try:
        from pipeline import STAGES
        return list(STAGES).index(stage)
    except Exception:       # noqa: BLE001 — an unknown stage is not an error
        return -1


def config_now() -> dict[str, str]:
    """The configuration the current process is running under.

    Read from `llm`'s module-level constants rather than from the environment,
    because those are what the run actually used: `CODE_MODEL` and
    `REVIEW_MODEL` both *default to* `MODEL`, so a row built from
    `os.environ` would record two of the four fields as absent on the default
    configuration and make it indistinguishable from a partly-configured one.
    """
    condition = condition_now()
    if condition == "B-mcp":
        # The model is the CLIENT's, not this process's (this process calls
        # none): what the runner asked `claude -p` for, passed in the
        # environment. What it actually used is only known from the client's
        # stream, after this process is gone, so the runner records that in
        # `claude_run.json` beside the run and joins on `run_dir`.
        client = os.environ.get("ATHENA_CLIENT_MODEL", "").strip() or "(unrecorded)"
        return {"provider": "claude-code", "model": client,
                "code_model": client, "review_model": client,
                "vision_model": client, "no_think": "0",
                "cad": backend.name(), "condition": condition}
    return {
        "provider": str(getattr(getattr(llm, "ACTIVE", None), "name", "")
                        or PRE_PROVIDER),
        "model": str(llm.MODEL),
        "code_model": str(llm.CODE_MODEL),
        "review_model": str(llm.REVIEW_MODEL),
        # NO_VISION rather than "None": a provider that HAS no vision model is
        # a real difference from one that has a working one, and `str(None)`
        # would put the word "None" in a column of model names.
        "vision_model": str(llm.VISION_MODEL or NO_VISION),
        "no_think": "1" if getattr(llm, "NO_THINK", False) else "0",
        # Which CAD built it. The same models driving a different kernel are
        # a different configuration: what an operation costs, and which ones
        # fail, both change underneath them.
        "cad": backend.name(),
        "condition": condition,
    }


def condition_now() -> str:
    """The benchmark condition this process runs as: `AI_CAD_CONDITION`.

    Unset is the one agent (condition B), the only runtime since the
    pipeline was removed, unless a benchmark runner says otherwise. A value outside `CONDITIONS` is recorded
    as unknown rather than refused, because the ledger never raises.
    """
    # The one agent is condition B (FRONTIER.md 4.3: Intuition CAD's tools, one agent),
    # so a run that selected it is recorded as B without being told twice.
    # With delegation on it is B2 (FRONTIER.md 6.6): the same agent plus the
    # `delegate` tool. `providers.delegate_selected` also decides whether the
    # tool is offered, so the label and the toolset cannot disagree.
    value = (os.environ.get("AI_CAD_CONDITION", "").strip()
             or ("T" if providers.tree_selected() else
                 "B2" if providers.delegate_selected() else
                 "B" if providers.agent_selected() == "one" else "pipeline"))
    return value if value in CONDITIONS else UNKNOWN_CONDITION


def condition_of(config: dict | None) -> str:
    """A row's condition; unknown for a row written before the column."""
    value = (config or {}).get("condition")
    return value if value in CONDITIONS else UNKNOWN_CONDITION


def commit_now() -> str:
    """The checkout's short commit, `+dirty` if it has changes, or ""."""
    root = Path(__file__).resolve().parent
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                              cwd=root, capture_output=True, text=True,
                              timeout=5)
        if head.returncode != 0:
            return ""
        status = subprocess.run(["git", "status", "--porcelain",
                                 "--untracked-files=no"], cwd=root,
                                capture_output=True, text=True, timeout=5)
        dirty = status.returncode == 0 and bool(status.stdout.strip())
        return head.stdout.strip() + ("+dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return ""


#: What a row with no `provider` field was. Recorded rows only gained one when
#: a second provider became possible, and until then this process could reach exactly one host, so
#: this RECOVERS a value that was certain rather than guessing one.
#:
#: That is the narrow exception to "never fill a blank at read time", and the
#: distinction is the danger the rule names: what must not happen is a reader
#: filling a field from `llm.MODEL`, because that tracks TODAY'S setting and
#: would relabel history with it, making the table read as though the change
#: it exists to measure had made no difference. A frozen constant cannot do
#: that. Without it the two runs that settled the current model default would
#: sit in a different group from every future cloud run, halving the evidence
#: on both sides of a table whose floor for ranking anything is 2 runs.
#:
#: Only an ABSENT key is recovered. A row that recorded an empty provider
#: recorded something odd and stays distinguishable.
PRE_PROVIDER = "cloud"

#: What a row with no `cad` field was built in. Until the kernel existed there
#: was one CAD a run could use, so this recovers a certainty in exactly the
#: way `PRE_PROVIDER` does, and for its reason: without it every run in the
#: record would sit in a different group from the next Fusion run.
PRE_KERNEL = "fusion"

#: The `vision_model` value for a provider that has none. See `config_now`.
NO_VISION = "(none)"


def normalised(config: dict | None) -> dict:
    """*config* with the pre-provider-field host recovered. See `PRE_PROVIDER`."""
    out = dict(config or {})
    if out and "provider" not in out:
        out["provider"] = PRE_PROVIDER
    if out and "cad" not in out:
        out["cad"] = PRE_KERNEL
    return out


def config_key(config: dict | None) -> tuple:
    """A hashable identity for a configuration.

    Keyed on the whole dict rather than on `describe()`'s output: the display
    collapses the three roles that match `model`, and two genuinely different
    configurations must never merge because their descriptions happened to.

    The provider is part of that identity and has to be, because two hosts can
    serve the same model NAME — grouping on the names alone would be correct
    only for as long as no two hosts happened to serve a model of one name,
    which is a property of a catalogue rather than of this code.
    """
    return tuple(sorted((str(k), str(v))
                        for k, v in normalised(config).items()))


def describe(config: dict | None) -> str:
    """A configuration as one short line, saying only what differs.

    `CODE_MODEL`, `REVIEW_MODEL` and `VISION_MODEL` all default to `MODEL`, so
    on the ordinary configuration three of the five fields carry no
    information and printing them four times over would push the numbers —
    which is what the table is for — off the right-hand edge.
    """
    config = normalised(config)
    base = config.get("model") or "(unrecorded)"
    parts = [str(base)]
    # Named only when it is not the one every measurement in this project was
    # taken on, the same "say only what differs" rule the roles below follow.
    provider = str(config.get("provider") or "")
    if provider and provider != PRE_PROVIDER:
        parts.append(f"@{provider}")
    for field_name, label in (("code_model", "code"),
                              ("review_model", "review"),
                              ("vision_model", "vision")):
        value = config.get(field_name)
        if value and value != base:
            parts.append(f"{label}={value}")
    if str(config.get("no_think", "0")) == "1":
        parts.append("+no_think")
    cad = str(config.get("cad") or "")
    if cad and cad != PRE_KERNEL:
        parts.append(f"cad={cad}")
    # The pipeline is what nearly every row is, so it goes unsaid, as Fusion
    # does above; a benchmark condition is named, and a row from before the
    # column says it cannot tell.
    if config:
        condition = condition_of(config)
        if condition != "pipeline":
            parts.append(f"[{'?' if condition == UNKNOWN_CONDITION else condition}]")
    return " ".join(parts)


def row(run_id: str, *, brief: str = "", ended: str = "", stage: str = "",
        steps: int = 0, scripts: int = 0, failures: int = 0, bodies: int = 0,
        marked: int = 0, plan_steps: int = 0, actions: int = 0,
        batches: int = 0, labelled: int = 0,
        seconds: float = 0.0, usage: dict | None = None,
        config: dict | None = None, entry: str = "",
        instruction: str = "", commit: str | None = None,
        items: int = 0, items_passed: int = 0, items_given_up: int = 0,
        delegated: int = 0, worker_model: str = "",
        tree: dict | None = None, run_dir: str | None = None) -> Row:
    """Build one row. Pure: reads the clock and the usage table, writes nothing.

    *usage* defaults to `llm.usage_by_agent()` and is summed here rather than
    stored per agent. The per-agent breakdown is what a person debugging one
    run needs and `summary.txt` already carries it; what a table across runs
    needs is one number per row, and keeping both would make every row grow
    with the agent list.
    """
    usage = llm.usage_by_agent() if usage is None else usage
    return Row(
        run=str(run_id),
        at=datetime.now().isoformat(timespec="seconds"),
        brief=(brief or "")[:MAX_BRIEF_CHARS],
        ended=ended,
        stage=stage,
        reached=stage_ordinal(stage),
        steps=int(steps),
        scripts=int(scripts),
        failures=int(failures),
        bodies=int(bodies),
        marked=int(marked),
        plan_steps=int(plan_steps),
        actions=int(actions),
        batches=int(batches),
        labelled=int(labelled),
        seconds=round(float(seconds), 1),
        tokens=int(sum(r.get("tokens", 0) for r in usage.values())),
        reasoning_tokens=llm.total_reasoning(usage),
        calls=int(sum(r.get("calls", 0) for r in usage.values())),
        config=config_now() if config is None else dict(config),
        entry=str(entry or ""),
        instruction=(instruction or "")[:MAX_BRIEF_CHARS],
        commit=commit_now() if commit is None else str(commit),
        items=int(items), items_passed=int(items_passed),
        items_given_up=int(items_given_up),
        delegated=int(delegated), worker_model=str(worker_model or ""),
        tree=dict(tree or {}),
        run_dir=(os.environ.get("ATHENA_RUN_DIR", "").strip()
                 if run_dir is None else str(run_dir)),
        worker_tokens=int(sum(r.get("tokens", 0) for a, r in usage.items()
                              if a.startswith(WORKER_AGENT_PREFIX))),
        worker_calls=int(sum(r.get("calls", 0) for a, r in usage.items()
                             if a.startswith(WORKER_AGENT_PREFIX))),
    )


def record(entry: Row, log_dir: Path | None = None) -> bool:
    """Append one row. Never raises; returns whether it was written.

    Best-effort by construction, for `_write_outcome`'s reason and from inside
    it: a run already ending badly must not end worse because its row could not
    be appended. The call site is that one function because it is the funnel
    every exit already passes through — the same argument that puts the budget
    check in `get_agent_decision`.

    That funnel is also why **the parametric fast path records nothing**, which
    is a decision rather than an oversight: `try_parametric_edit` makes no agent
    call and traverses no stage, so its row would carry `reached = -1` and about
    a second, and every one of them would drag its configuration's medians
    toward zero. A run that never called a model is not evidence about a model.
    `_write_edit_log` is that path's own record, and `test_ledger` pins that it
    stays out of here.
    """
    if not enabled():
        return False
    try:
        target = path(log_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(entry.to_json() + "\n")
        return True
    except Exception:       # noqa: BLE001 — a ledger is never worth a raise
        return False


def read(log_dir: Path | None = None) -> list[Row]:
    """Every readable row, oldest first. `[]` for anything unreadable.

    A line that does not parse, or parses to something that is not an object,
    is skipped rather than raised on — which is the point of one row per line.
    Unknown fields are dropped and missing ones keep their defaults, so a row
    written by an older version of this file still counts toward its
    configuration instead of taking the whole table down.
    """
    try:
        text = path(log_dir).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return []
    known = set(Row().__dict__)
    rows: list[Row] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        try:
            rows.append(Row(**{k: v for k, v in data.items() if k in known}))
        except (TypeError, ValueError):
            continue
    return rows[-MAX_ROWS_READ:]


@dataclass
class Group:
    """Every run that used one configuration.

    `comparable` is the whole epistemic content of this file: below the floor
    the numbers are still real and still printed, and what is withheld is the
    conclusion drawn from them.
    """

    config: dict
    rows: list[Row] = field(default_factory=list)

    @property
    def runs(self) -> int:
        return len(self.rows)

    @property
    def comparable(self) -> bool:
        return self.runs >= MIN_RUNS_PER_CONFIG

    @property
    def completed(self) -> int:
        return sum(1 for r in self.rows if r.ended == "completed")

    @property
    def reached(self) -> tuple[float, float, float]:
        """(median, worst, best) stage ordinal.

        `median_low`, not `median`: a stage index is an ordinal, so the average
        of "plan" and "geometry" is not a stage and `stage_named` cannot name
        it — an even number of runs printed as `?`. The low median is a stage
        some run actually reached, and it errs toward the shorter run, which is
        the safe direction for a number that will be read as progress.
        """
        values = [float(r.reached) for r in self.rows] or [-1.0]
        return (statistics.median_low(values), min(values), max(values))

    @property
    def seconds(self) -> tuple[float, float, float]:
        values = [float(r.seconds) for r in self.rows] or [0.0]
        return (statistics.median(values), min(values), max(values))

    def stage_named(self, ordinal: float) -> str:
        """The stage name recorded alongside *ordinal*, from these rows.

        Read back out of the rows rather than from `pipeline.STAGES` so the
        reader never has to import the pipeline — and so a row written when the
        stage list was different still prints the name it actually stopped in
        rather than today's stage at that index.
        """
        for r in self.rows:
            if float(r.reached) == float(ordinal) and r.stage:
                return r.stage
        return "?"


#: The entries that make a row a FULL run: the empty string (every row written
#: before entry stages existed) and the pipeline's first stage. A run the lead
#: started at geometry that "reached geometry" did not die at geometry — it
#: went nowhere it was not sent — and letting it into the grouped table would
#: drag every median toward the stage it started from.
FULL_RUN_ENTRIES = ("", "research")


def full_runs(rows: list[Row]) -> list[Row]:
    """The rows the configuration comparison is allowed to see."""
    return [r for r in rows if (r.entry or "") in FULL_RUN_ENTRIES]


def compare(rows: list[Row]) -> list[Group]:
    """Group runs by configuration, furthest-and-fastest first.

    Only FULL runs are grouped (`full_runs`); `--rows` still prints the rest.

    The sort is median `reached` descending, then median seconds ascending:
    how far a configuration gets is the question, and how long it took is the
    tie-break, in that order because a configuration that finishes nothing
    quickly is not winning.
    """
    groups: dict[tuple, Group] = {}
    for r in full_runs(rows):
        key = config_key(r.config)
        # `normalised`, not the raw dict, so the config a group DISPLAYS is
        # the one it was keyed by: an old row and a new cloud row land in the
        # same group, and the label must not depend on which arrived first.
        groups.setdefault(key, Group(config=normalised(r.config))).rows.append(r)
    return sorted(groups.values(),
                  key=lambda g: (-g.reached[0], g.seconds[0]))


#: Short names for the config fields a label may have to render. Anything not
#: in here renders under its own key, so a field added to `config_now()` later
#: still distinguishes two rows instead of making them look identical.
_SHORT = {"code_model": "code", "review_model": "review",
          "vision_model": "vision"}


def labels(groups: list[Group]) -> list[str]:
    """One short label per group, naming only what differs BETWEEN them.

    `describe()` states a configuration completely, which is right for a single
    row and wrong for a table: `vision_model` differs from `model` on every
    configuration by construction — it is a vision model — so describing each
    row in full prints that same 38-character constant on every line and pushes
    the numbers this table exists for off the right-hand edge. What tells two
    rows apart is what varies across the rows in hand, and that is computable
    from them without reading anything about the current process.

    The model is always shown even when it does not vary, because a table whose
    rows are labelled `+no_think` and nothing else does not say what was run.
    """
    fields = {k for g in groups for k in (g.config or {})} - {"model"}
    varying = sorted(f for f in fields
                     if len({(g.config or {}).get(f) for g in groups}) > 1)
    out = []
    for group in groups:
        config = group.config or {}
        model = str(config.get("model") or "(unrecorded)")
        parts = [model]
        for field_name in varying:
            value = config.get(field_name)
            if field_name == "condition":
                condition = condition_of(config)
                parts.append(f"[{'?' if condition == UNKNOWN_CONDITION else condition}]")
            elif field_name == "no_think":
                parts.append("+no_think" if str(value) == "1" else "no_think=off")
            elif field_name in _SHORT:
                # A ROLE also has to differ from its own row's model to be
                # worth printing. Every role defaults to `model`, so on the
                # ordinary configuration `code=` and `review=` would repeat the
                # model twice more on the same line — and "varies across the
                # groups" is true of them precisely BECAUSE the model varies,
                # which is the thing already in the first column.
                if value and value != model:
                    parts.append(f"{_SHORT[field_name]}={value}")
            else:
                parts.append(f"{field_name}="
                             f"{value if value is not None else '(unset)'}")
        out.append(" ".join(parts))
    return out


def _mins(seconds: float) -> str:
    return f"{seconds / 60:.0f}m" if seconds >= 60 else f"{seconds:.0f}s"


def format_table(groups: list[Group]) -> list[str]:
    """The comparison as plain lines. Empty when there is nothing to say."""
    if not groups:
        return []
    shown = labels(groups)
    lines = [f"  {'configuration':<42} {'runs':>4} {'reached':<30} "
             f"{'completed':>9}  working time"]
    # strict: `labels()` returns one label per group by construction, and a
    # silent truncation here would DROP configurations from the comparison —
    # the one table meant to settle the model question, quietly showing fewer
    # rows than the record holds. Loud beats short.
    for group, label in zip(groups, shown, strict=True):
        median_reached, low, high = group.reached
        span = (f" ({group.stage_named(low)}–{group.stage_named(high)})"
                if low != high else "")
        reached = f"{group.stage_named(median_reached)}{span}"
        median_secs, fastest, slowest = group.seconds
        working = _mins(median_secs) + (
            f" ({_mins(fastest)}–{_mins(slowest)})" if fastest != slowest else "")
        mark = "" if group.comparable else "  *"
        lines.append(f"  {label[:42]:<42} {group.runs:>4} "
                     f"{reached[:30]:<30} {group.completed:>9}  {working}{mark}")

    thin = [g for g in groups if not g.comparable]
    if thin:
        lines.append(f"  * fewer than {MIN_RUNS_PER_CONFIG} runs — printed, not "
                     "compared. The free tier has been measured at a 24x spread "
                     "on identical work, so one run ranks the queue.")

    # The leader is stated only when at least two configurations have cleared
    # the floor, and stated as what it is. Every other number in this project's
    # record has been read as more than it was at least once.
    ranked = [(g, label) for g, label in zip(groups, shown, strict=True)
              if g.comparable]
    if len(ranked) >= 2:
        best, label = ranked[0]
        lines.append(f"  furthest on median: {label} "
                     f"({best.runs} runs). This is a measurement of these runs, "
                     "not a verdict on the models.")
    return lines


def main(argv: list[str] | None = None) -> int:
    """`python ledger.py` — what has been run, grouped by configuration."""
    import argparse

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--log-dir", default=None,
                        help="where the run logs live (default: "
                             "self_correction_logs/)")
    parser.add_argument("--rows", action="store_true",
                        help="print every row instead of the comparison")
    args = parser.parse_args(argv)

    log_dir = Path(args.log_dir) if args.log_dir else None
    rows = read(log_dir)
    if not rows:
        print(f"No runs recorded yet ({path(log_dir)}).")
        print("A row is appended when a run ends — every exit, not just the "
              "ones that finish.")
        return 0

    if args.rows:
        # ADOPTION belongs here and NOT in the grouped table, which compares
        # configurations: how much of a plan carried markers is a property of
        # the run, not of the models it used, so a column for it there would
        # average two different questions together. `marked/steps` is the
        # planner's half and `actions` / `batches` the builder's — both savings
        # this system has arrive only with marked plans, and the record could
        # not say whether that had happened.
        print(f"{'when':<19}  {'ended':<24} {'stage':<14} {'secs':>7}  "
              f"{'marked':>7} {'acts':>5} {'batch':>5} {'lbl':>5}  configuration")
        for r in rows:
            marks = (f"{r.marked}/{r.plan_steps}" if r.plan_steps else "-")
            labels = (f"{r.labelled}/{r.scripts}" if r.scripts else "-")
            entered = ("" if (r.entry or "") in FULL_RUN_ENTRIES else
                       f"  [from {r.entry}: {r.instruction[:60]}]")
            print(f"{r.at}  {r.ended:<24} {r.stage:<14} "
                  f"{r.seconds:>7.0f}s {marks:>7} {r.actions:>5} "
                  f"{r.batches:>5} {labels:>5}  "
                  f"{describe(r.config)[:34]:<34} {r.brief}{entered}")
        return 0

    partial = len(rows) - len(full_runs(rows))
    print(f"{len(rows)} run(s) recorded."
          + (f" {partial} started part-way by the lead and are not grouped "
             f"below (--rows lists them)." if partial else "") + "\n")
    for line in format_table(compare(rows)):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
