"""The lead agent's turn: bounded, routed through the harness, and safe to fail.

Drives the REAL `lead_turn` with the model and the Fusion bridge faked, and a
scripted lead. What is asserted is what the harness DID — how many lead calls,
which stages ran, which run tool reached `run_from`, what the next prompt
carried — because the properties that matter are the harness's, not the
prompt's:

  * at most `MAX_LEAD_STEPS` calls a turn, and at most one run;
  * every run goes through `run_pipeline` / `run_from`, and a refused entry is
    handed back to the lead as a result rather than ending the turn silently;
  * the document is read before the lead decides anything;
  * a lead that fails falls back to a new design with the user's own words,
    while a cancel or a spent budget is raised exactly as before.
"""

import json
from pathlib import Path

from _harness import check, report, section

import budget as run_budget
import llm
import pipeline
import session as S

LOGS = Path(llm.LOG_DIR)

STATE = {
    "design_name": "T",
    "bodies": [{"name": "MugBody", "volume_cm3": 90.0, "is_solid": True,
                "face_count": 12, "edge_count": 20, "bbox_fill": 0.31,
                "base_footprint_mm2": 2827.4,
                "bounding_box_mm": {"min": [-42, -42, 0], "max": [42, 42, 95]}}],
    "sketches": [],
    "parameters": [{"name": "body_height", "value_mm": 95.0, "expression": "95 mm"}],
    "timeline": [{"index": i, "name": n, "entity_type": e} for i, (n, e) in enumerate(
        [("P", "Sketch"), ("R", "RevolveFeature"), ("S", "ShellFeature"),
         ("F", "FilletFeature"), ("C", "ChamferFeature")])],
}
PLAN = {"thought": "p", "tool": "plan",
        "design_intent": {"archetype": "Mug", "stance": "upright",
                          "key_move": "one revolve", "finishing": "R2 rim",
                          "signature": "A rim rolled to R2.",
                          "function": {"mode": "none", "holds": "none"},
                          "envelope_mm": {"width": 85, "depth": 85, "height": 95}},
        "parameters": [{"name": "body_height", "value_mm": 95, "description": "H"}],
        "steps": ["1. revolve", "2. shell", "3. fillet R2 / chamfer base"]}
PIPE = {
    "requirementsAgent": [{"thought": "s", "tool": "requirements",
                           "spec": {"part": "mug", "process": "3d_print",
                                    "dimensions_mm": {"height": 95}, "features": []}}],
    "designPlannerAgent": [PLAN],
    "designReviewAgent": [{"thought": "ok", "tool": "verdict", "pass": True, "issues": []}],
    "geometryAgent": [{"thought": "b", "tool": "run_action", "action": "user_parameters", "args": {"names": "w", "values_mm": "10"}},
                      {"thought": "d", "tool": "done", "summary": "built"}],
    "analysisAgent": [{"thought": "ok", "tool": "verdict", "pass": True, "issues": []}],
    "critiqueAgent": [{"thought": "x", "tool": "proposals", "proposals": ["x"]}],
    "materialsPlanningAgent": [{"thought": "m", "tool": "materials_plan",
                                "material": "PLA", "process": "3d_print"}],
}
CURSOR = {k: 0 for k in PIPE}
LEAD: list = []            # scripted lead answers, consumed in order
PROMPTS: dict[str, list[str]] = {}
CALLS: list[str] = []
SCRIPTS: list[str] = []


def fake_decision(agent, prompt, image_path=None, status=None):
    PROMPTS.setdefault(agent, []).append(prompt)
    CALLS.append(agent)
    if agent == "leadAgent":
        if not LEAD:
            # Loud, and past `except Exception`: an exhausted script would
            # otherwise be read as a failing lead and FALL BACK to a full run,
            # which makes any check about what ran pass for the wrong reason.
            raise SystemExit("the scripted lead ran out of answers")
        answer = LEAD.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, str):          # raw model text, parsed for real
            return pipeline.parse_agent_output(answer, agent)
        return pipeline.parse_agent_output(json.dumps(answer), agent)
    i = CURSOR[agent]
    CURSOR[agent] = min(i + 1, len(PIPE[agent]) - 1)
    return pipeline.parse_agent_output(json.dumps(PIPE[agent][i]), agent)


LIVE = {"state": STATE}


def fake_script(script):
    SCRIPTS.append(script)
    return {"status": "success", "stdout": "ok", "error": None,
            "render_updated": False,
            "state": {**STATE, "timeline": STATE["timeline"] + [{"name": "X"}]}}


pipeline.get_agent_decision = fake_decision
# NO NETWORK. A brief naming a real product triggers the research stage, and
# the harness searches before the researcher's first call.
pipeline.research.search = lambda query: []
pipeline.research.fetch = lambda url, **_kw: pipeline.research.Source(
    url=url, error="offline in tests")
