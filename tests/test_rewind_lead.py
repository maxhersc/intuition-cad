"""The lead writes a change to a built part, and the harness checks it. No kernel needed.

REWIND.md is the note. `test_rewind_edit` proves the changes, `test_rewind`
proves the replay in a real document. This is the part between them: what the
lead is shown when it looks at the recipe, what the entry refuses and says, and
the lead's own loop — look, write the change, be told why it was refused, write
it again — inside its three calls a turn. There is no agent for it: the lead
writes the changes itself, and the model is scripted here to do so.
"""

import json

from _harness import check, report, section

import agents
import fusion_actions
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

pipeline._quick_state = lambda: STATE

WIDER = {"change": "number", "entry": 3, "slot": "dia_mm", "to": 6}
COUNTERBORE = {"change": "add", "after": 3, "action": "counterbore",
               "slots": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
                         "clearance_dia_mm": 3.4, "head_dia_mm": 6,
                         "head_depth_mm": 2},
               "step": "[counterbore] 'Lid' M3 head at (20, 10)"}


def built_session(**over):
    sess = design_session.DesignSession(
        id="rewind-test", brief="a lid plate", requirements={"part": "lid plate"},
        plan=json.loads(json.dumps(PLAN)), recipe=[dict(e) for e in RECIPE],
        ended="completed", sync=design_session.MATCH)
    for k, v in over.items():
        setattr(sess, k, v)
    return sess


section("`recipe` shows the lead what a change is written against")
look = pipeline._lead_recipe(built_session())
check("the actions are numbered, one line each, with their slots and plan steps",
      "3. [hole] body_name=Lid, center_x_mm=20, center_y_mm=10, dia_mm=3.4  "
      "(plan step 3)" in look, look[:1500])
check("  ...with the plan's parameters, so a value can name one",
      "THE PLAN'S PARAMETERS (a value may name one of these, and nothing else): "
      "plate_t = 4 mm" in look, look[:900])
check("  ...beside the plan, for what each was for",
      "3. [hole] 'Lid' at (20, 10), Ø3.4." in look)
check("  ...and the catalog's index, with the slots of the actions the part uses",
      "[counterbore]" in look and "dia_mm: hole diameter" in look, look[-800:])
check("  ...but not the slots of one it does not use",
      "head_depth_mm" not in look)
look = pipeline._lead_recipe(built_session(), ["counterbore"])
check("naming an action in `actions` shows its slots, so it can be added",
      "head_depth_mm" in look and "NOT IN THE CATALOG" not in look)
check("  ...and one that does not exist is said not to",
      "NOT IN THE CATALOG: teleport" in pipeline._lead_recipe(built_session(), ["teleport"]))
check("with nothing to change it says so, in the harness's words",
      pipeline._lead_recipe(built_session(ended="cancelled")).startswith("REFUSED")
      and "ended cancelled" in pipeline._lead_recipe(built_session(ended="cancelled")))
check("the look is bounded: the whole of it is a few thousand characters, "
      "not the catalog's full slot detail",
      # Relative to the catalog, which grows: the full slot detail of every
      # action is several times this (47 KB at 51 actions); the index alone
      # is a few thousand characters.
      len(pipeline._lead_recipe(built_session()))
      < len(fusion_actions.builder_view(None)) / 2,
      len(pipeline._lead_recipe(built_session())))

section("the entry checks the changes before anything runs")
check("a valid change is accepted",
      pipeline.entry_refusal(built_session(), "rewind", "wider hole",
                             changes=[WIDER]) == "")
for what, changes, said in [
    ("no changes", None, "at least one"),
    ("an entry that does not exist",
     [{"change": "remove", "entry": 9}], "there is no entry 9"),
    ("an action not in the catalog",
     [dict(COUNTERBORE, action="teleport")], "not in the catalog"),
    ("a slot the action does not have",
     [{"change": "number", "entry": 3, "slot": "radius_mm", "to": 2}], "has no slot"),
]:
    got = pipeline.entry_refusal(built_session(), "rewind", "x", changes=changes)
    check(f"refused on {what}, saying so", said in got, got)
check("  ...but not with no instruction",
      "needs an instruction" in pipeline.entry_refusal(
          built_session(), "rewind", "", changes=[WIDER]))
