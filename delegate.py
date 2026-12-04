"""
delegate.py — condition B2: the one agent hands bounded jobs to cheap workers.

FRONTIER.md 6.6 (MAX-30). The lead (`one_agent.py` on a strong model) gets one
more tool, `delegate(tasks)`. Each task is `{kind, instruction, design?}`; a
Haiku-class worker (`providers.worker_model`) runs it as a small tool loop of its
own and returns a short result the lead can CHECK:

    research / extract   facts, each with the page it came from and a verbatim
                         quote; the harness marks each VERIFIED (the quote is in
                         a page the worker actually fetched and holds the number)
                         or UNVERIFIED
    variant / component  a recipe FRAGMENT (the catalog actions the worker ran on
                         its copy, with their arguments) plus what the harness
                         measured on the copy and the checks' findings
    diagnose             the worker's findings plus every measurement it took

WHAT A WORKER CANNOT DO. It has no `done`, no `ask_user`, no `rewind`, no `script`
and no way to name the lead's design: the build kinds work on a COPY of the part
(`kernel_pool.KernelPool.fork`, a separate kernel process), so nothing a worker
does can reach the lead's part. The lead's design changes ONLY if the lead
applies a returned fragment through its own action tools. A worker that crashes,
times out or runs out of turns returns one line saying so and changes nothing.

CAPS. Tasks in one call: the pool size (`AI_CAD_KERNEL_POOL`, default 3), and
`MAX_TASKS_PER_RUN` in all. Per worker: `MAX_TURNS` model calls, `SECONDS` of
wall clock. Worker tokens are metered under `ledger.WORKER_AGENT_PREFIX`
in the same usage table the budget reads, so they count against the run's
ceilings, and the ledger row names the worker model and its tokens and calls.

The worker's prompt is `WORKER_SYSTEM` and `JOBS`, here and nowhere else. No
live run has been made (no Anthropic key, no baseline); the loop is proved by a
scripted model at the SDK boundary, and the fork by the real kernel.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field

import anthropic_client as AC
import tool_backend as TB
import design_checks
import fusion_actions
import kernel_pool
import ledger
import llm
import providers
import runtime

TOOL = "delegate"

#: What a worker may be asked. `variants` is accepted as `variant`.
KINDS = ("research", "variant", "component", "diagnose", "extract")
#: The kinds that work on a copy of the part, in a pool kernel.
KERNEL_KINDS = ("variant", "component", "diagnose")
#: The kinds that change the copy (the others only read it).
BUILD_KINDS = ("variant", "component")

MAX_TURNS = 12
SECONDS = 240.0
MAX_TASKS_PER_RUN = 12
INSTRUCTION_CHARS = 1500
WORKER_MAX_TOKENS = 8000
#: What the lead sees of all the results of one call; `one_agent` clips to it.
RESULT_CHARS = 3600
_PER_WORKER = 1100
#: How long a fork may wait for a free pool kernel.
FORK_WAIT = 30.0
PAGE_CHARS = 4000

WORKER_SYSTEM = """\
You are a worker for a CAD design agent. You do ONE bounded job and report it.
Lengths are millimetres. You cannot ask questions and nobody will answer one:
if the job cannot be done as stated, say so in `report` and stop.
Rules: stay inside the job; use only the tools you are given; every number you
report must come from a tool result, never from memory. Call `report` once, when
done. Your result goes to the lead, which checks it.
"""

#: One line per kind, appended to the job. The only per-kind wording.
JOBS = {
    "research": "Find the fact asked for. `fetch` pages, then `report` each fact "
                "with its `source` (the page URL you fetched) and a verbatim "
                "`quote` containing the number. A fact without a quote from a "
                "page you fetched is marked UNVERIFIED.",
    "extract": "Read the numbers asked for out of the page, datasheet or text "
               "named. `fetch` it, then `report` each number with its `unit`, "
               "`source` and a verbatim `quote` containing it.",
    "variant": "You have a COPY of the part. Build the one variant asked for "
               "with the action tools, check it with `check`, then `report`. "
               "Nothing you do reaches the original; the lead applies what you "
               "ran, so run only the steps that make the variant.",
    "component": "You have a COPY of the part. Build the one component asked "
                 "for, to the interface stated, with the action tools. `check` "
                 "it, then `report`. The lead joins it to the part.",
    "diagnose": "You have a COPY of the part and may only read it: `state`, "
                "`check`, `measure`. Find the cause of what is described and "
                "`report` findings that each name the number that shows it.",
}

LEAD_NOTE = """\