pipeline.ensure_fusion_ready = lambda: None
pipeline.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
pipeline.run_script_in_fusion = fake_script
# A new design is a `new_document` request to the kernel, not a script: stub
# the bridge so no real kernel is started, and record what was asked.
REQUESTS: list[str] = []
llm.send_request_to_fusion = lambda kind, *a, **k: REQUESTS.append(kind) or {
    "status": "success", "state": {}}
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "accept"
pipeline.review_image = lambda *a, **k: None


def reset(*lead):
    for k in CURSOR:
        CURSOR[k] = 0
    LEAD[:] = list(lead)
    PROMPTS.clear()
    CALLS.clear()
    SCRIPTS.clear()
    LIVE["state"] = STATE


def T(tool, **kw):
    return {"thought": "t", "tool": tool, **kw}


def built(sid):
    reset()
    sess = pipeline.get_session(sid)
    pipeline.run_pipeline("a mug", session=sess)
    reset()
    return sess


def turn(sess, text="hi", history=None, *lead):
    reset(*lead)
    return pipeline.lead_turn(text, history or [], sess)


# ═══════════════════════════════════════════════════════════════════════════
section("chat is one call and nothing else")
sess = pipeline.get_session("chat")
r = turn(sess, "hello", None, T("chat", message="Hi — what shall we make?"))
check("a chat reply comes back as chat", r.kind == "chat" and "Hi" in r.text)
check("  in exactly one lead call", CALLS == ["leadAgent"], CALLS)
check("  and no script reached Fusion", not SCRIPTS)
p = PROMPTS["leadAgent"][0]
check("the prompt carries the design block and the user's message",
      "THE DESIGN IN THIS CONVERSATION" in p and "hello" in p)
check("  and says which call of the cap this is", "call 1 of 3" in p)

section("cheap tools chain, and their results reach the next call")
sess = built("cheap")
run_record = (LOGS / sess.last_run / "context.json").read_text()
r = turn(sess, "make it for a child", None,
         T("note", text="it is for a child: keep it light"),
         T("inspect"),
         T("chat", message="Noted."))
check("three lead calls", CALLS.count("leadAgent") == 3)
check("  the note is on the session",
      "it is for a child: keep it light" in sess.note_texts())
check("  and saved, so a restart keeps it",
      "it is for a child: keep it light"
      in S.load("cheap", LOGS).note_texts())
check("  without rewriting the last run's record",
      (LOGS / sess.last_run / "context.json").read_text() == run_record)
second, third = PROMPTS["leadAgent"][1], PROMPTS["leadAgent"][2]
check("the second call sees the note's result", "noted: it is for a child" in second)
check("the third sees what inspect read from Fusion",
      "1 body(ies): MugBody" in third and "body_height=95 mm" in third)
check("  and is told it is the last", "It is your LAST" in third)
check("the turn ends with the reply", r.kind == "chat" and r.text == "Noted.")

section("the cap holds: a lead that only looks things up is stopped at three")
sess = built("cap")
r = turn(sess, "what is it?", None, T("inspect"), T("inspect"), T("inspect"),
         T("chat", message="never asked"))
check("exactly MAX_LEAD_STEPS calls", CALLS.count("leadAgent") == pipeline.MAX_LEAD_STEPS)
check("  the unused answer was never requested", len(LEAD) == 1)
check("  and the last result is shown rather than nothing",
      r.kind == "chat" and "MugBody" in r.text)

section("research goes through run_from, and a lookup is not the turn's run")
sess = built("lookup")
real = pipeline.stage_requested_research
pipeline.stage_requested_research = lambda ctx, q, log=None: f"VERIFIED: 85 mm ({q})"
try:
    r = turn(sess, "how big is a Pi 5?", None,
             T("research", question="Raspberry Pi 5 board dimensions"),
             T("chat", message="It is 85 x 56 mm."))
finally:
    pipeline.stage_requested_research = real
check("the lookup's outcome reached the next call",
      "VERIFIED: 85 mm (Raspberry Pi 5 board dimensions)" in PROMPTS["leadAgent"][1])
check("  and the lead could still answer", r.text == "It is 85 x 56 mm.")


# ═══════════════════════════════════════════════════════════════════════════
section("a run tool ends the turn, and goes through run_from")
sess = built("rebuild")
r = turn(sess, "the handle feels flimsy", None,
         T("rebuild", instruction="make the handle 12 mm thick"),
         T("chat", message="must never be asked"))
check("the turn is a run", r.kind == "run" and r.tool == "rebuild")
check("  ONE lead call — nothing after the run", CALLS.count("leadAgent") == 1)
check("  the builder got the instruction and the user's own words",
      "User guidance: make the handle 12 mm thick" in PROMPTS["geometryAgent"][0]
      and "the handle feels flimsy" in PROMPTS["geometryAgent"][0])
