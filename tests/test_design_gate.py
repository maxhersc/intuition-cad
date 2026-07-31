"""The design gate must not approve a plan while listing real defects.

Reproduces an observed verdict: pass=true with "Handle opening size is
slightly under the recommended size for two fingers (>= 45 mm)" in issues.
The plan was approved and the finding silently dropped, so the part was built
with a handle nobody can use. Prompt text alone did not hold — the harness has
to enforce it.

The gate now also runs design_checks.check_plan before the reviewer speaks, so
a plan can be rejected by arithmetic that the reviewer approved. That matters
because the reviewer and the planner are the SAME model (both on NVIDIA_MODEL)
and share their blind spots; a measurement does not.

Also covers the state formatting that makes a cone distinguishable from a mug.
"""

import json

from _harness import check, report, section

import agents.designPlannerAgent
import design_checks
import llm
import pipeline


def _raises(call) -> bool:
    try:
        call()
    except Exception:
        return True
    return False

#: A plan the harness has nothing to say about, so the checks below isolate the
#: behaviour they are actually about. handle_opening 35 is deliberately kept:
#: it is what the reviewer objects to, and 35 clears the harness's own 25 mm
#: floor, so this also shows the two are not duplicating each other. 35 as a
#: DEPTH is a correct two-finger opening — which is why the harness does not
#: block it, and why blocking at 45 would report a fault in a good handle.
PLAN = {"thought": "p", "tool": "plan",
        "design_intent": {"archetype": "Mug",
                          "stance": "stands on XY, H95 x Ø85 (H/Ø 1.12)",
                          "key_move": "one continuous revolved taper",
                          "finishing": "R2 rim, 0.5x45 chamfer on the base",
                          "envelope_mm": {"width": 115, "depth": 85, "height": 95}},
        "parameters": [{"name": "handle_opening", "value_mm": 35,
                        "description": "clear opening"}],
        "steps": ["1. params", "2. revolve the half-profile", "3. shell it",
                  "4. sweep the handle joined to the body",
                  "5. fillet R2 and chamfer the base"]}

PASS_WITH_ISSUES = {
    "thought": "minor issues that do not significantly impact the design",
    "tool": "verdict", "pass": True,
    "issues": ["Handle opening 35 mm is under the 45 mm needed for two fingers."],
}

SCRIPT: dict[str, list[dict]] = {}
SERVED: dict[str, int] = {}
CALLS: list[str] = []
PROMPTS: dict[str, list[str]] = {}


def scripted(agent: str, *decisions: dict) -> None:
    """Queue what *agent* answers next, from the top.

    The cursor is per-script rather than derived from CALLS, which the
    scenarios below clear at will — deriving it meant a scenario's first replan
    was served the same entry as the plan that set the scenario up, so a
    planner scripted to MOVE returned the identical plan and tripped the stall
    guard it was written to avoid.
    """
    SCRIPT[agent] = list(decisions)
    SERVED[agent] = 0


def fake_decision(agent, prompt, image_path=None, status=None):
    """Serve the agent's script in order, repeating the last entry after that.

    A one-entry script is a planner that answers every replan with the same
    plan — which is now a STALL, not a loop that runs to the cap, so a scenario
    about the cap has to script a planner that actually moves.
    """
    PROMPTS.setdefault(agent, []).append(prompt)
    CALLS.append(agent)
    script = SCRIPT[agent]
    served = script[min(SERVED[agent], len(script) - 1)]
    SERVED[agent] += 1
    return pipeline.parse_agent_output(json.dumps(served), agent)


def moved(plan: dict, by: int = 1) -> dict:
    """The same plan with a parameter changed, so it is not a stalled replan."""
    out = json.loads(json.dumps(plan))
    out["parameters"] = [dict(p, value_mm=p["value_mm"] + by)
                         for p in out["parameters"]]
    return out


pipeline.get_agent_decision = fake_decision
pipeline.emit = lambda kind, **kw: None

ctx = pipeline.PipelineContext(brief="mug")
ctx.requirements = {"part": "mug"}
scripted("designReviewAgent", PASS_WITH_ISSUES)
scripted("designPlannerAgent", PLAN, moved(PLAN, 1), moved(PLAN, 2))
pipeline.stage_plan(ctx)
CALLS.clear()
pipeline.stage_design_gate(ctx, lambda *a, **k: None)

