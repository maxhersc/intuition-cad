"""
one_agent.py — ONE agent with native tool use (FRONTIER.md section 5, condition B).

The ten-agent pipeline decides the order of work: requirements, plan, gate,
build, review. This is the other runtime. One frontier model has the tools that
already exist and chooses its own order:

    state       the part as measured, now
    <action>    each catalog action, a typed tool (slots from `fusion_actions`)
    check       `design_checks.check_geometry` on the part as it stands
    rewind      a change as numbers on the recipe, replayed with no model
    ask_user    a question to the person
    done        end the run

What the HARNESS keeps, and the agent does not decide: the budgets (checked
before every model call, `pipeline._check_budget`), a transaction per call (an
action is one bridge request; a failure rolls the document back), the run log,
the ledger row (condition `B`, the model), cancellation, and the session — the
design is saved at the end of the turn, so a later turn, `rewind` and the Mac
app work on what this built exactly as on a pipeline build. It no longer
decides ORDER: there is no plan stage, no gate, no review loop, and a stalled
or repeated call is the model's to notice.

THE PLAN IS DERIVED, NOT WRITTEN. `rewind_edit` and `amend_refusal` need a plan
whose steps the recipe's entries point at. The agent writes none, so each
action it runs adds one step (`[action] why`) and the entry carries that step's
number. The recipe is the record; the plan is its index.

`pipeline` is passed in (`turn(pl, ...)`), never imported: under
`python pipeline.py` it is `__main__`, and importing it again would build a
second copy whose event sink nothing reads (CLAUDE.md, tui hand-off).

NOT BUILT HERE, on purpose (FRONTIER.md 6.1 / 6.2): the guarded `script` tool,
the acceptance-list contract that refuses `done`, the MCP server. `done` reports
the findings still open instead of refusing.
"""

from __future__ import annotations

import json

import anthropic_client as AC
import design_checks
import fusion_actions
import llm
import providers
import rewind_edit

AGENT = "oneAgent"

#: Model calls in one turn. A ceiling for a run that is not converging, under
#: the wall-clock and token budgets (`budget.py`), which are the real limits.
MAX_AGENT_CALLS = 80

#: Tool results are clipped: a Fusion traceback is long and its end is the part
#: that matters (`llm._condense_error` keeps the end for the same reason).
RESULT_CHARS = 1800

HISTORY_TURNS = 8

SYSTEM = """\
You are Athena's design agent: you build parametric CAD parts in millimetres, in
a CAD kernel you drive through tools. One person is talking to you; they want a
real part, correct to the numbers they gave.

HOW YOU WORK
- Read before you build: `state` returns the part as measured (bodies, sizes,
  volumes, faces, parameters). Numbers come from it, never from a picture.
- Build with the action tools. Each one is a single guarded operation: it either
  happens or it is refused and the part is unchanged, and a refusal says why.
  Copy body names exactly. Every length is mm. Give `why` (one short line) so the
  recipe reads as a plan.
- After a feature that matters, call `check`: it measures the part and lists the
  findings with numbers. A BLOCKING finding is a defect to fix, not to explain.
- To change a part that already exists, use `rewind` (numbers on the recipe, then
  a replay) rather than building a second copy.
- Ask the person (`ask_user`) only when a size you cannot choose is missing. A
  size they did not give is yours to choose; say what you chose.
- Call `done` when the part is finished, with a plain summary. Say what is not as
  asked. A part with an open blocking finding is not finished.
- Answer a question that needs no tool in plain text, with no tool call.
"""


def enabled() -> bool:
    """True when `AI_CAD_AGENT=one`."""
    return providers.agent_selected() == "one"


def ensure_provider() -> None:
    """Make the Anthropic provider the active one, and prove the client builds.

    Raises `llm.PipelineError` (with the key hint) before a run is opened, so a
    missing key is a message rather than a run that died on its first call.
    """
    if llm.ACTIVE.kind != "anthropic":
        llm.use_provider(providers.anthropic_provider())
    llm._get_client()


# ─── the tools the model is shown ───────────────────────────────────────────

_NUMERIC = ("mm", "coord", "deg", "num")
_LISTS = ("namelist", "numlist", "toothlist")


def _slot_schema(slot) -> dict:
    """A JSON schema for one slot. Loose where the harness accepts more than one
    shape: a number slot takes a parameter's NAME as well as a number (the
    recipe keeps names so a replay re-reads them), and a list slot takes an
    array or a comma-separated string."""
    kind = slot.kind
    if kind in _NUMERIC:
        schema: dict = {"type": ["number", "string"]}
    elif kind in _LISTS or kind == "points":
        schema = {"type": ["array", "string"]}
    elif kind == "enum" and slot.choices:
        schema = {"type": "string", "enum": list(slot.choices)}
    else:
        schema = {"type": "string"}
    unit = {"mm": " (mm)", "coord": " (mm, any sign)", "deg": " (degrees)"}.get(kind, "")
    note = slot.describe + unit
    if not slot.required and slot.default is not None:
        note += f" [default {slot.default}]"
    schema["description"] = note
    return schema