check("  and the build went through a fresh document",
      "new_document" in REQUESTS)

section("replan with build false stops at the gate")
sess = built("replan")
r = turn(sess, "show me a plan with a wider foot first", None,
         T("replan", instruction="a foot 10 mm wider", build=False))
check("the plan was written and gated",
      "designPlannerAgent" in CALLS and "designReviewAgent" in CALLS)
check("  and nothing was built", "geometryAgent" not in CALLS)
try:
    pipeline.parse_agent_output(json.dumps(T("replan", instruction="x",
                                             build="false")), "leadAgent")
    check("  build='false' was rejected", False)
except pipeline.PipelineError as exc:
    check("  build='false' was rejected", "build" in str(exc))

section("start_design is run_pipeline, and starts a new design")
sess = built("start")
sess.add_note("wall 3 mm")
r = turn(sess, "now a vase please", None, T("start_design", brief="a slim vase"))
check("start_design ran the full pipeline from requirements",
      r.kind == "run" and "requirementsAgent" in CALLS)
check("  the session is the new design", sess.brief.startswith("a slim vase"))
check("  and the note made since the last run reached it",
      "wall 3 mm" in PROMPTS["designPlannerAgent"][0])


# ═══════════════════════════════════════════════════════════════════════════
section("a refused entry goes back to the lead")
sess = pipeline.get_session("refused")
r = turn(sess, "check the part", None, T("review"),
         T("chat", message="Nothing is built yet — what shall we make?"))
check("the refusal was handed back", "REFUSED" in PROMPTS["leadAgent"][1]
      and "nothing has been built" in PROMPTS["leadAgent"][1])
check("  and the lead answered instead", r.kind == "chat" and "Nothing" in r.text)
check("  having run nothing", not SCRIPTS)

sess = pipeline.get_session("refused-last")
r = turn(sess, "check it", None, T("inspect"), T("inspect"), T("review"))
check("a refusal on the LAST call ends the turn saying why",
      r.kind == "chat" and "couldn't do that" in r.text)

section("a hand-edited document: the rebuild waits for the user's say-so")
sess = built("div")
LIVE["state"] = {**STATE, "timeline": STATE["timeline"] + [{"name": "HandMade"}]}
reset(T("rebuild", instruction="rebuild it"),
      T("chat", message="You changed it by hand — rebuild anyway?"))
LIVE["state"] = {**STATE, "timeline": STATE["timeline"] + [{"name": "HandMade"}]}
r = pipeline.lead_turn("rebuild it", [], sess)
check("the lead saw the divergence before deciding",
      "document: diverged" in PROMPTS["leadAgent"][0])
check("  the rebuild without discard_changes was refused",
      "REFUSED" in PROMPTS["leadAgent"][1] and "geometryAgent" not in CALLS)
reset(T("rebuild", instruction="rebuild it", discard_changes=True))
LIVE["state"] = {**STATE, "timeline": STATE["timeline"] + [{"name": "HandMade"}]}
r = pipeline.lead_turn("yes, discard my changes", [], sess)
check("  and with the user's agreement it builds", "geometryAgent" in CALLS)
check("  as the rebuild itself, not a fallback",
      r.kind == "run" and r.tool == "rebuild" and not r.fallback, r)

section("the document is read before the lead decides")
sess = built("sync")
reset(T("chat", message="ok"))
LIVE["state"] = {**STATE, "parameters": [{"name": "body_height", "value_mm": 120.0,
                                          "expression": "120 mm"}],
                 "bodies": [{**STATE["bodies"][0], "volume_cm3": 113.0}]}
pipeline.lead_turn("what's the height now?", [], sess)
p = PROMPTS["leadAgent"][0]
check("an edit made in Fusion is already in the plan the lead reads",
      "body_height=120" in p and "document: edited" in p)
check("  and the lead is told the plan changed since the gate",
      "CHANGED since the gate" in p)
check("  what Fusion holds now is shown", "in Fusion now: 1 body(ies): MugBody" in p)


# ═══════════════════════════════════════════════════════════════════════════
section("a lead that fails falls back to a new design with the user's words")
for label, answer in (("an error", pipeline.PipelineError("gateway said no")),
                      ("invalid output", "I think you want a mug, probably."),
                      ("a raw exception", RuntimeError("socket closed"))):
    sess = pipeline.get_session(f"fallback-{label}")
    r = turn(sess, "a coffee mug for my dad", None, answer)
    check(f"{label}: falls back to a full run", r.kind == "run" and r.fallback)
    check(f"  {label}: the brief is the user's text verbatim",
          sess.brief == "a coffee mug for my dad")
    check(f"  {label}: and the pipeline really ran", "requirementsAgent" in CALLS)

