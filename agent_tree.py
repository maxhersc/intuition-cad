"""
agent_tree.py — condition T: a TREE of agents builds a big design (VISION_AGENT_TREE.md).

`AI_CAD_AGENT=tree` makes the one agent (`one_agent.py`) the ROOT of a tree. It
gets nine more tools; a section LEAD it starts gets the same nine (bar one) and
may start workers, and a WORKER gets only its job and a question for its parent:

    spawn      start a child: a WORKER (a bounded job, `delegate.py`'s kinds) or a
               section LEAD (a section of the contract, its own copy of the part,
               its own share of the budget, the lead tools itself)
    message    to one of YOUR OWN children: an instruction, or the answer to the
               question it asked
    status     your children: running, waiting on a question, done, failed,
               stopped, over budget; tokens and time; what changed since
    wait       block until a child finishes or asks, or a time passes
    stop       a child, and so its whole subtree
    collect    a finished child's result: summary, recipe fragment, what the
               HARNESS measured on its copy, findings
    apply      replay a collected fragment into YOUR design through your own
               action path (the same guards), step by step
    integrate  the harness measures YOUR design against the contract: bodies
               against their section's envelope, every pair of bodies for
               interference; each failure goes to the sections involved, with
               the numbers
    contract   read it, request a change, decide a request on an interface you
               own, acknowledge a recheck. The root also writes it, once.

THE RULES THAT KEEP IT FROM GETTING OUT OF HAND, all enforced here and tested:
- A lead controls only its OWN children. It cannot message, stop or collect a
  grandchild or a sibling's child (`_child`); siblings never chat. They meet in
  the CONTRACT (`contract.py`): an interface has one owner, a request from anyone
  else is HELD for the owner, and an accepted change marks every dependent
  section to recheck.
- Children never reach the user. `ask_parent` blocks the child until the parent
  answers (`message`) or a time passes; only the root has `ask_user`.
- Children run in parallel threads on FORKS of their parent's design
  (`kernel_pool`, `source=` the parent's own kernel for a sub-lead's workers).
  Nothing a child does reaches its parent's part: it changes only when the
  parent `apply`s a fragment. A child that crashes changes nothing.
- Caps: depth (`AI_CAD_TREE_DEPTH`, 3 levels with the root as level 1), live
  agents (`AI_CAD_TREE_AGENTS`, 8), and one pool kernel per child that has a
  copy (`AI_CAD_KERNEL_POOL`, 3). A refused spawn is a sentence, never a crash.
- Budgets are CARVED. A child's token budget is reserved out of its parent's
  (`available`), and what it does not spend comes back when it ends; a node
  stops itself before a call that would pass its budget (spent + reserved for
  its children + its largest call so far), and a node that stops stops its
  subtree. So the whole tree cannot spend more than the root's budget, which
  is the pipeline's token ceiling when one is set. Seconds are a DEADLINE a
  child cannot move past its parent's (wall clock is parallel and cannot be
  summed).
- The HARNESS measures; an agent's claim that parts fit does not count
  (`integrate`).

Models are Claude's only (`providers.tree_models`): the root is the provider's
agent model, leads Sonnet, workers Haiku, each overridable by env; the ledger
row (`Row.tree`) records the shape (agents, depth, tokens per level, models,
stopped / failed / over-budget).

NOT BUILT, said plainly: no live run has been made (no Anthropic key), nothing
says a tree builds better parts than one agent or costs less than B2; identical
sections are a prompt rule, not an operation; a tree is not shown in the Mac
app; the pool's default of 3 kernels is a hard ceiling on parallel children.
`tests/test_agent_tree.py` drives scripted models at the SDK boundary,
`tests/test_kernel_agent_tree.py` the real kernel.
"""

from __future__ import annotations

import json
import os
import threading
import time
import types
from dataclasses import dataclass, field

import anthropic_client as AC
import tool_backend as TB
import contract as contract_mod
import delegate
import kernel_pool
import ledger
import llm
import providers
import runtime


def tree_models() -> dict:
    """The model at each level of a tree. On Claude it is `providers.tree_models`
    (root, lead and worker at their own levels); on any other provider every
    level runs on the model in force, because another host's cheaper models are
    not in any table here."""
    if llm.ACTIVE.kind == "anthropic":
        return providers.tree_models()
    return {"root": llm.MODEL, "lead": llm.MODEL, "worker": llm.MODEL}


ROOT, LEAD, WORKER = "root", "lead", "worker"
LIVE = ("running", "waiting")
TERMINAL = ("done", "failed", "stopped", "over_budget")

#: What a lead (root included) can do, and what a child can ask.
LEAD_TOOLS = ("spawn", "message", "status", "wait", "stop", "collect", "apply",
              "integrate", "contract")
TOOL_NAMES = LEAD_TOOLS + ("ask_parent",)

RESULT_CHARS = 3600
MIN_TOKENS = 4000
WAIT_MAX = 120.0
LEAD_MAX_TOKENS = 8000


@dataclass
class Caps:
    depth: int = 3
    live: int = 8
    tokens: int = 2_000_000
    seconds: float = 5400.0
    lead_turns: int = 40
    worker_tokens: int = 60_000
    ask_seconds: float = 300.0


def _int(raw, default, low=1):
    try:
        return max(low, int(float(raw)))
    except (TypeError, ValueError):
        return default


def caps_from_env(env=None) -> Caps:
    if env is None:
        env = {"AI_CAD_TREE_DEPTH": os.environ.get("AI_CAD_TREE_DEPTH"),
               "AI_CAD_TREE_AGENTS": os.environ.get("AI_CAD_TREE_AGENTS"),
               "AI_CAD_TREE_TOKENS": os.environ.get("AI_CAD_TREE_TOKENS"),
               "AI_CAD_TREE_SECONDS": os.environ.get("AI_CAD_TREE_SECONDS")}
    c = Caps()
    c.depth = _int(env.get("AI_CAD_TREE_DEPTH"), c.depth, 2)
    c.live = _int(env.get("AI_CAD_TREE_AGENTS"), c.live)
    c.tokens = _int(env.get("AI_CAD_TREE_TOKENS"), c.tokens, MIN_TOKENS)
    c.seconds = float(_int(env.get("AI_CAD_TREE_SECONDS"), c.seconds, 10))
    return c


def enabled() -> bool:
    """True for condition T (see `providers.tree_selected`)."""
    return providers.tree_selected()


class _Gone(Exception):
    """A node must end: `state` is one of TERMINAL, `reason` says why."""

    def __init__(self, state: str, reason: str):
        super().__init__(reason)
        self.state, self.reason = state, reason


# ─── prompts: here and nowhere else ─────────────────────────────────────────

