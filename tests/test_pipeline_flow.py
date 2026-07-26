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
import design_checks
import pipeline

CALLS: list[str] = []
PROMPTS: dict[str, list[str]] = {}

STATE = {
    "design_name": "Test",
    "bodies": [{"name": "MugBody", "volume_cm3": 90.0, "is_solid": True,
                "face_count": 12, "edge_count": 20, "bbox_fill": 0.31,
                "base_footprint_mm2": 2827.4,
                "bounding_box_mm": {"min": [-42, -42, 0], "max": [42, 42, 95]}}],
    "sketches": [], "parameters": [],
    # A finished build: base, hollow, then the finishing pass last. The harness
    # measures this timeline for D1, so an empty one would make every review in
    # this run fail on a mock detail rather than on what it is testing.
    "timeline": [{"index": 0, "name": "BaseProfile", "entity_type": "Sketch"},
                 {"index": 1, "name": "Revolve1", "entity_type": "RevolveFeature"},
                 {"index": 2, "name": "Shell1", "entity_type": "ShellFeature"},
                 {"index": 3, "name": "Sweep1", "entity_type": "SweepFeature"},
                 {"index": 4, "name": "Fillet1", "entity_type": "FilletFeature"},
                 {"index": 5, "name": "Chamfer1", "entity_type": "ChamferFeature"}],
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

section("the harness design checks reach every stage that acts on them")
# Wiring a check up and forgetting one consumer is the easy failure here: the
# gate can reject a plan the builder then never hears about, and a reviewer
# can be handed facts the critic writing the fix cannot see.
check("the gate is handed the measured PLAN checks",
      pipeline.DESIGN_CHECK_TITLE in PROMPTS["designReviewAgent"][0])
check("the inspector is handed the measured GEOMETRY checks",
      pipeline.DESIGN_CHECK_TITLE in inspector_prompt)
check("the critic is handed them too, so it can fix what they name",
      pipeline.DESIGN_CHECK_TITLE in PROMPTS["critiqueAgent"][0])
check("the builder is handed them on a rebuild",
      pipeline.DESIGN_CHECK_TITLE in PROMPTS["geometryAgent"][-1])
# Asserted directly rather than off the run: this mock returns the finished
# STATE from the very first get_fusion_state, so it cannot represent the empty
# document a real first build starts from.
empty = pipeline.PipelineContext(brief="mug")
empty.plan, empty.state = PLAN_V2, {"bodies": []}
check("an empty document is told nothing — a clean sheet there is a false "
      "reassurance", pipeline._geometry_check_block(empty) == "")
check("a clean run reports the checks as a floor, not an approval",
      "floor, not an approval" in inspector_prompt)

# The two plans in this run differ by exactly the defect the gate rejected V1
# for, so the arithmetic and the scripted reviewer have to agree about them.
SPEC = SCRIPT["requirementsAgent"][0]["spec"]
v1 = design_checks.blocking_texts(design_checks.check_plan(PLAN_V1, SPEC))
v2 = design_checks.blocking_texts(design_checks.check_plan(PLAN_V2, SPEC))
check("the rejected plan is blocked by measurement as well",
      any(t.startswith("D4") for t in v1), f"{len(v1)} blocking")
check("the approved plan is clean by measurement", v2 == [], str(v2))

section("run log")
logged = sorted(p.name.split("_", 1)[1] for p in tmp.iterdir() if p.is_dir())
check("the spec is recorded", "requirementsAgent" in logged)
check("the plan is recorded", "designPlannerAgent" in logged)
check("the design verdict is recorded", "designReviewAgent" in logged)
check("builder steps are recorded", "geometryAgent" in logged)

print("\ncall order: " + " → ".join(CALLS))
raise SystemExit(report(min_checks=28))