DELEGATING. `delegate` hands up to a few bounded jobs to cheap workers that run
at the same time, each on its own COPY of the part (or, for `research` and
`extract`, on the web). Kinds: research (one fact, with sources), extract
(numbers out of a datasheet or page), variant (one way to build one feature),
component (one part of an assembly, to an interface you state), diagnose (the
cause of a refusal or a failing item, from measurements). A worker's result is
a claim, not a fact: unverified research is memory; a fragment is only applied
when YOU run its steps with the action tools, and then `check` it. Nothing a
worker does changes your part. Keep for yourself: the acceptance list, choosing
between results, joining parts, any step that follows another on one body, and
`done`. Give each job one sentence of what, with the numbers it needs.
"""


def tool() -> dict:
    """The lead's `delegate` tool. Deterministic, so the cached prefix is stable."""
    return {
        "name": TOOL,
        "description": (
            "Hand bounded jobs to cheap workers, run in parallel (at most the "
            "kernel pool's size per call; default 3). A build job runs on a "
            "COPY of the part; your part changes only if you then apply a "
            "returned recipe fragment yourself. Returns each worker's result "
            "or a one-line failure."),
        "input_schema": {"type": "object", "properties": {
            "tasks": {"type": "array", "items": {"type": "object", "properties": {
                "kind": {"type": "string", "enum": list(KINDS),
                         "description": "\n".join(f"{k}: {v.split('.')[0]}"
                                                  for k, v in JOBS.items())},
                "instruction": {"type": "string",
                                "description": "The one job, with the numbers "
                                               "it needs."},
                "design": {"type": "string",
                           "description": "Build kinds: the design to copy "
                                          "(default: the one you are working on)."}},
                "required": ["kind", "instruction"]}}},
            "required": ["tasks"]}}


def worker_model() -> str:
    """The model a worker runs on: Claude's cheap one on Claude (or the one
    `AI_CAD_WORKER_MODEL` names), and on any other provider the model in force,
    because another host's cheap model is not something this table knows."""
    named = (os.environ.get("AI_CAD_WORKER_MODEL") or "").strip()
    if named or llm.ACTIVE.kind == "anthropic":
        return providers.worker_model()
    return llm.MODEL


def enabled() -> bool:
    """True for condition B2 (see `providers.delegate_selected`)."""
    return providers.delegate_selected()


# ─── the pool ───────────────────────────────────────────────────────────────

_pool: kernel_pool.KernelPool | None = None
_pool_lock = threading.Lock()


def pool() -> kernel_pool.KernelPool:
    """The process's worker pool, made on first use. Nothing starts until a
    task forks into it."""
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = kernel_pool.KernelPool()
        return _pool


def use_pool(new) -> None:
    """Replace the pool (a test's, or None to forget it). Not shut down here."""
    global _pool
    with _pool_lock:
        _pool = new


def _tasks(args: dict, limit: int, already: int):
    """`(tasks, problem)`: the validated tasks of a call, or why not."""
    raw = args.get("tasks")
    if not isinstance(raw, list) or not raw:
        return None, "`delegate` needs `tasks`: a list of {kind, instruction}."
    if len(raw) > limit:
        return None, (f"at most {limit} tasks at once (the kernel pool's size); "
                      f"send the rest after these return.")
    if already + len(raw) > MAX_TASKS_PER_RUN:
        return None, (f"this run has delegated {already} of {MAX_TASKS_PER_RUN} "
                      f"jobs; do the rest yourself.")
    tasks = []
    for i, item in enumerate(raw, 1):
        item = item if isinstance(item, dict) else {}
        kind = str(item.get("kind") or "").strip().lower()
        kind = "variant" if kind == "variants" else kind
        text = " ".join(str(item.get("instruction") or "").split())
        if kind not in KINDS:
            return None, f"task {i}: kind must be one of {', '.join(KINDS)}."
        if not text:
            return None, f"task {i}: `instruction` is empty."
        design = str(item.get("design") or "").strip() or None
        tasks.append(Task(i, kind, text[:INSTRUCTION_CHARS], design))
    return tasks, ""


# ─── a worker ───────────────────────────────────────────────────────────────