check("an add with no plan line is accepted: the harness writes one",
      pipeline.entry_refusal(built_session(), "rewind", "counterbore",
                             changes=[{k: v for k, v in COUNTERBORE.items() if k != "step"}]) == "")
for what, (over, said) in {
    "no plan": (dict(plan=None), "no plan to change"),
    "no recipe": (dict(recipe=[]), "replan instead"),
    "an unlabelled action": (dict(recipe=RECIPE + [{"action": "hole", "plan_step": None}]),
                             "not tied to a plan step"),
    "a stopped run": (dict(ended="cancelled"), "ended cancelled part way"),
    "another document": (dict(sync=design_session.FOREIGN, sync_detail="none of its bodies"),
                         "not this design's last build"),
}.items():
    got = pipeline.entry_refusal(built_session(**over), "rewind", "wider hole",
                                 changes=[WIDER])
    check(f"refused on {what}, saying so", said in got, got)
check("rewind is an entry, run by run_from",
      "rewind" in pipeline.ENTRIES and "rewind" not in pipeline.BUILDING_ENTRIES)

section("a change the catalog would not render is refused before a run opens")
RAN: list = []
_real_run = pipeline._run_rewind
pipeline._run_rewind = lambda sess, instruction, rewound, *a, **k: (
    RAN.append((instruction, rewound.lines)) or "changed")
try:
    sizeless = dict(COUNTERBORE, slots={"body_name": "Lid", "center_x_mm": 20,
                                        "center_y_mm": 10})
    try:
        pipeline.run_from(built_session(), "rewind", "counterbore the hole",
                          changes=[sizeless])
        refused = ""
    except pipeline.EntryRefused as exc:
        refused = str(exc)
    check("an add with no sizes is refused with the catalog's own words, and "
          "nothing ran", "entry 4 would not build" in refused and RAN == [], (refused, RAN))
    got = pipeline.run_from(built_session(), "rewind", "wider hole", changes=[WIDER])
    check("a change that renders reaches the run, with its changes applied",
          got == "changed" and len(RAN) == 1 and RAN[0][1] == ["entry 3 [hole] dia_mm 3.4 -> 6"],
          (got, RAN))
finally:
    pipeline._run_rewind = _real_run

section("the lead looks, writes a change, is told why it was refused, writes it again")
CALLS: list[str] = []
PROMPTS: list[str] = []
SCRIPT: list[dict] = []


def fake_decision(agent, prompt, image_path=None, status=None):
    PROMPTS.append(prompt)
    reply = SCRIPT[min(len(CALLS), len(SCRIPT) - 1)]
    CALLS.append(agent)
    return pipeline.parse_agent_output(json.dumps(reply), agent)


pipeline.get_agent_decision = fake_decision
pipeline.emit = lambda kind, **kw: None
_ran = []
_real = pipeline._run_rewind, pipeline.sync_session
pipeline._run_rewind = lambda sess, instruction, rewound, user_words="", *a, **k: (
    _ran.append((instruction, rewound.lines, user_words)) or "changed")
pipeline.sync_session = lambda sess: None
SCRIPT[:] = [
    {"thought": "look first", "tool": "recipe", "actions": ["counterbore"]},
    {"thought": "write it", "tool": "rewind", "instruction": "Counterbore the hole.",
     "changes": [{"change": "remove", "entry": 9}]},
    {"thought": "again", "tool": "rewind", "instruction": "Counterbore the hole.",
     "changes": [COUNTERBORE]},
]
try:
    result = pipeline.lead_turn("counterbore the screw hole", [], built_session())
finally:
    pipeline._run_rewind, pipeline.sync_session = _real
check("three lead calls, and no other agent was asked",
      CALLS == ["leadAgent"] * 3, CALLS)
check("  ...the second call was shown the look at the recipe",
      "THE ACTIONS THAT BUILT THE PART" in PROMPTS[1] and "head_depth_mm" in PROMPTS[1])
check("  ...the third was told what was wrong with the first change, and by whom",
      "REFUSED" in PROMPTS[2] and "there is no entry 9" in PROMPTS[2], PROMPTS[2][-900:])
