"""
reviewer.py — the app's door to the design review (DESIGN_REVIEW.md): the one
agent's `review` tool runs a reader that did not build the design.

It is a `delegate` worker with another job: the same loop, caps and metering
(`delegate._Worker`, `delegate.run_worker`), on a `kernel_pool` FORK of the
part, so nothing it does can reach the design. It opens with the review packet
(`review_packet.py`, the same one the MCP server's `review` writes) and has only
tools that read: `state`, `check`, `measure`, `simulate`, `part`, `render` and
`report`. It is given the person's words, rules and picture and the acceptance
list; never the program, its parameters, a `why`, a reply, a give-up reason or
an earlier review.

It returns FINDINGS, each `{where, finding, measured, basis}`. No score, no
verdict, nothing `done` reads. The harness keeps every one, says which field a
finding left out, and lists what the reviewer itself measured; it verifies
none.

OFF unless `AI_CAD_REVIEWER=1`: it spends the person's tokens and nothing
measured says it pays. It runs on the lead's model (`AI_CAD_REVIEW_MODEL` names
another). Tokens are metered as `worker:review`. No live run has been made; the
loop is proved by a scripted model at the SDK boundary.
"""

from __future__ import annotations

import contextlib
import json
import os
import time

import anthropic_client as AC
import delegate
import kernel_client
import ledger
import llm
import parts_library
import research_arms
import review_packet
import runtime
from render_args import RENDER, drawn_words, render_request

TOOL = "review"
KIND = "review"
MAX_TURNS = 16
#: Wall clock for the reviewer's own turns; the packet is made before it starts.
SECONDS = 420.0
MAX_PER_RUN = 3
#: What the lead sees of one review; `one_agent` clips to it.
RESULT_CHARS = 12000
#: The most of one tool answer the reviewer is shown.
ANSWER_CHARS = 6000
FIELDS = ("where", "finding", "measured", "basis")
_LABELS = {"where": "WHERE", "finding": "WHAT", "measured": "MEASURED", "basis": "BASIS"}
_SHOWN_TAKEN = 12

#: The reviewer's whole instruction: its role and the shape of an answer.
SYSTEM = review_packet.ROLE + """
Lengths are millimetres. You work on a copy of the design, with tools that only
read. Nobody will answer a question. Call `report` once, last."""


def enabled() -> bool:
    """Whether the app's one agent is offered `review`. Never a research arm."""
    return review_packet.switched(False) and research_arms.current() is None


def model() -> str:
    return (os.environ.get("AI_CAD_REVIEW_MODEL") or "").strip() or llm.MODEL


def tool() -> dict:
    """The lead's `review` tool. Deterministic, so the cached prefix is stable."""
    return {
        "name": TOOL,
        "description": (
            "A design review of the part as it stands by a reader that did not "
            "build it: a model with a context of its own, on a copy, with tools "
            "that only read. It is given the person's words, rules and picture, "
            "the acceptance list measured again, and what the kernel measures and "
            "draws (walls, shared volumes, what holds, mass, sweeps, loads, views, "
            "sections, joints at their limits); not your program, its parameters "
            "or any reason of yours. Returns its findings, each with a place, a "
            "measurement and what it rests on. They are its claims, not verified "
            "here; `done` does not read them. Takes minutes and tokens of this "
            f"run's budget; at most {MAX_PER_RUN} a run. No arguments."),
        "input_schema": {"type": "object", "properties": {}},
    }


def _report_tool() -> dict:
    text = {"type": "string"}
    return {
        "name": "report",
        "description": "Your findings. Call once, last.",
        "input_schema": {"type": "object", "properties": {
            "findings": {"type": "array", "items": {"type": "object", "properties": {
                "where": {**text, "description": "Bodies, faces, coordinates or a joint."},
                "finding": {**text, "description": "What is wrong."},
                "measured": {**text, "description": ("A number with its unit from a "
                                                     "result, or what a named picture "
                                                     "shows.")},
                "basis": {**text, "description": ("The request line, list item, "
                                                  "measurement or picture it rests on.")}}}},
            "summary": {**text, "description": "What you looked at."}},
            "required": ["findings"]},
    }