@dataclass
class Task:
    n: int
    kind: str
    instruction: str
    design: str | None = None


@dataclass
class Result:
    """What one worker came back with. `failure` is the whole story when set."""
    task: Task
    failure: str = ""
    summary: str = ""
    fragment: list = field(default_factory=list)
    measured: str = ""
    findings: list = field(default_factory=list)
    facts: list = field(default_factory=list)
    taken: list = field(default_factory=list)      # diagnose: measurements made
    turns: int = 0
    seconds: float = 0.0
    log: list = field(default_factory=list)        # (request, response) pairs

    @property
    def ok(self) -> bool:
        return not self.failure


class _Stop(Exception):
    """A worker ends without a result: the message is its one-line failure."""


def _norm(text) -> str:
    return " ".join(str(text or "").lower().split())


def _numbers(text: str) -> list[float]:
    out = []
    for m in re.findall(r"-?\d[\d,]*\.?\d*", str(text)):
        try:
            out.append(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def verify_fact(fact: dict, pages: dict) -> str:
    """"VERIFIED" when the fact's quote is in the page it names, a page the
    worker fetched, and holds its number; else "UNVERIFIED: <why>". Arithmetic
    over strings, no model: the same bargain `research.verify` makes."""
    source, quote = str(fact.get("source") or ""), _norm(fact.get("quote"))
    if source not in pages:
        return "UNVERIFIED: its source is not a page the worker fetched"
    if not quote or quote not in _norm(pages[source]):
        return "UNVERIFIED: the quote is not in that page"
    value = fact.get("value")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not any(abs(n - value) < 1e-6 for n in _numbers(quote)):
            return "UNVERIFIED: the quote does not contain that number"
    return "VERIFIED"


class _Worker:
    """One job: its toolset, its fork, and what it has done so far."""

    def __init__(self, task: Task, run, model: str, deadline: float, source_design):
        self.task, self.run, self.model = task, run, model
        self.deadline = deadline
        self.source = source_design
        self.member = None
        self.name = ""
        self.reported: dict | None = None
        self.fragment: list = []
        self.pages: dict = {}
        self.taken: list = []
        self.result = Result(task)
        # A read-only copy of what the checks need from the lead's context.
        self.plan = json.loads(json.dumps(run.ctx.plan or {}))
        self.requirements = run.ctx.requirements

    # tools ------------------------------------------------------------------

    def tools(self) -> list[dict]:
        kind = self.task.kind
        report: dict = {"summary": {"type": "string"}}
        if kind in ("research", "extract"):
            report["facts"] = {"type": "array", "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "value": {"type": ["number", "string"]},
                "unit": {"type": "string"}, "source": {"type": "string"},
                "quote": {"type": "string"}}, "required": ["name", "value"]}}
        if kind == "diagnose":
            report["findings"] = {"type": "array", "items": {"type": "string"},
                                  "description": "Each names the number that shows it."}
        out = []
        if kind in ("research", "extract"):
            out.append({"name": "fetch", "description": "Read one web page or PDF.",
                        "input_schema": {"type": "object", "properties": {
                            "url": {"type": "string"}, "focus": {"type": "string"}},
                            "required": ["url"]}})
        else:
            out += [{"name": "state", "description": "The copy of the part, as measured.",
                     "input_schema": {"type": "object", "properties": {}}},
                    {"name": "check", "description": "Measure the copy against the "
                     "design rules; list findings with numbers.",
                     "input_schema": {"type": "object", "properties": {}}}]
        if kind == "diagnose":
            out.append({"name": "measure", "description":
                        "Read-only measurement: distance, clearance, interference, "
                        "wall_thickness or section, or a machine test "
                        "(sweep, mass, balance, statics, beam, buckle); `args` "
                        "as the kernel names them.",
                        "input_schema": {"type": "object", "properties": {
                            "query": {"type": "string"},
                            "args": {"type": "object"}}, "required": ["query"]}})
        if kind in BUILD_KINDS:
            import one_agent
            out += one_agent.action_tools()
        out.append({"name": "report", "description": "Your result. Call once, last.",
                    "input_schema": {"type": "object", "properties": report,
                                     "required": ["summary"]}})
        return out

    # what the loop asks of a worker; the design reviewer (`reviewer.py`)
    # answers some of these differently ---------------------------------------

    def limits(self) -> tuple[int, float]:
        """(model calls, seconds of wall clock) the job may take."""
        return MAX_TURNS, SECONDS

    def instructions(self) -> str:
        return WORKER_SYSTEM

    def tool_result(self, call, text: str, bad: bool) -> dict:
        return AC.tool_result(call.id, _clip(text), bad)

    def nudge(self, turns_left: int) -> str:
        """Words added after a turn's results, or ""."""
        return ""

    def silent(self, said) -> None:
        """The model answered with no tool call, before `report`."""
        raise _Stop("it ended without a report")

    def fork(self, pool) -> None:
        """A copy of the part, in a pool kernel of this worker's own."""
        try:
            self.member = pool.fork(self.source, wait=FORK_WAIT)
        except kernel_pool.PoolFull:
            raise _Stop("no free pool kernel (all busy)") from None
        except Exception as exc:    # noqa: BLE001 — a failed fork is the job's failure
            raise _Stop(f"could not copy the part: {_oneline(exc)}") from None
        self.name = self.source or "fork"

    def start(self, pool) -> str | list:
        """Fork the copy for a kernel kind; what the job opens with: its text,
        or content blocks."""
        opening = f"JOB ({self.task.kind}): {self.task.instruction}\n{JOBS[self.task.kind]}"
        if self.task.kind not in KERNEL_KINDS:
            return opening
        self.fork(pool)
        state = self.read_state()
        return (opening + "\n\nTHE PART (your copy):\n"
                + llm.format_state_for_prompt(state))

    def release(self, pool) -> None:
        if self.member is not None:
            try:
                pool.release(self.member)
            except Exception:       # noqa: BLE001 — the pool stops a member it cannot clean
                pass
            self.member = None

    # handlers: each returns (text, is_error) -----------------------------------

    def read_state(self) -> dict:
        reply = self.member.request("get_state", design=self.name, timeout=60)
        return reply.get("state") or {}

    def handle(self, call) -> tuple[str, bool]:
        name, args = call.name, call.input
        try:
            if name == "report":
                return self.report(args)
            if name == "fetch" and self.task.kind in ("research", "extract"):
                return self.fetch(args)
            if self.task.kind in KERNEL_KINDS:
                if name == "state":
                    return _clip(llm.format_state_for_prompt(self.read_state())), False
                if name == "check":
                    return self.check()
                if name == "measure" and self.task.kind == "diagnose":
                    return self.measure(args)
                if (self.task.kind in BUILD_KINDS
                        and fusion_actions.get(name) is not None):
                    return self.action(name, args)
        except (llm.PipelineCancelled, llm.PipelineError, _Stop):
            raise
        except Exception as exc:    # noqa: BLE001 — a tool's bug is the model's result
            return f"{name} failed: {type(exc).__name__}: {_oneline(exc)}", True
        return f"There is no tool `{name}` for this job.", True

    def fetch(self, args) -> tuple[str, bool]:
        import research
        url = str(args.get("url") or "").strip()
        if not research.enabled():
            return "Fetching is switched off (AI_CAD_RESEARCH).", True
        got = research.fetch(url, focus=str(args.get("focus") or "") or None)
        if not got.ok:
            return f"Could not read {url}: {got.error or 'no text'}", True
        self.pages[url] = got.text
        if got.final_url:
            self.pages.setdefault(got.final_url, got.text)
        return _clip(got.text, PAGE_CHARS), False

    def check(self) -> tuple[str, bool]:
        state = self.read_state()
        found = design_checks.physical_findings(state)
        lines = [f"note {f.code}: {f.text}" for f in found]
        return (llm.state_digest(state) + "\n"
                + ("\n".join(lines) or "No findings."), False)

    def measure(self, args) -> tuple[str, bool]:
        query, margs = str(args.get("query") or ""), args.get("args") or {}
        reply = self.member.request("measure", design=self.name, query=query,
                                    args=margs, timeout=60)
        if reply.get("status") != "success":
            return f"REFUSED: {_oneline(reply.get('error'))}", True
        text = json.dumps(reply.get("measurement"), sort_keys=True, default=str)
        self.taken.append(f"{query} {json.dumps(margs, sort_keys=True)} -> {_clip(text, 240)}")
        return _clip(text), False

    def action(self, action_id, args) -> tuple[str, bool]:
        action = fusion_actions.get(action_id)
        slots = {k: v for k, v in args.items() if k != "why"}
        why = " ".join(str(args.get("why") or "").split())
        try:
            script = fusion_actions.render(
                action, fusion_actions.normalise_args(action, dict(slots)))
        except fusion_actions.ActionError as exc:
            return f"REFUSED: {exc}", True
        script, _ = llm.normalise_script(script)
        problem = llm.check_script(script)
        if problem:
            return f"REFUSED before the CAD: {problem}", True
        reply = self.member.request("execute_script", design=self.name,
                                    script=script, render={},
                                    timeout=max(10.0, min(120.0, self.deadline - time.monotonic())))
        if reply.get("status") != "success":
            return f"FAILED, and the copy is unchanged: {_clip(reply.get('error'), 600)}", True
        self.fragment.append({"action": action_id, "args": slots, "why": why})
        return f"OK. {llm.state_digest(reply.get('state'))}", False

    def report(self, args) -> tuple[str, bool]:
        if self.reported is not None:
            return "Already reported.", True
        self.reported = dict(args)
        return "Reported.", False

    # result -----------------------------------------------------------------

    def finish(self) -> None:
        rep, res = self.reported or {}, self.result
        res.summary = " ".join(str(rep.get("summary") or "").split())
        if self.task.kind in ("research", "extract"):
            for fact in rep.get("facts") or []:
                if isinstance(fact, dict):
                    res.facts.append({**fact, "check": verify_fact(fact, self.pages)})
        if self.task.kind == "diagnose":
            res.findings = [str(f) for f in rep.get("findings") or []][:6]
            res.taken = self.taken[-8:]
        if self.task.kind in KERNEL_KINDS:
            state = self.read_state()
            res.measured = llm.state_digest(state)
            res.findings = res.findings or [
                f"note {f.code}: {f.text}"
                for f in design_checks.physical_findings(state)][:5]
        if self.task.kind in BUILD_KINDS:
            res.fragment = self.fragment
            if not self.fragment:
                res.failure = "it built nothing (no action ran)"


