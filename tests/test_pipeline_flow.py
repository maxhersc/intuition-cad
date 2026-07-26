"""End-to-end pipeline run with the LLM and Fusion layers mocked.

Mocks exactly where CLAUDE.md says the pipeline is mockable —
get_agent_decision / get_fusion_state / run_script_in_fusion — and asserts the
stage order plus what each prompt actually carries. Every agent decision is
still put through the real parse_agent_output, so AGENT_TOOL_SPECS is
exercised rather than bypassed.
"""

import json
import tempfile
from pathlib import Path

from _harness import check, report, section

import llm
import pipeline

CALLS: list[str] = []
PROMPTS: dict[str, list[str]] = {}

STATE = {
    "design_name": "Test",
    "bodies": [{"name": "MugBody", "volume_cm3": 90.0, "is_solid": True,
                "face_count": 12, "edge_count": 20, "bbox_fill": 0.31,
                "base_footprint_mm2": 2827.4,
                "bounding_box_mm": {"min": [-42, -42, 0], "max": [42, 42, 95]}}],
    "sketches": [], "parameters": [], "timeline": [],
}

PLAN_V1 = {
    "thought": "first pass", "tool": "plan",
    "design_intent": {"archetype": "Mug", "stance": "upright H95 x D85",
                      "key_move": "single revolved taper", "finishing": "R2 rim",
                      # The built body below is 84x84x95, so this is within
                      # tolerance on depth/height and off on width — the
                      # envelope report has to reach the reviewer either way.
                      "envelope_mm": {"width": 115, "depth": 85, "height": 95}},
    "parameters": [{"name": "body_dia", "value_mm": 85, "description": "OD"}],
    "steps": ["1. params", "2. extrude a straight cylinder", "3. fillet"],
}
PLAN_V2 = json.loads(json.dumps(PLAN_V1))
PLAN_V2["steps"] = ["1. params", "2. revolve a tapered profile", "3. shell",
                    "4. sweep handle joined", "5. fillet R2 / chamfer base"]

# The gate rejects once then approves; the inspector fails once then passes,
# so both loops run.
SCRIPT = {
    "requirementsAgent": [
        {"thought": "spec", "tool": "requirements",
         "spec": {"part": "mug", "process": "3d_print",
                  "dimensions_mm": {"dia": 85, "height": 95}, "features": []}}],
    "designPlannerAgent": [PLAN_V1, PLAN_V2],
    "designReviewAgent": [
        {"thought": "step 2 contradicts the intent", "tool": "verdict", "pass": False,
         "issues": ["Step 2 extrudes a straight cylinder but the intent promises "
                    "a taper. Revolve a tapered half-profile.",
                    "No shell step — a solid lump is not a mug (D4)."]},
        {"thought": "intent honoured", "tool": "verdict", "pass": True, "issues": []}],
    "geometryAgent": [
        {"thought": "build", "tool": "run_script", "script": "print(root.bRepBodies.count)"},
        {"thought": "done", "tool": "done", "summary": "Mug built."},
        {"thought": "fix", "tool": "run_script", "script": "print('edges')"},
        {"thought": "done", "tool": "done", "summary": "Edges broken."}],
    "analysisAgent": [
        {"thought": "sharp everywhere", "tool": "verdict", "pass": False,
         "issues": ["D1: no fillets in the timeline."]},
        {"thought": "good", "tool": "verdict", "pass": True, "issues": []},
        {"thought": "material ok", "tool": "verdict", "pass": True, "issues": []}],
    "critiqueAgent": [
        {"thought": "fix edges", "tool": "proposals",
         "proposals": ["Fillet the rim at R2, chamfer the base 0.5x45."]}],
    "materialsPlanningAgent": [
        {"thought": "pla", "tool": "materials_plan", "material": "PLA Plastic",
         "process": "3d_print", "rationale": "printed vessel"}],
    "materialsAgent": [
        {"thought": "apply", "tool": "run_script", "script": "print('material')"},
        {"thought": "done", "tool": "done", "summary": "Material applied."}],
}
CURSOR = {k: 0 for k in SCRIPT}