def _words(value) -> str:
    return " ".join(str("" if value is None else value).split())


def findings_of(raw) -> list[dict]:
    """Every finding *raw* holds, as {where, finding, measured, basis}. Nothing
    is dropped for its shape: a bare sentence is a finding with only `finding`,
    and a key of the reviewer's own is kept with it."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
    if raw in (None, ""):
        return []
    out = []
    for item in raw if isinstance(raw, list) else [raw]:
        if isinstance(item, dict):
            found = {k: _words(item.get(k)) for k in FIELDS}
            extra = {k: v for k, v in item.items() if k not in FIELDS and v}
            if extra:
                found["finding"] = _words(f"{found['finding']} "
                                          f"{json.dumps(extra, default=str)}")
        else:
            found = {**{k: "" for k in FIELDS}, "finding": _words(item)}
        if any(found.values()):
            out.append(found)
    return out


class _Reviewer(delegate._Worker):
    """The worker whose job is the review."""

    def __init__(self, task, run, model_, deadline, source_design, *, folder,
                 asked, image=None, image_words: str = ""):
        super().__init__(task, run, model_, deadline, source_design)
        self.folder, self.asked = folder, asked
        self.image, self.image_words = image, image_words
        self.packet = None
        self.pictures: list = []        # drawn by the call being answered
        self.drawn = 0
        self.unstructured = False

    # the loop's questions ---------------------------------------------------

    def limits(self):
        return MAX_TURNS, SECONDS

    def instructions(self):
        return SYSTEM

    def nudge(self, turns_left):
        if turns_left == 1 and self.reported is None:
            return "One turn is left: call `report` now with what you have."
        return ""

    def silent(self, said):
        """Its words are kept when it ends without `report`."""
        if not (said.text or "").strip():
            super().silent(said)
        self.reported = {"summary": said.text, "findings": []}
        self.unstructured = True

    def tool_result(self, call, text, bad):
        import one_agent    # one_agent imports this module
        block = AC.tool_result(call.id, one_agent.fit(text, ANSWER_CHARS), bad)
        images = [b for b in (AC.image_block(p) for p in self.pictures) if b]
        self.pictures = []
        if images:
            block["content"] = images + [{"type": "text", "text": block["content"]}]
        return block

    # the copy ----------------------------------------------------------------

    @contextlib.contextmanager
    def on_copy(self):
        """This thread's bridge requests go to the fork inside the block."""
        with llm.scoped_design(), kernel_client.using(self.member):
            llm.use_design(self.name)
            yield

    def start(self, pool) -> list:
        self.fork(pool)
        folder = runtime._project_folder
        library = parts_library.library(folder)
        with self.on_copy():
            try:
                packet = review_packet.build(
                    self.folder, "the design", self.read_state(), self.asked,
                    llm.measure, review_packet.kernel_render,
                    lookup=lambda lid: library.entries.get(lid), sources=library.sources)
            except ValueError as exc:
                raise delegate._Stop(str(exc)) from None
        self.packet = packet
        content: list = []
        picture = AC.image_block(self.image) if self.image else None
        if picture is not None:
            content += [{"type": "text", "text": self.image_words}, picture]
        content.append({"type": "text", "text": packet.text})
        for shot in packet.pictures:
            block = AC.image_block(shot.path)
            if block is not None:
                content += [{"type": "text", "text": f"{shot.file}: {shot.caption}"}, block]
        # the packet is sent again with every turn: cache it
        content[-1] = {**content[-1], "cache_control": {"type": "ephemeral"}}
        # making the packet is the kernel's time, not the reviewer's
        self.deadline = time.monotonic() + SECONDS
        return content

    # tools -------------------------------------------------------------------

    def tools(self):
        import one_agent
        shared = {t["name"]: t for t in one_agent.core_tools()}
        render = RENDER["description"].replace(" (kept under `build/` in the project)", "")
        return [
            {"name": "state", "description": "The copy as measured: bodies with sizes, "
             "volumes and faces, parts and joints.",
             "input_schema": {"type": "object", "properties": {}}},
            {"name": "check", "description": "What `check` finds on the copy (pieces, "
             "shared volumes, thinnest walls) and what holds, with nothing stated.",
             "input_schema": {"type": "object", "properties": {}}},
            shared["measure"], shared["simulate"], shared["part"],
            {"name": "render", "description": render,
             "input_schema": RENDER["inputSchema"]},
            _report_tool()]

    def handle(self, call):
        name, args = call.name, call.input or {}
        if name == "report":
            return self.report(args)
        reader = {"state": self.see_state, "check": self.see_check,
                  "measure": self.see_measure, "simulate": self.see_simulate,
                  "part": self.see_part, "render": self.see_render}.get(name)
        if reader is None:
            return f"There is no tool `{name}` in a review.", True
        try:
            with self.on_copy():
                text, bad = reader(args)
        except (llm.PipelineCancelled, delegate._Stop):
            raise
        except Exception as exc:    # noqa: BLE001 — a tool's bug is the model's result
            return f"{name} failed: {type(exc).__name__}: {delegate._oneline(exc)}", True
        if not bad and name in ("measure", "simulate", "check", "render"):
            asked = json.dumps(args, sort_keys=True, default=str) if args else ""
            self.taken.append(f"{name} {asked}".strip()
                              + f" -> {_words(text)[:160]}")
        return text, bad

    def see_state(self, _args):
        state = {k: v for k, v in self.read_state().items()
                 if k not in ("parameters", "timeline", "sketches")}   # the builder's
        return llm.format_state_for_prompt(state), False

    def see_check(self, _args):
        return "\n".join(review_packet.check_lines(self.read_state(), llm.measure)), False

    def see_measure(self, args):
        import one_agent
        return one_agent.measure_answer(args)

    def see_simulate(self, args):
        import one_agent
        return one_agent.simulate_answer(args)

    def see_part(self, args):
        import one_agent
        return one_agent.part_answer(args)

    def see_render(self, args):
        views, options, problem = render_request(args)
        if problem:
            return problem, True
        self.drawn += 1
        paths = {v: self.folder / f"asked-{self.drawn:02d}-{v}.png" for v in views}
        reply = review_packet.kernel_render(paths, options or {})
        made = [paths[v] for v in views if paths[v].exists()]
        if not made:
            return (f"Nothing was drawn: "
                    f"{delegate._oneline(reply.get('error') or 'no picture')}"), True
        self.pictures = made
        return "Drawn: " + "; ".join(drawn_words(views, options, reply.get("drawn"))), False

    # result -------------------------------------------------------------------

    def finish(self):
        rep, res = self.reported or {}, self.result
        res.summary = _words(rep.get("summary"))
        res.findings = findings_of(rep.get("findings"))
        res.taken = list(self.taken)


