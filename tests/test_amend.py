"""A change to a built part is edits, one review of the change, and a build of it.

20261012_231545 is the whole argument. A Pi 5 case was built, and then "add
a counterbore to the lid screw holes" cost a full design: the planner wrote
the whole plan again four times, the gate spent four replans on objections
to steps the change never touched, and every step was built again in a new
document. 44 calls, 57 minutes, and no counterbores. CHANGES.md is the note.

This module drives the amendment with the model scripted: the planner's
edits (`stage_amend_plan`), the gate that judges only the change
(`_amend_gate`), and the build that keeps what the change does not touch.
"""

import json

from _harness import check, report, section

import pipeline
import plan_repair

#: The Pi 5 case's shape without the board, so `plan_repair`'s board layout
#: leaves it alone (a real stored plan has already been through it): a
#: screwed box and two openings. What `check_plan` says about it is standing
#: — the part was accepted with it. Put through `plan_repair` here, as every
#: stored plan has been, so the fixture is what a run would hand an amendment.
PI = {
    "design_intent": {
        "archetype": "Sensor project box", "stance": "stands on XY",
        "key_move": "one [enclosure] (step 2) with the ports cut in its walls",
        "finishing": "the box's own rounded corners",
        "function": {"mode": "none", "holds": "none"},
        "envelope_mm": {"width": 91, "depth": 62, "height": 25.5}},
    "parameters": [{"name": "lid_thickness", "value_mm": 3, "description": "lid"}],
    "steps": [
        "1. [user_parameters] Create user parameters lid_thickness.",
        "2. [enclosure] Base and lid: length_mm=91, width_mm=62, height_mm=25.5, "
        "wall_mm=2, lid_mm=3, closure=screws, screw=M3.",
        "3. [face_pocket] Cable gland opening on the +X face of 'Base', through=yes.",
        "4. [face_pocket] Switch opening on the -Y face of 'Base', through=yes.",
    ],
}
PI = plan_repair.repair(PI)[0]

check("the fixture is a plan as a run stores it: plan_repair leaves it alone",
      plan_repair.repair(PI)[0] == PI, plan_repair.repair(PI)[1])

CALLS: list[str] = []
PROMPTS: dict[str, list[str]] = {}
SCRIPT: dict[str, list[dict]] = {}


def fake_decision(agent, prompt, image_path=None, status=None):
    PROMPTS.setdefault(agent, []).append(prompt)
    replies = SCRIPT[agent]
    reply = replies[min(CALLS.count(agent), len(replies) - 1)]
    CALLS.append(agent)
    return pipeline.parse_agent_output(json.dumps(reply), agent)


pipeline.get_agent_decision = fake_decision
LOGGED: list = []


def log(agent, decision, response=None):
    LOGGED.append((agent, decision, response))


def fresh(script):
    CALLS.clear()
    PROMPTS.clear()
    LOGGED.clear()
    SCRIPT.clear()
    SCRIPT.update(script)
    ctx = pipeline.PipelineContext(brief="a project box with a screw-on lid")
    ctx.requirements = {"part": "project box"}
    ctx.plan = json.loads(json.dumps(PI))
    return ctx


def amend(*edits):
    return {"thought": "the change", "tool": "amend", "edits": list(edits)}


PASS = {"thought": "fine", "tool": "verdict", "pass": True, "issues": []}
COUNTERBORE = {"op": "insert", "after": 4,
               "step": "[counterbore] M3 heads in the lid at the enclosure's holes"}
SLOT = {"op": "replace", "step": 2,
        "with": "[enclosure] Base and lid: length_mm=91, width_mm=62, "
                "height_mm=25.5, wall_mm=2, lid_mm=4, closure=screws, screw=M3, "
                "screw_head=counterbore."}

section("the planner is asked for edits to the plan it is shown")
ctx = fresh({"designPlannerAgent": [amend(SLOT)]})
got = pipeline.stage_amend_plan(ctx, PI, "counterbore the lid screw holes",
                                "add counterbores for the lid screws", log)