def action_tools() -> list[dict]:
    """One tool per catalog action, in the catalog's own (stable) order."""
    tools = []
    for action in fusion_actions.available():
        props = {s.name: _slot_schema(s) for s in action.slots}
        props["why"] = {"type": "string",
                        "description": "One short line: what this step is for."}
        text = action.purpose + (f" AFTERWARDS: {action.expect}" if action.expect else "")
        tools.append({"name": action.id, "description": text,
                      "input_schema": {
                          "type": "object", "properties": props,
                          "required": [s.name for s in action.slots if s.required]}})
    return tools


def _object(**props) -> dict:
    return {"type": "object", "properties": props}


def core_tools() -> list[dict]:
    from agents import leadAgent
    return [
        {"name": "state",
         "description": "Read the part as measured right now: bodies with sizes "
                        "and volumes, faces, parameters, the timeline.",
         "input_schema": _object()},
        {"name": "check",
         "description": "Measure the part as it stands and list the findings "
                        "with numbers. BLOCKING ones are defects.",
         "input_schema": _object()},
        {"name": "rewind",
         "description": "Change the part built so far by changing its recipe "
                        "(the numbered actions), then replay it with no model "
                        "call. All or nothing: a change that does not build "
                        "leaves the part as it was.\n" + leadAgent.REWIND_PROTOCOL,
         "input_schema": {"type": "object", "properties": {
             "changes": {"type": "array", "items": {"type": "object"},
                         "description": "At most 6 changes; see the protocol."}},
             "required": ["changes"]}},
        {"name": "ask_user",
         "description": "Ask the person one question and wait for the answer.",
         "input_schema": {"type": "object", "properties": {
             "question": {"type": "string"}}, "required": ["question"]}},
        {"name": "done",
         "description": "End the run. State plainly what was built and anything "
                        "that is not as asked.",
         "input_schema": {"type": "object", "properties": {
             "summary": {"type": "string"}}, "required": ["summary"]}},
    ]


def tools() -> list[dict]:
    """The whole tool list. Deterministic, so the cached prefix is stable."""
    return core_tools() + action_tools()


# ─── the run ────────────────────────────────────────────────────────────────

def _clip(text, n: int = RESULT_CHARS) -> str:
    text = str(text or "")
    return text if len(text) <= n else "…" + text[-(n - 1):]


def _pairs(args: dict) -> list[tuple[str, float]]:
    """(name, value_mm) from a `user_parameters` call's slots."""
    def items(v):
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        return list(v) if isinstance(v, (list, tuple)) else []
    out = []
    for name, value in zip(items(args.get("names")), items(args.get("values_mm"))):
        try:
            out.append((str(name), float(value)))
        except (TypeError, ValueError):
            continue
    return out