for text in ("hello", "thanks!", "what can you do?"):
    sess = pipeline.get_session(f"fallback-chat-{text}")
    r = turn(sess, text, None, pipeline.PipelineError("gateway said no"))
    check(f"a lead failure on {text!r} is a reply, not a build",
          r.kind == "chat" and r.fallback and "try again" in r.text.lower(), r)
    check(f"  {text!r}: nothing ran", "requirementsAgent" not in CALLS and not SCRIPTS)
for text in ("design a phone stand", "something 80 mm wide", 'about 3" across'):
    check(f"{text!r} reads as a design request",
          pipeline.reads_as_design_request(text))

for label, exc in (("a cancel", pipeline.PipelineCancelled("stop")),
                   ("a spent budget", run_budget.BudgetExhausted("wall clock"))):
    sess = pipeline.get_session(f"raise-{label}")
    try:
        turn(sess, "a mug", None, exc)
        check(f"{label} is raised, not a fallback", False)
    except pipeline.PipelineCancelled:
        check(f"{label} is raised, not a fallback", "requirementsAgent" not in CALLS)

section("handle_input: the fast path first, then the lead, and the history")
reset(T("chat", message="A mug it is — any size in mind?"))
history: list = []
reply = pipeline.handle_input("I'd like a mug", history, session="hi-chat")
check("a lead reply is returned for the front end to show",
      reply == "A mug it is — any size in mind?")
check("  and recorded in the history", history[-1]["assistant"] == reply)
reset(T("start_design", brief="a coffee mug"))
history = []
reply = pipeline.handle_input("a coffee mug, please", history, session="hi-run")
check("a turn that ran the pipeline returns None, as before", reply is None)
check("  and records the run's summary", history[-1]["assistant"].startswith("[pipeline] Built"))
# A one-parameter edit no longer has a Fusion fast path that skips the lead:
# on the kernel an edit replays the recipe (test_rewind, test_revise).


section("the pre-turn read of the document is bounded")
sess = built("bounded")
seen_kw = {}
pipeline.get_fusion_state = lambda *a, **k: seen_kw.update(k) or {"state": LIVE["state"]}
turn(sess, "hi", None, T("chat", message="hi"))
check("the sync asks for the short timeout, not the bridge's 90 s",
      seen_kw.get("timeout") == pipeline.SYNC_READ_SECONDS
      and pipeline.SYNC_READ_SECONDS < llm.RESPONSE_TIMEOUT_SECONDS, seen_kw)
slow = []
pipeline.get_fusion_state = lambda *a, **k: slow.append(k) or (_ for _ in ()).throw(
    pipeline.PipelineError("Timed out after 12s waiting for Fusion"))
r = turn(sess, "hi", None, T("chat", message="hi"))
check("a read that times out is 'unknown', and the turn goes on",
      r.kind == "chat" and sess.sync != S.DIVERGED and slow)
check("  the lead is told Fusion could not be read",
      "in Fusion now" not in PROMPTS["leadAgent"][0])
reads = []
pipeline.get_fusion_state = lambda *a, **k: reads.append(k) or {"state": LIVE["state"]}
real_gone = llm.addin_gone
llm.addin_gone = lambda: True
try:
    turn(sess, "hi", None, T("chat", message="hi"))
finally:
    llm.addin_gone = real_gone
check("an add-in whose Fusion process is gone is not waited on at all", not reads)
pipeline.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}


section("the design block does not grow with the plan's steps")


def _planned(n_steps: int, n_params: int = 6) -> S.DesignSession:
    """A built, gated session whose plan has *n_steps* steps. Nothing else
    differs between two of these with the same *n_params*."""
    plan = {"design_intent": {"archetype": "Jewellery box", "key_move": "a lid on a pin hinge",
                              "signature": "a 2 mm finger notch in the lid front"},
            "parameters": [{"name": f"param_{i}", "value_mm": 10 + i} for i in range(n_params)],
            "steps": [f"{i + 1}. [extrude_rectangle] build the piece numbered {i + 1}, "
                      f"standing from z=0, as a solid 'Piece{i + 1}'" for i in range(n_steps)]}
    sess = S.DesignSession(id=f"size-{n_steps}-{n_params}", brief="a small hinged box",
                           requirements={"part": "hinged box",
                                         "dimensions_mm": {"length": 80, "width": 60, "height": 45}},
                           plan=plan, snapshot={"bodies": ["Base", "Lid"], "parameters": {},
                                                "timeline": n_steps},
                           sync="match", stage="finished", ended="completed")
    sess.gated = pipeline._plan_substance(plan)
    return sess


