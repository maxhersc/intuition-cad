"""The one agent: a scripted model driving the real harness.

The model is a scripted stand-in AT THE SDK BOUNDARY and the CAD bridge is
faked (`run_script_in_fusion`, `get_fusion_state`), as in `test_lead`. What is
asserted is what the HARNESS did with each tool call, because that is what the
agent runtime owns: that every catalog action is a typed tool, that an action
becomes a script and a recipe entry with a derived plan step, that a refused or
failed call changes nothing and is handed back as an error result, that the
assistant turn is replayed whole, that `done` reports open findings instead of
hiding them, that the run is a metered one with a ledger row of condition B and
the model, and that `rewind` goes through the existing replay. **No live
Anthropic run has been made**; this proves the loop, not the model.
"""

import json
import os
import re
import types

from _harness import check, report, section

import design_checks
import fusion_actions
import ledger
import llm
import one_agent
import pipeline
import providers

CLOUD = llm.CLOUD
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
os.environ["AI_CAD_AGENT"] = "one"


def block(**kw):
    return types.SimpleNamespace(**kw)


def reply(*calls, text="", stop="tool_use"):
    content = [block(type="thinking", thinking="", signature="s")]
    if text:
        content.append(block(type="text", text=text))
    for i, (name, args) in enumerate(calls):
        content.append(block(type="tool_use", id=f"id{i}_{name}", name=name, input=args))
    return types.SimpleNamespace(
        content=content, stop_reason=stop,
        usage=types.SimpleNamespace(input_tokens=100, output_tokens=20,
                                    cache_read_input_tokens=0,
                                    cache_creation_input_tokens=0))


class FakeStream:
    def __init__(self, msg): self.msg = msg
    def __enter__(self): return self
    def __exit__(self, *e): return False
    def get_final_message(self): return self.msg


class FakeClient:
    def __init__(self, *replies):
        self.requests, self.replies = [], list(replies)
        self.messages = types.SimpleNamespace(stream=self._stream)

    def _stream(self, **kw):
        # Snapshot: the message list is mutated after the call returns.
        self.requests.append({**kw, "messages": json.loads(json.dumps(
            kw["messages"], default=lambda o: {"type": getattr(o, "type", "?")}))})
        if not self.replies:
            raise SystemExit("the scripted model ran out of answers")
        return FakeStream(self.replies.pop(0))


STATE0 = {"design_name": "T", "bodies": [], "sketches": [], "parameters": [],
          "timeline": []}
LIVE = {"state": STATE0}
SCRIPTS: list[str] = []
FAIL_NEXT = {"on": False}


def body_state(n):
    return {"design_name": "T", "parameters": [], "sketches": [],
            "bodies": [{"name": "Box", "volume_cm3": 10.0, "is_solid": True,
                        "face_count": 6, "edge_count": 12, "bbox_fill": 1.0,
                        "base_footprint_mm2": 400.0,
                        "bounding_box_mm": {"min": [0, 0, 0], "max": [20, 20, 25]}}],
            "timeline": [{"index": i, "name": f"F{i}", "entity_type": "X"}
                         for i in range(n)]}


def fake_script(script):
    SCRIPTS.append(script)
    if FAIL_NEXT["on"]:
        FAIL_NEXT["on"] = False
        return {"status": "failure", "stdout": "", "error": "boom: nothing cut",
                "state": LIVE["state"]}
    n = len(LIVE["state"].get("timeline") or []) + 1
    LIVE["state"] = body_state(n)
    return {"status": "success", "stdout": "ok", "error": None,
            "render_updated": False, "state": LIVE["state"]}


pipeline.ensure_fusion_ready = lambda: None
pipeline.check_addin_current = lambda: None
pipeline.start_in_clean_document = lambda ctx: ""
pipeline.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
pipeline.run_script_in_fusion = fake_script
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "make it 20 mm"
pipeline.review_image = lambda *a, **k: None
pipeline.sync_session = lambda sess: None


def run(*replies, user="make a box", sess_id="oa", history=None):
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
    client = FakeClient(*replies)
    llm._client = client
    SCRIPTS.clear()
    LIVE["state"] = STATE0
    sess = pipeline.get_session(sess_id)
    result = one_agent.turn(pipeline, user, history or [], sess)
    return result, client, sess


BOX = ("extrude_rectangle", {"body_name": "Box", "length_mm": 20, "width_mm": 20,
                             "height_mm": 25, "why": "the block"})

