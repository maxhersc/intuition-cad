"""The design gate must not approve a plan while listing real defects.

Reproduces an observed verdict: pass=true with "Handle opening size is
slightly under the recommended size for two fingers (>= 45 mm)" in issues.
The plan was approved and the finding silently dropped, so the part was built
with a handle nobody can use. Prompt text alone did not hold — the harness has
to enforce it.

Also covers the state formatting that makes a cone distinguishable from a mug.
"""

import json

from _harness import check, report, section

import llm
import pipeline

PLAN = {"thought": "p", "tool": "plan",
        "design_intent": {"archetype": "Mug", "stance": "upright",
                          "key_move": "revolve", "finishing": "R2"},
        "parameters": [{"name": "handle_opening", "value_mm": 35,
                        "description": "clear opening"}],
        "steps": ["1. params", "2. revolve", "3. fillet"]}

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
check("fill ratio is reported", "fills 26%" in text and "fills 31%" in text)
check("a real footprint is reported", "base 2827 mm²" in text)
check("the good body is not flagged", "NO FLAT BASE" not in text.split("Mug")[1])
check("bodies with neither field still format",
      "MainBody" in llm.format_state_for_prompt({
          "bodies": [{"name": "MainBody", "volume_cm3": 1.0, "is_solid": True,
                      "bounding_box_mm": {"min": [0, 0, 0], "max": [1, 1, 1]}}]}))

raise SystemExit(report(min_checks=11))