LEAD_SYSTEM = """\
You are a SECTION LEAD in a tree of CAD agents that builds one large design in
parallel. You build ONE section, in millimetres, on your own COPY of the part,
against the CONTRACT you are shown. Nobody talks to the person but the root.

- The contract is the only thing you share with your siblings: stay inside your
  section's envelope, build your bodies under the names it lists, and meet the
  interfaces you use at the numbers in their spec. Never message a sibling.
- You do NOT own an interface you merely use. If one cannot be met, `contract`
  action `request` with the change you need and why; the owner decides. If you
  own one, you decide the requests held for you (`decide`), and when it changes
  you recheck your work and `ack`.
- Build with the action tools, and `check` what you built. Numbers come from
  tool results, never from memory or from a picture.
- Split only at a real interface. A bounded job (one feature, a datasheet, a
  cause) is a WORKER: `spawn` it with a budget, `wait`, `collect`, and `apply`
  what it built; it works on a copy of YOUR part. Identical parts are one job:
  build it once and place copies, never one agent per copy.
- `wait` instead of polling `status`. A child that asks you a question is
  answered with `message`. If you are blocked on something only your parent can
  settle, `ask_parent` (it waits for the answer); never guess a number that
  decides a fit.
- `integrate` measures your design against the contract and tells the sections
  involved. A claim that parts fit is not a measurement.
- When your section is built and checked, call `report` once with a plain
  summary and anything that is not as the contract says. Your parent applies
  your fragment (every action you ran or applied) to its own design.
"""

WORKER_NOTE = """\

If the job cannot be done because a fact is missing, you may `ask_parent` one
question and wait for the answer; otherwise do not ask.
"""

ROOT_NOTE = """\

THE TREE. This design may be too big for one agent. You are the ROOT of a tree:
`spawn` section LEADS (each builds one section on its own copy, against a shared
CONTRACT, with a share of your budget) and WORKERS (bounded jobs). Use it only
for a design with several sections that meet at real interfaces (a drone: frame,
arms, battery bay); a bracket stays one agent, and so does anything whose
sections have no clean boundary. How:
1. Write the contract once with `contract` action `set`: sections (an envelope
   box in mm, the bodies each will make, optional token budget), interfaces (a
   bolt pattern, a seat, an axis; each has ONE owner and the sections that use
   it, with a spec of numbers). Envelopes must not overlap.
2. `spawn` one lead per section, in parallel; give each its section, one line
   of instruction and a token budget (a child's budget is taken from yours).
3. `wait`; answer a child's question with `message`; decide the contract
   requests held for you. You control only your own children.
4. `collect` a finished lead and `apply` its fragment into YOUR design, then
   `integrate`: the harness measures envelopes and interference between
   sections and reports each failure, with numbers, to the sections involved.
   Fix by `message`-ing the lead, or by a contract change; never by saying so.
5. Declare the acceptance list, `check`, and `done` as always.
Identical sections are one job: build one arm and place it four times.
"""


# ─── the tool specs ─────────────────────────────────────────────────────────