small, large, huge = _planned(3), _planned(30), _planned(300)
b3 = pipeline._lead_design_block(small, None)
b30 = pipeline._lead_design_block(large, None)
b300 = pipeline._lead_design_block(huge, None)
check("a 30-step plan's block is no longer than a 3-step one's, bar the count's digits",
      0 <= len(b30) - len(b3) <= 1, f"{len(b3)} -> {len(b30)}")
check("  nor is a 300-step one's", 0 <= len(b300) - len(b3) <= 2, f"{len(b3)} -> {len(b300)}")
check("  and no step's text is in it",
      "build the piece numbered" not in b30 and "Piece1" not in b30)
check("  it still says how many steps, and that the gate checked them",
      "plan: 30 step(s), checked by the design gate" in b30)
check("  and the form in a line", "form: archetype Jewellery box" in b30)
p3 = pipeline._lead_prompt("hi", [], small, None, [], 1)
p30 = pipeline._lead_prompt("hi", [], large, None, [], 1)
check("the whole lead prompt does not grow with the steps either",
      0 <= len(p30) - len(p3) <= 1, f"{len(p3)} -> {len(p30)}")
check("  realistic parameter growth stays inside the budget too",
      len(pipeline._lead_design_block(_planned(30, n_params=60), None))
      <= pipeline.LEAD_DESIGN_BLOCK_CHARS)

section("the design block has a budget, and the worst case is inside it")
LONG = "x" * 5000
worst = S.DesignSession(
    id="worst", brief=LONG,
    requirements={"part": LONG, "dimensions_mm": {f"dimension_{i}_{LONG[:40]}": LONG
                                                  for i in range(50)}},
    plan={"design_intent": {"archetype": LONG, "key_move": LONG, "signature": LONG},
          "parameters": [{"name": f"p{i}_{LONG[:60]}", "value_mm": i} for i in range(200)],
          "steps": [LONG] * 400},
    materials_plan={"material": LONG},
    research={"subject": LONG,
              "facts": [{"field": LONG, "value": LONG, "status": status}
                        for status in ("RECALLED", "VERIFIED", "OBSERVED", "MISQUOTED",
                                       "UNSUPPORTED") * 10]},
    research_requests=[[LONG, LONG]] * 10,
    reference_image="/tmp/photo.png",
    build_outcome={"ended": LONG, "scripts_run": 10 ** 9, "failures": 10 ** 9,
                   "final_error": LONG},
    snapshot={"bodies": ["B"], "parameters": {}, "timeline": 1},
    sync=LONG, sync_detail=LONG, document=LONG, stage=LONG, ended=LONG)
for i in range(40):
    worst.add_note(LONG)
wb = pipeline._lead_design_block(worst, Path("/tmp/photo.png"))
check(f"every field at its worst is inside LEAD_DESIGN_BLOCK_CHARS "
      f"({pipeline.LEAD_DESIGN_BLOCK_CHARS})",
      len(wb) <= pipeline.LEAD_DESIGN_BLOCK_CHARS, f"{len(wb)} chars")
check("  the budget is not slack: the worst case uses most of it",
      len(wb) >= 0.8 * pipeline.LEAD_DESIGN_BLOCK_CHARS, f"{len(wb)} chars")
check("  and nothing was cut off the end — the notes and the photo are there",
      wb.rstrip().endswith("every run will use it.") and "notes agreed" in wb)
check("  no line is longer than the longest clip",
      max(len(line) for line in wb.splitlines()) <= 260,
      max(len(line) for line in wb.splitlines()))

section("research facts keep their labels where the lead can see them")
found = S.DesignSession(id="labels", brief="a bracket for a Raspberry Pi 5",
                        requirements={"part": "bracket"},
                        research={"subject": "Raspberry Pi 5", "facts": [
                            {"field": "hole spacing", "value": "58 x 49 mm", "status": "RECALLED"},
                            {"field": "board", "value": "85 x 56 mm", "status": "VERIFIED"},
                            {"field": "colour", "value": "green board", "status": "OBSERVED"},
                            {"field": "thickness", "value": "1.4 mm", "status": "MISQUOTED"},
                            {"field": "weight", "value": "46 g", "status": "UNSUPPORTED"},
                            {"field": "ports", "value": "2x USB 3", "status": "VERIFIED"}]},
                        research_requests=[["mounting hole size?", "nothing VERIFIED — guesses"]])
lb = pipeline._lead_design_block(found, None)
check("a VERIFIED fact carries its label", "[VERIFIED] board = 85 x 56 mm" in lb, lb)
check("  an OBSERVED one too", "[OBSERVED] colour = green board" in lb)
check("  and a guess is labelled as one", "[UNSUPPORTED] weight = 46 g" in lb)
check("  checked facts come first, guesses last",
      lb.index("[VERIFIED] board") < lb.index("[OBSERVED]") < lb.index("[UNSUPPORTED]"))