check("  ...beside the reason it saw the change it had written, to correct rather than redo",
      '"changes": [{"change": "remove", "entry": 9}]' in PROMPTS[2]
      and '"instruction": "Counterbore the hole."' in PROMPTS[2], PROMPTS[2][-1100:])
check("  ...and the corrected change ran, with the user's own words beside it",
      result.kind == "run" and result.tool == "rewind" and len(_ran) == 1
      and _ran[0][0] == "Counterbore the hole."
      and _ran[0][1][0].startswith("added [counterbore] as plan step 4")
      and _ran[0][2] == "counterbore the screw hole", (result, _ran))

PROMPTS.clear()
CALLS.clear()
SCRIPT[:] = [{"thought": "w", "tool": "rewind", "instruction": "x",
              "changes": [{"change": "remove", "entry": 9}]}]
pipeline.sync_session = lambda sess: None
try:
    result = pipeline.lead_turn("remove it", [], built_session())
finally:
    pipeline.sync_session = _real[1]
check("a lead that keeps writing a change the harness refuses runs out of turns "
      "(the three, and the two more a rewind is given), and the user is told why",
      CALLS == ["leadAgent"] * (pipeline.MAX_LEAD_STEPS + pipeline.REWIND_RETRY_STEPS)
      and result.kind == "chat" and "there is no entry 9" in result.text, (CALLS, result))

section("a real build's unlabelled action does not make the part unchangeable")
FILLETS = [dict(e) for e in RECIPE[:3]] + [
    {"seq": 3, "plan_step": None, "action": "chamfer_edges",
     "args": {"body_name": "Lid", "distance_mm": 0.5, "where": "top"},
     "timeline_before": 2, "params_before": ["plate_t"]},
    {"seq": 4, "plan_step": 4, "action": "chamfer_edges",
     "args": {"body_name": "Lid", "distance_mm": 0.5, "where": "bottom"},
     "timeline_before": 3, "params_before": ["plate_t"]},
]
unlabelled = built_session(recipe=FILLETS)
check("a recipe with an action sent without its plan step is refused for both paths",
      "not tied to a plan step" in pipeline.amend_refusal(unlabelled))
_notes = []
pipeline.emit = lambda kind, **kw: _notes.append(kw.get("text", ""))
_real_sync = pipeline.sync_session
pipeline.sync_session = lambda sess: None
SCRIPT[:] = [{"thought": "hi", "tool": "chat", "message": "hello"}]
CALLS.clear()
try:
    pipeline.lead_turn("hello", [], unlabelled)
finally:
    pipeline.sync_session = _real_sync
    pipeline.emit = lambda kind, **kw: None
check("at the start of a turn the session is healed from the twin beside it",
      pipeline.amend_refusal(unlabelled) == ""
      and unlabelled.recipe[3]["plan_step"] == 4
      and unlabelled.recipe[3]["plan_step_inferred"] is True, unlabelled.recipe[3])
check("  ...and the user is told it was a guess",
      any("1 action(s) the last build sent without a plan step" in t for t in _notes), _notes)
withprev = built_session(recipe=[dict(e) for e in RECIPE],
                         previous={"plan": PLAN, "recipe": FILLETS})
pipeline._heal_recipe_labels(withprev)
check("  ...the previous recipe, kept for undo, is healed the same way",
      withprev.previous["recipe"][3]["plan_step"] == 4, withprev.previous["recipe"][3])
other = built_session(recipe=RECIPE + [{"action": "hole", "plan_step": None, "args": {}}])
pipeline._heal_recipe_labels(other)
check("an action with no twin is left alone, and the part is still refused",
      "not tied to a plan step" in pipeline.amend_refusal(other))

section("the protocol arrives with the look and is gone with the turn")
PROTOCOL = pipeline.agents.leadAgent.REWIND_PROTOCOL
check("how to write a rewind is NOT in the lead's standing prompt",
      "HOW TO WRITE A REWIND" not in agents.AGENTS["leadAgent"].INSTRUCTIONS
      and '"change": "number"' not in agents.AGENTS["leadAgent"].INSTRUCTIONS
      # 10000 until 2026-11-20, when three project tools (component, doc,
      # start_chat: one line each, their usage in their own replies) took the
      # prompt from 9983 to about 10350. The protocol itself is still out:
      # the two checks above are the guard, this only catches it coming back
      # under another heading.
      and len(agents.AGENTS["leadAgent"].INSTRUCTIONS) < 10500,
      len(agents.AGENTS["leadAgent"].INSTRUCTIONS))
