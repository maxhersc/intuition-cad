"""The rewind agent's one call, and the lead's way into it. No kernel needed.

REWIND.md is the note. `test_rewind_edit` proves the changes, `test_rewind`
proves the replay in a real document. This is the part between them that only
a model touches: what `rewindAgent` is shown, what the harness does with what
it answers (apply it, refuse it, give it one more try), and how the lead gets
here. The model is scripted; nothing reaches a document.
"""

import json

from _harness import check, report, section

import agents
import pipeline
import session as design_session
import tui

PLAN = {
    "design_intent": {}, "parameters": [{"name": "plate_t", "value_mm": 4}],
    "steps": ["1. [user_parameters] plate_t.",
              "2. [extrude_rectangle] 'Lid' 60 x 40 x plate_t.",
              "3. [hole] 'Lid' at (20, 10), Ø3.4.",
              "4. [chamfer_edges] 'Lid' 0.5 on the top edges."],
}
RECIPE = [
    {"seq": 0, "plan_step": 1, "action": "user_parameters",
     "args": {"names": "plate_t", "values_mm": "4"},
     "timeline_before": 0, "params_before": []},
    {"seq": 1, "plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40,
              "height_mm": "plate_t"},
     "timeline_before": 0, "params_before": ["plate_t"]},
    {"seq": 2, "plan_step": 3, "action": "hole",
     "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
              "dia_mm": 3.4},
     "timeline_before": 1, "params_before": ["plate_t"]},
    {"seq": 3, "plan_step": 4, "action": "chamfer_edges",
     "args": {"body_name": "Lid", "distance_mm": 0.5},
     "timeline_before": 2, "params_before": ["plate_t"]},
]
STATE = {"design_name": "T", "bodies": [{"name": "Lid", "volume_cm3": 9.0,
                                         "is_solid": True}],
         "parameters": [{"name": "plate_t", "value_mm": 4.0}], "timeline": []}

CALLS: list[str] = []
PROMPTS: dict[str, list[str]] = {}
SCRIPT: dict[str, list[dict]] = {}
EVENTS: list[dict] = []
LOGGED: list = []


def fake_decision(agent, prompt, image_path=None, status=None):
    PROMPTS.setdefault(agent, []).append(prompt)
    replies = SCRIPT[agent]
    reply = replies[min(CALLS.count(agent), len(replies) - 1)]
    CALLS.append(agent)
    return pipeline.parse_agent_output(json.dumps(reply), agent)


pipeline.get_agent_decision = fake_decision
pipeline.emit = lambda kind, **kw: EVENTS.append({"kind": kind, **kw})


def log(agent, decision, response=None):
    LOGGED.append((agent, decision, response))


def fresh(script):
    CALLS.clear()
    PROMPTS.clear()
    EVENTS.clear()
    LOGGED.clear()
    SCRIPT.clear()
    SCRIPT.update(script)
    ctx = pipeline.PipelineContext(brief="a lid plate")
    ctx.requirements = {"part": "lid plate"}
    ctx.plan = json.loads(json.dumps(PLAN))
    ctx.state = STATE
    ctx.state_text = pipeline.format_state_for_prompt(STATE)
    return ctx


def rewind(*changes):
    return {"thought": "the change", "tool": "rewind", "changes": list(changes)}


WIDER = {"change": "number", "entry": 3, "slot": "dia_mm", "to": 6}
COUNTERBORE = {"change": "add", "after": 3, "action": "counterbore",
               "slots": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
                         "clearance_dia_mm": 3.4, "head_dia_mm": 6,
                         "head_depth_mm": 2},
               "step": "[counterbore] 'Lid' M3 head at (20, 10)"}


def ask(ctx):
    return pipeline.stage_rewind_changes(ctx, PLAN, RECIPE, "make the hole wider",
                                         "make the hole bigger", log)


section("the agent is shown the part, the actions that built it, and the catalog")
ctx = fresh({"rewindAgent": [rewind(WIDER)]})
got = ask(ctx)
prompt = PROMPTS["rewindAgent"][0]
check("one call, and the changes come back applied",
      CALLS == ["rewindAgent"] and not isinstance(got, str)
      and got.recipe[2]["args"]["dia_mm"] == 6 and got.first == 2, got)