try:
    # ═══════════════════════════════════════════════════════════════════════
    section("every catalog action is a typed tool, and the list is stable")
    # ═══════════════════════════════════════════════════════════════════════
    tl = one_agent.tools()
    names = [t["name"] for t in tl]
    core = {"state", "check", "rewind", "ask_user", "done"}
    check("the core tools are the ones the brief names", core <= set(names))
    check("every available catalog action is a tool",
          {a.id for a in fusion_actions.available()} <= set(names))
    check("tool names are unique and valid for the API",
          len(names) == len(set(names))
          and all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", n) for n in names))
    check("the list is identical on every call (a stable cached prefix)",
          json.dumps(one_agent.tools(), sort_keys=True) == json.dumps(tl, sort_keys=True))
    box = next(t for t in tl if t["name"] == "extrude_rectangle")
    check("a catalog tool carries its slots as a schema with the required ones",
          "length_mm" in box["input_schema"]["properties"]
          and "length_mm" in box["input_schema"]["required"]
          and "why" in box["input_schema"]["properties"]
          and "why" not in box["input_schema"]["required"])
    check("a length slot takes a number or a parameter's name",
          set(box["input_schema"]["properties"]["length_mm"]["type"]) == {"number", "string"})
    check("rewind carries the protocol it is written against",
          "HOW TO WRITE A REWIND" in next(t for t in tl if t["name"] == "rewind")["description"])

    # ═══════════════════════════════════════════════════════════════════════
    section("a build: action, check, done")
    # ═══════════════════════════════════════════════════════════════════════
    result, client, sess = run(
        reply(("state", {}), BOX),
        reply(("check", {})),
        reply(("done", {"summary": "A 20 x 20 x 25 box."})),
        sess_id="oa-build")
    check("the turn is a run with the agent's summary",
          result.kind == "run" and result.text.startswith("A 20 x 20 x 25 box."),
          f"{result.kind}: {result.text}")
    check("the action reached the bridge once, as a rendered script",
          len(SCRIPTS) == 1 and "Box" in SCRIPTS[0], str(len(SCRIPTS)))
    check("it is in the session's recipe with a derived plan step",
          [e["action"] for e in sess.recipe] == ["extrude_rectangle"]
          and sess.recipe[0]["plan_step"] == 1
          and sess.plan["steps"] == ["[extrude_rectangle] the block"], str(sess.plan))
    check("the session ended completed, so rewind and the app can use it",
          sess.ended == "completed", sess.ended)
    sent = client.requests
    check("three model calls, on the active model, with the tools and system prompt",
          len(sent) == 3 and all(r["model"] == llm.MODEL for r in sent)
          and sent[0]["system"][0]["text"] == one_agent.SYSTEM
          and len(sent[0]["tools"]) == len(tl))
    second = sent[1]["messages"]
    check("the assistant turn is replayed after the first call, tool results answer it",
          second[1]["role"] == "assistant" and second[2]["role"] == "user"
          and [b["type"] for b in second[2]["content"]] == ["tool_result", "tool_result"]
          and second[2]["content"][0]["tool_use_id"] == "id0_state")
    check("a thinking block is in the replayed assistant content, first",
          second[1]["content"][0]["type"] == "thinking")
    check("the message list only grows between calls",
          len(sent[0]["messages"]) == 1 and len(sent[1]["messages"]) == 3
          and len(sent[2]["messages"]) == 5)
    check("the first user turn carries the words",
          "make a box" in sent[0]["messages"][0]["content"][-1]["text"])
    rows = ledger.read(llm.LOG_DIR)
    last = rows[-1] if rows else None
    check("the ledger row records condition B and the model",
          last is not None and last.config.get("condition") == "B"
          and last.config.get("model") == "claude-sonnet-5-5"
          and last.config.get("provider") == "anthropic",
          str(last.config if last else None))
    check("  ...and the action count",
          last is not None and last.actions == 1 and last.scripts == 1,
          str((last.actions, last.scripts) if last else None))

    # ═══════════════════════════════════════════════════════════════════════
    section("refusals and failures change nothing and go back as errors")
    # ═══════════════════════════════════════════════════════════════════════
    FAIL_NEXT["on"] = False
    result, client, sess = run(
        reply(("extrude_rectangle", {"body_name": "Box"})),                 # slots missing
        reply(("no_such_action", {})),                                      # unknown tool
        reply(BOX),
        reply(("done", {"summary": "ok"})),
        sess_id="oa-refuse")
    msgs = client.requests[-1]["messages"]
    results = [b for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
               for b in m["content"] if b.get("type") == "tool_result"]
    check("a call with missing slots is a refusal result, not an exception",
          results[0].get("is_error") is True and "REFUSED" in results[0]["content"],
          str(results[0]))
    check("an unknown tool name is an error result",
          results[1].get("is_error") is True and "no tool" in results[1]["content"])
    check("neither reached the CAD", len(SCRIPTS) == 1)

    FAIL_NEXT["on"] = True
    result, client, sess = run(reply(BOX), reply(BOX), reply(("done", {"summary": "x"})),
                               sess_id="oa-fail")
    msgs = client.requests[-1]["messages"]
    results = [b for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
               for b in m["content"] if b.get("type") == "tool_result"]
    check("a script that fails at the CAD is an error result naming the error",
          results[0].get("is_error") is True and "boom" in results[0]["content"])
    check("  ...and records no recipe entry (the part is unchanged)",
          len(sess.recipe) == 1, str(len(sess.recipe)))

    # ═══════════════════════════════════════════════════════════════════════
    section("done reports what is open; a reply with no tool is a chat answer")
    # ═══════════════════════════════════════════════════════════════════════
    result, client, sess = run(reply(("done", {"summary": "nothing"})),
                               sess_id="oa-empty")
    check("done on an empty design says nothing was built",
          "Nothing was built" in result.text, result.text)
    result, client, sess = run(reply(text="A 3 mm wall is typical.", stop="end_turn"),
                               user="how thick should a wall be?", sess_id="oa-chat")
    check("an answer with no tool call is a chat reply, with no recipe",
          result.kind == "chat" and "3 mm" in result.text and not sess.recipe,
          f"{result.kind}: {result.text}")

    # ═══════════════════════════════════════════════════════════════════════
    section("the harness's guards still stand under the agent")
    # ═══════════════════════════════════════════════════════════════════════
    real_findings = design_checks.check_geometry
    design_checks.check_geometry = lambda *a, **k: [
        design_checks.Finding("D5", "the wall is 0.4 mm", blocking=True)]
    try:
        result, client, sess = run(reply(BOX), reply(("done", {"summary": "finished"})),
                                   sess_id="oa-open")
    finally:
        design_checks.check_geometry = real_findings
    check("done reports a blocking finding that is still open instead of hiding it",
          "1 blocking finding(s) still open" in result.text and "0.4 mm" in result.text,
          result.text)

    real_pre = llm.check_script
    llm.check_script = lambda script: "SyntaxError at line 1"
    try:
        result, client, sess = run(reply(BOX), reply(("done", {"summary": "x"})),
                                   sess_id="oa-pre")
    finally:
        llm.check_script = real_pre
    res = client.requests[-1]["messages"][-1]["content"][0]
    check("a script the preflight rejects never reaches the CAD",
          not SCRIPTS and res.get("is_error") is True and "SyntaxError" in res["content"],
          str(res))

    result, client, sess = run(reply(BOX, stop="max_tokens"),
                               reply(("done", {"summary": "x"})), sess_id="oa-cut")
    res = client.requests[-1]["messages"][-1]["content"][0]
    check("a tool call cut off at max_tokens is not run",
          not SCRIPTS and res.get("is_error") is True and "cut off" in res["content"],
          str(res))

    asked = []
    real_budget = pipeline._check_budget
    pipeline._check_budget = lambda name: asked.append(name)
    try:
        run(reply(("state", {})), reply(("done", {"summary": "x"})), sess_id="oa-budget")
    finally:
        pipeline._check_budget = real_budget
    check("the budget is checked before EVERY model call",
          asked == [one_agent.AGENT, one_agent.AGENT], str(asked))

    pipeline.try_parametric_edit = lambda *a, **k: None
    taken = []
    real_lead = pipeline.lead_turn
    real_turn = one_agent.turn
    pipeline.lead_turn = lambda *a, **k: (taken.append("lead"),
                                          pipeline.LeadResult("chat", "lead"))[1]
    one_agent.turn = lambda *a, **k: (taken.append("one"),
                                      pipeline.LeadResult("chat", "one"))[1]
    try:
        pipeline.handle_input("hi", [], session="oa-sel")
        os.environ.pop("AI_CAD_AGENT")
        pipeline.handle_input("hi", [], session="oa-sel")
        os.environ["AI_CAD_AGENT"] = "one"
    finally:
        pipeline.lead_turn, one_agent.turn = real_lead, real_turn
    check("handle_input gives the turn to the agent when selected, the lead otherwise",
          taken == ["one", "lead"], str(taken))

    # ═══════════════════════════════════════════════════════════════════════
    section("rewind goes through the existing replay")
    # ═══════════════════════════════════════════════════════════════════════
    pipeline.revert_design_to = lambda marker, params, design: {
        "status": "success", "state": body_state(marker)}
    change = {"change": "number", "entry": 1, "slot": "height_mm", "to": 30}
    result, client, sess = run(
        reply(BOX), reply(("rewind", {"changes": [change]})),
        reply(("done", {"summary": "taller"})), sess_id="oa-rewind")
    msgs = client.requests[-1]["messages"]
    res = [b for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
           for b in m["content"] if b.get("type") == "tool_result"]
    check("a rewind replays the recipe with the new number, no model call for it",
          res[1].get("is_error") is not True and len(SCRIPTS) == 2
          and sess.recipe[0]["args"]["height_mm"] == 30
          and len(client.requests) == 3, f"{res[1]} scripts={len(SCRIPTS)}")
    result, client, sess = run(
        reply(("rewind", {"changes": [change]})), reply(("done", {"summary": "x"})),
        sess_id="oa-rewind-empty")
    res = client.requests[-1]["messages"][-1]["content"][0]
    check("a rewind with nothing built is refused with the reason",
          res.get("is_error") is True and "nothing built" in res["content"], str(res))
    result, client, sess = run(
        reply(BOX), reply(("rewind", {"changes": [{"change": "number", "entry": 9,
                                                   "slot": "height_mm", "to": 3}]})),
        reply(("done", {"summary": "x"})), sess_id="oa-rewind-bad")
    res = client.requests[-1]["messages"][-1]["content"][0]
    check("a change the harness cannot apply is a refusal, and the part is as it was",
          res.get("is_error") is True and "REFUSED" in res["content"]
          and sess.recipe[0]["args"]["height_mm"] == 25 and len(SCRIPTS) == 1, str(res))

    # ═══════════════════════════════════════════════════════════════════════
    section("ask_user, the call ceiling and the key")
    # ═══════════════════════════════════════════════════════════════════════
    result, client, sess = run(reply(("ask_user", {"question": "how wide?"})),
                               reply(("done", {"summary": "ok"})), sess_id="oa-ask")
    got = client.requests[1]["messages"][-1]["content"][0]
    check("the person's answer is the tool result", got["content"] == "make it 20 mm",
          str(got))
    saved = one_agent.MAX_AGENT_CALLS
    one_agent.MAX_AGENT_CALLS = 2
    try:
        result, client, sess = run(reply(("state", {})), reply(("state", {})),
                                   reply(("state", {})), sess_id="oa-cap")
    finally:
        one_agent.MAX_AGENT_CALLS = saved
    check("a run that never calls done stops at the ceiling and says so",
          len(client.requests) == 2 and "without `done`" in result.text,
          result.text)
    llm.use_provider(CLOUD)
    llm._client = None
    os.environ.pop("ANTHROPIC_API_KEY")
    try:
        one_agent.ensure_provider()
        said = ""
    except pipeline.PipelineError as exc:
        said = str(exc)
    check("selecting the agent with no key is a message naming the variable",
          "ANTHROPIC_API_KEY" in said, said)

    # ═══════════════════════════════════════════════════════════════════════
    section("the runtime is chosen by AI_CAD_AGENT, and the pipeline is the default")
    # ═══════════════════════════════════════════════════════════════════════
    os.environ.pop("AI_CAD_AGENT")
    check("unset, the condition is pipeline", ledger.condition_now() == "pipeline")
    os.environ["AI_CAD_AGENT"] = "one"
    check("with the agent selected and no condition, it is B",
          ledger.condition_now() == "B")
    os.environ["AI_CAD_CONDITION"] = "K"
    check("an explicit condition wins", ledger.condition_now() == "K")
    os.environ.pop("AI_CAD_CONDITION")
finally:
    llm.use_provider(CLOUD)
    llm._client = None
    os.environ.pop("AI_CAD_AGENT", None)

raise SystemExit(report(min_checks=39))