look = pipeline._lead_recipe(built_session())
check("it is the first thing the look says, with all three kinds of change",
      look.startswith(PROTOCOL) and all(f'"change": "{k}"' in look
                                        for k in ("number", "add", "remove")), look[:300])
check("  ...and the look gives a worked example made from the part's own actions",
      "FOR EXAMPLE, to make entry 2's length_mm 75 instead of 60" in look
      and '"entry": 2, "slot": "length_mm", "to": 75.0' in look, look[-1800:-900])
check("  ...no example when no action has a number to change",
      pipeline._rewind_example([{"action": "user_parameters",
                                 "args": {"names": "a", "values_mm": "4"}}]) == "")


def run_turn(script, session, user="make it wider"):
    PROMPTS.clear()
    CALLS.clear()
    SCRIPT[:] = script
    real = pipeline._run_rewind, pipeline.sync_session
    pipeline._run_rewind = lambda sess, instruction, rewound, *a, **k: (
        _ran.append(instruction) or "changed")
    pipeline.sync_session = lambda sess: None
    try:
        return pipeline.lead_turn(user, [], session)
    finally:
        pipeline._run_rewind, pipeline.sync_session = real


MARK = "HOW TO WRITE A REWIND"
LIMIT = pipeline.MAX_LEAD_STEPS + pipeline.REWIND_RETRY_STEPS
_ran.clear()
result = run_turn([{"thought": "look", "tool": "recipe"},
                   {"thought": "write", "tool": "rewind", "instruction": "wider",
                    "changes": [WIDER]}], built_session())
check("the first call of a turn is without it; the call after `recipe` has it",
      MARK not in PROMPTS[0] and MARK in PROMPTS[1], [MARK in p for p in PROMPTS])
check("  ...and the change was written and run",
      result.kind == "run" and _ran == ["wider"], (result, _ran))
run_turn([{"thought": "just chatting", "tool": "chat", "message": "hello"}],
         built_session(), "thanks")
check("the next turn's prompt does not carry it: a tool result stays in its turn",
      MARK not in PROMPTS[0], len(PROMPTS[0]))

_ran.clear()
result = run_turn([{"thought": "blind", "tool": "rewind", "instruction": "wider",
                    "changes": [WIDER]},
                   {"thought": "write", "tool": "rewind", "instruction": "wider",
                    "changes": [WIDER]}], built_session())
check("a rewind written WITHOUT the look is refused, and the refusal is the look",
      "you have not looked at the part's actions this turn" in PROMPTS[1]
      and MARK in PROMPTS[1] and "THE ACTIONS THAT BUILT THE PART" in PROMPTS[1],
      PROMPTS[1][-600:])
check("  ...it did not run, and the next one, written with the look, did",
      CALLS == ["leadAgent", "leadAgent"] and _ran == ["wider"]
      and result.kind == "run", (CALLS, _ran))

_ran.clear()
result = run_turn([{"thought": "i", "tool": "inspect"}, {"thought": "i", "tool": "inspect"},
                   {"thought": "blind, third call", "tool": "rewind",
                    "instruction": "wider", "changes": [WIDER]},
                   {"thought": "write", "tool": "rewind",
                    "instruction": "wider", "changes": [WIDER]}], built_session())
check("a blind rewind on the third call is still held up: the turn is given the room",
      CALLS == ["leadAgent"] * 4 and _ran == ["wider"]
      and "you have not looked" in PROMPTS[3] and f"call 4 of {LIMIT}" in PROMPTS[3],
      (CALLS, _ran, PROMPTS[3][-300:]))

section("a turn that writes a rewind has room for the writes the harness refuses")
_ran.clear()
bad = {"thought": "wrong", "tool": "rewind", "instruction": "wider",
       "changes": [{"change": "remove", "entry": 9}]}