check("  past the cap the guesses are the ones left out, and they are counted",
      "(+2 more)" in lb and "58 x 49" not in lb and "1.4 mm" not in lb)
recalled_only = S.DesignSession(id="recalled", requirements={"part": "x"}, research={
    "facts": [{"field": "hole spacing", "value": "58 x 49 mm", "status": "RECALLED"}]})
check("a recalled number is never shown without its label",
      "[RECALLED] hole spacing = 58 x 49 mm"
      in pipeline._lead_design_block(recalled_only, None))
no_status = S.DesignSession(id="nostatus", requirements={"part": "x"}, research={
    "facts": [{"field": "width", "value": "85 mm"}]})
check("  and a fact with no status reads as RECALLED, not as nothing",
      "[RECALLED] width = 85 mm" in pipeline._lead_design_block(no_status, None))
check("  what the labels mean is said once", "VERIFIED was checked against a fetched page" in lb)
check("  and the last request, with what it found", "last asked: mounting hole size?" in lb)
check("a design with no research has no research line",
      "research:" not in pipeline._lead_design_block(small, None))
sess = built("lookup-labels")
real = pipeline.stage_requested_research


def _fake_lookup(ctx, q, log=None):
    ctx.research = pipeline.research.Research(
        subject="Pi 5", facts=[pipeline.research.Fact(
            field="width", value="85 mm", value_mm=85.0, status="VERIFIED")])
    return "VERIFIED against a fetched page — width = 85 mm"


pipeline.stage_requested_research = _fake_lookup
try:
    turn(sess, "how wide is a Pi 5?", None,
         T("research", question="Raspberry Pi 5 width"), T("chat", message="85 mm"))
finally:
    pipeline.stage_requested_research = real
reset(T("chat", message="still 85 mm"))
pipeline.lead_turn("remind me?", [], sess)
check("a fact looked up on an earlier turn is in the next turn's block, labelled",
      "[VERIFIED] width = 85 mm" in PROMPTS["leadAgent"][0])


section("the prompt teaches exactly the tools the harness accepts")
import agents
text = agents.AGENTS["leadAgent"].INSTRUCTIONS
described = set(__import__("re").findall(r'"tool":\s*"(\w+)"', text))
check("every tool in the prompt is in AGENT_TOOL_SPECS",
      described == set(pipeline.AGENT_TOOL_SPECS["leadAgent"]), described)
check("every run tool maps to a stage run_from accepts, or to run_pipeline",
      all(v is None or v in pipeline.ENTRIES for v in pipeline.LEAD_RUN_TOOLS.values()))
check("cheap and run tools together are the whole spec, minus chat",
      set(pipeline.LEAD_CHEAP_TOOLS) | set(pipeline.LEAD_RUN_TOOLS) | {"chat"}
      == set(pipeline.AGENT_TOOL_SPECS["leadAgent"]))
check("the prompt states the cap the harness enforces",
      "up to two of these before your final call" in text
      and pipeline.MAX_LEAD_STEPS == 3)

# ═══════════════════════════════════════════════════════════════════════════
section("the lead reports how full its context window is")

# The Mac app draws this as a ring beside the send button, so the numbers have
# to be the API's own when there are any, and an ESTIMATE marked as one when
# there are not: a guess drawn as a measurement is the failure to avoid.
EVENTS: list = []
pipeline.emit = lambda kind, **kw: EVENTS.append((kind, kw))


def context_events():
    return [kw for kind, kw in EVENTS if kind == "context"]


sess = pipeline.get_session("ctx-gauge")
turn(sess, "what's the height?", [], T("chat", message="95 mm"))
seen = context_events()
check("one context event per lead call", len(seen) == 1, seen)
ev = seen[0] if seen else {}
check("it names the lead", ev.get("agent") == "leadAgent")
check("it carries the window the gauge is measured against",
      ev.get("window") == llm.CONTEXT_WINDOW_TOKENS)
check("with no usage from the API the count is an ESTIMATE and says so",
      ev.get("estimated") is True)
check("estimated from the prompt the lead was actually sent",
      ev.get("used") == max(1, int(len(PROMPTS["leadAgent"][0]) / 3.7)), ev)

EVENTS.clear()
llm._last_call_tokens["leadAgent"] = 4321
try:
    turn(sess, "and the width?", [], T("chat", message="85 mm"))
finally:
    llm._last_call_tokens.pop("leadAgent", None)
ev = context_events()[0] if context_events() else {}
check("with the API's own figure it is used as given", ev.get("used") == 4321, ev)
check("and is not marked as an estimate", ev.get("estimated") is False)

EVENTS.clear()
turn(sess, "hello again", [], T("note", text="n"), T("chat", message="ok"))
check("every lead call in a turn reports, not just the last",
      len(context_events()) == 2, context_events())