check("  ...it was shown the actions numbered, with their slots and plan steps",
      "NAME THEM BY THESE NUMBERS" in prompt
      and "3. [hole] body_name=Lid, center_x_mm=20, center_y_mm=10, dia_mm=3.4  "
          "(plan step 3)" in prompt, prompt[-3500:])
check("  ...the plan beside them, for what each was for",
      "3. [hole] 'Lid' at (20, 10), Ø3.4." in prompt)
check("  ...the part as it stands",
      "THE PART AS IT STANDS" in prompt and "plate_t" in prompt)
check("  ...every action in the catalog WITH its slots (to add one it was not "
      "built with)",
      "[counterbore]" in prompt and "head_depth_mm" in prompt and "more_centers_mm" in prompt)
check("  ...the change, in the lead's words and the user's",
      "make the hole wider" in prompt and "Their own words: make the hole bigger" in prompt)
check("  ...and the harness's own check on what it wrote went to the log",
      LOGGED and LOGGED[-1][2]["changes"] == got.lines, LOGGED)
check("  ...and the changed plan was announced",
      any(e["kind"] == "plan" and len(e["steps"]) == 4 for e in EVENTS))

section("a refusal goes back once, with its reason, and no more")
ctx = fresh({"rewindAgent": [rewind({"change": "number", "entry": 9, "slot": "dia_mm",
                                     "to": 6}), rewind(WIDER)]})
got = ask(ctx)
check("changes naming an entry that does not exist are refused, and the second try applies",
      CALLS == ["rewindAgent", "rewindAgent"] and not isinstance(got, str)
      and got.recipe[2]["args"]["dia_mm"] == 6, (CALLS, got))
second = PROMPTS["rewindAgent"][1]
check("  ...the second prompt carries what it wrote and why it was refused",
      "YOUR LAST CHANGES WERE REFUSED" in second and "there is no entry 9" in second
      and '"entry": 9' in second, second[-1500:])
check("  ...and the first prompt had no such block",
      "YOUR LAST CHANGES WERE REFUSED" not in PROMPTS["rewindAgent"][0])