prompt = PROMPTS["designPlannerAgent"][0]
check("one planner call, and the edits come back applied",
      CALLS == ["designPlannerAgent"] and not isinstance(got, str)
      and got.changed() == [2] and got.first_touched() == 2, got)
check("  ...it was shown the plan as built, numbered, and told it is built",
      "THE CURRENT PLAN — ALL OF IT IS BUILT" in prompt
      and "3. [face_pocket] Cable gland opening" in prompt, prompt[-3000:])
check("  ...with the change and the user's own words beside it",
      "counterbore the lid screw holes" in prompt
      and "Their own words: add counterbores for the lid screws" in prompt)
check("  ...and how to answer: edits, not a plan",
      "HOW TO ANSWER: EDITS, NOT A PLAN" in prompt and '"op": "insert"' in prompt)
check("the steps it did not name are exactly the plan's own",
      got.plan["steps"][2:] == PI["steps"][2:] and got.plan["steps"][0] == PI["steps"][0])

section("a whole plan where edits were asked for is compared, not trusted")
whole = {"thought": "rewrote it", "tool": "plan",
         "design_intent": PI["design_intent"], "parameters": PI["parameters"],
         "steps": PI["steps"][:3] + ["4. [face_pocket] Switch opening on the -Y "
                                     "face of 'Base', 1 mm wider, through=yes."]}
ctx = fresh({"designPlannerAgent": [whole]})
got = pipeline.stage_amend_plan(ctx, PI, "widen the switch opening by 1 mm", "", log)
check("its one reworded step is the one changed step",
      not isinstance(got, str) and got.changed() == [4] and got.first_touched() == 4,
      got)
drift = dict(whole, steps=[f"{n}. [face_pocket] something else {n}" for n in range(1, 12)])
ctx = fresh({"designPlannerAgent": [drift]})
check("  ...and one that rewrote the plan is refused as the replan it is",
      "replan instead" in str(pipeline.stage_amend_plan(ctx, PI, "x", "", log)))
ctx = fresh({"designPlannerAgent": [amend({"op": "remove", "step": 9})]})
check("edits naming a step that does not exist are refused, not guessed at",
      "there is no step 9" in str(pipeline.stage_amend_plan(ctx, PI, "x", "", log)))

section("the gate judges the change: one review, new findings only")
ctx = fresh({"designPlannerAgent": [amend(SLOT)], "designReviewAgent": [PASS]})
first = pipeline.stage_amend_plan(ctx, PI, "counterbore the lid screw holes", "", log)
standing = pipeline._new_findings(ctx, PI, PI)[1]
check("the accepted plan carries a blocking finding of its own (no signature)",
      any("signature is missing" in t for t in pipeline.design_checks.blocking_texts(
          pipeline.design_checks.check_plan(PI, ctx.requirements, brief=ctx.brief))))
check("  ...and an amendment is not blocked by it: only the change's own count",
      standing == [] and not any("signature" in t for t in
                                 pipeline._new_findings(ctx, PI, first.plan)[1]),
      standing)
out = pipeline._amend_gate(ctx, PI, first, "counterbore the lid screw holes", "", log)
review = PROMPTS["designReviewAgent"][0]
check("one review and no replan when the change is clean",
      CALLS == ["designPlannerAgent", "designReviewAgent"] and out is first, CALLS)
check("  ...the reviewer is told to judge the change and that step 2 is it",
      "JUDGE THE CHANGE, NOT THE PART" in review and "Step 2 is new or changed" in review
      and "ALREADY BUILT and was accepted" in review, review[-2500:])
check("  ...the gated plan is the amended one, with nothing left as notes",
      ctx.plan == first.plan and ctx.design_notes == []
      and ctx.gated == pipeline._plan_substance(first.plan))

# A change that brings its own defect: the lid drilled again after the screwed
# box drilled it — D9, measured. It is new, so it blocks, and it goes back to
# the planner once with the review's words and the measurement.
ctx = fresh({"designPlannerAgent": [amend(COUNTERBORE), amend(SLOT)],
             "designReviewAgent": [PASS]})