def asked_of(run) -> review_packet.Asked:
    """What the design was asked to be, from the turn: the person's words and
    rules and the acceptance list. Nothing the agent said or reasoned."""
    ctx = run.ctx
    brief = str(ctx.brief or "").strip()
    later: list = []
    for turn in getattr(run, "history", None) or []:
        later.append(str(turn.get("user") or "").strip())
    later.append(str(ctx.instruction or "").strip())
    later = [t for i, t in enumerate(later) if t and t != brief and t not in later[:i]]
    return review_packet.Asked(request=brief, later=later,
                               rules=runtime._rules_block().strip(),
                               items=list(run.items))


def render(result, who: str, folder, unstructured: bool = False,
           built: bool = True) -> str:
    """What the lead reads of one review."""
    head = f"({who}, {result.turns} turn(s), {result.seconds:.0f} s)"
    kept = f"\nPacket and pictures: {folder}" if built else ""
    if result.failure:
        return (f"The review FAILED {head}: {result.failure}. It reported no finding, "
                f"which says nothing about the design.{kept}\nYour part has not changed.")
    found = result.findings
    lines = [f"A review of the part as it stands, by a reader that did not build it {head}. "
             "It had the person's words, the acceptance list and what the kernel measures "
             "and draws, on a copy; not your program or any reason of yours. Each finding "
             "is its claim: nothing here verified it. `done` does not read them."]
    if unstructured:
        lines.append("It ended without `report`; its words, which are not in findings:")
        lines.append(delegate._clip(result.summary, RESULT_CHARS // 2))
    else:
        lines.append(f"{len(found)} finding(s):")
    # every finding is shown; a long list shortens each field instead
    room = max(60, min(500, (RESULT_CHARS - 3500) // (4 * max(1, len(found)))))
    for n, f in enumerate(found, 1):
        for i, key in enumerate(FIELDS):
            value = f[key] if len(f[key]) <= room else f[key][:room] + "..."
            lines.append(f"{f'{n}.' if i == 0 else '  '} {_LABELS[key]}: "
                         f"{value or '(not given)'}")
    if result.summary and not unstructured:
        lines.append(f"What it says it looked at: {delegate._clip(result.summary, 600)}")
    if result.taken:
        shown = result.taken[-_SHOWN_TAKEN:]
        lines.append(f"Measured and drawn by it after reading the packet "
                     f"({len(result.taken)} call(s)"
                     + (f", the last {len(shown)}" if len(shown) < len(result.taken) else "")
                     + "):")
        lines += [f"- {t}" for t in shown]
    else:
        lines.append("It made no measurement or picture of its own beyond the packet's.")
    text = "\n".join(lines)
    tail = f"{kept}\nYour part has not changed."
    if len(text) + len(tail) > RESULT_CHARS:
        text = text[:RESULT_CHARS - len(tail) - 20] + "\n... (cut here)"
    return text + tail


def handle(run, args: dict) -> tuple[str, bool]:
    """The lead's `review` call. Returns `(text, is_error)`. The lead waits."""
    if not enabled():
        return "`review` is not available in this run.", True
    done = getattr(run, "reviews", 0)
    if done >= MAX_PER_RUN:
        return f"This run has had {MAX_PER_RUN} reviews, which is all it gets.", True
    run.ctx.refresh_state()
    if not (run.ctx.state or {}).get("bodies"):
        return "There is nothing to review: the design has no body.", True
    number = done + 1
    folder = run.run.run_dir / f"review-{number}"
    sess, image, image_words = run.sess, None, ""
    if getattr(sess, "reference_image", None):
        import one_agent
        image, image_words = sess.reference_image, one_agent.image_note(sess)
    made: list = []

    def make(*job):
        made.append(_Reviewer(*job, folder=folder, asked=asked_of(run), image=image,
                              image_words=image_words))
        return made[0]

    who = model()
    llm.note_progress("review: a second reader is looking at a copy of the part")
    result = delegate.run_worker(
        delegate.Task(number, KIND, "design review"), run, run.pl, llm._get_client(),
        who, delegate.pool(), make=make)
    worker = made[0] if made else None
    if result.turns:
        run.reviews = number          # a review that never ran is not counted
        if not run.ctx.worker_model:
            run.ctx.worker_model = who
    for request, response in result.log:
        run.run.log(f"{ledger.WORKER_AGENT_PREFIX}{KIND}", request, response)
    text = render(result, who, folder, bool(worker and worker.unstructured),
                  built=bool(worker and worker.packet))
    return text, bool(result.failure)