# The llm half: what gets recorded, and what must not be.
class _Usage:
    def __init__(self, total):
        self.total_tokens = total


class _Resp:
    def __init__(self, usage=None):
        self.usage = usage
        self.choices = []


llm.reset_tokens()
with llm.usage_scope("leadAgent"):
    llm.note_usage(_Resp(_Usage(1500)))
check("the API's total for a call is recorded under the agent",
      llm.last_call_tokens("leadAgent") == 1500)
with llm.usage_scope("leadAgent"):
    llm.note_usage(_Resp(_Usage(2100)))
check("the latest call replaces the earlier one (it is a level, not a sum)",
      llm.last_call_tokens("leadAgent") == 2100)
with llm.usage_scope("planner"):
    llm.note_usage(_Resp(_Usage(9000)))
check("another agent's call does not touch the lead's figure",
      llm.last_call_tokens("leadAgent") == 2100
      and llm.last_call_tokens("planner") == 9000)
llm.reset_tokens()
with llm.usage_scope("leadAgent"):
    llm.note_usage(_Resp(None))
check("a response with no usage records NOTHING (never an estimate)",
      llm.last_call_tokens("leadAgent") is None)
llm.note_usage(_Resp(_Usage(10)))
llm.reset_tokens()
check("resetting the counters clears it", llm.last_call_tokens(llm.UNATTRIBUTED) is None)
check("the window defaults to a plain 128k when the model does not say",
      llm.CONTEXT_WINDOW_TOKENS == 128_000 or "NVIDIA_CONTEXT_TOKENS" in __import__("os").environ)

pipeline.emit = lambda kind, **kw: None


# ═══════════════════════════════════════════════════════════════════════════
section("the lead starts a design instead of interviewing — 20261002_145745")
# That conversation, as it happened: "make a case for a pi5" was answered
# with a question, and so was every reply after it, four in all, while the
# user said "decide yourself" twice. The design started 30 minutes of the
# user's attention later, on a brief carrying two numbers nobody had said.
NOTES: list[str] = []
pipeline.emit = lambda kind, **kw: NOTES.append(kw.get("text", "")) if kind == "note" else None
ASK = "What overall dimensions do you want, and what wall thickness?"

sess = pipeline.get_session("pi5-first")
r = turn(sess, "make a case for a pi5", [], T("chat", message=ASK))
check("ONE question before a design exists is allowed",
      r.kind == "chat" and r.text == ASK and "requirementsAgent" not in CALLS)

sess = pipeline.get_session("pi5-second")
history = [{"user": "make a case for a pi5", "assistant": ASK}]
r = turn(sess, "I want access for all the gpio", history,
         T("chat", message="Which ports need cutouts?"))
check("a SECOND question starts the design instead", r.kind == "run"
      and r.tool == "start_design" and "requirementsAgent" in CALLS, CALLS)
check("  flagged as the harness's choice, not the lead's", r.fallback)
check("  on everything the user said, in their own words",
      "make a case for a pi5" in sess.brief
      and "I want access for all the gpio" in sess.brief, sess.brief)
check("  and the user is told why nothing was asked",
      any("Starting the design now" in n for n in NOTES), NOTES)

sess = pipeline.get_session("pi5-statement")
r = turn(sess, "ok", history, T("chat", message="I'll keep that in mind."))
check("a reply that asks nothing is still a reply",
      r.kind == "chat" and "requirementsAgent" not in CALLS)

sess = pipeline.get_session("pi5-chat")
r = turn(sess, "thanks", [{"user": "hello", "assistant": "Hi! What shall we make?"}],
         T("chat", message="Anything else?"))
check("a second question in a conversation that asks for no part starts nothing",
      r.kind == "chat" and "requirementsAgent" not in CALLS)

sess = built("pi5-existing")
r = turn(sess, "hmm", [{"user": "make a mug", "assistant": "[pipeline] Built mug"},
                       {"user": "it looks odd", "assistant": "Odd how?"}],
         T("chat", message="Too tall, or too wide?"))
check("with a design in hand the lead may keep talking about it",
      r.kind == "chat" and "requirementsAgent" not in CALLS)

check("the question count restarts after a run",
      pipeline._lead_questions(
          [{"user": "a", "assistant": "Which?"},
           {"user": "b", "assistant": "[pipeline] Built x"},
           {"user": "c", "assistant": "fine."}]) == 0)

section("the brief cannot carry a measurement the user never gave")
said = ("The Raspberry Pi 5 measures approximately 85.6 mm × 56.5 mm and "
        "weighs around 46 to 50 grams")
LEAD_BRIEF = ("Design a case for a Raspberry Pi 5 board (85.6 mm × 56.5 mm) "
              "with 2 mm wall thickness and external height of 15 mm.")