good = {"thought": "right", "tool": "rewind", "instruction": "wider", "changes": [WIDER]}
result = run_turn([{"thought": "look", "tool": "recipe"}, bad, bad, bad, good], built_session())
check("a look, three refused writes and a good one: five calls, and it runs",
      CALLS == ["leadAgent"] * 5 and _ran == ["wider"] and result.kind == "run", (CALLS, _ran))
check("  ...the prompts say how many calls there are, and the last says it is the last",
      f"call 2 of {LIMIT}" in PROMPTS[1] and "call 5 of" in PROMPTS[4]
      and "It is your LAST" not in PROMPTS[4] and "It is your LAST" not in PROMPTS[3],
      [p[-200:] for p in PROMPTS])
check("  ...and a refusal says to keep what was right and fix only what it names",
      "keep every change that was right, and fix only what the reason names" in PROMPTS[2])
run_turn([{"thought": "hi", "tool": "chat", "message": "hello"}], built_session())
check("a turn that never looks or writes one is still the ordinary three calls",
      "call 1 of 3" in PROMPTS[0], PROMPTS[0][-120:])

section("a rewind that did not build and left the part as it was goes back to the lead")
_summaries = ["Could not make the change: entry 5 ([face_pocket], plan step 14) would "
              "not build: depth_mm 2.0 stops inside the material. The part is back as it was.",
              "changed"]
_ran = []


def run_with_summaries(summaries, script):
    PROMPTS.clear()
    CALLS.clear()
    SCRIPT[:] = script
    replies = list(summaries)
    real = pipeline._run_rewind, pipeline.sync_session
    pipeline._run_rewind = lambda sess, instruction, rewound, *a, **k: (
        _ran.append(instruction) or replies.pop(0))
    pipeline.sync_session = lambda sess: None
    try:
        return pipeline.lead_turn("make it thicker", [], built_session())
    finally:
        pipeline._run_rewind, pipeline.sync_session = real


write = {"thought": "write", "tool": "rewind", "instruction": "thicker", "changes": [WIDER]}
fixed = {"thought": "fixed", "tool": "rewind", "instruction": "thicker and deeper",
         "changes": [WIDER, {"change": "number", "entry": 2, "slot": "length_mm", "to": 70}]}
result = run_with_summaries(_summaries, [{"thought": "look", "tool": "recipe"}, write, fixed])
check("a change that did not build is a result the lead can correct, not the end of the turn",
      CALLS == ["leadAgent"] * 3 and result.kind == "run" and result.text == "changed"
      and _ran == ["thicker", "thicker and deeper"], (CALLS, result, _ran))
check("  ...it was told the part is as it was, and what to do about it",
      "DID NOT BUILD, and the part is exactly as it was" in PROMPTS[2]
      and "entry 5 ([face_pocket], plan step 14)" in PROMPTS[2]
      and "depth that must follow a thickness" in PROMPTS[2], PROMPTS[2][-900:])
check("  ...and was shown its own change beside the reason, to edit rather than rewrite",
      '"changes": [{"change": "number", "entry": 3, "slot": "dia_mm", "to": 6}]'
      in PROMPTS[2], PROMPTS[2][-1400:])
_ran.clear()
result = run_with_summaries(
    ["Could not make the change: entry 5 would not build: x. Putting it back failed as well, "
     "so the part stops before entry 5: ask for a rebuild."],
    [{"thought": "look", "tool": "recipe"}, write, fixed])
check("a part left PART WAY is not handed back: the turn ends with what happened",
      CALLS == ["leadAgent"] * 2 and result.kind == "run" and "stops before entry 5" in result.text
      and _ran == ["thicker"], (CALLS, result, _ran))
_ran.clear()
result = run_with_summaries(
    [_summaries[0]] * (LIMIT - 1), [{"thought": "look", "tool": "recipe"}] + [write] * LIMIT)
check("on the LAST call a failure is the result, and the user is told what happened",
      CALLS == ["leadAgent"] * LIMIT and result.kind == "run"
      and result.text.startswith("Could not make the change:") and len(_ran) == LIMIT - 1,
      (CALLS, result, _ran))

section("an amend written without the look is refused with it")
_amended = []
_real_amend = pipeline._run_amend
pipeline._run_amend = lambda sess, instruction, *a, **k: _amended.append(instruction) or "amended"
try:
    result = run_turn([{"thought": "blind", "tool": "amend", "instruction": "counterbore"},
                       {"thought": "after the look", "tool": "amend",
                        "instruction": "counterbore"}], built_session())