def _oneline(exc) -> str:
    text = " ".join(str(exc or "").split())
    return text[-240:] if len(text) > 240 else text or type(exc).__name__


def _clip(text, n: int = 1800) -> str:
    text = str(text or "")
    return text if len(text) <= n else "…" + text[-(n - 1):]


def _converse(worker: _Worker, opening, client, pl) -> None:
    """The worker's model/tool loop, to its `report` or to a `_Stop`."""
    task, res = worker.task, worker.result
    tools = worker.tools()
    first = opening if isinstance(opening, list) else [{"type": "text", "text": opening}]
    messages: list = [{"role": "user", "content": first}]
    turns, seconds = worker.limits()
    for turn in range(1, turns + 1):
        if time.monotonic() >= worker.deadline:
            raise _Stop(f"timed out after {seconds:.0f} s")
        llm.raise_if_cancelled()
        runtime._check_budget(f"worker:{task.kind}")
        res.turns = turn
        with llm.usage_scope(f"{ledger.WORKER_AGENT_PREFIX}{task.kind}"):
            message = llm.call_with_gateway_retry(
                lambda: TB.create(client, worker.model, worker.instructions(), tools,
                                  messages, WORKER_MAX_TOKENS),
                what="worker call")
            llm.note_usage(message)
        said = TB.read(message)
        res.log.append(({"worker": task.n, "kind": task.kind, "turn": turn,
                         "model": worker.model},
                        {"stop_reason": said.stop_reason,
                         "content": AC.block_dicts(said.content)}))
        messages.append({"role": "assistant", "content": said.content})
        if not said.calls:
            worker.silent(said)
            return
        results = []
        for call in said.calls:
            if said.stop_reason == "max_tokens":
                text, bad = "Your answer was cut off; send it again, smaller.", True
            elif call.error:
                text, bad = call.error, True      # arguments that were not valid JSON
            else:
                text, bad = worker.handle(call)
                res.log.append(({"worker": task.n, "tool": call.name,
                                 "input": call.input}, {"result": _clip(text, 600)}))
            results.append(worker.tool_result(call, text, bad))
        note = worker.nudge(turns - turn)
        if note:
            results.append({"type": "text", "text": note})
        messages.append({"role": "user", "content": results})
        if worker.reported is not None:
            return
    raise _Stop(f"no report after {turns} turns")