class _Run:
    """What one turn holds: the pipeline module, the context and the counters."""

    def __init__(self, pl, ctx, run, sess):
        self.pl, self.ctx, self.run, self.sess = pl, ctx, run, sess
        self.calls = self.actions = self.failures = 0
        self.summary = ""
        self.finished = False
        if ctx.plan is None:
            ctx.plan = {"parameters": [], "steps": [], "design_intent": {}}
        ctx.plan.setdefault("parameters", [])
        ctx.plan.setdefault("steps", [])

    # each handler returns (text, is_error)

    def state(self, _args):
        self.ctx.refresh_state()
        return self.ctx.state_text, False

    def check(self, _args):
        self.ctx.refresh_state()
        found = design_checks.check_geometry(self.ctx.plan, self.ctx.state,
                                             self.ctx.requirements)
        lines = [f"{'BLOCKING' if f.blocking else 'note'} {f.code}: {f.text}"
                 for f in found]
        head = llm.state_digest(self.ctx.state)
        return (head + "\n" + ("\n".join(lines) if lines else
                               "No findings: nothing the checks can measure objects."),
                False)

    def ask_user(self, args):
        question = str(args.get("question") or "").strip()
        if not question:
            return "ask_user needs a `question`.", True
        return self.pl.ask_user(question), False

    def done(self, args):
        said = str(args.get("summary") or "").strip() or "Done."
        self.ctx.refresh_state()
        open_ = [f"{f.code}: {f.text}" for f in design_checks.check_geometry(
            self.ctx.plan, self.ctx.state, self.ctx.requirements) if f.blocking]
        if open_:
            said += (f" {len(open_)} blocking finding(s) still open: "
                     + "; ".join(_clip(t, 160) for t in open_[:3]))
        if not self.ctx.recipe:
            said += " (Nothing was built.)"
        self.summary, self.finished = said, True
        return "Run ended.", False

    def rewind(self, args):
        pl, ctx = self.pl, self.ctx
        changes = args.get("changes")
        if not ctx.recipe:
            return "There is nothing built to rewind: build with the actions.", True
        rewound = rewind_edit.apply(ctx.recipe, ctx.plan, changes)
        if isinstance(rewound, str):
            return (f"REFUSED: {rewound} Keep every change that was right and "
                    f"fix only what this names."), True
        base_plan = json.loads(json.dumps(ctx.plan))
        base_recipe = [dict(e) for e in ctx.recipe]
        ok, why = pl.build_rewind(ctx, base_plan, base_recipe, rewound)
        if not ok:
            return f"DID NOT BUILD: {why}", True
        self.actions += len(rewound.changed)
        return ("Changed the part: " + "; ".join(rewound.lines[:6])
                + ". " + llm.state_digest(ctx.state)), False

    def action(self, action_id, args):
        pl, ctx = self.pl, self.ctx
        action = fusion_actions.get(action_id)
        slots = {k: v for k, v in args.items() if k != "why"}
        why = " ".join(str(args.get("why") or "").split())
        args = pl._resolve_slot_names(
            action, fusion_actions.normalise_args(action, dict(slots)), ctx)
        try:
            script = fusion_actions.render(action, args)
        except fusion_actions.ActionError as exc:
            return f"REFUSED: {exc}", True
        script, _ = llm.normalise_script(script)
        problem = llm.check_script(script)
        if problem:
            return f"REFUSED before the CAD: {problem}", True
        pl.emit("tool", agent="geometryAgent", tool="run_action", step=self.calls)
        pl.emit("script", agent="geometryAgent", code=script)
        before_len = llm.timeline_len(ctx.state)
        before_params = pl._param_names(ctx.state)
        response = pl.run_script_in_fusion(script)
        status = response.get("status", "failure")
        ctx.state = response.get("state") or ctx.state
        ctx.state_text = llm.format_state_for_prompt(ctx.state)
        error = response.get("error")
        pl.emit("script_result", ok=status == "success",
                stdout=response.get("stdout", ""), error=error)
        pl.emit("state", state=ctx.state, state_text=ctx.state_text)
        if response.get("render_updated"):
            pl.emit("render")
        self.run.log(AGENT, {"tool": "action", "action": action_id,
                             "args": slots, "why": why},
                     {**response, "script": script})
        if status != "success":
            self.failures += 1
            return (f"FAILED, and the part is unchanged: {_clip(error)}"), True
        self.actions += 1
        steps = ctx.plan["steps"]
        steps.append(f"[{action_id}] {why or action.purpose}")
        number = len(steps)
        seq = ctx.build_seq
        ctx.build_seq += 1
        ctx.recipe.append({"seq": seq, "action": action_id,
                           "args": pl._recipe_args(action_id, slots),
                           "timeline_before": before_len,
                           "params_before": before_params, "plan_step": number})
        if before_len is not None:
            ctx.rewind_points[number] = (before_len, before_params, seq)
        if action_id == "user_parameters":
            known = {p.get("name"): p for p in ctx.plan["parameters"]}
            for name, value in _pairs(slots):
                if name in known:
                    known[name]["value_mm"] = value
                else:
                    ctx.plan["parameters"].append(
                        {"name": name, "value_mm": value, "description": ""})
        out = _clip(response.get("stdout") or "ok", 600)
        return f"OK. {out}\n{llm.state_digest(ctx.state)}", False

    def dispatch(self, call):
        handler = {"state": self.state, "check": self.check,
                   "rewind": self.rewind, "ask_user": self.ask_user,
                   "done": self.done}.get(call.name)
        try:
            if handler is not None:
                return handler(call.input)
            if fusion_actions.get(call.name) is not None:
                return self.action(call.name, call.input)
        except (llm.PipelineCancelled, llm.PipelineError):
            raise
        except Exception as exc:    # noqa: BLE001 — a tool's bug is the model's result
            return f"{call.name} failed: {type(exc).__name__}: {exc}", True
        return f"There is no tool `{call.name}`.", True


