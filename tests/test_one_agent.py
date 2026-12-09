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
from pathlib import Path
import os
import re
import shutil
import tempfile

from _harness import check, report, section
from _scripted_model import FakeClient, block, reply  # noqa: F401

import design_checks
import fusion_actions
import guarded_script
import ledger
import llm
import acceptance
import one_agent
import pipeline
import providers
import runtime

CLOUD = llm.CLOUD
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
os.environ["AI_CAD_AGENT"] = "one"
# This module tests the TYPED authoring mode (the catalog as tools); the
# default since 2026-11-27, `program`, is tested in test_program_recipe.py.
os.environ["AI_CAD_AUTHORING"] = "actions"
os.environ.pop("AI_CAD_DELEGATE", None)     # B, not B2
# `held` (does the design hold together) is the kernel's measurement, tested on
# real geometry in test_kernel_held and the loop of test_kernel_one_agent; the
# fake CAD here has none, so the gate is off and only its switch is checked.
os.environ["AI_CAD_HELD"] = "0"
# What `check` measures unasked (overlap, walls) is the kernel's too, tested in
# test_measured_facts and test_kernel_measured_facts; off here so the counts of
# kernel calls below are the acceptance list's alone.
os.environ["AI_CAD_FACTS"] = "0"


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
        return {"status": "failure", "stdout": "",
                "error": FAIL_NEXT.pop("error", "boom: nothing cut"),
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
#: The acceptance list `done` is held to (MAX-44): the box is 25 mm tall.
ACC = ("accept", {"items": [{"id": "height", "says": "a box 25 mm tall",
                             "kind": "size", "axis": "z", "mm": 25, "tol_mm": 0.5}]})

try:
    # ═══════════════════════════════════════════════════════════════════════
    section("every catalog action is a typed tool, and the list is stable")
    # ═══════════════════════════════════════════════════════════════════════
    tl = one_agent.tools()
    names = [t["name"] for t in tl]
    core = {"state", "accept", "check", "rewind", "ask_user", "done"}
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
        reply(("state", {}), ACC, BOX),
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
          and [b["type"] for b in second[2]["content"]] == ["tool_result"] * 3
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
        reply(ACC, BOX),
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
    result, client, sess = run(reply(BOX), reply(ACC, BOX), reply(("done", {"summary": "x"})),
                               sess_id="oa-fail")
    msgs = client.requests[-1]["messages"]
    results = [b for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
               for b in m["content"] if b.get("type") == "tool_result"]
    check("a script that fails at the CAD is an error result naming the error",
          results[0].get("is_error") is True and "boom" in results[0]["content"])
    check("  ...and records no recipe entry (the part is unchanged)",
          len(sess.recipe) == 1, str(len(sess.recipe)))

    # FULL_ANSWERS.md §1: an operation's handler answers with the WHOLE error and
    # everything printed; the app's loop is the caller that sizes them.
    long_error = "START-OF-TRACEBACK\n" + "frame line\n" * 600 + "ValueError: the end"
    whole = one_agent._failed("FAILED, and the part is unchanged: ", long_error)
    check("a failed operation's handler text holds the WHOLE error, start and end",
          whole == "FAILED, and the part is unchanged: " + long_error, len(whole))
    app = one_agent.fit(whole, one_agent.app_limit("extrude_rectangle"))
    check("  ...and the app sizes it to its limit, keeping the error's END as before",
          len(app) <= one_agent.RESULT_CHARS and app.endswith("ValueError: the end")
          and "START-OF-TRACEBACK" not in app, len(app))
    printed = "line\n" * 400 + "LAST PRINTED"
    ok_text = one_agent._ok("FIRST PRINTED\n" + printed, "\nDIGEST")
    check("a built operation's handler text holds EVERYTHING the program printed",
          ok_text.startswith("OK. FIRST PRINTED") and ok_text.endswith("LAST PRINTED\nDIGEST"),
          len(ok_text))
    noted = one_agent._ok("printed", "\nDIGEST", ["note: this program drew random numbers with no seed"])
    check("what the kernel SAID of a program (its notes) is in the answer, and the app's "
          "shorter form keeps it", "no seed" in noted and "no seed" in noted.shorter(10))
    check("  ...and the app keeps the last 600 characters printed, as it always did",
          one_agent.fit(ok_text, 1800) == "OK. …" + ("FIRST PRINTED\n" + printed)[-599:] + "\nDIGEST")
    FAIL_NEXT["on"], FAIL_NEXT["error"] = True, long_error
    result, client, sess = run(reply(BOX), reply(("done", {"summary": "x"})), sess_id="oa-fail-long")
    got = [b for m in client.requests[-1]["messages"] if m["role"] == "user"
           and isinstance(m["content"], list) for b in m["content"]
           if b.get("type") == "tool_result"][0]
    check("  ...and through the app's turn loop the model reads the sized error",
          got.get("is_error") is True and got["content"].endswith("ValueError: the end")
          and len(got["content"]) <= one_agent.RESULT_CHARS, len(got["content"]))

    # ═══════════════════════════════════════════════════════════════════════
    section("done on an empty design; a reply with no tool is a chat answer")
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
    # The pipeline's rulebook is not the one agent's gate (2026-11-28): in
    # every benchmark run its only findings were a Fusion add-in message and
    # "no fillet anywhere" refusing `done`. A rule that would block is not
    # even asked.
    # The rulebook itself went with the pipeline (PIPELINE_REMOVAL.md).
    result, client, sess = run(
        reply(ACC, BOX), reply(("done", {"summary": "finished"})),
        sess_id="oa-open")
    check("no pipeline design rule exists to run or refuse `done`",
          not hasattr(design_checks, "check_geometry") and not sess.ended.startswith("not done")
          and "no fillet" not in json.dumps(client.requests, default=str), sess.ended)
    lumpy = {"bodies": [{"name": "Base", "disjoint_lumps": 2}]}
    found = design_checks.physical_findings(lumpy)
    check("a body in pieces is a fact the agent is told, as a note, never blocking",
          len(found) == 1 and "2 disconnected pieces" in found[0].text
          and not found[0].blocking, found)
    check("  ...and a body in one piece says nothing",
          design_checks.physical_findings({"bodies": [{"name": "B", "disjoint_lumps": 1}]}) == [])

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
    real_turn = one_agent.turn
    one_agent.turn = lambda *a, **k: (taken.append("one"),
                                      pipeline.LeadResult("chat", "one"))[1]
    try:
        pipeline.handle_input("hi", [], session="oa-sel")
        os.environ.pop("AI_CAD_AGENT")
        pipeline.handle_input("hi", [], session="oa-sel")
        os.environ["AI_CAD_AGENT"] = "pipeline"
        said = pipeline.handle_input("hi", [], session="oa-sel")
        os.environ["AI_CAD_AGENT"] = "one"
    finally:
        one_agent.turn = real_turn
    check("handle_input gives every turn to the one agent; AI_CAD_AGENT=pipeline is told it was removed",
          taken == ["one", "one"] and said == providers.PIPELINE_REMOVED
          and "removed" in said, str((taken, said)))

    # The Mac app's context gauge was fed by the lead (`context`); the one agent
    # feeds it now, from the API's own count for each call.
    seen_events = []
    real_emit = pipeline.emit
    pipeline.emit = lambda kind, **kw: seen_events.append({"kind": kind, **kw})
    try:
        run(reply(("state", {})), reply(("done", {"summary": "x"})), sess_id="oa-context")
    finally:
        pipeline.emit = real_emit
    gauges = [e for e in seen_events if e["kind"] == "context"]
    check("each model call tells the app how full the context is: the API's count, not a guess",
          len(gauges) == 2 and all(g["used"] > 0 and g["window"] == llm.CONTEXT_WINDOW_TOKENS
                                   and g["estimated"] is False for g in gauges), gauges)

    # ═══════════════════════════════════════════════════════════════════════
    section("rewind goes through the existing replay")
    # ═══════════════════════════════════════════════════════════════════════
    pipeline.revert_design_to = lambda marker, params, design: {
        "status": "success", "state": body_state(marker)}
    change = {"change": "number", "entry": 1, "slot": "height_mm", "to": 30}
    result, client, sess = run(
        reply(ACC, BOX), reply(("rewind", {"changes": [change]})),
        reply(("done", {"summary": "taller"})), sess_id="oa-rewind")
    msgs = client.requests[-1]["messages"]
    res = [b for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
           for b in m["content"] if b.get("type") == "tool_result"]
    check("a rewind replays the recipe with the new number, no model call for it",
          res[2].get("is_error") is not True and len(SCRIPTS) == 2
          and sess.recipe[0]["args"]["height_mm"] == 30
          and len(client.requests) == 3, f"{res[2]} scripts={len(SCRIPTS)}")
    result, client, sess = run(
        reply(("rewind", {"changes": [change]})), reply(("done", {"summary": "x"})),
        sess_id="oa-rewind-empty")
    res = client.requests[-1]["messages"][-1]["content"][0]
    check("a rewind with nothing built is refused with the reason",
          res.get("is_error") is True and "nothing built" in res["content"], str(res))
    result, client, sess = run(
        reply(ACC, BOX), reply(("rewind", {"changes": [{"change": "number", "entry": 9,
                                                   "slot": "height_mm", "to": 3}]})),
        reply(("done", {"summary": "x"})), sess_id="oa-rewind-bad")
    res = client.requests[-1]["messages"][-1]["content"][0]
    check("a change the harness cannot apply is a refusal, and the part is as it was",
          res.get("is_error") is True and "REFUSED" in res["content"]
          and sess.recipe[0]["args"]["height_mm"] == 25 and len(SCRIPTS) == 1, str(res))

    # ═══════════════════════════════════════════════════════════════════════
    section("done is held to the acceptance list (MAX-44)")
    # ═══════════════════════════════════════════════════════════════════════
    def tool_results(client):
        return [b for m in client.requests[-1]["messages"]
                if m["role"] == "user" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_result"]

    TALL = ("accept", {"items": [{"id": "tall", "says": "the box is 60 mm tall",
                                  "kind": "size", "axis": "z", "mm": 60, "tol_mm": 1}]})
    result, client, sess = run(
        reply(BOX), reply(("done", {"summary": "all good"})),
        reply(ACC), reply(("done", {"summary": "all good"})), sess_id="oa-nolist")
    res = tool_results(client)
    check("building and calling done with no acceptance list is refused",
          res[1].get("is_error") is True and "no acceptance list" in res[1]["content"],
          str(res[1]))
    check("  ...and declaring it lets the same done through, completed",
          result.text.startswith("all good") and sess.ended == "completed",
          f"{result.text!r} {sess.ended}")

    result, client, sess = run(
        reply(TALL, BOX), reply(("done", {"summary": "a tall box, as asked"})),
        reply(("done", {"summary": "a 25 mm box",
                        "give_up": [{"id": "tall", "why": "the block is only 25 mm"}]})),
        sess_id="oa-fails")
    res = tool_results(client)
    refusal_text = next(b["content"] for b in res if "REFUSED" in b.get("content", ""))
    check("a failing measured item refuses done with the item and the number",
          "tall" in refusal_text and "25.000 mm" in refusal_text
          and "60 mm tall" in refusal_text, refusal_text)
    check("  ...and the part and the session are untouched by the refusal",
          len(sess.recipe) == 1 and len(SCRIPTS) == 1)
    check("giving it up ends the run NOT DONE, in the session",
          sess.ended == "not done (1 acceptance item not met)", sess.ended)
    check("the summary carries the agent's words AND the measured result",
          result.text.startswith("a 25 mm box") and "GIVEN UP tall" in result.text
          and "25.000 mm" in result.text and "the block is only 25 mm" in result.text,
          result.text)
    last = ledger.read(llm.LOG_DIR)[-1]
    check("the ledger row says not done, and counts the items",
          last.ended == "not done (1 acceptance item not met)"
          and (last.items, last.items_passed, last.items_given_up) == (1, 0, 1),
          str((last.ended, last.items, last.items_passed, last.items_given_up)))
    check("the saved list holds the item, so the next turn is held to it",
          [i["id"] for i in sess.acceptance] == ["tall"])
    result, client, sess2 = run(
        reply(("done", {"summary": "again"})),
        reply(("done", {"summary": "again", "give_up": [
            {"id": "tall", "why": "still only 25 mm, as before"}]})),
        sess_id="oa-fails", history=[])
    check("the next turn is shown the list it inherits",
          "THE ACCEPTANCE LIST SO FAR" in client.requests[0]["messages"][0]["content"][-1]["text"]
          and "tall" in client.requests[0]["messages"][0]["content"][-1]["text"])
    check("  ...and its done is refused until that item passes or is given up",
          "REFUSED" in tool_results(client)[0]["content"]
          and sess2.ended.startswith("not done"), sess2.ended)

    # The list cannot be softened in silence.
    LOOSE = ("accept", {"items": [{"id": "tall", "says": "the box is 20+ mm tall",
                                   "kind": "size", "axis": "z", "min_mm": 20}]})
    result, client, sess = run(reply(TALL), reply(LOOSE, BOX),
                               reply(("done", {"summary": "tall enough"})),
                               sess_id="oa-loosen")
    check("an item rewritten to pass is accepted but reported as revised, with the first ask",
          sess.ended == "completed" and "REVISED 1x" in result.text
          and "59 to 61" in result.text.split("first asked:")[-1], result.text)
    res = tool_results(client)
    check("  ...and the agent is told it was a revision",
          "revised" in res[1]["content"], res[1]["content"])

    result, client, sess = run(reply(("accept", {"items": [{"id": "x", "says": "s",
                                                             "kind": "size"}]})),
                               reply(("done", {"summary": "x"})), sess_id="oa-badlist")
    res = tool_results(client)
    check("a list entry with no number to check is KEPT, not refused, and the reply says what it lacks",
          not res[0].get("is_error") and "cannot be measured as written" in res[0]["content"]
          and "`axis`" in res[0]["content"], str(res[0]))
    check("  ...and it reads NOT MEASURED at done, which it does not block",
          "NOT MEASURED x" in result.text and sess.ended == "completed",
          (result.text, sess.ended))

    result, client, sess = run(
        reply(("accept", {"items": [{"id": "look", "says": "looks like a box",
                                     "kind": "stated"}]}), BOX),
        reply(("done", {"summary": "a box"})), sess_id="oa-stated")
    check("a judgement is reported NOT MEASURED, never passed, and does not block",
          "NOT MEASURED look" in result.text and "PASS look" not in result.text
          and sess.ended == "completed", result.text)
    res = tool_results(client)
    check("  ...and the agent is told that nothing on the list will be measured",
          "nothing will be checked" in res[0]["content"], res[0]["content"])

    # A run that builds and never says done is not "completed".
    saved = one_agent.MAX_AGENT_CALLS
    one_agent.MAX_AGENT_CALLS = 2
    try:
        result, client, sess = run(reply(TALL, BOX), reply(("check", {})),
                                   reply(("done", {"summary": "x"})), sess_id="oa-nodone")
    finally:
        one_agent.MAX_AGENT_CALLS = saved
    check("building without ever calling done ends not done, with the numbers",
          sess.ended == "not done (stopped without `done`)"
          and "without `done`" in result.text and "FAIL tall" in result.text,
          f"{sess.ended}: {result.text}")

    # The geometric kinds ask the kernel, through the one entry point.
    GAP = ("accept", {"items": [{"id": "gap", "says": "0.5 mm between the parts",
                                 "kind": "clearance", "a": "Box", "b": "Box",
                                 "min_mm": 0.5}]})
    real_measure = one_agent._measure
    seen = []
    one_agent._measure = lambda q, **a: (seen.append((q, a)),
                                          {"verdict": "clear", "gap_mm": 0.2})[1]
    try:
        result, client, sess = run(reply(GAP, BOX), reply(("done", {"summary": "x"})),
                                   reply(("check", {})),
                                   reply(("done", {"summary": "x", "give_up": [
                                       {"id": "gap", "why": "no second body to space"}]})),
                                   sess_id="oa-gap")
    finally:
        one_agent._measure = real_measure
    refusal_text = next(b["content"] for b in tool_results(client)
                        if "REFUSED" in b.get("content", ""))
    check("a measured gap that is too small refuses done with the kernel's number",
          "gap 0.200 mm" in refusal_text and seen[0][0] == "clearance", refusal_text)
    check("  ...and the kernel was asked ONCE: the check and the second done found the "
          "same design and the same list, and reused the first done's measurement",
          len(seen) == 1 and seen[0] == ("clearance", {"a": "Box", "b": "Box"}),
          str(seen))
    check("  ...and the check says its numbers are the last measurement's",
          any("Nothing has changed since the last check" in b.get("content", "")
              for b in tool_results(client)), [b.get("content", "")[:80] for b in tool_results(client)])
    seen.clear()
    one_agent._measure = lambda q, **a: (seen.append((q, a)),
                                          {"verdict": "clear", "gap_mm": 0.2})[1]
    try:
        result, client, sess = run(reply(GAP, BOX), reply(("check", {})), reply(BOX),
                                   reply(("check", {})),
                                   reply(("done", {"summary": "x", "give_up": [
                                       {"id": "gap", "why": "no second body to space"}]})),
                                   sess_id="oa-gap-rebuilt")
    finally:
        one_agent._measure = real_measure
    check("a build between two checks measures again; the done after the second reuses it",
          len(seen) == 2, str(seen))
    GAP2 = ("accept", {"items": [{"id": "gap2", "says": "another 0.1 mm gap",
                                  "kind": "clearance", "a": "Box", "b": "Box",
                                  "min_mm": 0.1}]})
    seen.clear()
    one_agent._measure = lambda q, **a: (seen.append((q, a)),
                                          {"verdict": "clear", "gap_mm": 0.2})[1]
    try:
        result, client, sess = run(reply(GAP, BOX), reply(("check", {})), reply(GAP2),
                                   reply(("check", {})),
                                   reply(("done", {"summary": "x", "give_up": [
                                       {"id": "gap", "why": "no second body to space"}]})),
                                   sess_id="oa-gap-accept")
    finally:
        one_agent._measure = real_measure
    check("an accept that ADDS an item between two checks measures only the new item "
          "(exp6: every check after an accept measured everything again)",
          len(seen) == 2, str(seen))
    check("  ...and the second check says how many it reused",
          any("1 item(s) were measured before on this same design" in b.get("content", "")
              for b in tool_results(client)), [b.get("content", "")[-120:] for b in tool_results(client)])
    PRINTS = ("accept", {"items": [{"id": "thin", "says": "nothing too thin to print",
                                    "kind": "print_unprinted", "max_mm3": 0,
                                    "limit_source": "brief: x"}]})
    printed = {"measured": True, "missing": [], "bodies": [], "complete": True,
               "answers": {"unprinted": {"measured": True, "complete": True,
                                         "guessed": [], "volume_mm3": 0.0}}}
    project = Path(tempfile.mkdtemp(prefix="athena-test-print-"))
    asked = {}
    for name, changes in (("kept", False), ("changed", True)):
        (project / "project.toml").write_text("[print]\nlayer_mm = 0.2\n")
        seen.clear()

        def _printed(q, _changes=changes, **a):
            seen.append((q, a))
            if _changes:                       # the person edits their printer
                (project / "project.toml").write_text("[print]\nlayer_mm = 0.3\n")
            return printed
        one_agent._measure = _printed
        runtime.use_project(str(project))
        try:
            run(reply(PRINTS, BOX), reply(("check", {})), reply(("check", {})),
                reply(("done", {"summary": "a box"})), sess_id=f"oa-print-{name}")
        finally:
            one_agent._measure = real_measure
            runtime.use_project(None)
        asked[name] = len(seen)
    shutil.rmtree(project, ignore_errors=True)
    check("a print item is kept for an unchanged design and printer, and measured again "
          "when the project's `[print]` table changed under the same design",
          asked["kept"] == 1 and asked["changed"] == 2, str(asked))
    def _cannot(q, **a):
        raise acceptance.Unavailable("the CAD kernel cannot measure that here")
    one_agent._measure = _cannot
    try:
        result, client, sess = run(reply(GAP, BOX), reply(("done", {"summary": "x"})),
                                   sess_id="oa-gap-nokernel")
    finally:
        one_agent._measure = real_measure
    check("with no kernel to measure it the item is NOT MEASURED, and done is not blocked",
          "NOT MEASURED gap" in result.text and sess.ended == "completed", result.text)

    # A plain box has no fillet (the removed rulebook's D1), and that is the
    # model's call, not the harness's (2026-11-28).
    result, client, sess = run(
        reply(ACC, BOX), reply(("done", {"summary": "a box"})),
        sess_id="oa-real")
    check("a sharp-edged box is finished when the model says so: no fillet rule refuses done",
          sess.ended == "completed" and not any(
              "REFUSED" in b.get("content", "") for b in tool_results(client)),
          str(tool_results(client)))

    # ═══════════════════════════════════════════════════════════════════════
    section("measure and look: numbers on demand, and a picture the model sees")
    # ═══════════════════════════════════════════════════════════════════════
    asked = []
    real_llm_measure = llm.measure
    llm.measure = lambda q, **a: (asked.append((q, a)),
                                  {"gap_mm": 1.5, "summary": "1.5 mm apart"})[1]
    try:
        result, client, sess = run(
            reply(ACC, BOX), reply(("measure", {"query": "clearance",
                                                "args": {"a": "Box", "b": "Lid"}})),
            reply(("done", {"summary": "box"})), sess_id="oa-measure")
    finally:
        llm.measure = real_llm_measure
    res = tool_results(client)
    check("measure asks the kernel ONE measurement, with the query's arguments",
          asked == [("clearance", {"a": "Box", "b": "Lid"})], asked)
    check("  ...and hands the model the kernel's numbers",
          "1.5 mm apart" in res[2]["content"] and not res[2].get("is_error"),
          str(res[2]))
    def _refuse(q, **a):
        raise llm.PipelineError("no body named 'Lid'")
    llm.measure = _refuse
    try:
        result, client, sess = run(
            reply(ACC, BOX), reply(("measure", {"query": "clearance",
                                                "args": {"a": "Box", "b": "Lid"}})),
            reply(("done", {"summary": "box"})), sess_id="oa-measure-bad")
    finally:
        llm.measure = real_llm_measure
    res = tool_results(client)
    check("a measurement the kernel refuses is the model's error, not the run's end",
          res[2].get("is_error") is True and "no body named 'Lid'" in res[2]["content"]
          and sess.ended == "completed", (str(res[2]), sess.ended))

    import base64 as _b64
    _png = _b64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
        "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    drawn = []
    real_send = llm.send_request_to_fusion

    def _render(kind, *a, **k):
        if kind != "render":
            return real_send(kind, *a, **k)
        drawn.append(k.get("render"))
        for path in (k.get("render") or {}).values():
            Path(path).write_bytes(_png)
        return {"status": "success"}
    llm.send_request_to_fusion = _render
    try:
        result, client, sess = run(
            reply(("look", {})), reply(ACC, BOX), reply(("look", {"view": "top"})),
            reply(("done", {"summary": "box"})), sess_id="oa-look")
    finally:
        llm.send_request_to_fusion = real_send
    res = tool_results(client)
    check("look on an empty design says there is nothing to see, and draws nothing",
          res[0].get("is_error") is True and "nothing to look at" in str(res[0]["content"])
          and len(drawn) == 1, (str(res[0]), drawn))
    pictured = res[3]["content"]
    check("look asks the kernel for the view it was given",
          list(drawn[-1]) == ["top"], drawn)
    check("  ...and the picture reaches the model as an image block in the result",
          isinstance(pictured, list) and pictured[0].get("type") == "image"
          and pictured[0]["source"]["media_type"] == "image/png"
          and pictured[1]["text"].startswith("The part from the top"), str(pictured)[:200])

    # ═══════════════════════════════════════════════════════════════════════
    section("the guarded script tool (MAX-45)")
    # ═══════════════════════════════════════════════════════════════════════
    GUARDED = []
    GUARD_REPLY = {"on": None}
    real_guarded = pipeline.run_script_guarded

    def fake_guarded(script, expect):
        GUARDED.append((script, expect))
        if GUARD_REPLY["on"] is not None:
            return GUARD_REPLY["on"]
        n = len(LIVE["state"].get("timeline") or []) + 1
        LIVE["state"] = body_state(n)
        return {"status": "success", "stdout": "", "error": None, "state": LIVE["state"],
                "render_updated": False,
                "postconditions": {"held": True, "measured": {"volume_mm3": {
                    "before": 10000.0, "after": 9875.0, "delta": -125.0}}}}

    pipeline.run_script_guarded = fake_guarded
    os.environ["AI_CAD_BACKEND"] = "kernel"
    CODE = "set_body('Box', body('Box').cut(Part.makeBox(5, 5, 5)))"
    EXPECT = {"volume": "decrease", "bodies": 1}
    SCRIPT = ("script", {"code": CODE, "expect": EXPECT, "why": "notch the corner"})
    try:
        tl_script = next(t for t in one_agent.tools() if t["name"] == "script")
        check("`script` is a tool; code and expect are required",
              set(tl_script["input_schema"]["required"]) == {"code", "expect"}
              and "volume" in tl_script["description"]
              and "rolls the whole script back" in tl_script["description"])
        GUARDED.clear()
        before_rows = len(guarded_script.read(llm.LOG_DIR))
        result, client, sess = run(reply(ACC, BOX), reply(SCRIPT),
                                   reply(("done", {"summary": "notched box"})),
                                   sess_id="oa-script")
        res = tool_results(client)
        check("a script that held reaches the kernel once, with its declaration",
              GUARDED == [(CODE, EXPECT)], str(GUARDED))
        check("  ...and the model is told it held, with the volume",
              res[2].get("is_error") is not True and "postcondition held" in res[2]["content"]
              and "-125" in res[2]["content"], str(res[2]))
        check("  ...it is a recipe entry whose action is `script`, with the code and expect",
              [e["action"] for e in sess.recipe] == ["extrude_rectangle", "script"]
              and sess.recipe[1]["args"] == {"code": CODE, "expect": EXPECT}
              and sess.recipe[1]["plan_step"] == 2, str(sess.recipe[1]))
        check("  ...and a plan step, so rewind can name it",
              sess.plan["steps"][1] == "[script] notch the corner", str(sess.plan["steps"]))
        rows = guarded_script.read(llm.LOG_DIR)[before_rows:]
        check("  ...and its shape is logged with its outcome and declared direction",
              len(rows) == 1 and rows[0]["outcome"] == "ok" and rows[0]["volume"] == "decrease"
              and rows[0]["calls"] == guarded_script.shape(CODE)["calls"], str(rows))
        check("  ...and the run ended completed (the list held)", sess.ended == "completed",
              sess.ended)

        # A violated postcondition: the kernel rolled it back.
        GUARD_REPLY["on"] = {
            "status": "failure", "stdout": "", "state": body_state(1),
            "error": "PostconditionError: rolled back",
            "postconditions": {"held": False, "violated": [
                "volume: declared a decrease, the design measured +0.000 mm3 (10000.000 -> 10000.000)"]}}
        before_rows = len(guarded_script.read(llm.LOG_DIR))
        result, client, sess = run(
            reply(ACC, BOX), reply(SCRIPT), reply(("done", {"summary": "box"})),
            sess_id="oa-script-miss")
        res = tool_results(client)
        check("a script that missed is an error result with the numbers and 'as it was'",
              res[2].get("is_error") is True and "ROLLED BACK" in res[2]["content"]
              and "+0.000 mm3" in res[2]["content"] and "exactly as it was" in res[2]["content"],
              str(res[2]))
        check("  ...and records nothing in the recipe or the plan",
              [e["action"] for e in sess.recipe] == ["extrude_rectangle"]
              and len(sess.plan["steps"]) == 1)
        rows = guarded_script.read(llm.LOG_DIR)[before_rows:]
        check("  ...and is logged as rolled back, naming the kind of miss",
              rows and rows[0]["outcome"] == "rolled_back" and rows[0]["violated"] == ["volume"],
              str(rows))
        GUARD_REPLY["on"] = {"status": "failure", "stdout": "", "state": body_state(1),
                             "error": "Traceback...\nValueError: boom"}
        result, client, sess = run(reply(ACC, BOX), reply(SCRIPT),
                                   reply(("done", {"summary": "box"})), sess_id="oa-script-raise")
        res = tool_results(client)
        check("a script that raised is a failure with the error, not a rollback",
              res[2].get("is_error") is True and "boom" in res[2]["content"]
              and "ROLLED BACK" not in res[2]["content"], str(res[2]))
        GUARD_REPLY["on"] = None

        # What is refused before the CAD is asked.
        GUARDED.clear()
        for what, args, word in (
            ("no declaration", {"code": CODE}, "expect"),
            ("a declaration with no volume", {"code": CODE, "expect": {"bodies": 1}}, "expect.volume"),
            ("an empty script", {"code": " ", "expect": EXPECT}, "empty"),
            # a try/except round an operation is no longer refused (FULL_ANSWERS.md §3)
            ("an operation that does not exist",
             {"code": "ops.no_such_operation(body_name='Box')", "expect": EXPECT},
             "does not exist"),
        ):
            result, client, sess = run(reply(ACC, BOX), reply(("script", args)),
                                       reply(("done", {"summary": "box"})), sess_id="oa-script-bad")
            res = tool_results(client)
            check(f"{what}: refused, with a reason naming it",
                  res[2].get("is_error") is True and word in res[2]["content"], str(res[2]))
        check("  ...and none of them reached the kernel", GUARDED == [])
        SWALLOW = ("try:\n    set_body('Box', body('Box').cut(Part.makeBox(1,1,1)))\n"
                   "except Exception:\n    pass")
        caught = "Caught inside the program and not done: `set_body` at line 2 (ValueError: no)"
        GUARD_REPLY["on"] = {"status": "success", "stdout": "", "error": None,
                             "state": body_state(1), "render_updated": False,
                             "notes": [caught], "postconditions": {"held": True, "measured": {}}}
        result, client, sess = run(reply(ACC, BOX), reply(("script", {"code": SWALLOW, "expect": EXPECT})),
                                   reply(("done", {"summary": "box"})), sess_id="oa-script-caught")
        GUARD_REPLY["on"] = None
        res = tool_results(client)
        check("a try/except round an operation is NOT refused: it reaches the kernel, and "
              "what the kernel caught is in the answer",
              GUARDED and GUARDED[-1][0].startswith("try:") and not res[2].get("is_error")
              and caught in res[2]["content"], str(res[2]))

        # Replay: rewind, undo and a reopened file run the script again, guarded.
        pipeline.run_script_in_fusion = fake_script
        entry = {"seq": 1, "action": "script", "plan_step": 1,
                 "args": {"code": CODE, "expect": EXPECT}}
        GUARDED.clear()
        error, replayed, state = pipeline._replay_entries([entry], None, body_state(1))
        check("replaying a script step sends the same code with the same declaration",
              error == "" and GUARDED == [(CODE, EXPECT)] and replayed[0]["action"] == "script",
              f"{error!r} {GUARDED}")
        GUARD_REPLY["on"] = {
            "status": "failure", "stdout": "", "state": body_state(1),
            "error": "PostconditionError: rolled back\n- bbox: 'Box' z extent is 40.000 mm, declared 20 to 20"}
        error, replayed, state = pipeline._replay_entries([entry], None, body_state(1))
        check("a replay whose postconditions no longer hold FAILS, naming the script and the number",
              error.startswith("script (recipe step 1)") and "40.000 mm" in error
              and replayed == [], error)
        GUARD_REPLY["on"] = None
        import rewind_edit
        recipe = [{"seq": 0, "action": "extrude_rectangle", "plan_step": 1,
                   "args": {"body_name": "Box", "length_mm": 20, "width_mm": 20,
                            "height_mm": 25}}, entry | {"plan_step": 2}]
        plan = {"parameters": [], "steps": ["[extrude_rectangle] box", "[script] notch"]}
        refusal = rewind_edit.apply(recipe, plan, [{"change": "number", "entry": 2,
                                                    "slot": "code", "to": 1}])
        check("a number change aimed at a script is refused, saying to remove it and rewrite",
              isinstance(refusal, str) and "[script]" in refusal and "no slots" in refusal,
              str(refusal))
        shown = rewind_edit.numbered(recipe)
        check("the recipe the agent is shown lists the script as a numbered step",
              "2. [script] code=" in shown, shown)
    finally:
        pipeline.run_script_guarded = real_guarded
        os.environ.pop("AI_CAD_BACKEND", None)

    # ═══════════════════════════════════════════════════════════════════════
    section("simulate: machine tests, and the machine items that gate done")
    # ═══════════════════════════════════════════════════════════════════════
    check("`simulate` is a core tool and lists its fourteen queries (`stress` is the "
          "finite-element one, `print` the layer-by-layer slice, the last six "
          "SIMULATION_DYNAMICS.md's)",
          "simulate" in names and next(t for t in tl if t["name"] == "simulate")[
              "input_schema"]["properties"]["query"]["enum"]
          == ["sweep", "mass", "balance", "statics", "beam", "buckle", "stress", "print",
              "motion", "drive", "modal", "buckling", "thrust", "drag"])
    check("its description says nothing is looked up and a stated figure is used and listed",
          "No modulus, yield, mass or torque rating is stored anywhere"
          in next(t for t in tl if t["name"] == "simulate")["description"]
          and "they are used and listed in the answer"
          in next(t for t in tl if t["name"] == "simulate")["description"])
    check("the prompt tells the agent to declare machine items and to give its figures, "
          "its own estimate tagged guess, used and listed",
          "declare `motion` items" in one_agent.SYSTEM and '`source: "guess"`' in one_agent.SYSTEM
          and "used and listed in the answer" in one_agent.SYSTEM
          and "cannot source reads NOT MEASURED" not in one_agent.SYSTEM)
    check("`accept` shows the six machine kinds",
          all(k in next(t for t in tl if t["name"] == "accept")["description"]
              for k in ("motion:", "reach:", "mass:", "balance:", "joint_torque:", "structure:")))

    asked = []
    answer = {"ok": True, "summary": "no collision over 31 poses (Swing step 3)",
              "assumptions": ["positions only"], "poses_tested": 31}
    llm.measure = lambda q, **a: (asked.append((q, a)), answer)[1]
    try:
        result, client, sess = run(
            reply(("simulate", {"query": "sweep", "args": {"joints": ["Swing"], "steps": 30}})),
            reply(("simulate", {"query": "fea"})),
            reply(("simulate", {"query": "mass", "args": "nope"})),
            reply(("done", {"summary": "x"})), sess_id="oa-sim")
    finally:
        llm.measure = real_llm_measure
    res = tool_results(client)
    check("simulate asks the kernel ONE query with the arguments given",
          asked == [("sweep", {"joints": ["Swing"], "steps": 30})], asked)
    check("  ...and hands the model the summary, then the assumptions, then the numbers",
          res[0]["content"].startswith("no collision over 31 poses")
          and "Assumptions: positions only" in res[0]["content"]
          and '"poses_tested":31' in res[0]["content"] and not res[0].get("is_error"),
          str(res[0]))
    check("an unknown query is the model's error and lists the queries",
          res[1].get("is_error") is True and "sweep, mass, balance, statics, beam, buckle"
          in res[1]["content"], str(res[1]))
    check("args that are not an object are refused", res[2].get("is_error") is True
          and "object" in res[2]["content"], str(res[2]))

    def _refused(q, **a):
        raise llm.PipelineError("joint 'Elbow' is asked for 150 deg, outside its limits 0 to 120")
    llm.measure = _refused
    try:
        result, client, sess = run(
            reply(("simulate", {"query": "statics", "args": {"pose": {"Elbow": 150}}})),
            reply(("done", {"summary": "x"})), sess_id="oa-sim-bad")
    finally:
        llm.measure = real_llm_measure
    res = tool_results(client)
    check("a kernel refusal is the model's error with the kernel's sentence, not the run's end",
          res[0].get("is_error") is True and "outside its limits 0 to 120" in res[0]["content"]
          and "Could not simulate" in res[0]["content"], str(res[0]))

    huge = {"summary": "COLLISION: A meets B from about Swing = 12.01", "assumptions": ["a"] * 3,
            "bodies": [{"name": f"B{i}", "mass_g": i, "com_mm": [i, i, i]} for i in range(400)]}
    text = one_agent.simulate_text(huge)
    check("a huge answer is WHOLE from the handler: every number, nothing cut "
          "(FULL_ANSWERS.md §1)",
          text.startswith("COLLISION: A meets B") and '"B399"' in text
          and "(numbers cut)" not in text, len(text))
    sized = one_agent.fit(one_agent.Sized(text, lambda n: one_agent.simulate_text(huge, n)),
                          one_agent.app_limit("simulate"), one_agent.app_shorter("simulate", {"query": "sweep"}))
    check("  ...and the app's loop sizes it inside its limit, from its NUMBERS, never the summary",
          len(sized) <= one_agent.SIMULATE_CHARS + 60 and sized.startswith("COLLISION: A meets B")
          and "(numbers cut)" in sized, len(sized))
    whole, _ = (llm.__setattr__("measure", lambda q, **a: huge),
                one_agent.simulate_answer({"query": "sweep", "args": {}}))[1]
    llm.measure = real_llm_measure
    check("the `simulate` HANDLER answers whole; only a caller sizes it",
          len(whole) == len(text) and '"B399"' in whole and isinstance(whole, one_agent.Sized), len(whole))
    llm.measure = lambda q, **a: huge
    try:
        result, client, sess = run(
            reply(("simulate", {"query": "sweep", "args": {}})),
            reply(("done", {"summary": "x"})), sess_id="oa-sim-huge")
    finally:
        llm.measure = real_llm_measure
    got = tool_results(client)[0]["content"]
    check("  ...and the app's turn loop is that caller: the model reads it sized to "
          "SIMULATE_CHARS, summary first, numbers cut",
          len(got) <= one_agent.SIMULATE_CHARS + 60 and got.startswith("COLLISION: A meets B")
          and "(numbers cut)" in got, len(got))
    fem = {"measured": True, "summary": "max von Mises 1.6 MPa", "assumptions": ["a"] * 4,
           "warnings": ["w"], "mesh": {"size_mm": 3.0}, "filler": "x" * 3000,
           "probes": [{"label": f"p{i}", "point_mm": [i, 0, 1], "node_distance_mm": 0.1,
                       "von_mises_mpa": 1.5 + i, "s_xx_mpa": 1.0, "displacement_mm": [0, 0, -0.2],
                       "near": True} for i in range(24)]}
    text = one_agent.simulate_text(fem, one_agent.SIMULATE_CHARS)
    check("probe readings the model asked for survive the app's length cut (dropped until 2026-12-04)",
          "(numbers cut)" in text and all(f"p{i} at" in text for i in range(24))
          and "von Mises 24.5" in text, text[-300:])
    check("  ...and the whole answer holds the filler the app cut",
          "x" * 3000 in one_agent.simulate_text(fem))
    check("an answer that is not an object is still returned",
          one_agent.simulate_text([1, 2]) == "[1, 2]")

    # A failing motion item refuses done with the kernel's numbers; a passing one lets it end.
    SWING = ("accept", {"items": [
        {"id": "height", "says": "a box 25 mm tall", "kind": "size", "axis": "z", "mm": 25, "tol_mm": 0.5},
        {"id": "swing", "says": "the arm swings 0-90 with no collision", "kind": "motion",
         "joints": [{"joint": "Swing", "from": 0, "to": 90}], "steps": 30}]})
    hit = {"ok": False, "complete": True,
           "summary": "COLLISION: BarPart meets FramePart from about Swing = 12.01; 3.2 mm3 shared"}
    asked = []
    llm.measure = lambda q, **a: (asked.append((q, a)), hit)[1]
    try:
        result, client, sess = run(
            reply(SWING, BOX), reply(("done", {"summary": "x"})),
            reply(("done", {"summary": "x", "give_up": [
                {"id": "swing", "why": "the bar is meant to touch the post"}]})),
            sess_id="oa-swing")
    finally:
        llm.measure = real_llm_measure
    refusal = next(b["content"] for b in tool_results(client) if "REFUSED" in b.get("content", ""))
    check("done is REFUSED while the sweep finds a collision, with the parts and the angle",
          "FAIL swing" in refusal and "BarPart" in refusal and "12.01" in refusal, refusal)
    check("  ...the kernel was asked the item's own arguments, at done",
          asked and asked[0][0] == "sweep" and asked[0][1]["steps"] == 30, asked)
    check("  ...and giving the item up ends the run NOT DONE, naming it",
          sess.ended.startswith("not done") and "swing" in result.text, f"{sess.ended}: {result.text}")
    clear = {"ok": True, "complete": True, "summary": "no collision over 31 poses"}
    llm.measure = lambda q, **a: clear
    try:
        result, client, sess = run(reply(SWING, BOX), reply(("done", {"summary": "x"})),
                                   sess_id="oa-swing-ok")
    finally:
        llm.measure = real_llm_measure
    check("with the sweep clear, done ends the run completed and the report says PASS swing",
          sess.ended == "completed" and "PASS swing" in result.text, f"{sess.ended}: {result.text}")
    cut = {"ok": None, "complete": False, "summary": "no collision over 6 poses in the poses reached"}
    llm.measure = lambda q, **a: cut
    try:
        result, client, sess = run(reply(SWING, BOX), reply(("done", {"summary": "x"})),
                                   sess_id="oa-swing-cut")
    finally:
        llm.measure = real_llm_measure
    check("a sweep cut short is NOT MEASURED: it does not block done, and is never reported PASS",
          sess.ended == "completed" and "NOT MEASURED swing" in result.text
          and "PASS swing" not in result.text, f"{sess.ended}: {result.text}")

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
    llm.use_provider(providers.anthropic_provider())
    llm._client = None
    os.environ.pop("ANTHROPIC_API_KEY")
    try:
        one_agent.ensure_provider()
        said = ""
    except pipeline.PipelineError as exc:
        said = str(exc)
    check("selecting the agent with no key is a message naming the variable",
          "ANTHROPIC_API_KEY" in said, said)
    llm.use_provider(CLOUD)
    llm._client = None
    os.environ.pop("NVIDIA_API_KEY", None)
    os.environ.pop("NVIDIA_API_TOKEN", None)
    try:
        one_agent.ensure_provider()
        said = ""
    except pipeline.PipelineError as exc:
        said = str(exc)
    check("the agent runs on whichever provider is in force: another host's missing key is named, not Claude's",
          "NVIDIA" in said and "ANTHROPIC" not in said and llm.ACTIVE is CLOUD, said)

    # ═══════════════════════════════════════════════════════════════════════
    section("the runtime is the one agent, and AI_CAD_AGENT names only the tree")
    # ═══════════════════════════════════════════════════════════════════════
    os.environ.pop("AI_CAD_AGENT")
    check("unset, the condition is the one agent's, B", ledger.condition_now() == "B")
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

section("the held gate's switch")
os.environ.pop("AI_CAD_HELD", None)
check("held is on by default", one_agent.held_gate() is True)
os.environ["AI_CAD_HELD"] = "0"
check("  ...and AI_CAD_HELD=0 turns it off", one_agent.held_gate() is False)
os.environ.pop("AI_CAD_HELD", None)
os.environ["ATHENA_ARM"] = "freecad-plus"
check("  ...off in a research arm, which stays what it was measured as",
      one_agent.held_gate() is False)
os.environ["AI_CAD_HELD"] = "1"
check("  ...unless AI_CAD_HELD=1 asks for it", one_agent.held_gate() is True)
os.environ.pop("ATHENA_ARM", None)
os.environ["AI_CAD_HELD"] = "0"

raise SystemExit(report(min_checks=106))