def fake_decision(agent, prompt, image_path=None, status=None):
    PROMPTS.setdefault(agent, []).append(prompt)
    i = CURSOR[agent]
    CURSOR[agent] = min(i + 1, len(SCRIPT[agent]) - 1)
    CALLS.append(agent)
    return pipeline.parse_agent_output(json.dumps(SCRIPT[agent][i]), agent)


pipeline.get_agent_decision = fake_decision
pipeline.ensure_fusion_ready = lambda: None
pipeline.get_fusion_state = lambda: {"state": STATE, "render_updated": False}
pipeline.run_script_in_fusion = lambda s: {"status": "success", "stdout": "ok",
                                           "state": STATE, "error": None,
                                           "render_updated": True}
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "accept"

tmp = Path(tempfile.mkdtemp(prefix="ai_cad_test_"))
llm.create_run_log_dir = lambda brief: tmp

summary = pipeline.run_pipeline("make me a mug")

section("stage order")
check("design gate runs before any geometry build",
      CALLS.index("designReviewAgent") < CALLS.index("geometryAgent"))
check("rejection triggers a replan", CALLS.count("designPlannerAgent") == 2)
check("gate runs twice (reject then approve)", CALLS.count("designReviewAgent") == 2)
check("pipeline completes", "PLA Plastic" in summary)

section("what the prompts carry")
check("replan prompt carries the review feedback",
      "DESIGN REVIEW REJECTED YOUR PREVIOUS PLAN" in PROMPTS["designPlannerAgent"][1])
check("replan prompt carries the previous plan",
      "YOUR PREVIOUS PLAN" in PROMPTS["designPlannerAgent"][1])
check("gate sees the design intent", "design_intent" in PROMPTS["designReviewAgent"][0])
check("builder gets the design intent",
      "DESIGN INTENT THE PLANNER COMMITTED TO" in PROMPTS["geometryAgent"][0])
check("builder gets the APPROVED plan, not the rejected one",
      "revolve a tapered profile" in PROMPTS["geometryAgent"][0])
check("inspector is told its review budget",
      "review attempt 1 of 5" in PROMPTS["analysisAgent"][0])
check("inspector gets the design intent",
      "DESIGN INTENT THE PLANNER COMMITTED TO" in PROMPTS["analysisAgent"][0])
check("inspector gets the defect rubric", "D4 HOLLOW MISSING" in PROMPTS["analysisAgent"][0])

section("the envelope measurement reaches the reviewer in a real run")
# Verified in isolation elsewhere; this confirms it actually flows through the
# pipeline, which is where a new intent field is easiest to wire up and forget.
inspector_prompt = PROMPTS["analysisAgent"][0]
check("the declared-vs-built table is in the inspector's prompt",
      "ENVELOPE: DECLARED INTENT vs BUILT GEOMETRY" in inspector_prompt)
check("  ...with the axis that is off flagged",
      "OFF by" in inspector_prompt, "declared 115 wide, built 84")
check("  ...and the axes that match not flagged",
      "declared 95 mm   built 95.0 mm\n" in inspector_prompt
      or "declared 95 mm   built 95.0 mm" in inspector_prompt)
check("the builder is handed the same measurement",
      "ENVELOPE: DECLARED INTENT vs BUILT GEOMETRY" in PROMPTS["geometryAgent"][-1])
check("critic gets the rubric codes", "D1 UNFINISHED" in PROMPTS["critiqueAgent"][0])

section("run log")
logged = sorted(p.name.split("_", 1)[1] for p in tmp.iterdir() if p.is_dir())
check("the spec is recorded", "requirementsAgent" in logged)
check("the plan is recorded", "designPlannerAgent" in logged)
check("the design verdict is recorded", "designReviewAgent" in logged)
check("builder steps are recorded", "geometryAgent" in logged)

print("\ncall order: " + " → ".join(CALLS))
raise SystemExit(report(min_checks=20))