ctx = fresh({"rewindAgent": [rewind(dict(COUNTERBORE, slots={
    "body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10})), rewind(COUNTERBORE)]})
got = ask(ctx)
check("an add the catalog would not render (sizes missing) is refused BEFORE anything "
      "moves, then fixed",
      CALLS == ["rewindAgent", "rewindAgent"] and not isinstance(got, str)
      and got.recipe[3]["action"] == "counterbore"
      and "would not build" in PROMPTS["rewindAgent"][1], (CALLS, got))

ctx = fresh({"rewindAgent": [rewind({"change": "remove", "entry": 9})]})
got = ask(ctx)
check("two refusals in a row end it with the reason, after exactly two calls",
      CALLS == ["rewindAgent", "rewindAgent"] and isinstance(got, str)
      and "there is no entry 9" in got, (CALLS, got))

section("cannot ends it at once, with nothing changed")
ctx = fresh({"rewindAgent": [{"thought": "no", "tool": "cannot",
                              "reason": "no action makes a knurled grip"}]})
got = ask(ctx)
check("one call, and the reason is what comes back",
      CALLS == ["rewindAgent"] and got == "no action makes a knurled grip", (CALLS, got))
check("  ...and it was logged as a refusal to change, not as changes",
      LOGGED[-1][2] == {"cannot": "no action makes a knurled grip"}, LOGGED)

section("what the agent may say is typed at the boundary")
check("rewind needs its `changes` as a list",
      pipeline.AGENT_TOOL_SPECS["rewindAgent"]["rewind"] == {"changes": list}
      and pipeline.AGENT_TOOL_SPECS["rewindAgent"]["cannot"] == {"reason": str}
      and "pause" in pipeline.AGENT_TOOL_SPECS["rewindAgent"])
try:
    pipeline.parse_agent_output(json.dumps({"thought": "x", "tool": "rewind",
                                            "changes": "make it wider"}), "rewindAgent")
    rejected = False
except pipeline.PipelineError:
    rejected = True
check("  ...a string where the list goes is rejected, not iterated by character",
      rejected)
check("the agent is registered, and routed to the ordinary text model",
      agents.AGENTS["rewindAgent"].NAME == "rewindAgent"
      and pipeline.model_for("rewindAgent") == pipeline.llm.MODEL)

section("rewind is refused, with the reason, when there is no part to change")


def built_session(**over):
    sess = design_session.DesignSession(
        id="rewind-test", brief="a lid plate", requirements={"part": "lid plate"},
        plan=json.loads(json.dumps(PLAN)), recipe=[dict(e) for e in RECIPE],
        ended="completed", sync=design_session.MATCH)
    for k, v in over.items():
        setattr(sess, k, v)
    return sess


check("a finished build in the open document can be rewound",
      pipeline.entry_refusal(built_session(), "rewind", "wider hole") == "")
check("  ...but not with no instruction",
      "needs an instruction" in pipeline.entry_refusal(built_session(), "rewind", ""))
for what, (over, said) in {
    "no plan": (dict(plan=None), "no plan to change"),
    "no recipe": (dict(recipe=[]), "replan instead"),
    "an unlabelled action": (dict(recipe=RECIPE + [{"action": "hole", "plan_step": None}]),
                             "not tied to a plan step"),
    "a stopped run": (dict(ended="cancelled"), "ended cancelled part way"),
    "another document": (dict(sync=design_session.FOREIGN, sync_detail="none of its bodies"),
                         "not this design's last build"),
}.items():
    got = pipeline.entry_refusal(built_session(**over), "rewind", "wider hole")
    check(f"refused on {what}, saying so", said in got, got)
check("rewind is an entry, run by run_from",
      "rewind" in pipeline.ENTRIES and "rewind" not in pipeline.BUILDING_ENTRIES)

section("the lead sees whether it is available, and can call it")
block = pipeline._lead_design_block(built_session(), None)
check("the design block says amend and rewind are available",
      "changes: amend is available; rewind is available" in block, block)
block = pipeline._lead_design_block(built_session(ended="cancelled"), None)
check("  ...or why not, in the harness's words",
      "amend is NOT available — the last run ended cancelled" in block
      and "(nor is rewind)" in block, block)
check("rewind is a lead tool that starts its own entry",
      pipeline.AGENT_TOOL_SPECS["leadAgent"]["rewind"] == {"instruction": str}
      and pipeline.LEAD_RUN_TOOLS["rewind"] == "rewind")
_seen = []
_real = pipeline.run_from, pipeline.sync_session
pipeline.run_from = lambda sess, start, instruction="", **kw: (
    _seen.append((start, instruction, kw.get("user_words"))) or "changed")
pipeline.sync_session = lambda sess: None
SCRIPT.clear()
CALLS.clear()
SCRIPT["leadAgent"] = [{"thought": "a change", "tool": "rewind",
                        "instruction": "Make the hole 6 mm."}]
try:
    result = pipeline.lead_turn("make the hole bigger", [], built_session())
finally:
    pipeline.run_from, pipeline.sync_session = _real
check("a lead that chooses rewind starts the rewind entry, with the user's words",
      result.kind == "run" and _seen == [("rewind", "Make the hole 6 mm.",
                                          "make the hole bigger")], (_seen, result))
lead = agents.AGENTS["leadAgent"].INSTRUCTIONS
check("the lead's prompt makes rewind the default and amend its fallback",
      '"tool": "rewind"' in lead and "→ rewind. That is the default for any" in lead
      and "amend is for a change rewind said it could not" in lead, lead[-3000:])
check("  ...and the agent's own prompt names only tools it has",
      set(__import__("re").findall(r'"tool":\s*"(\w+)"',
                                   agents.AGENTS["rewindAgent"].INSTRUCTIONS))
      == {"rewind", "cannot", "pause"})
check("the terminal shows the stage by a short name",
      tui._STAGE_NAMES.get("Changing the part") == "Rewind")

raise SystemExit(report(min_checks=33))
