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
import llm
import pipeline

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

SCRIPT = {"designPlannerAgent": [PLAN], "designReviewAgent": [PASS_WITH_ISSUES]}
CALLS: list[str] = []
PROMPTS: dict[str, list[str]] = {}


def fake_decision(agent, prompt, image_path=None, status=None):
    PROMPTS.setdefault(agent, []).append(prompt)
    CALLS.append(agent)
    return pipeline.parse_agent_output(json.dumps(SCRIPT[agent][0]), agent)


pipeline.get_agent_decision = fake_decision
pipeline.emit = lambda kind, **kw: None

ctx = pipeline.PipelineContext(brief="mug")
ctx.requirements = {"part": "mug"}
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
SCRIPT["designReviewAgent"] = [{"thought": "ok", "tool": "verdict",
                               "pass": True, "issues": []}]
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
SCRIPT["designPlannerAgent"] = [PLAN]          # the replan fixes it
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
# other unresolved issue rather than being dropped on the floor.
SCRIPT["designPlannerAgent"] = [BAD]           # the replan never fixes it
CALLS.clear()
ctx.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
pipeline.stage_design_gate(ctx, lambda *a, **k: None)
check("the cap still stops the loop",
      CALLS.count("designReviewAgent") == pipeline.MAX_DESIGN_REVISIONS + 1)
check("the measured findings are carried to the builder",
      any("D1:" in n for n in ctx.design_notes)
      and any("D4:" in n for n in ctx.design_notes),
      f"{len(ctx.design_notes)} notes")
check("the builder prompt shows them",
      "No step in this plan breaks any edge"
      in pipeline._plan_block(ctx, "geometry"))

section("the gate rejects the planner's own example, handed back to it")
# The observed failure this exists for: six logged runs answered a mug brief
# with the worked example from designPlannerAgent's prompt, verbatim, and the
# gate approved every one — because the only measured field in design_intent
# was envelope_mm, and a copied envelope is arithmetically fine. Everything
# after the gate then built and reviewed a transcription.
COPIED = json.loads(json.dumps(PLAN))
COPIED["design_intent"] = dict(
    agents.designPlannerAgent.EXAMPLE_PLAN["design_intent"])
SCRIPT["designPlannerAgent"] = [PLAN]          # the replan writes a real intent
SCRIPT["designReviewAgent"] = [{"thought": "looks well-structured",
                                "tool": "verdict", "pass": True, "issues": []}]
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

raise SystemExit(report(min_checks=27))