finally:
    pipeline._run_amend = _real_amend
check("a blind amend is refused: a rewind makes most changes with no model call",
      "an amend makes the change with several model calls" in PROMPTS[1]
      and "THE ACTIONS THAT BUILT THE PART" in PROMPTS[1], PROMPTS[1][-400:])
check("  ...and once the lead has looked, an amend is allowed, and runs",
      _amended == ["counterbore"] and result.kind == "run" and CALLS == ["leadAgent"] * 2,
      (_amended, CALLS))
_amended.clear()
pipeline._run_amend = lambda sess, instruction, *a, **k: _amended.append(instruction) or "amended"
try:
    result = run_turn([{"thought": "blind", "tool": "amend", "instruction": "counterbore"}],
                      built_session(ended="cancelled"))
finally:
    pipeline._run_amend = _real_amend
check("with no recipe to look at an amend is the entry's to refuse, not the look's",
      _amended == [] and "you have not looked" not in PROMPTS[-1], PROMPTS[-1][-300:])

_ran.clear()
result = run_turn([{"thought": "blind", "tool": "rewind", "instruction": "wider",
                    "changes": [WIDER]}], built_session(ended="cancelled"))
check("with no recipe to look at, a blind rewind is refused by the entry in its "
      "own words, not by the look-first rule",
      "you have not looked" not in PROMPTS[1]
      and "REFUSED: cannot start at rewind" in PROMPTS[1]
      and "ended cancelled" in PROMPTS[1], PROMPTS[1][-500:])
check("  ...and a refused rewind is told to write it again against the numbers",
      "Write the change again, against the numbered actions you were shown"
      in PROMPTS[1])
check("  ...and a lead that keeps at it is stopped with the reason, in the user's terms",
      result.kind == "chat" and "ended cancelled" in result.text, result)

section("what the lead may say is typed at the boundary, and told")
spec = pipeline.AGENT_TOOL_SPECS["leadAgent"]
check("rewind carries its instruction and its changes as a list; recipe takes none",
      spec["rewind"] == {"instruction": str, "changes": list} and spec["recipe"] == {}
      and pipeline.AGENT_OPTIONAL_FIELDS["leadAgent"]["recipe"] == {"actions": list}
      and pipeline.LEAD_RUN_TOOLS["rewind"] == "rewind"
      and "recipe" in pipeline.LEAD_CHEAP_TOOLS)
try:
    pipeline.parse_agent_output(json.dumps({"thought": "x", "tool": "rewind",
                                            "instruction": "x", "changes": "wider"}),
                                "leadAgent")
    rejected = False
except pipeline.PipelineError:
    rejected = True
check("  ...a string where the list goes is rejected, not iterated by character",
      rejected)
check("there is no agent for it: the lead writes the changes",
      "rewindAgent" not in agents.AGENTS
      and "rewindAgent" not in pipeline.AGENT_TOOL_SPECS)
lead = agents.AGENTS["leadAgent"].INSTRUCTIONS
check("the lead's prompt makes `recipe` then rewind the default, amend the fallback",
      '"tool": "rewind"' in lead and '"tool": "recipe"' in lead
      and "`recipe`, then rewind. That is the" in lead
      and "default for any change to a built design" in lead
      and "amend is for a change no action in" in lead, lead[-2500:])
block = pipeline._lead_design_block(built_session(), None)
check("the design block says amend and rewind are available",
      "changes: amend is available; rewind is available" in block, block)
block = pipeline._lead_design_block(built_session(ended="cancelled"), None)
check("  ...or why not, in the harness's words",
      "amend is NOT available — the last run ended cancelled" in block
      and "(nor is rewind)" in block, block)
check("the terminal shows the stage by a short name",
      tui._STAGE_NAMES.get("Changing the part") == "Rewind")
check("the lead's design block still fits its bound with all this in the prompt",
      len(pipeline._lead_design_block(built_session(), None))
      <= pipeline.LEAD_DESIGN_BLOCK_CHARS)

raise SystemExit(report(min_checks=68))