first = pipeline.stage_amend_plan(ctx, PI, "counterbore the lid screw holes", "", log)
new = pipeline._new_findings(ctx, PI, first.plan)[1]
check("the change's own defect is a new finding (the lid drilled twice)",
      any("drill" in t and "screw_head counterbore" in t for t in new), new)
out = pipeline._amend_gate(ctx, PI, first, "counterbore the lid screw holes", "", log)
check("  ...it sends the planner back ONCE, with its last edits and what was found",
      CALLS == ["designPlannerAgent", "designReviewAgent", "designPlannerAgent"]
      and "YOUR LAST EDITS, AND WHAT THE REVIEW OF THEM FOUND"
      in PROMPTS["designPlannerAgent"][1], CALLS)
check("  ...and the revised edits are what gets built, clean",
      out.changed() == [2] and "screw_head=counterbore." in ctx.plan["steps"][1]
      and ctx.design_notes == [], (out.changed(), ctx.design_notes))

ctx = fresh({"designPlannerAgent": [amend(COUNTERBORE)],
             "designReviewAgent": [{"thought": "no", "tool": "verdict", "pass": False,
                                    "issues": ["the counterbore duplicates step 2"]}]})
first = pipeline.stage_amend_plan(ctx, PI, "counterbore the lid screw holes", "", log)
out = pipeline._amend_gate(ctx, PI, first, "counterbore the lid screw holes", "", log)
check("a revision that still blocks is not revised again: the cap is one",
      CALLS.count("designPlannerAgent") == 2 and CALLS.count("designReviewAgent") == 1,
      CALLS)
check("  ...and what still stands goes to the builder as notes",
      any("drill" in n for n in ctx.design_notes), ctx.design_notes)

section("where the build starts when a parameter changes")
import plan_diff  # noqa: E402

PLATE = {"design_intent": {}, "parameters": [{"name": "plate_t", "value_mm": 4}],
         "steps": ["1. [user_parameters] plate_t.",
                   "2. [extrude_rectangle] 'Lid' 60 x 40 x plate_t.",
                   "3. [hole] 'Lid' at (20, 10), through plate_t.",
                   "4. [chamfer_edges] 'Lid' 0.5 on the top edges."]}
