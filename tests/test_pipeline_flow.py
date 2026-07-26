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

section("the user's own words reach every stage, not just requirementsAgent")
# The brief used to stop at requirementsAgent and become a spec — part,
# process, dimensions_mm, features — which carries the numbers and drops the
# reason for them. Anything without a field to land in ("for my father, who has
# arthritic hands") was gone by the time the planner chose the handle opening.
# The same loss the reference photo had before ctx.ref_photo() existed.
BRIEF = "make me a mug"
for agent in ("requirementsAgent", "designPlannerAgent", "designReviewAgent",
              "geometryAgent", "analysisAgent", "critiqueAgent",
              "materialsPlanningAgent", "materialsAgent"):
    check(f"{agent} is given the brief verbatim",
          all(BRIEF in p for p in PROMPTS[agent]),
          f"missing from {sum(BRIEF not in p for p in PROMPTS[agent])} "
          f"of {len(PROMPTS[agent])} prompt(s)")

# The precedence wording is the whole safety argument. A brief is ambiguous by
# nature and requirementsAgent resolves it once, with the user available to
# answer; an agent that re-derived dimensions from the raw text would reopen a
# question the pipeline had already closed.
planner_prompt = PROMPTS["designPlannerAgent"][0]
check("the spec is named as authoritative over the brief's own numbers",
      "do not re-derive dimensions from this text" in planner_prompt)
check("  ...and the brief is scoped to what a spec cannot hold",
      "the purpose, the emphasis, who it is for" in planner_prompt)
check("an empty brief adds nothing rather than an empty heading",
      pipeline._brief_block(pipeline.PipelineContext(brief="   ")) == "")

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
# ...and is wired to the BUILDER audience. Asserted off the real run rather
# than by calling the helper with "builder" by hand, because the bug being
# guarded is a miswiring in pipeline.py, which calling it by hand cannot see.
builder_prompt = PROMPTS["geometryAgent"][-1]
check("  ...worded for a builder, which cannot report an issue",
      "Report it as an issue" not in builder_prompt)
check("  ...and told the box is still growing as it builds",
      "still to come" in builder_prompt)
check("  ...while the inspector still gets the reviewer wording",
      "Report it as an issue" in inspector_prompt
      and "still to come" not in inspector_prompt)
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

section("a measured FAIL tells each reader something it can actually do")
# The same fact reaches a reviewer, which records verdicts, and a builder,
# which writes scripts. A real run (self_correction_logs/20260726_125623)
# carried a FAIL D5 and a -51% envelope into the BUILDER's prompt, both ending
# in "report it as an issue" — an action the builder has no tool for. It spent
# its last nineteen steps on a fillet and never fixed either. An instruction
# the reader cannot perform is noise sitting where the strongest signal should.
broken = pipeline.PipelineContext(brief="mug")
broken.plan = PLAN_V2
broken.requirements = SCRIPT["requirementsAgent"][0]["spec"]
broken.state = {"bodies": [
    {"name": "Body", "volume_cm3": 9.0, "bbox_fill": 0.2,
     "base_footprint_mm2": 500.0,
     "bounding_box_mm": {"min": [0, 0, 0], "max": [8.7, 8.7, 9.7]}},
    {"name": "Body (1)", "volume_cm3": 1.0, "bbox_fill": 0.2,
     "base_footprint_mm2": 10.0,
     "bounding_box_mm": {"min": [0, 0, 0], "max": [5, 5, 5]}},
]}
for_builder = pipeline._geometry_check_block(broken, "builder")
for_reviewer = pipeline._geometry_check_block(broken, "reviewer")

check("the fixture really does trip a blocking check", "FAIL" in for_builder,
      for_builder.splitlines()[-1][:60] if for_builder else "(silent)")
check("both audiences get the identical measured facts",
      [ln for ln in for_builder.splitlines() if ln.startswith(("FAIL", "NOTE"))]
      == [ln for ln in for_reviewer.splitlines() if ln.startswith(("FAIL", "NOTE"))])
check("the builder is not told to report an issue it cannot report",
      "Report each one as an issue" not in for_builder)
check("  ...it is told the measurement describes the part as it stands now",
      "AS IT STANDS RIGHT NOW" in for_builder)
check("  ...and that a step still ahead of it in the plan clears itself",
      "still ahead of you in the plan" in for_builder,
      "no fillet exists until the finishing pass — a builder mid-build must "
      "not be told to stop and fix that")
check("  ...but that a step already run and not taken must be fixed first",
      "did not take" in for_builder)
check("  ...and that it cannot be left standing at the end",
      "sends the build straight back to you" in for_builder)
check("the reviewer is still told to report and not to pass",
      "do not pass while they stand" in for_reviewer)
check("  ...and is not given the builder's mid-build caveat, having none",
      "AS IT STANDS RIGHT NOW" not in for_reviewer)

section("an envelope miss: a missing feature reads differently from a unit error")
# The builder sees this mid-build, where being UNDER the declared envelope is
# the normal state of a correct part — the handle is not on yet. Only a
# deviation no unbuilt feature can explain gets told to stop.
partial = pipeline.PipelineContext(brief="mug")
partial.plan = PLAN_V2      # declares 115 x 85 x 95
partial.state = {"bodies": [{"name": "MugBody", "volume_cm3": 90.0,
                             "bounding_box_mm": {"min": [-42, -42, 0],
                                                 "max": [42, 42, 95]}}]}
partial_text = pipeline._envelope_check(partial, "builder")
check("a mug still missing its handle is flagged as off", "OFF by" in partial_text,
      "84 wide vs 115 declared = -27%")
check("  ...but the builder is NOT told to stop building",
      "STOP building new features" not in partial_text)
check("  ...it is told an unbuilt feature explains it",
      "still to come" in partial_text)

# The same part at a tenth of its size — the observed bug. No feature explains
# a factor of ten, so this one does stop the build.
tenth = pipeline.PipelineContext(brief="mug")
tenth.plan = PLAN_V2
tenth.state = {"bodies": [{"name": "MugBody", "volume_cm3": 0.57,
                           "bounding_box_mm": {"min": [-4.35, -4.35, 0],
                                               "max": [4.35, 4.35, 9.7]}}]}
tenth_text = pipeline._envelope_check(tenth, "builder")
check("a part built at a tenth of its size DOES stop the build",
      "STOP building new features" in tenth_text, "8.7 mm vs 115 declared")
check("  ...and is told the double conversion that causes it",
      "converted twice" in tenth_text and "poly(s, [(mm(43.5), 0)])" in tenth_text)
check("the reviewer's envelope wording is unchanged either way",
      "Report it as an issue" in pipeline._envelope_check(tenth, "reviewer")
      and "STOP building" not in pipeline._envelope_check(tenth, "reviewer"))

# A typo'd audience must not quietly fall back to the reviewer wording — that
# would reintroduce the exact bug, silently, at the next call site added.
try:
    design_checks.render([design_checks.Finding("D5", "x", blocking=True)],
                         "clean", "nobdy")
    refused = False
except ValueError:
    refused = True
check("an unknown audience is refused, not silently defaulted", refused)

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
raise SystemExit(report(min_checks=58))