section("approving with issues is treated as rework")
check("pass-with-issues did not end the gate", CALLS.count("designReviewAgent") > 1,
      f"{CALLS.count('designReviewAgent')} gate calls")
check("it forced replans up to the cap",
      CALLS.count("designPlannerAgent") == pipeline.MAX_DESIGN_REVISIONS)
check("the gate stopped at the cap, not forever",
      CALLS.count("designReviewAgent") == pipeline.MAX_DESIGN_REVISIONS + 1)
check("the replan prompt carried the ignored finding",
      "45 mm needed for two fingers" in PROMPTS["designPlannerAgent"][1])

section("findings that survive the budget reach the builder")
check("they are held on the context", ctx.design_notes == PASS_WITH_ISSUES["issues"])
plan_block = pipeline._plan_block(ctx, "geometry")
check("the builder prompt shows them",
      "UNRESOLVED DESIGN-REVIEW NOTES" in plan_block and "45 mm" in plan_block)

section("a clean approval still passes immediately")
scripted("designReviewAgent", {"thought": "ok", "tool": "verdict",
                              "pass": True, "issues": []})
CALLS.clear()
ctx.design_notes = []
pipeline.stage_design_gate(ctx, lambda *a, **k: None)
check("one gate call, no notes",
      CALLS.count("designReviewAgent") == 1 and not ctx.design_notes)
check("the reviewer was told the measured checks came back clean",
      "No measured check found a fault" in PROMPTS["designReviewAgent"][-1])
check("  ...and that a clean sheet is not an approval",
      "floor, not an approval" in PROMPTS["designReviewAgent"][-1])

section("arithmetic can reject a plan the reviewer approved outright")
# The reviewer here says pass with NO issues — the previous rule (approve while
# listing defects) cannot fire. A solid mug with no finishing pass still has to
# go back, because the planner and the reviewer are one model and this is the
# defect that model does not see in its own output.
BAD = json.loads(json.dumps(PLAN))
BAD["design_intent"]["finishing"] = "none"
BAD["steps"] = ["1. params", "2. revolve the half-profile", "3. name the body"]
scripted("designPlannerAgent", PLAN)           # the replan fixes it
CALLS.clear()
PROMPTS["designReviewAgent"] = []
ctx.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
pipeline.stage_design_gate(ctx, lambda *a, **k: None)

check("an unqualified approval did not end the gate",
      CALLS.count("designReviewAgent") == 2,
      f"{CALLS.count('designReviewAgent')} gate calls")
check("it forced exactly one replan, then cleared",
      CALLS.count("designPlannerAgent") == 1)
check("nothing was left over for the builder", not ctx.design_notes)
first = PROMPTS["designReviewAgent"][0]
check("the reviewer saw the measured findings, not just the plan",
      "FAIL  D1" in first and "FAIL  D4" in first)
check("  ...told they are already failed, so it cannot weigh them away",
      "ALREADY failed" in first)
check("the second round came back clean",
      "No measured check found a fault" in PROMPTS["designReviewAgent"][1])

section("a measured finding survives the revision cap")
# Out of replans, the arithmetic's findings must reach the builder like any
# other unresolved issue rather than being dropped on the floor. The replans
# here MOVE the plan without fixing it, which is the case the cap is for; a
# replan that moves nothing is the stall two sections below.
scripted("designPlannerAgent", moved(BAD, 1), moved(BAD, 2))
CALLS.clear()
ctx.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
pipeline.stage_design_gate(ctx, lambda *a, **k: None)
check("the cap still stops the loop",
      CALLS.count("designReviewAgent") == pipeline.MAX_DESIGN_REVISIONS + 1,
      f"{CALLS.count('designReviewAgent')} gate calls")
check("the measured findings are carried to the builder",
      any("D1:" in n for n in ctx.design_notes)
      and any("D4:" in n for n in ctx.design_notes),
      f"{len(ctx.design_notes)} notes")
check("the builder prompt shows them",
      "No step in this plan breaks any edge"
      in pipeline._plan_block(ctx, "geometry"))

section("the planner is shown the arithmetic, not a paraphrase of it")
# THE PLANNER WAS THE ONLY AGENT THAT NEVER SAW check_plan's output, and it is
# the only one that can act on it. 20260729_154924 was handed the reviewer's
# "Inconsistent taper in design intent and parameters" where the finding said
# "at 4° the foot would be Ø71.0", changed 4° to 3.5°, and was rejected again.
replan = PROMPTS["designPlannerAgent"][-1]
check("the replan prompt carries the measured findings themselves",
      "No step in this plan breaks any edge" in replan)