def run_worker(task: Task, run, pl, client, model: str, pool, make=None) -> Result:
    """One job to its `Result`. Never raises for the worker's own failure; a
    stop or a spent budget is the only thing that propagates. *make* builds the
    worker (`_Worker`'s arguments); the design reviewer passes its own."""
    started = time.monotonic()
    source = task.design or llm.active_design()
    worker = (make or _Worker)(task, run, model, started, source)
    worker.deadline = started + worker.limits()[1]
    res = worker.result
    try:
        opening = worker.start(pool)
        _converse(worker, opening, client, pl)
        worker.finish()
    except _Stop as stop:
        res.failure = str(stop)
    except (llm.PipelineCancelled, llm.PipelineError) as exc:
        res.failure = _oneline(exc)
        if isinstance(exc, llm.PipelineCancelled):
            res.seconds = time.monotonic() - started
            worker.release(pool)
            raise
    except Exception as exc:    # noqa: BLE001 — a worker's crash is one line, not the run's
        res.failure = f"{type(exc).__name__}: {_oneline(exc)}"
    finally:
        worker.release(pool)
        res.seconds = time.monotonic() - started
    if res.failure:             # a failed worker offers nothing to apply
        res.fragment, res.facts = [], []
    return res


# ─── what the lead is told ──────────────────────────────────────────────────