RECIPE = [
    {"seq": 0, "plan_step": 1, "action": "user_parameters",
     "args": {"names": "plate_t", "values_mm": "4"}},
    {"seq": 1, "plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40, "height_mm": "plate_t"}},
    {"seq": 2, "plan_step": 3, "action": "hole",
     "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10, "dia_mm": 3.4}},
    {"seq": 3, "plan_step": 4, "action": "chamfer_edges",
     "args": {"body_name": "Lid", "distance_mm": 0.5}}]
thicker = plan_diff.apply(PLATE, [{"op": "parameter", "name": "plate_t", "value_mm": 5}])
start, builder, unbuilt = pipeline._amend_starts(thicker, RECIPE, set())
check("a parameter a kept step READS starts the build at that step, replayed",
      start == 2 and 2 not in builder, (start, builder))
check("  ...a kept step that NAMES it but built it as a number is the builder's",
      3 in builder, builder)
check("  ...the parameters step itself is never the builder's",
      1 not in builder and 4 not in builder and unbuilt == [], (builder, unbuilt))
gap = [e for e in RECIPE if e["plan_step"] != 4]
added = plan_diff.apply(PLATE, [{"op": "insert", "after": 2, "step": "[hole] a vent"}])
start, builder, unbuilt = pipeline._amend_starts(added, gap, {4})
check("a step the last build set aside stays set aside, and is said",
      start == 3 and builder == {3} and unbuilt == [5], (start, builder, unbuilt))
start, builder, unbuilt = pipeline._amend_starts(added, gap, set())
check("  ...one with no recipe that was NOT set aside is the builder's to make",
      builder == {3, 5} and unbuilt == [], (builder, unbuilt))

section("amend is refused, with the reason, when there is no part to change")
import session as design_session  # noqa: E402


def built_session(**over):
    sess = design_session.DesignSession(id="amend-test", brief="a project box",
                                        requirements={"part": "project box"},
                                        plan=json.loads(json.dumps(PLATE)),
                                        recipe=[dict(e) for e in RECIPE],
                                        ended="completed", sync=design_session.MATCH)
    for k, v in over.items():
        setattr(sess, k, v)
    return sess


check("a finished build in the open document can be amended",
      pipeline.entry_refusal(built_session(), "amend", "add a vent") == "")
check("  ...but not with no instruction",
      "needs an instruction" in pipeline.entry_refusal(built_session(), "amend", ""))
refusals = {
    "no plan": (dict(plan=None), "no plan to change"),
    "no recipe": (dict(recipe=[]), "replan instead"),
    "an unlabelled action": (dict(recipe=RECIPE + [{"action": "hole", "plan_step": None}]),
                             "not tied to a plan step"),
    "a stopped run": (dict(ended="cancelled"), "ended cancelled part way"),
    "another document": (dict(sync=design_session.FOREIGN, sync_detail="none of its bodies"),
                         "not this design's last build"),
    "a hand edit": (dict(sync=design_session.DIVERGED), "not this design's last build"),
}
for what, (over, said) in refusals.items():
    got = pipeline.entry_refusal(built_session(**over), "amend", "add a vent")
    check(f"refused on {what}, saying so", said in got, got)
check("undo needs a change to undo",
      "no change to undo" in pipeline.entry_refusal(built_session(), "undo")
      and pipeline.entry_refusal(built_session(previous={"plan": PLATE, "recipe": RECIPE}),
                                 "undo") == "")

section("the lead sees whether amend is available, and can call it")
block = pipeline._lead_design_block(built_session(), None)
check("the design block says amend is available",
      "changes: amend is available" in block, block)
block = pipeline._lead_design_block(built_session(ended="cancelled"), None)
check("  ...or why not, in the harness's words",
      "amend is NOT available — the last run ended cancelled" in block, block)
check("amend and undo are lead tools, and each starts its own entry",
      pipeline.AGENT_TOOL_SPECS["leadAgent"]["amend"] == {"instruction": str}
      and pipeline.AGENT_TOOL_SPECS["leadAgent"]["undo"] == {}
      and pipeline.LEAD_RUN_TOOLS["amend"] == "amend"
      and pipeline.LEAD_RUN_TOOLS["undo"] == "undo")
_seen = []
_real_run_from, _real_sync = pipeline.run_from, pipeline.sync_session
pipeline.run_from = lambda sess, start, instruction="", **kw: (
    _seen.append((start, instruction, kw.get("user_words"))) or "changed")
pipeline.sync_session = lambda sess: None
SCRIPT.clear()
SCRIPT["leadAgent"] = [{"thought": "a change to the built part", "tool": "amend",
                        "instruction": "Add M3 counterbores to the lid holes."}]
CALLS.clear()
try:
    result = pipeline.lead_turn("counterbore the lid screws", [], built_session())
finally:
    pipeline.run_from, pipeline.sync_session = _real_run_from, _real_sync
check("a lead that chooses amend starts the amend entry, with the user's words",
      result.kind == "run" and _seen == [("amend", "Add M3 counterbores to the lid holes.",
                                          "counterbore the lid screws")], (_seen, result))
check("the lead's prompt makes amend the default for a change to a built part",
      "default for any" in pipeline.agents.AGENTS["leadAgent"].INSTRUCTIONS
      and '"tool": "amend"' in pipeline.agents.AGENTS["leadAgent"].INSTRUCTIONS)

_fresh_ctx = pipeline.PipelineContext(brief="a project box")
_fresh_ctx.clean_start = True
_s = built_session(previous={"plan": PLATE, "recipe": RECIPE})
pipeline._absorb(_s, _fresh_ctx, "completed")
check("a design built from scratch afterwards leaves no change to undo",
      _s.previous is None)
_kept = built_session(previous={"plan": PLATE, "recipe": RECIPE})
pipeline._absorb(_kept, pipeline.PipelineContext(brief="x"), "completed")
check("  ...while a run that built nothing keeps it",
      _kept.previous is not None)
check("previous is a session field that survives the round trip",
      design_session.DesignSession.from_dict(
          built_session(previous={"plan": PLATE, "recipe": RECIPE}).to_dict()).previous
      == {"plan": PLATE, "recipe": RECIPE})

check("  ...and one of the wrong JSON type is a file nothing here wrote: unread",
      design_session.DesignSession.from_dict(
          dict(built_session().to_dict(), previous="the old plan")) is None)

section("an amendment to a known board's case: what the harness lays out is not the planner's edit")
# 20261014_004308: "use screws" on a Pi 5 case was refused as "7 steps changed",
# with one edit from the planner. The screw bosses grow the box, and the six port
# openings on its outer walls, laid out by the harness from the drawing, move with
# it. Those are derived, not edited; the cap is for a planner rewriting a plan.
import copy  # noqa: E402

_pi_lip = {
    "design_intent": {"archetype": "A Raspberry Pi 5 case",
                      "function": {"mode": "encloses", "holds": "a Raspberry Pi 5",
                                   "access": "+Z", "article_mm": [85, 56, 1.6]}},
    "parameters": [{"name": "L", "value_mm": 92}, {"name": "W", "value_mm": 62},
                   {"name": "H", "value_mm": 28}],
    "steps": ["1. [user_parameters] Create L, W, H.",
              "2. [enclosure] Build base and lid: length_mm=L, width_mm=W, height_mm=H, "
              "wall=2, lid=2, closure lip.",
              "3. [fillet_edges] Fillet the lid's top edges, radius 1."]}
BOARD = plan_repair.repair(copy.deepcopy(_pi_lip))[0]
check("the fixture is a laid-out board case that repair leaves alone",
      len(BOARD["harness_actions"]) == 15 and plan_repair.repair(copy.deepcopy(BOARD))[0] == BOARD)
_step2 = BOARD["steps"][1].split(". ", 1)[1]
SCREWS = {"op": "replace", "step": 2, "with": _step2.replace("closure lip", "closure screws")}
ctx = fresh({"designPlannerAgent": [amend(SCREWS)]})
ctx.plan = copy.deepcopy(BOARD)
got = pipeline.stage_amend_plan(ctx, BOARD, "use screws", "", log)
check("one edit that grows the box is ONE amendment, not a refused replan",
      not isinstance(got, str) and CALLS == ["designPlannerAgent"], got)
check("  ...the harness's own steps (the box's, and the six ports on its outer walls) "
      "are still changed steps, so they are built again",
      got.changed() == [2, 11, 12, 13, 14, 15, 16], got.changed())
check("  ...and the box's growth is a parameter change the build sets",
      got.parameters.get("L") == 101.0 and got.parameters.get("W") == 69.0, got.parameters)
check("  ...the build starts at the enclosure, and keeps the posts it does not move",
      got.first_touched() == 2 and 3 not in got.changed() and 10 not in got.changed())

_gpio = next(n for n, st in enumerate(BOARD["steps"], 1) if "GPIO header slot" in st)
_edit = {"op": "replace", "step": _gpio, "with": BOARD["steps"][_gpio - 1].split(". ", 1)[1]
         .replace("length_mm=51.8", "length_mm=60")}
ctx = fresh({"designPlannerAgent": [amend(_edit)]})
ctx.plan = copy.deepcopy(BOARD)
got = pipeline.stage_amend_plan(ctx, BOARD, "widen the GPIO slot", "", log)
check("an edit to a step the harness lays out is put back, and refused with that "
      "reason, not reported as a change",
      isinstance(got, str) and f"lays out step {_gpio} from the board's drawing" in got
      and "would do nothing" in got, got)
ctx = fresh({"designPlannerAgent": [amend({"op": "insert", "after": len(BOARD["steps"]),
                                           "step": "[chamfer_edges] chamfer the lid, 0.5 mm"})]})
ctx.plan = copy.deepcopy(BOARD)
got = pipeline.stage_amend_plan(ctx, BOARD, "chamfer the lid", "", log)
check("an ordinary edit on a board case is applied, as before",
      not isinstance(got, str) and got.changed() == [len(BOARD["steps"]) + 1], got)

raise SystemExit(report(min_checks=49))