check("  ...marked FAIL, so they are not read as suggestions",
      "FAIL  D1" in replan and "FAIL  D4" in replan)
check("  ...told in the planner's own terms what to do about one",
      "measured by the harness on YOUR plan" in replan
      and "do not re-emit the same plan with the wording adjusted" in replan)
check("the builder's mid-build wording is NOT what the planner got",
      "part-way through your build" not in replan)
check("a note tells the planner to fix it, not to weigh it",
      "Fixing one costs" in design_checks.render(
          [design_checks.Finding("D9", "taper", blocking=False)], "clean",
          "planner"))
check("  ...while the reviewer is still told to weigh it",
      "weigh them with everything else" in design_checks.render(
          [design_checks.Finding("D9", "taper", blocking=False)], "clean",
          "reviewer"))
check("an unknown audience still raises rather than defaulting",
      _raises(lambda: design_checks.render([], "clean", "nobody")))

section("the gate gives up when the replan changes nothing")
# 20260729_154924, the first run this gate ever rejected: three plans with
# IDENTICAL parameters and steps — the edits were to design_intent prose and,
# on the third, "4 deg" to "3.5 deg" — against the same two objections in a
# different order. Five calls at 138–700 s each, and the user abandoned it
# before the third review returned. The cap alone does not stop that; the gate
# was the last loop in the system with no way to give up.
scripted("designPlannerAgent", BAD)            # every replan is the same plan
CALLS.clear()
ctx.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
pipeline.stage_design_gate(ctx, lambda *a, **k: None)
check("it stopped before the cap",
      CALLS.count("designReviewAgent") < pipeline.MAX_DESIGN_REVISIONS + 1,
      f"{CALLS.count('designReviewAgent')} gate calls")
check("  ...after exactly one wasted replan",
      CALLS.count("designPlannerAgent") == 1)
check("the findings still reach the builder", bool(ctx.design_notes))

section("a stall needs BOTH halves — either alone is a healthy round")
check("a moved plan against the same issues is not a stall",
      pipeline._gate_stalled({"parameters": [1], "steps": ["a"]},
                             {"parameters": [2], "steps": ["a"]},
                             ["x"], ["x"]) is None)
check("an unmoved plan against a NEW issue is not a stall",
      pipeline._gate_stalled({"parameters": [1], "steps": ["a"]},
                             {"parameters": [1], "steps": ["a"]},
                             ["x"], ["y"]) is None)
check("the same plan and the same issues is",
      pipeline._gate_stalled({"parameters": [1], "steps": ["a"]},
                             {"parameters": [1], "steps": ["a"]},
                             ["x"], ["x"]) is not None)
check("  ...and the order the reviewer lists them in does not launder it",
      pipeline._gate_stalled({"parameters": [1], "steps": ["a"]},
                             {"parameters": [1], "steps": ["a"]},
                             ["x", "y"], ["y", "x"]) is not None)
check("rewording design_intent alone does not count as moving",
      pipeline._gate_stalled({"parameters": [1], "steps": ["a"],
                              "design_intent": {"key_move": "a taper"}},
                             {"parameters": [1], "steps": ["a"],
                              "design_intent": {"key_move": "one taper"}},
                             ["x"], ["x"]) is not None)
check("the first round, with no previous plan, is never a stall",
      pipeline._gate_stalled(None, {"parameters": [1]}, [], ["x"]) is None)

section("the gate rejects the planner's own example, handed back to it")
# The observed failure this exists for: six logged runs answered a mug brief
# with the worked example from designPlannerAgent's prompt, verbatim, and the
# gate approved every one — because the only measured field in design_intent
# was envelope_mm, and a copied envelope is arithmetically fine. Everything
# after the gate then built and reviewed a transcription.
COPIED = json.loads(json.dumps(PLAN))
COPIED["design_intent"] = dict(
    agents.designPlannerAgent.EXAMPLE_PLAN["design_intent"])
scripted("designPlannerAgent", PLAN)           # the replan writes a real intent
scripted("designReviewAgent", {"thought": "looks well-structured",
                               "tool": "verdict", "pass": True, "issues": []})