def render(result: Result, model: str) -> str:
    t = result.task
    head = f"Worker {t.n} ({t.kind}, {result.turns} turn(s), {result.seconds:.0f} s)"
    if result.failure:
        return f"{head}: FAILED, {result.failure}. Nothing changed."
    lines = [f"{head}: OK. {_clip(result.summary, 300)}"]
    for i, step in enumerate(result.fragment, 1):
        args = json.dumps(step["args"], sort_keys=True, separators=(",", ":"))
        lines.append(f"  {i}. {step['action']} {_clip(args, 260)}"
                     + (f"  # {step['why']}" if step.get("why") else ""))
    if result.fragment:
        lines.append("  (a fragment: nothing is applied until you run these "
                     "steps yourself)")
    for fact in result.facts:
        lines.append(f"  - {fact.get('name')}: {fact.get('value')} "
                     f"{fact.get('unit') or ''} [{fact['check']}] "
                     f"{fact.get('source') or ''}".rstrip())
    for finding in result.findings:
        lines.append(f"  * {finding}")
    for line in result.taken:
        lines.append(f"  measured: {line}")
    if result.measured:
        lines.append(f"  on its copy: {result.measured}")
    return _clip("\n".join(lines), _PER_WORKER)


def handle(run, args: dict) -> tuple[str, bool]:
    """The lead's `delegate` call. Returns `(text, is_error)`.

    Workers run in threads, one per task; the lead waits for all of them. Each
    worker's transcript goes to the run log, not into the text.
    """
    pl = run.pl
    if not enabled():
        return "`delegate` is not available in this run.", True
    pl_pool = pool()
    tasks, problem = _tasks(args, pl_pool.size, getattr(run.ctx, "delegated", 0))
    if problem:
        return f"REFUSED: {problem}", True
    client, model = llm._get_client(), worker_model()
    run.ctx.delegated = getattr(run.ctx, "delegated", 0) + len(tasks)
    run.ctx.worker_model = model
    results: list[Result | None] = [None] * len(tasks)
    stopped: list[BaseException] = []

    def work(i, task):
        try:
            results[i] = run_worker(task, run, pl, client, model, pl_pool)
        except BaseException as exc:    # noqa: BLE001 — carried to the lead's thread
            stopped.append(exc)

    threads = [threading.Thread(target=work, args=(i, t), daemon=True,
                                name=f"worker-{t.n}") for i, t in enumerate(tasks)]
    for th in threads:
        th.start()
    hard = time.monotonic() + SECONDS + FORK_WAIT + 60
    for th in threads:
        th.join(max(0.0, hard - time.monotonic()))
    if stopped:
        raise stopped[0]                # a Stop or a spent budget ends the lead too
    lines = []
    for task, result in zip(tasks, results):
        if result is None:              # the thread outlived every cap
            result = Result(task, failure="it did not finish in time")
        for request, response in result.log:
            run.run.log(f"worker:{task.kind}", request, response)
        lines.append(render(result, model))
    return "\n".join(lines) + "\nYour part has not changed.", False