def _context_text(pl, user_input, history, sess) -> str:
    """The volatile part of the first message: the part now, and the words."""
    parts = []
    if sess.recipe:
        parts.append("THE PART SO FAR (the actions that built it; `rewind` "
                     "names them by these numbers):\n" + rewind_edit.numbered(sess.recipe))
    else:
        parts.append("NOTHING IS BUILT YET.")
    faces = pl._lead_faces_block(sess)
    if faces:
        parts.append(faces)
    if history:
        parts.append("CONVERSATION SO FAR:\n" + "\n".join(
            f"User: {t.get('user', '')}\nAssistant: {t.get('assistant', '')}"
            for t in history[-HISTORY_TURNS:]))
    parts.append("USER:\n" + user_input)
    return "\n\n".join(parts)


def turn(pl, user_input: str, history: list, sess, reference_image=None):
    """One user turn handled by the one agent. Returns a `pl.LeadResult`.

    Every turn runs inside `_metered_run`: the add-in check, the log, the budget,
    the outcome on every exit and the ledger row are the harness's, exactly as
    for a pipeline run. A new design starts in a clean document; a change is
    built onto the open part.
    """
    ensure_provider()
    before = (sess.sync, sess.plan)
    pl.sync_session(sess)
    if (sess.sync, sess.plan) != before:
        pl._save_between_runs(sess)
    pl._heal_recipe_labels(sess)

    new_design = not sess.recipe
    if new_design:
        kind = sess.image_kind
        sess.start_new_design(user_input)
        ctx = pl.PipelineContext(brief=user_input, reference_image=reference_image,
                                 image_kind=kind, notes=sess.pending_notes())
    else:
        ctx = pl._context_from_session(sess, sess.brief or user_input,
                                       reference_image)
    ctx.entry, ctx.instruction = "geometry", "" if new_design else user_input

    with pl._metered_run(ctx.brief, reference_image, session=sess, ctx=ctx,
                         clean_document=new_design) as run:
        state = _Run(pl, ctx, run, sess)
        ctx.stage = pl.STAGES[4]
        pl.emit("stage", label="Working on the part", agent="geometryAgent")
        reply = _loop(pl, state, user_input, history, sess, reference_image)
        ctx.stage = pl.STAGES[7]
        ctx.attempts.append(pl.BuildOutcome(
            phase="geometry", ended="done" if state.finished else "cap",
            summary=state.summary, steps_used=state.calls,
            scripts_run=state.actions + state.failures,
            failures=state.failures, actions_run=state.actions))
        ctx.build_outcome = ctx.attempts[-1]
        ctx.refresh_state()
        run.summary = state.summary or reply
    if not state.actions and not state.finished:
        return pl.LeadResult("chat", run.summary, tool="chat")
    return pl.LeadResult("run", run.summary, tool="one_agent")


def _loop(pl, state, user_input, history, sess, reference_image) -> str:
    """The model/tool loop. Returns the last plain text the model said."""
    client = llm._get_client()
    content: list = []
    block = AC.image_block(reference_image) if reference_image else None
    if block is not None:
        content.append(block)
    content.append({"type": "text",
                    "text": _context_text(pl, user_input, history, sess)})
    messages: list = [{"role": "user", "content": content}]
    tool_list = tools()
    said = ""
    while state.calls < MAX_AGENT_CALLS and not state.finished:
        llm.raise_if_cancelled()
        pl._check_budget(AGENT)
        state.calls += 1
        with llm.usage_scope(AGENT):
            message = llm.call_with_gateway_retry(
                lambda: AC.create(client, llm.MODEL, SYSTEM, tool_list, messages),
                what="agent call")
            llm.note_usage(message)
        turn_ = AC.read(message)
        state.run.log(AGENT, {"call": state.calls, "model": llm.MODEL},
                      {"stop_reason": turn_.stop_reason,
                       "content": AC.block_dicts(turn_.content),
                       "tokens": {"in": turn_.input_tokens, "out": turn_.output_tokens,
                                  "cache_read": turn_.cache_read,
                                  "cache_write": turn_.cache_write}})
        if turn_.text:
            said = turn_.text
            pl.emit("thought", text=turn_.text)
        if turn_.stop_reason == "refusal":
            raise llm.PipelineError(f"`{llm.MODEL}` declined the request")
        # The assistant turn goes back WHOLE (thinking blocks included) and the
        # list is only ever appended to.
        messages.append({"role": "assistant", "content": turn_.content})
        if not turn_.calls:
            return said
        results = []
        for call in turn_.calls:
            if turn_.stop_reason == "max_tokens":
                text, bad = ("Your answer was cut off before this call finished; "
                             "send it again, smaller.", True)
            else:
                text, bad = state.dispatch(call)
            results.append(AC.tool_result(call.id, _clip(text), bad))
        messages.append({"role": "user", "content": results})
    if not state.finished:
        state.summary = (f"Stopped after {state.calls} model call(s) without "
                         f"`done`; the part is as it stands.")
    return said