def _obj(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


def tools(role: str) -> list[dict]:
    """The tree tools a node of *role* is shown. Deterministic (a stable
    cached prefix)."""
    if role == WORKER:
        return [{"name": "ask_parent",
                 "description": "Ask your parent ONE question and wait for the "
                                "answer. For a missing fact only.",
                 "input_schema": _obj({"question": {"type": "string"}}, ["question"])}]
    out = [
        {"name": "spawn",
         "description": "Start a child that runs in parallel on its own copy of "
                        "your part. role `worker`: a bounded job (`kind`: "
                        + ", ".join(delegate.KINDS) + "). role `lead`: a section "
                        "of the contract (`section`). Its token budget is "
                        "RESERVED out of yours and unspent tokens come back "
                        "when it ends. Refused with a sentence when a cap "
                        "(depth, live agents, kernels, budget) is hit.",
         "input_schema": _obj({
             "role": {"type": "string", "enum": [LEAD, WORKER]},
             "kind": {"type": "string", "enum": list(delegate.KINDS),
                      "description": "worker only"},
             "section": {"type": "string", "description": "lead only: a section "
                                                          "name from the contract"},
             "instruction": {"type": "string",
                             "description": "One job, with the numbers it needs."},
             "name": {"type": "string",
                      "description": "optional short id to refer to it by"},
             "tokens": {"type": "integer",
                        "description": "its budget (default: the section's, "
                                       "else a share of what you have left)"},
             "seconds": {"type": "number",
                         "description": "its wall-clock limit (default: yours)"}},
             ["role", "instruction"])},
        {"name": "message",
         "description": "To one of YOUR OWN children: an instruction, or the "
                        "answer to the question it is waiting on. Not a "
                        "grandchild, not a sibling's child.",
         "input_schema": _obj({"child": {"type": "string"},
                               "text": {"type": "string"}}, ["child", "text"])},
        {"name": "status",
         "description": "Your children: state, tokens against budget, time, any "
                        "question waiting for you, and what changed.",
         "input_schema": _obj({})},
        {"name": "wait",
         "description": "Block until a child finishes or asks you something, or "
                        "`seconds` pass (default 30, at most 120). Returns "
                        "`status`. Use this, not repeated `status`.",
         "input_schema": _obj({"seconds": {"type": "number"}})},
        {"name": "stop",
         "description": "Stop one of your children and its whole subtree. Its "
                        "partial work stays collectable.",
         "input_schema": _obj({"child": {"type": "string"}}, ["child"])},
        {"name": "collect",
         "description": "A finished child's result: summary, recipe fragment, "
                        "what the harness measured on its copy, findings. Your "
                        "part does not change.",
         "input_schema": _obj({"child": {"type": "string"}}, ["child"])},
        {"name": "apply",
         "description": "Replay a collected child's fragment into YOUR part, "
                        "step by step, through the same guarded actions you "
                        "would call. Stops at the first step that fails and says "
                        "how many applied. A stopped or over-budget child needs "
                        "`partial`: true.",
         "input_schema": _obj({"child": {"type": "string"},
                               "partial": {"type": "boolean"}}, ["child"])},
        {"name": "integrate",
         "description": "The harness measures YOUR part against the contract: "
                        "each section's bodies against its envelope, every pair "
                        "of bodies for shared volume. Failures are sent, with "
                        "the numbers, to the sections involved.",
         "input_schema": _obj({})},
        {"name": "contract",
         "description": "The shared contract. action `view`; `set` (root only, "
                        "once, before any lead starts): `contract` = {goal, "
                        "sections:[{name, envelope:{min:[x,y,z],max:[x,y,z]}, "
                        "bodies:[...], budget:{tokens}, brief}], interfaces:[{id, "
                        "owner, users:[...], kind, says, spec:{...}}]}; "
                        "`request`: `interface`, `change` (spec keys to set), "
                        "`why` (held for the owner unless you own it); `decide`: "
                        "`request`, `accept`, `reason` (owner or root only); "
                        "`ack`: you rechecked your section.",
         "input_schema": _obj({
             "action": {"type": "string",
                        "enum": ["view", "set", "request", "decide", "ack"]},
             "contract": {"type": "object"}, "interface": {"type": "string"},
             "change": {"type": "object"}, "why": {"type": "string"},
             "request": {"type": "string"}, "accept": {"type": "boolean"},
             "reason": {"type": "string"}}, ["action"])},
    ]
    if role == LEAD:
        out.append(tools(WORKER)[0])
    return out


# ─── a node ─────────────────────────────────────────────────────────────────

@dataclass(eq=False)
class Node:
    id: str
    role: str
    level: int
    parent: "Node | None"
    model: str
    kind: str = ""
    instruction: str = ""
    section: str = ""
    budget_tokens: int = 0
    deadline: float = 0.0
    state: str = "running"
    reason: str = ""
    calls: int = 0
    headroom: int = 0
    own_fn: object = None
    site: object = None
    agent: object = None
    result: object = None
    question: str = ""
    answer: str = ""
    applied: bool = False
    collected: bool = False
    needs_member: bool = False
    thread: object = None
    started: float = 0.0
    ended: float = 0.0
    _own: int = 0
    children: list = field(default_factory=list)
    inbox: list = field(default_factory=list)
    events: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    log: list = field(default_factory=list)
    stop: threading.Event = field(default_factory=threading.Event)
    answered: threading.Event = field(default_factory=threading.Event)

    @property
    def own_tokens(self) -> int:
        return int(self.own_fn()) if self.own_fn else self._own

    @property
    def live(self) -> bool:
        return self.state in LIVE

    def take_inbox(self) -> str:
        notes, self.inbox = self.inbox, []
        return "\n".join(notes)


class _RootSite:
    """The root's design, as the integration measures it: the shared kernel
    through the one agent's own run."""

    def __init__(self, run):
        self.run = run

    def state(self):
        self.run.ctx.refresh_state()
        return self.run.ctx.state

    def measure(self, query, **args):
        return llm.measure(query, **args)

    def apply(self, action_id, args):
        return self.run.action(action_id, args)


class _AgentSite:
    """A lead's design: its copy, in its own pool kernel."""

    def __init__(self, agent):
        self.agent = agent

    def state(self):
        return self.agent.read_state()

    def measure(self, query, **args):
        reply = self.agent.member.request("measure", design=self.agent.name,
                                          query=query, args=args, timeout=60)
        if reply.get("status") != "success":
            raise llm.PipelineError(str(reply.get("error") or "no answer")
                                    .strip().splitlines()[-1])
        return reply["measurement"]

    def apply(self, action_id, args):
        return self.agent.action(action_id, args)


class TreeAgent(delegate._Worker):
    """One child's hands: `delegate._Worker` (its fork, the action path, the
    checks, `report`) plus the lead tools. Not a second worker implementation."""

    def __init__(self, node: Node, tree: "Tree"):
        self.node, self.tree = node, tree
        kind = node.kind if node.role == WORKER else "component"
        task = delegate.Task(len(tree.nodes), kind, node.instruction)
        super().__init__(task, tree.ctxrun, node.model, node.deadline,
                         tree.source_design(node))

    # tools ------------------------------------------------------------------

    def tools(self) -> list[dict]:
        base = super().tools()
        extra = tools(self.node.role)
        return base[:-1] + extra + base[-1:]       # `report` stays last

    def start(self, pool) -> str:
        node = self.node
        if node.role == LEAD:
            head = (f"YOU ARE THE LEAD OF SECTION '{node.section}' (level "
                    f"{node.level} of at most {self.tree.caps.depth}).\n"
                    f"JOB: {node.instruction}\n"
                    f"BUDGET: {node.budget_tokens:,} tokens for you and "
                    f"everything below you; {max(0, node.deadline - time.monotonic()):.0f} s.\n"
                    + (self.tree.contract.view(node.section)
                       if self.tree.contract else "There is no contract.")
                    + "\nWhen the section is built and checked, call `report`.")
        else:
            head = (f"JOB ({self.task.kind}): {node.instruction}\n"
                    f"{delegate.JOBS[self.task.kind]}\n"
                    f"BUDGET: {node.budget_tokens:,} tokens.")
        if self.task.kind not in delegate.KERNEL_KINDS:
            return head
        src_design, src_member = self.tree.fork_source(node)
        try:
            kw = {"source": src_member} if src_member is not None else {}
            self.member = pool.fork(src_design, wait=delegate.FORK_WAIT, **kw)
        except kernel_pool.PoolFull:
            raise delegate._Stop("no free pool kernel (all busy)") from None
        except Exception as exc:    # noqa: BLE001 — a failed fork is the job's failure
            raise delegate._Stop(f"could not copy the part: "
                                 f"{delegate._oneline(exc)}") from None
        self.name = src_design or "fork"
        node.site = _AgentSite(self)
        return head + "\n\nTHE PART (your copy):\n" + llm.format_state_for_prompt(
            self.read_state())

    def handle(self, call):
        node, name = self.node, call.name
        try:
            if name in LEAD_TOOLS and node.role == LEAD:
                return self.tree.tool(node, name, call.input)
            if name == "ask_parent":
                return self.tree.ask_parent(node, call.input)
            if name == "report" and node.role == LEAD:
                live = [c.id for c in node.children if c.live]
                if live:
                    return (f"Not yet: {', '.join(live)} still running. `wait` "
                            f"for them or `stop` them, then report."), True
        except (_Gone, llm.PipelineCancelled, delegate._Stop):
            raise
        except Exception as exc:    # noqa: BLE001 — a tool's bug is the model's result
            return f"{name} failed: {type(exc).__name__}: {delegate._oneline(exc)}", True
        return super().handle(call)


# ─── the tree ───────────────────────────────────────────────────────────────

class Tree:
    def __init__(self, *, caps: Caps | None = None, pool=None, models=None,
                 root_tokens: int | None = None, root_seconds: float | None = None,
                 check_budget=None, design: str | None = None, site=None,
                 ctxrun=None, root_own=None):
        self.caps = caps or Caps()
        self._pool = pool
        self.models = dict(models or tree_models())
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.check_budget = check_budget
        self.design = design
        self.contract: contract_mod.Contract | None = None
        self.ctxrun = ctxrun or types.SimpleNamespace(
            ctx=types.SimpleNamespace(plan={}, requirements=None))
        self.holders = 0
        self.nodes: dict[str, Node] = {}
        self._n = 0
        self.root = Node(
            ROOT, ROOT, 1, None, self.models["root"], kind=ROOT,
            budget_tokens=int(root_tokens or self.caps.tokens),
            deadline=time.monotonic() + float(root_seconds or self.caps.seconds),
            own_fn=root_own, site=site, started=time.monotonic())
        self.nodes[ROOT] = self.root

    @classmethod
    def for_run(cls, run) -> "Tree":
        """The tree of one `one_agent` turn: budgets from the pipeline's own,
        the root's tokens read off the usage table, the shared kernel as the
        root's design."""
        caps = caps_from_env()
        ceiling = getattr(runtime.BUDGET, "tokens", None)
        seconds = getattr(runtime.BUDGET, "seconds", None) or caps.seconds
        models = tree_models()
        models["root"] = llm.MODEL
        tree = cls(caps=caps, models=models,
                   root_tokens=min(caps.tokens, ceiling) if ceiling else caps.tokens,
                   root_seconds=seconds, check_budget=runtime._check_budget,
                   design=llm.active_design(), site=_RootSite(run), ctxrun=run,
                   root_own=lambda: int(llm.usage_by_agent()
                                        .get("oneAgent", {}).get("tokens", 0)))
        return tree

    def pool(self):
        return self._pool if self._pool is not None else delegate.pool()

    # accounting -------------------------------------------------------------

    def subtree_tokens(self, node: Node) -> int:
        return node.own_tokens + sum(self.subtree_tokens(c) for c in node.children)

    def reserved(self, node: Node) -> int:
        """Tokens set aside for *node*'s children: a live child's whole budget,
        an ended child's actual spend (the unspent part came back)."""
        return sum(self.subtree_tokens(c) if c.state in TERMINAL else c.budget_tokens
                   for c in node.children)

    def available(self, node: Node) -> int:
        with self.lock:
            return node.budget_tokens - node.own_tokens - self.reserved(node)

    def live_count(self) -> int:
        return sum(1 for n in self.nodes.values() if n.role != ROOT and n.live)

    def descendants(self, node: Node) -> list[Node]:
        out, todo = [], list(node.children)
        while todo:
            n = todo.pop()
            out.append(n)
            todo.extend(n.children)
        return out

    def source_design(self, node: Node):
        return self.fork_source(node)[0]

    def fork_source(self, node: Node):
        """`(design id, kernel)` a node's copy is made from: its parent's."""
        p = node.parent
        if p is None or p.role == ROOT or p.agent is None:
            return self.design, None
        return p.agent.name, p.agent.member

    def _child(self, caller: Node, ident):
        n = self.nodes.get(str(ident or ""))
        if n is None or n.parent is None or n.parent.id != caller.id:
            return None, (f"REFUSED: '{ident}' is not one of your children. You "
                          f"control only the agents you started"
                          f"{': ' + ', '.join(c.id for c in caller.children) if caller.children else ''}.")
        return n, ""

    def _holder(self, section: str) -> Node | None:
        held = [n for n in self.nodes.values() if n.section == section and n.role == LEAD]
        return held[-1] if held else None

    def _tell(self, section: str, text: str) -> None:
        """Deliver a harness or contract notice to the lead of *section* (or to
        the root's events)."""
        with self.lock:
            if section == contract_mod.ROOT:
                self.root.events.append(text)
            else:
                node = self._holder(section)
                if node is not None and node.live:
                    node.inbox.append(text)
                elif node is not None and node.parent is not None:
                    node.parent.events.append(f"{node.id} (ended): {text}")
            self.cond.notify_all()

    # dispatch ---------------------------------------------------------------

    def tool(self, caller: Node, name: str, args) -> tuple[str, bool]:
        args = args if isinstance(args, dict) else {}
        if name not in LEAD_TOOLS or caller.role == WORKER:
            return f"There is no tool `{name}` for you.", True
        handler = {"spawn": self.spawn, "message": self.message,
                   "status": self.status, "wait": self.wait, "stop": self.stop,
                   "collect": self.collect, "apply": self.apply,
                   "integrate": self.integrate, "contract": self.contract_tool}[name]
        try:
            return handler(caller, args)
        except (_Gone, llm.PipelineCancelled, delegate._Stop):
            raise
        except Exception as exc:    # noqa: BLE001 — a tool's bug is the model's result
            return f"{name} failed: {type(exc).__name__}: {delegate._oneline(exc)}", True

    # spawn ------------------------------------------------------------------

    def spawn(self, caller: Node, a: dict):
        role = str(a.get("role") or "").strip().lower()
        text = " ".join(str(a.get("instruction") or "").split())[:delegate.INSTRUCTION_CHARS]
        if role not in (LEAD, WORKER):
            return "REFUSED: `role` must be `lead` or `worker`.", True
        if not text:
            return "REFUSED: `instruction` is empty.", True
        if not (caller.role == ROOT or caller.live):
            return f"REFUSED: you are {caller.state} and cannot start agents.", True
        kind = section = ""
        if role == WORKER:
            kind = str(a.get("kind") or "variant").strip().lower()
            kind = "variant" if kind == "variants" else kind
            if kind not in delegate.KINDS:
                return f"REFUSED: worker `kind` must be one of {', '.join(delegate.KINDS)}.", True
        else:
            section = str(a.get("section") or "").strip()
            if self.contract is None:
                return ("REFUSED: write the contract first (`contract` action "
                        "`set`): a lead builds a section of it."), True
            if section not in self.contract.sections:
                return (f"REFUSED: '{section}' is not a section of the contract "
                        f"({', '.join(self.contract.sections)})."), True
        level = caller.level + 1
        with self.lock:
            if level > self.caps.depth:
                return (f"REFUSED: depth cap. The tree has at most {self.caps.depth} "
                        f"levels and you are on level {caller.level}; do this "
                        f"yourself."), True
            if role == LEAD and level >= self.caps.depth:
                return (f"REFUSED: a lead on level {level} could start nothing "
                        f"(the depth cap is {self.caps.depth}). Start a worker."), True
            if role == LEAD:
                other = self._holder(section)
                if other is not None and other.live:
                    return (f"REFUSED: section '{section}' already has a lead "
                            f"({other.id}, {other.state}); a live section has one."), True
            if self.live_count() >= self.caps.live:
                return (f"REFUSED: {self.live_count()} agents are live and the "
                        f"cap is {self.caps.live}. `wait` for one to finish."), True
            needs_member = role == LEAD or kind in delegate.KERNEL_KINDS
            if needs_member:
                if self.holders >= self.pool().size:
                    return (f"REFUSED: all {self.pool().size} pool kernels are "
                            f"held by running agents (AI_CAD_KERNEL_POOL "
                            f"raises it). `wait`, or do this yourself."), True
            avail = self.available(caller)
            want = a.get("tokens")
            if not isinstance(want, (int, float)) or isinstance(want, bool) or want <= 0:
                want = (self.contract.section_tokens(section) if role == LEAD else None) \
                    or (int(avail * 0.4) if role == LEAD
                        else min(self.caps.worker_tokens, avail))
            want = int(want)
            if want < MIN_TOKENS:
                return (f"REFUSED: a budget of {want} tokens is under the "
                        f"minimum of {MIN_TOKENS}; you have {avail:,} left."), True
            if want > avail:
                return (f"REFUSED: you asked {want:,} tokens for the child but "
                        f"only {avail:,} are free (budget {caller.budget_tokens:,}, "
                        f"your spend {caller.own_tokens:,}, reserved for your "
                        f"children {self.reserved(caller):,}). A child's budget "
                        f"comes out of yours."), True
            now = time.monotonic()
            left = caller.deadline - now
            if left < 5:
                return "REFUSED: you have no time left to give a child.", True
            secs = a.get("seconds")
            secs = float(secs) if isinstance(secs, (int, float)) and not isinstance(secs, bool) \
                and secs > 0 else left
            self._n += 1
            ident = "".join(ch if ch.isalnum() or ch in "-_" else "_"
                            for ch in str(a.get("name") or "").strip())[:30]
            if not ident or ident in self.nodes or ident == ROOT:
                ident = f"{section or kind}-{self._n}".replace(" ", "_")
            node = Node(ident, role, level, caller,
                        self.models["lead" if role == LEAD else "worker"],
                        kind=kind or LEAD, instruction=text, section=section,
                        budget_tokens=want, deadline=now + min(secs, left - 1),
                        needs_member=needs_member, started=now)
            node.agent = TreeAgent(node, self)
            node.result = node.agent.result
            node.site = _AgentSite(node.agent) if needs_member else None
            caller.children.append(node)
            self.nodes[ident] = node
            if needs_member:
                self.holders += 1
            if role == WORKER:
                self.ctxrun.ctx.delegated = getattr(self.ctxrun.ctx, "delegated", 0) + 1
                self.ctxrun.ctx.worker_model = self.models["worker"]
            node.thread = threading.Thread(target=self._main, args=(node,),
                                           daemon=True, name=f"tree-{ident}")
            node.thread.start()
        return (f"Started {ident} ({role}{' ' + kind if kind != LEAD and kind else ''}"
                f"{', section ' + section if section else ''}; level {level}; "
                f"{node.model}; {want:,} tokens, {min(secs, left - 1):.0f} s). You "
                f"have {self.available(caller):,} tokens left. `wait` for it, "
                f"then `collect`."), False

    # a node's thread --------------------------------------------------------

    def gate(self, node: Node) -> None:
        """Before every model call: stop, time, the run's own budget, tokens."""
        if node.stop.is_set():
            raise _Gone("stopped", node.reason or "stopped by its parent")
        if time.monotonic() >= node.deadline:
            raise _Gone("over_budget", "out of time")
        llm.raise_if_cancelled()
        if self.check_budget is not None:
            self.check_budget(f"tree:{node.id}")
        with self.lock:
            need = node.own_tokens + self.reserved(node) + node.headroom
            if need > node.budget_tokens:
                raise _Gone("over_budget",
                            f"tokens: spent {node.own_tokens:,} + reserved for "
                            f"its children {self.reserved(node):,} + its largest "
                            f"call {node.headroom:,} would pass its budget of "
                            f"{node.budget_tokens:,}")

    def root_gate(self) -> None:
        """The root's own check, before each of its calls: the tree's budget."""
        root = self.root
        last = llm.last_call_tokens("oneAgent") or 0
        root.headroom = max(root.headroom, last)
        with self.lock:
            need = root.own_tokens + self.reserved(root) + root.headroom
            if need > root.budget_tokens:
                import budget as run_budget
                raise run_budget.BudgetExhausted(
                    f"the tree's tokens: the root's {root.own_tokens:,} + "
                    f"{self.reserved(root):,} spent or reserved below it + "
                    f"{root.headroom:,} for the next call pass "
                    f"{root.budget_tokens:,}")

    def _charge(self, node: Node, turn) -> None:
        used = int(turn.input_tokens + turn.output_tokens + turn.cache_read
                   + turn.cache_write)
        with self.lock:
            node._own += used
            node.calls += 1
            node.headroom = max(node.headroom, used)

    def _main(self, node: Node) -> None:
        agent, res = node.agent, node.agent.result
        # Failed until it is shown otherwise: a thread that dies on something
        # that is not an `Exception` must never read as a success.
        state, reason = "failed", "it ended without a result"
        started = time.monotonic()
        try:
            opening = agent.start(self.pool())
            self._converse(node, opening)
            agent.finish()
            state, reason = ("failed", res.failure) if res.failure else ("done", "")
        except _Gone as gone:
            state, reason = gone.state, gone.reason
            res.fragment = list(agent.fragment)
            res.summary = f"ended early ({gone.state}): {gone.reason}"
        except delegate._Stop as stop:
            state, reason = "failed", str(stop)
        except llm.PipelineCancelled as exc:
            state, reason = "stopped", delegate._oneline(exc)
            res.fragment = list(agent.fragment)
            self.abort(f"the run was cancelled: {delegate._oneline(exc)}")
        except Exception as exc:    # noqa: BLE001 — a child's crash is one line, not the run's
            state, reason = "failed", f"{type(exc).__name__}: {delegate._oneline(exc)}"
        finally:
            self._stop_subtree(node, f"{node.id} ended")
            agent.release(self.pool())
            res.seconds = time.monotonic() - started
            res.turns = node.calls
            if state == "failed":
                res.failure, res.fragment, res.facts = reason, [], []
            with self.lock:
                if node.state not in TERMINAL:      # `stop` may have set it already
                    node.state, node.reason = state, reason
                node.ended = time.monotonic()
                node.question = ""
                if node.needs_member:
                    self.holders -= 1
                if node.parent is not None:
                    node.parent.events.append(self._event(node))
                self.cond.notify_all()

    @staticmethod
    def _event(node: Node) -> str:
        return (f"{node.id} is {node.state}" + (f": {node.reason}" if node.reason else "")
                + ".")

    def _converse(self, node: Node, opening: str) -> None:
        agent = node.agent
        client = llm._get_client()
        tool_list = agent.tools()
        system = (LEAD_SYSTEM if node.role == LEAD
                  else delegate.WORKER_SYSTEM + WORKER_NOTE)
        meter = (f"tree:L{node.level}" if node.role == LEAD
                 else f"{ledger.WORKER_AGENT_PREFIX}{node.kind}")
        max_tokens = LEAD_MAX_TOKENS if node.role == LEAD else delegate.WORKER_MAX_TOKENS
        turns = self.caps.lead_turns if node.role == LEAD else delegate.MAX_TURNS
        messages: list = [{"role": "user", "content": [{"type": "text", "text": opening}]}]
        for turn in range(1, turns + 1):
            self.gate(node)
            note = node.take_inbox()
            if note:
                messages[-1]["content"].append({"type": "text", "text": note})
            with llm.usage_scope(meter):
                message = llm.call_with_gateway_retry(
                    lambda: TB.create(client, node.model, system, tool_list,
                                      messages, max_tokens),
                    what=f"{node.role} call")
                llm.note_usage(message)
            said = TB.read(message)
            self._charge(node, said)
            node.log.append(({"agent": node.id, "role": node.role, "turn": turn,
                              "model": node.model},
                             {"stop_reason": said.stop_reason,
                              "content": AC.block_dicts(said.content)}))
            if node.stop.is_set():
                raise _Gone("stopped", node.reason or "stopped by its parent")
            messages.append({"role": "assistant", "content": said.content})
            if not said.calls:
                raise delegate._Stop("it ended without a report")
            results = []
            for call in said.calls:
                if said.stop_reason == "max_tokens":
                    text, bad = "Your answer was cut off; send it again, smaller.", True
                elif call.error:
                    text, bad = call.error, True      # arguments that were not valid JSON
                else:
                    text, bad = agent.handle(call)
                    node.log.append(({"agent": node.id, "tool": call.name,
                                      "input": call.input},
                                     {"result": delegate._clip(text, 600)}))
                results.append(AC.tool_result(call.id, delegate._clip(text, RESULT_CHARS), bad))
            messages.append({"role": "user", "content": results})
            if agent.reported is not None:
                return
        raise delegate._Stop(f"no report after {turns} turns")

    # stopping ---------------------------------------------------------------

    def _stop_subtree(self, node: Node, why: str) -> list[Node]:
        """Set the stop flag on every live descendant; state is set now, so the
        parent sees it at once, and each thread ends at its next gate."""
        hit = []
        with self.lock:
            for n in self.descendants(node):
                if n.live:
                    n.stop.set()
                    n.reason = why
                    n.state = "stopped"
                    n.answered.set()
                    hit.append(n)
            self.cond.notify_all()
        return hit

    def abort(self, why: str) -> None:
        self._stop_subtree(self.root, why)

    def close(self, timeout: float = 15.0) -> None:
        """End of the turn: stop whatever still runs, wait for the threads, give
        every kernel back. Safe to repeat."""
        self.abort("the run ended")
        end = time.monotonic() + timeout
        for n in list(self.nodes.values()):
            if n.thread is not None and n.thread.is_alive():
                n.thread.join(max(0.0, end - time.monotonic()))

    def stop(self, caller: Node, a: dict):
        child, bad = self._child(caller, a.get("child"))
        if child is None:
            return bad, True
        if not child.live:
            return f"{child.id} is already {child.state}.", False
        hit = self._stop_subtree(child, "stopped by its parent")
        with self.lock:
            child.stop.set()
            child.reason = "stopped by its parent"
            child.state = "stopped"
            child.answered.set()
            self.cond.notify_all()
        for n in [child, *hit]:
            if n.thread is not None:
                n.thread.join(5.0)
        below = len(hit)
        return (f"Stopped {child.id}" + (f" and {below} below it" if below else "")
                + f". Its tokens so far ({self.subtree_tokens(child):,}) stay "
                f"spent; its partial work can be collected."), False

    # talking ----------------------------------------------------------------

    def message(self, caller: Node, a: dict):
        child, bad = self._child(caller, a.get("child"))
        if child is None:
            return bad, True
        text = " ".join(str(a.get("text") or "").split())
        if not text:
            return "REFUSED: `text` is empty.", True
        with self.lock:
            if child.state == "waiting" and child.question:
                child.answer, child.question = text, ""
                child.answered.set()
                return f"Answer delivered to {child.id}.", False
            if child.live:
                child.inbox.append(f"MESSAGE FROM YOUR PARENT: {text}")
                return (f"Queued for {child.id}; it reads it before its next "
                        f"model call."), False
        return (f"{child.id} has already ended ({child.state}); a message "
                f"would never be read. `collect` it."), True

    def ask_parent(self, node: Node, a: dict):
        question = " ".join(str(a.get("question") or "").split())
        if not question or node.parent is None:
            return "ask_parent needs a `question`.", True
        with self.lock:
            node.question, node.answer = question, ""
            node.answered.clear()
            node.state = "waiting"
            node.parent.events.append(f"{node.id} asks: {question}")
            self.cond.notify_all()
        limit = min(node.deadline, time.monotonic() + self.caps.ask_seconds)
        while not node.answered.is_set():
            if node.stop.is_set():
                raise _Gone("stopped", node.reason or "stopped by its parent")
            if time.monotonic() >= limit:
                break
            node.answered.wait(0.1)
        with self.lock:
            answer, node.question = node.answer, ""
            if node.state == "waiting":
                node.state = "running"
        if node.stop.is_set():
            raise _Gone("stopped", node.reason or "stopped by its parent")
        if not answer:
            return ("No answer came in time. Go on with your best assumption "
                    "and state it in your report."), False
        return f"ANSWER FROM YOUR PARENT: {answer}", False

    def status(self, caller: Node, _a=None):
        with self.lock:
            lines = [f"You: {self.available(caller):,} of {caller.budget_tokens:,} "
                     f"tokens free (own {caller.own_tokens:,}, reserved for "
                     f"children {self.reserved(caller):,}); live agents "
                     f"{self.live_count()}/{self.caps.live}."]
            for c in caller.children:
                below = len(self.descendants(c))
                spent = self.subtree_tokens(c)
                lines.append(
                    f"- {c.id} [{c.role}"
                    f"{' ' + c.section if c.section else ' ' + c.kind}, L{c.level}, "
                    f"{c.model}] {c.state.upper()}"
                    f"{' (' + c.reason + ')' if c.reason and c.state in TERMINAL else ''}: "
                    f"{spent:,}/{c.budget_tokens:,} tokens, "
                    f"{(c.ended or time.monotonic()) - c.started:.0f} s"
                    + (f", {below} below it" if below else "")
                    + (", collected" if c.collected else "")
                    + (", APPLIED" if c.applied else "")
                    + (", NEEDS RECHECK" if c.section and self.contract
                       and self.contract.needs_recheck(c.section) else "")
                    + (f"\n    ASKS: {c.question}" if c.question else "")
                    + "".join(f"\n    finding: {f}" for f in c.findings[-3:]))
            if not caller.children:
                lines.append("You have no children.")
            events, caller.events = caller.events, []
            if events:
                lines.append("Since you last looked: " + " | ".join(events[-8:]))
            if self.contract is not None:
                held = self.contract.held_for(contract_mod.ROOT if caller.role == ROOT
                                              else caller.section)
                for r in held:
                    lines.append(f"HELD for you: request {r['id']} on "
                                 f"{r['interface']} by {r['by']}: {r['change']} "
                                 f"({r['why']}) — `contract` decide.")
        return "\n".join(lines), False

    def wait(self, caller: Node, a: dict):
        seconds = a.get("seconds")
        seconds = float(seconds) if isinstance(seconds, (int, float)) \
            and not isinstance(seconds, bool) and seconds > 0 else 30.0
        end = time.monotonic() + min(seconds, WAIT_MAX)
        with self.cond:
            while True:
                llm.raise_if_cancelled()
                if caller.role != ROOT and caller.stop.is_set():
                    raise _Gone("stopped", caller.reason or "stopped by its parent")
                if caller.events or not any(c.live for c in caller.children):
                    break
                left = min(end, caller.deadline) - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(min(left, 0.5))
        return self.status(caller)

    # collecting and applying ------------------------------------------------

    def collect(self, caller: Node, a: dict):
        child, bad = self._child(caller, a.get("child"))
        if child is None:
            return bad, True
        if child.live:
            return (f"{child.id} is still {child.state}. `wait` for it, or "
                    f"`stop` it to collect what it has."), True
        child.collected = True
        return render(child, self), False

    def apply(self, caller: Node, a: dict):
        child, bad = self._child(caller, a.get("child"))
        if child is None:
            return bad, True
        if child.live:
            return f"{child.id} is still {child.state}; `collect` it when it ends.", True
        if child.state in ("failed",):
            return f"{child.id} failed; it has nothing to apply.", True
        if child.state != "done" and not a.get("partial"):
            return (f"{child.id} ended {child.state}, so its work is partial. "
                    f"Pass `partial`: true to apply it anyway."), True
        if child.applied:
            return f"{child.id} was already applied; applying it again would repeat its bodies.", True
        steps = list(child.result.fragment) if child.result else []
        if not steps:
            return f"{child.id} has no steps to apply.", True
        site = caller.site
        if site is None:
            return "You have no part of your own to apply it to.", True
        last = ""
        for i, step in enumerate(steps, 1):
            args = dict(step.get("args") or {})
            if step.get("why"):
                args["why"] = step["why"]
            text, failed = site.apply(step["action"], args)
            last = text
            if failed:
                child.applied = bool(i - 1)
                return (f"APPLIED {i - 1} of {len(steps)}; step {i} "
                        f"({step['action']}) FAILED: {delegate._clip(text, 500)}\n"
                        f"Your part holds the first {i - 1} steps. Fix the cause "
                        f"or `message` {child.id}."), True
        child.applied = True
        return f"Applied all {len(steps)} steps of {child.id}. {delegate._clip(last, 600)}", False

    # contract ---------------------------------------------------------------

    def contract_tool(self, caller: Node, a: dict):
        action = str(a.get("action") or "").strip().lower()
        me = contract_mod.ROOT if caller.role == ROOT else caller.section
        if action == "set":
            if caller.role != ROOT:
                return "REFUSED: only the root writes the contract; `request` a change.", True
            if any(n.role == LEAD for n in self.nodes.values()):
                return ("REFUSED: the contract is in force (a lead has started). "
                        "Change it with `request`."), True
            c, problems = contract_mod.Contract.from_data(a.get("contract"))
            if c is None:
                return "REFUSED, the contract is not set:\n- " + "\n- ".join(problems), True
            self.contract = c
            reserved = sum(s["tokens"] or 0 for s in c.sections.values())
            note = (f"\nNote: the sections' budgets add up to {reserved:,} tokens "
                    f"and you have {self.available(self.root):,} free."
                    if reserved > self.available(self.root) else "")
            return f"Contract set.{note}\n{c.view()}", False
        if self.contract is None:
            return "There is no contract yet.", True
        c = self.contract
        if action == "view":
            return c.view(None if caller.role == ROOT else caller.section), False
        if not me:
            return "You hold no section, so you have no standing in the contract.", True
        if action == "ack":
            return f"Cleared {c.acknowledge(me)} recheck reason(s) for '{me}'.", False
        if action == "request":
            req, problem = c.request_change(str(a.get("interface") or ""), me,
                                            a.get("change"), str(a.get("why") or ""))
            if req is None:
                return f"REFUSED: {problem}", True
            owner = c.interfaces[req["interface"]]["owner"]
            if req["status"] == "accepted":
                self._after_accept(req)
                return (f"Request {req['id']} accepted at once ({me} owns "
                        f"'{req['interface']}'). Contract v{c.version}. Marked "
                        f"to recheck: {', '.join(req['marked']) or 'nobody'}."), False
            self._tell(owner, f"CHANGE REQUEST {req['id']} on interface "
                              f"'{req['interface']}' from section {me}: "
                              f"{req['change']} ({req['why']}). You own it: "
                              f"`contract` action `decide` with request "
                              f"'{req['id']}', accept true or false, and a reason.")
            return (f"Request {req['id']} is HELD for {owner}, who owns "
                    f"'{req['interface']}'; the spec is unchanged until they "
                    f"accept. Carry on with the current spec or `ask_parent`."), False
        if action == "decide":
            req, problem = c.decide(str(a.get("request") or ""), me,
                                    bool(a.get("accept")), str(a.get("reason") or ""))
            if req is None:
                return f"REFUSED: {problem}", True
            if req["status"] == "accepted":
                self._after_accept(req)
            else:
                self._tell(req["by"], f"Your change request {req['id']} on "
                                      f"'{req['interface']}' was REJECTED by "
                                      f"{req['decided_by']}: {req['reason']}. Build "
                                      f"to the current spec.")
            return (f"Request {req['id']} {req['status']}."
                    + (f" Contract v{c.version}; marked to recheck: "
                       f"{', '.join(req['marked'])}." if req["status"] == "accepted" else "")), False
        return "`action` must be view, set, request, decide or ack.", True

    def _after_accept(self, req: dict) -> None:
        c = self.contract
        for s in req["marked"]:
            self._tell(s, f"CONTRACT CHANGED to v{c.version}: interface "
                          f"'{req['interface']}' now {c.interfaces[req['interface']]['spec']} "
                          f"(request {req['id']}, {req['change']}). Recheck your "
                          f"section against it, fix what no longer fits, then "
                          f"`contract` action `ack`.")
        if req["by"] in c.sections:
            self._tell(req["by"], f"Your change request {req['id']} was ACCEPTED.")

    # integration ------------------------------------------------------------

    def integrate(self, caller: Node, _a=None):
        """The harness measures *caller*'s design against the contract. Pure
        arithmetic over the state and the kernel's own `interference`; an agent's
        word is not an input."""
        c, site = self.contract, caller.site
        if c is None:
            return "There is no contract to integrate against.", True
        if site is None:
            return "You have no part of your own to measure.", True
        state = site.state()
        bodies = {b.get("name"): b for b in state.get("bodies") or []}
        found: list[tuple[tuple, str]] = []
        for sec, s in c.sections.items():
            env = s["envelope"]
            for name in s["bodies"]:
                box = (bodies.get(name) or {}).get("bounding_box_mm")
                if env is None or not box:
                    continue
                over = contract_mod.box_overflow(
                    {"min": [float(v) for v in box["min"]],
                     "max": [float(v) for v in box["max"]]}, env)
                if over:
                    found.append(((sec,), f"{name} leaves section {sec}'s envelope: "
                                          f"{'; '.join(over)}"))
        not_measured = ""
        checked = 0
        try:
            m = site.measure("interference")
            checked = int(m.get("pairs_checked", 0))
            for p in m.get("pairs") or []:
                sa, sb = c.owner_of_body(p["a"]), c.owner_of_body(p["b"])
                if sa and sb and sa == sb:
                    continue
                if sa and sb and (sb in c.sections[sa]["overlaps_ok"]
                                  or sa in c.sections[sb]["overlaps_ok"]):
                    continue
                if not sa and not sb:
                    continue
                who = tuple(s for s in (sa, sb) if s)
                found.append((who, f"{p['a']} (section {sa or 'none'}) and {p['b']} "
                                   f"(section {sb or 'none'}) share "
                                   f"{p['volume_mm3']:.3f} mm3, "
                                   f"{100 * p.get('fraction_of_smaller', 0):.1f}% of the "
                                   f"smaller; overlap box {p.get('bbox_mm')}"))
        except (llm.PipelineError, KeyError, TypeError) as exc:
            not_measured = (f"Interference could NOT be measured "
                            f"({delegate._oneline(exc)}); that is not a pass.")
        told: dict[str, list[str]] = {}
        for sections, text in found:
            for s in sections:
                told.setdefault(s, []).append(text)
        for s, texts in told.items():
            for text in texts:
                c.mark_recheck(s, f"integration: {text}")
                holder = self._holder(s)
                if holder is not None:
                    holder.findings.append(text)
                self._tell(s, "INTEGRATION FINDING (measured by the harness, not "
                              f"claimed): {text}. Fix your section, or `contract` "
                              f"`request` a change if the interface is wrong.")
        if not found:
            return (f"INTEGRATION: no findings. {checked} body pair(s) measured, "
                    f"envelopes checked."
                    + (f"\n{not_measured}" if not_measured else "")), bool(not_measured)
        return (f"INTEGRATION: {len(found)} finding(s)\n- "
                + "\n- ".join(t for _, t in found)
                + f"\nReported to: {', '.join(sorted(told))}."
                + (f"\n{not_measured}" if not_measured else "")), bool(not_measured)

    # the record -------------------------------------------------------------

    def stats(self) -> dict:
        """The tree's shape and spend, for the ledger row."""
        with self.lock:
            nodes = list(self.nodes.values())
            by_level: dict[str, int] = {}
            for n in nodes:
                by_level[str(n.level)] = by_level.get(str(n.level), 0) + n.own_tokens
            states = [n.state for n in nodes if n.role != ROOT]
            return {"agents": len(nodes), "depth": max(n.level for n in nodes),
                    "leads": sum(1 for n in nodes if n.role == LEAD),
                    "workers": sum(1 for n in nodes if n.role == WORKER),
                    "tokens_by_level": by_level,
                    "tokens": self.subtree_tokens(self.root),
                    "budget_tokens": self.root.budget_tokens,
                    "stopped": states.count("stopped"),
                    "failed": states.count("failed"),
                    "over_budget": states.count("over_budget"),
                    "models": dict(self.models),
                    "contract_version": self.contract.version if self.contract else 0,
                    "requests": len(self.contract.requests) if self.contract else 0}

    def flush_logs(self, run) -> None:
        """Write every node's transcript to the run log, from one thread, after
        they have stopped."""
        for n in self.nodes.values():
            for request, response in n.log:
                run.run.log(f"tree:{n.id}", request, response)


# ─── what a parent is told ──────────────────────────────────────────────────

def render(node: Node, tree: Tree) -> str:
    res = node.result
    head = (f"{node.id} ({node.role}{' ' + node.section if node.section else ''}, "
            f"L{node.level}, {node.calls} call(s), "
            f"{tree.subtree_tokens(node):,}/{node.budget_tokens:,} tokens, "
            f"{len(tree.descendants(node))} below)")
    if node.state == "failed":
        return f"{head}: FAILED, {node.reason}. Nothing to apply; your part is unchanged."
    lines = [f"{head}: {node.state.upper()}"
             f"{' — ' + node.reason if node.reason else ''}. "
             f"{delegate._clip(res.summary if res else '', 400)}"]
    for i, step in enumerate(res.fragment if res else [], 1):
        a = json.dumps(step["args"], sort_keys=True, separators=(",", ":"))
        lines.append(f"  {i}. {step['action']} {delegate._clip(a, 200)}"
                     + (f"  # {step['why']}" if step.get("why") else ""))
    if res and res.fragment:
        lines.append("  (a fragment: nothing is applied until you `apply` it)")
    for f in res.findings if res else []:
        lines.append(f"  * {f}")
    for f in node.findings:
        lines.append(f"  integration: {f}")
    if res and res.measured:
        lines.append(f"  on its copy: {res.measured}")
    if node.section and tree.contract and tree.contract.needs_recheck(node.section):
        lines.append(f"  NEEDS RECHECK: {'; '.join(tree.contract.recheck[node.section][-2:])}")
    return delegate._clip("\n".join(lines), RESULT_CHARS)


# ─── the one agent's hooks (one_agent.py calls only these) ──────────────────

def attach(run) -> None:
    """On `_Run` creation: give the turn its tree."""
    run.tree = Tree.for_run(run) if enabled() else None


def call(run, name: str, args) -> tuple[str, bool]:
    """The root's tree tool call."""
    if run.tree is None:
        return "The agent tree is not available in this run.", True
    return run.tree.tool(run.tree.root, name, args)


def check_budget(run) -> None:
    """Before each of the root's calls."""
    if run.tree is not None:
        run.tree.root_gate()


def close(run) -> None:
    """On every exit of the turn: stop the children, give the kernels back, and
    put the shape in the ledger."""
    tree = getattr(run, "tree", None)
    if tree is None:
        return
    tree.close()
    run.ctx.tree_stats = tree.stats()
    try:
        tree.flush_logs(run)
    except Exception:       # noqa: BLE001 — a log is never worth the run
        pass