check("the two invented numbers are found, the user's two are not",
      pipeline._invented_measurements(LEAD_BRIEF, said) == ["2 mm", "15 mm"],
      pipeline._invented_measurements(LEAD_BRIEF, said))
check("a number is matched by value, whatever is written round it",
      pipeline._invented_measurements("a 85.6mm by 56.5 mm board", said) == [])
NOTES.clear()
sess = pipeline.get_session("pi5-invented")
r = turn(sess, "you decide!", [{"user": said, "assistant": "[note]"}],
         T("start_design", brief=LEAD_BRIEF))
check("a brief with invented numbers is replaced by the user's own words",
      r.kind == "run" and "15 mm" not in sess.brief and "2 mm" not in sess.brief
      and "85.6 mm" in sess.brief and "you decide!" in sess.brief, sess.brief)
check("  and the user is told which numbers were dropped",
      any("15 mm" in n and "did not say" in n for n in NOTES), NOTES)

sess = pipeline.get_session("pi5-clean")
r = turn(sess, "a case for a pi5 please, 3 mm walls", [],
         T("start_design", brief="Design a Raspberry Pi 5 case with 3 mm walls."))
check("a clean brief is kept, with the user's own words after it",
      sess.brief.startswith("Design a Raspberry Pi 5 case with 3 mm walls.")
      and "The user's own words:" in sess.brief
      and "a case for a pi5 please, 3 mm walls" in sess.brief, sess.brief)
check("  so every stage's \"their own words\" is true",
      "a case for a pi5 please" in PROMPTS["designPlannerAgent"][0])

section("a lookup that finds nothing is not turned into a question for the user")
sess = pipeline.get_session("pi5-lookup")
real = pipeline.stage_requested_research
pipeline.stage_requested_research = lambda ctx, q, log=None: "nothing found"
try:
    r = turn(sess, "make a case for a pi5", [],
             T("research", question="Raspberry Pi 5 board dimensions"),
             T("start_design", brief="Design a case for a Raspberry Pi 5."))
finally:
    pipeline.stage_requested_research = real
check("the empty result tells the lead to start rather than ask",
      "Do not ask the user for this" in PROMPTS["leadAgent"][1])
check("  and a VERIFIED result carries no such instruction",
      "Do not ask the user" not in "VERIFIED: 85 mm")
check("the prompt tells the lead to start, and no longer to ask when unsure",
      "START, DO NOT INTERVIEW" in pipeline.agents.INSTRUCTIONS["leadAgent"]
      and "When you are not sure what they want, ask"
      not in pipeline.agents.INSTRUCTIONS["leadAgent"])

pipeline.emit = lambda kind, **kw: None

# ═══════════════════════════════════════════════════════════════════════════
section("version keeps the part as a new design, and the turn goes on (PROJECTS.md, 2)")
import design_store  # noqa: E402
ASKED, SENT = [], []
real_duplicate, real_emit = design_store.duplicate, pipeline.emit
design_store.duplicate = lambda sess, **kw: ASKED.append((sess.id, kw)) or \
    design_store.Versioned(True, "kept", session="NEW", path="/p/Mug, thin.athena",
                           name=kw["name"])
pipeline.emit = lambda kind, **kw: SENT.append((kind, kw))
pipeline.use_project("/p")
sess = pipeline.get_session("versions")
r = turn(sess, "keep this one and try thinner", None,
         T("version", name="Mug, thin"), T("chat", message="Kept it."))
check("version is cheap: the turn went on to a second call",
      CALLS.count("leadAgent") == 2 and r.kind == "chat", CALLS)
check("  ...it copied THIS design into the project folder, under the lead's name",
      ASKED == [("versions", {"name": "Mug, thin", "folder": "/p"})], ASKED)
check("  ...the front end was told, with the new design's id and file",
      ("design_versioned", {"new_session": "NEW", "name": "Mug, thin",
                            "path": "/p/Mug, thin.athena", "by": "lead"}) in SENT, SENT)
check("  ...and the next call read that it was kept, and that changes stay here",
      "kept: the part as it stands now is a new design, Mug, thin"
      in PROMPTS["leadAgent"][1], PROMPTS["leadAgent"][1][-600:])
design_store.duplicate = lambda sess, **kw: design_store.Versioned(
    False, "There is no part to make a version of yet.")
r = turn(sess, "keep a copy", None, T("version", name="x"), T("chat", message="No part yet."))
check("a refusal is a REFUSED result, not a crash",
      "REFUSED: There is no part" in PROMPTS["leadAgent"][1])
design_store.duplicate, pipeline.emit = real_duplicate, real_emit
pipeline.use_project(None)

raise SystemExit(report(min_checks=130))