CALLS.clear()
PROMPTS["designReviewAgent"] = []
PROMPTS["designPlannerAgent"] = []
ctx.plan = {k: COPIED[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
pipeline.stage_design_gate(ctx, lambda *a, **k: None)

check("the reviewer's unqualified approval did not end the gate",
      CALLS.count("designReviewAgent") == 2,
      f"{CALLS.count('designReviewAgent')} gate calls")
check("it forced a replan", CALLS.count("designPlannerAgent") == 1)
check("the reviewer was shown the transcription as an already-failed fact",
      "FAIL  D2" in PROMPTS["designReviewAgent"][0]
      and "ALREADY failed" in PROMPTS["designReviewAgent"][0])
check("the replan prompt tells the planner what it did",
      "worked EXAMPLE from" in PROMPTS["designPlannerAgent"][0])
check("a real intent clears it", not ctx.design_notes)

section("a measurement that stops firing is withdrawn, not re-raised")
# The other half of 20260729_154924. `_merge_measured` only ever ran one way,
# so once the reviewer had copied the D2 finding back out it outlived the
# measurement that produced it and kept failing a plan that no longer had the
# defect. The reviewer cannot check that one itself — EXAMPLE_PLAN is not in
# its prompt — so it was being asked a question it had no evidence to answer,
# and it guessed conservatively twice.
D2 = design_checks.blocking_texts(
    design_checks.check_plan({k: COPIED[k] for k in
                              ("design_intent", "parameters", "steps")}, None))
check("the transcription really does measure as blocking", len(D2) == 1,
      f"{len(D2)} blocking")
check("a cleared finding is dropped from the issue list",
      pipeline._drop_settled(["something real", D2[0]], D2) == ["something real"])
check("  ...and a finding still firing is kept",
      pipeline._drop_settled([D2[0]], []) == [D2[0]])
history = pipeline._gate_history_block({"steps": []}, [D2[0], "my own doubt"],
                                       [D2[0]], [])
check("the history block reports the arithmetic's current verdict",
      "RESOLVED — the measurement no longer fires" in history)
check("  ...and forbids re-raising it in the reviewer's own words",
      "must not appear in your issues in any form" in history)
check("the reviewer's OWN objection is still handed back to it to re-check",
      "my own doubt" in history.split("The harness ALSO rejected it")[0])
check("  ...and the measurement is not attributed to the reviewer",
      D2[0] not in history.split("The harness ALSO rejected it")[0])
check("a finding that still fires is reported as such",
      "STILL FIRING" in pipeline._gate_history_block(
          {"steps": []}, [D2[0]], [D2[0]], [D2[0]]))
check("no history at all when the first round found nothing",
      pipeline._gate_history_block(None, [], [], []) == "")


section("state formatting distinguishes a cone from a mug")
# Same bounding box, different objects — this is exactly the case a render
# review missed, so it has to be readable from the state text.
text = llm.format_state_for_prompt({
    "design_name": "T",
    "bodies": [
        {"name": "Cone", "volume_cm3": 94.2, "is_solid": True, "face_count": 3,
         "edge_count": 2, "bbox_fill": 0.26, "base_footprint_mm2": 0.0,
         "bounding_box_mm": {"min": [0, 0, 0], "max": [60, 60, 100]}},
        {"name": "Mug", "volume_cm3": 90.0, "is_solid": True, "face_count": 9,
         "edge_count": 12, "bbox_fill": 0.31, "base_footprint_mm2": 2827.4,
         "bounding_box_mm": {"min": [0, 0, 0], "max": [60, 60, 100]}}],
})
print(text.split("Sketches")[0].rstrip())
check("the un-standable body is flagged", "NO FLAT BASE" in text)
check("fill ratio is reported",
      "fills 26.0%" in text and "fills 31.0%" in text)
check("a real footprint is reported", "base 2827 mm²" in text)
check("the good body is not flagged", "NO FLAT BASE" not in text.split("Mug")[1])
check("bodies with neither field still format",
      "MainBody" in llm.format_state_for_prompt({
          "bodies": [{"name": "MainBody", "volume_cm3": 1.0, "is_solid": True,
                      "bounding_box_mm": {"min": [0, 0, 0], "max": [1, 1, 1]}}]}))

raise SystemExit(report(min_checks=53))
