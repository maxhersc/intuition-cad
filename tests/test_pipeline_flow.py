"""End-to-end pipeline run with the LLM and Fusion layers mocked.

Mocks exactly where CLAUDE.md says the pipeline is mockable —
get_agent_decision / get_fusion_state / run_script_in_fusion — and asserts the
stage order plus what each prompt actually carries. Every agent decision is
still put through the real parse_agent_output, so AGENT_TOOL_SPECS is
exercised rather than bypassed.
"""

import json
import re
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import llm
import design_checks
import fusion_actions
import pipeline
from _harness import install_script_builder  # noqa: E402
install_script_builder()  # a test-only builder that writes run_script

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
                      # Named by the fillet step both versions carry, so the
                      # signature checks are silent on both and the ONE defect
                      # this pair is about — V1's missing shell — is what
                      # separates them.
                      "signature": "A rim rolled to R2 so the lip drinks clean.",
                      "function": {"mode": "none", "holds": "none"},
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
def _act(thought: str, tag: str = "w", value: float = 10) -> dict:
    """A geometryAgent turn. The builder writes no scripts any more — every
    turn is a catalog action — so a fixture that used to send `print('x')`
    sends a `user_parameters` call carrying *tag*, which renders a script
    containing `'tag'` and nothing else that varies."""
    return {"thought": thought, "tool": "run_action",
            "action": "user_parameters",
            "args": {"names": tag, "values_mm": str(value)}}


def _tagged(scripts: list[str], tag: str) -> int:
    """How many of *scripts* were rendered from `_act(..., tag)`."""
    return sum(f"'{tag}'" in sc for sc in scripts)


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
        _act("build", "built"),
        {"thought": "done", "tool": "done", "summary": "Mug built."},
        _act("fix", "edges"),
        {"thought": "done", "tool": "done", "summary": "Edges broken."}],
    "analysisAgent": [
        {"thought": "sharp everywhere", "tool": "verdict", "pass": False,
         "issues": ["D1: no fillets in the timeline; fillet_radii_mm is empty."]},
        {"thought": "good", "tool": "verdict", "pass": True, "issues": []},
        {"thought": "material ok", "tool": "verdict", "pass": True, "issues": []}],
    "critiqueAgent": [
        {"thought": "fix edges", "tool": "proposals",
         "proposals": ["Fillet the rim at R2, chamfer the base 0.5x45."]}],
    "materialsPlanningAgent": [
        {"thought": "pla", "tool": "materials_plan", "material": "PLA Plastic",
         "process": "3d_print", "rationale": "printed vessel"}],
    "scriptBuilderAgent": [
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
SCRIPTS: list[str] = []


#: How many features the fake has built so far. Real Fusion grows the timeline
#: when a script builds something, and `_no_progress_scripts` now reads exactly
#: that growth as the definition of progress — so a fake handing back a FIXED
#: timeline for every successful script models a build the harness (correctly)
#: considers dead, and every multi-step case below would stop at
#: STALL_NO_PROGRESS_SCRIPTS instead of testing the budget it was written for.
#: The no-progress guard gets its own fake, further down, that holds still on
#: purpose.
_BUILT = 0


def fake_script(script):
    global _BUILT
    SCRIPTS.append(script)
    _BUILT += 1
    grown = STATE["timeline"] + [
        {"index": 6 + i, "name": f"Extrude{i + 1}",
         "entity_type": "ExtrudeFeature"} for i in range(_BUILT)]
    # STATE itself is never mutated — several checks below read it as the
    # canonical finished build, and one asserts it holds exactly 6 features.
    return {"status": "success", "stdout": "ok",
            "state": {**STATE, "timeline": grown},
            "error": None, "render_updated": True}


pipeline.run_script_in_fusion = fake_script
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "accept"

tmp = Path(tempfile.mkdtemp(prefix="ai_cad_test_"))
llm.create_run_log_dir = lambda brief: tmp

# A review only buys a rebuild when check_geometry holds a BLOCKING finding on
# the part (an inspector quoting "fillet_radii_mm is empty" is not enough), so
# the unfilleted mug above has to actually fail D1, as the real check does on a
# part with no fillet in its timeline.
_real_check_geometry = pipeline.design_checks.check_geometry


def _unfilleted_check_geometry(*a, **k):
    return list(_real_check_geometry(*a, **k)) + [pipeline.design_checks.Finding(
        "D1", "no fillet in the timeline", blocking=True)]


pipeline.design_checks.check_geometry = _unfilleted_check_geometry
try:
    summary = pipeline.run_pipeline("make me a mug")
finally:
    pipeline.design_checks.check_geometry = _real_check_geometry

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
      f"review attempt 1 of {pipeline.MAX_REVIEW_ITERATIONS}" in PROMPTS["analysisAgent"][0])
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
              "materialsPlanningAgent"):
    check(f"{agent} is given the brief verbatim",
          all(BRIEF in p for p in PROMPTS[agent]),
          f"missing from {sum(BRIEF not in p for p in PROMPTS[agent])} "
          f"of {len(PROMPTS[agent])} prompt(s)")
# There is ONE agent for materials. The full run applies the planned material
# with a fixed script, so the only materials call a model makes is the planner's.
check("a full run makes no script-writing builder call for the material",
      "scriptBuilderAgent" not in PROMPTS and "materialsAgent" not in PROMPTS,
      sorted(PROMPTS))
check("  ...and the shipped registry has no materialsAgent",
      "materialsAgent" not in pipeline.agents.AGENTS
      and "materialsAgent" not in pipeline.AGENT_TOOL_SPECS)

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

section("the design gate remembers what it already demanded")
# The gate was the only stateless participant in its own loop. The planner gets
# "DESIGN REVIEW REJECTED YOUR PREVIOUS PLAN — FIX THESE" plus the plan it
# wrote; the reviewer then saw the replan with no record it had ever spoken, so
# it could not tell a plan that fixed what it asked for from one that ignored
# it. With only MAX_DESIGN_REVISIONS replans, a fresh objection each round
# exhausts the budget without the design ever converging.
gate_first, gate_second = PROMPTS["designReviewAgent"]
check("the first review has nothing to remember yet",
      "WHAT YOU REJECTED LAST TIME" not in gate_first)
check("the second is shown its own previous objections",
      "WHAT YOU REJECTED LAST TIME" in gate_second)
check("  ...quoting them verbatim, not paraphrased",
      "Step 2 extrudes a straight cylinder" in gate_second
      and "No shell step" in gate_second)
# Sliced with a guard, not [1]: when the section is absent this must report a
# failed check, not raise an IndexError that kills the module and silently
# takes every assertion after it with it.
_after_history = gate_second.partition("WHAT YOU REJECTED LAST TIME")[2]
check("  ...alongside the plan it said them about",
      "extrude a straight cylinder" in _after_history)
check("  ...and is told to check each one rather than re-litigate it",
      "still not addressed" in gate_second and "do not re-raise it" in gate_second)
check("  ...and told a fresh objection will not be acted on, which is true",
      "NEW objection raised now is NOT ACTED ON" in gate_second)
check("an empty issue list produces no section",
      pipeline._gate_history_block(PLAN_V1, []) == "")

section("how a build ended reaches whoever acts next")
# run_builder computed all of this and returned a string that all three call
# sites discarded. So a build that ran out of steps half-done looked identical
# to one that finished: the inspector judged a truncated part as a finished
# attempt, and the critic proposed fixes without knowing which operations had
# already been tried and had failed every time. The builder is the worst case —
# run_builder starts each call with an EMPTY step list, so a rebuild re-learns
# the previous attempt's dead ends from scratch.
capped = pipeline.PipelineContext(brief="mug")
capped.plan, capped.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
capped.state = STATE
FILLET_ERR = ('Traceback (most recent call last):\n'
              '  File "<fusion_script>", line 8, in <module>\n'
              'RuntimeError: 3 : Some input argument is invalid.')
outcome = pipeline._record_outcome(
    capped, "geometry", "cap",
    [{"tool": "run_script", "status": "success", "error": None}] * 4
    + [{"tool": "run_script", "status": "failure", "error": FILLET_ERR}] * 9,
    "")

check("the outcome is recorded on the context, not thrown away",
      capped.build_outcome is outcome and outcome.ended == "cap")
check("  ...counting the scripts and the failures",
      (outcome.scripts_run, outcome.failures) == (13, 9), str(outcome))
check("  ...and grouping the error that kept recurring",
      outcome.recurring and outcome.recurring[0][1] == 9,
      str(outcome.recurring))

for who in ("reviewer", "builder"):
    text = pipeline._build_outcome_block(capped, who, "geometry")
    check(f"the {who} is told the build did not finish",
          "did NOT finish" in text)
    check(f"  ...{who}: and that a missing feature is unbuilt, not a decision",
          "not a decision anyone made" in text)
    check(f"  ...{who}: and sees the recurring error with its count",
          "9x" in text and "input argument is invalid" in text)

builder_text = pipeline._build_outcome_block(capped, "builder", "geometry")
check("the builder is told not to re-send the call that never worked",
      "Do not re-send a call" in builder_text)
check("  ...and why its own history looks empty",
      "your step list starts empty" in builder_text)
check("the reviewer is not given that instruction, having no script to send",
      "Do not re-send a call"
      not in pipeline._build_outcome_block(capped, "reviewer", "geometry"))

# The geometry outcome is still on ctx when the materials build starts.
check("the materials stage is not shown the geometry build's errors",
      pipeline._build_outcome_block(capped, "builder", "materials") == "")

# A clean build must add nothing: a section in every prompt announcing that
# the last build was fine is weight with no signal in it.
clean = pipeline.PipelineContext(brief="mug")
pipeline._record_outcome(clean, "geometry", "done",
                         [{"tool": "run_script", "status": "success"}],
                         "Mug built.")
check("a build that finished cleanly adds no section at all",
      pipeline._build_outcome_block(clean, "reviewer", "geometry") == "")
check("  ...and a one-off error is not reported as recurring",
      pipeline._record_outcome(
          clean, "geometry", "done",
          [{"tool": "run_script", "status": "failure", "error": FILLET_ERR},
           {"tool": "run_script", "status": "success"}], "ok").recurring == [])

# A build that FINISHED and still carries errors. Every failed script is
# rolled back, so those errors left nothing behind; the inspector read "fillet
# failed 2x" beside a timeline holding the fillet and called the part
# unfinished (live hinged-box runs 20261002_071405 / _095255).
finished = pipeline.PipelineContext(brief="hinged box")
pipeline._record_outcome(
    finished, "geometry", "done",
    [{"tool": "run_script", "status": "success"}] * 6
    + [{"tool": "run_script", "status": "failure", "error": FILLET_ERR}] * 2
    + [{"tool": "run_script", "status": "success"}],
    "Box, lid and pin built.")
fin_rev = pipeline._build_outcome_block(finished, "reviewer", "geometry")
check("a finished build with recurring errors tells the reviewer it FINISHED",
      "This build FINISHED" in fin_rev, fin_rev)
check("  ...that the failed scripts left nothing behind",
      "rolled back" in fin_rev and "Judge the part by the state" in fin_rev)
check("  ...and not that a feature is missing because the build stopped",
      "because the build stopped" not in fin_rev)
check("  ...while the recurring error is still listed",
      "2x" in fin_rev and "input argument is invalid" in fin_rev)
fin_build = pipeline._build_outcome_block(finished, "builder", "geometry")
check("the builder's copy of a finished build is unchanged",
      "This build FINISHED" not in fin_build
      and "Do not re-send a call" in fin_build)
check("a capped build is never told it finished",
      "This build FINISHED"
      not in pipeline._build_outcome_block(capped, "reviewer", "geometry"))

# Wiring, not just behaviour: the reviewers read this through _intent_block.
check("the reviewers' shared block carries it",
      "HOW THE LAST BUILD ATTEMPT ENDED"
      in pipeline._intent_block(capped, "geometry"))

# The builder's copy has to be captured BEFORE this attempt overwrites it, so
# it can only be tested by actually running one.
rebuild_prompts: list[str] = []


def _capture(agent, prompt, image_path=None, status=None):
    rebuild_prompts.append(prompt)
    return pipeline.parse_agent_output(
        json.dumps({"thought": "t", "tool": "done", "summary": "rebuilt"}), agent)


_saved = pipeline.get_agent_decision
pipeline.get_agent_decision = _capture
pipeline.run_builder("geometryAgent", capped, "geometry",
                     ["fix the fillet"], lambda *a, **k: None)
pipeline.get_agent_decision = _saved

check("a REBUILD is handed the previous attempt's dead ends",
      "HOW THE LAST BUILD ATTEMPT ENDED" in rebuild_prompts[0]
      and "9x" in rebuild_prompts[0],
      "run_builder starts with an empty step list — without this the rebuild "
      "re-learns them")
check("  ...and the fresh outcome replaces the old one when it ends",
      capped.build_outcome.ended == "done"
      and capped.build_outcome.summary == "rebuilt")

# THE CRITIQUE ITSELF, which is the review loop's whole payload and which
# nothing asserted: `_critique_block` could be made to return "" with the
# entire suite still green, so critiqueAgent's proposals reaching the builder
# they are written FOR was never checked. Found by `tests/vacuity_sweep.py`
# rather than by reading, which is the point of that tool.
check("a REBUILD is handed the critique it is answering",
      "fix the fillet" in rebuild_prompts[0]
      and "FIX EXACTLY THESE" in rebuild_prompts[0],
      "the proposals stopped at the review loop")

first_prompts: list[str] = []


def _capture_first(agent, prompt, image_path=None, status=None):
    first_prompts.append(prompt)
    return pipeline.parse_agent_output(
        json.dumps({"thought": "t", "tool": "done", "summary": "built"}), agent)


pipeline.get_agent_decision = _capture_first
pipeline.run_builder("geometryAgent", capped, "geometry", None,
                     lambda *a, **k: None)
pipeline.get_agent_decision = _saved

# The other half, and the one a presence check alone would let through: a
# FIRST build has no critique, and a heading telling it to "fix exactly these"
# with nothing under it is an instruction it cannot follow.
check("  ...and a first build is not told to fix a critique it never got",
      "FIX EXACTLY THESE" not in first_prompts[0])


section("the user's answers reach the prompts that follow them")

# `_qa_block` could also be emptied with the suite green. A clarifying question
# is the one thing this system asks a person for, and an answer that reaches no
# later prompt is worse than not asking: the run proceeds as though the user
# had said nothing, having made them stop and type.
qa_prompts: list[str] = []
_asked: list[str] = []


def _pause_once(agent, prompt, image_path=None, status=None):
    qa_prompts.append(prompt)
    reply = ({"thought": "t", "tool": "pause",
              "question": "How many cups should it hold?"}
             if len(qa_prompts) == 1 else
             {"thought": "t", "tool": "requirements", "spec": {"part": "mug"}})
    return pipeline.parse_agent_output(json.dumps(reply), agent)


_saved_ask = pipeline.ask_user
pipeline.get_agent_decision = _pause_once
pipeline.ask_user = lambda q: (_asked.append(q), "two, about 400 ml")[1]
try:
    _decided = pipeline.run_stage_with_pause(
        "requirementsAgent", lambda qa: "SPEC THIS\n" + pipeline._qa_block(qa))
finally:
    pipeline.get_agent_decision = _saved
    pipeline.ask_user = _saved_ask

check("the loop really paused and came back with a decision",
      _asked == ["How many cups should it hold?"]
      and _decided["tool"] == "requirements", f"{_asked}, {_decided['tool']}")
check("the first prompt carries no clarifications, because none exist yet",
      "CLARIFICATIONS" not in qa_prompts[0])
check("the next prompt carries the QUESTION the user was asked",
      "How many cups should it hold?" in qa_prompts[1])
check("  ...and the ANSWER they gave", "two, about 400 ml" in qa_prompts[1],
      "the run would proceed as though they had said nothing")

section("a build that cannot execute is stopped, not run to the cap")
# The complaint this section exists for: "it just keeps adding more geometry
# agents and after a while they all just hit errors." Two multipliers produced
# that. Inside one build, the only exits were `done` and the 40-step cap, so an
# operation that could not be made to work consumed every remaining step — 7 of
# the 18 logged builds ended on 5+ consecutive failures, one wasting 19. Then
# the review loop restarted the builder with a FRESH full cap however badly the
# last attempt had gone: 20260726_192528 ran 39 steps into the cap, was
# critiqued, and started another builder for 8 more.
builder_calls: list[str] = []
#: A DIFFERENT error every time, which is the harder half to catch — it is the
# agent guessing at the API rather than re-sending one bad call, so no two
# errors match and the same-signature guard never fires. Only the consecutive
# count sees it. (The identical-error case is covered in test_retry_escalation,
# and would stop this build a step sooner.)
_errno = iter(range(1, 99))


def _fusion_fails(script):
    n = next(_errno)
    return {"status": "failure", "stdout": "", "state": STATE,
            "render_updated": False,
            "error": ('Traceback (most recent call last):\n'
                      f'  File "<fusion_script>", line {n}, in <module>\n'
                      f"RuntimeError: {n} : a different problem each time")}


def _always_fails(agent, prompt, image_path=None, status=None):
    builder_calls.append(agent)
    # A DIFFERENT script each call, on purpose: this section exercises the
    # consecutive-failures branch of _stall_reason for an agent guessing at
    # the API, which is distinct from resending one identical call — that
    # case is covered separately below, and reusing this fixture's literal
    # script text for it would make this section pass by coincidence rather
    # than by testing what its own comment says it tests.
    return pipeline.parse_agent_output(json.dumps(
        _act("try the fillet again", f"attempt{len(builder_calls)}")), agent)


_saved_decision = pipeline.get_agent_decision
_saved_run = pipeline.run_script_in_fusion
pipeline.get_agent_decision = _always_fails
pipeline.run_script_in_fusion = _fusion_fails

stalling = pipeline.PipelineContext(brief="mug")
stalling.plan, stalling.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
stalling.state = STATE
stall_outcome = pipeline.run_builder("geometryAgent", stalling, "geometry",
                                     None, lambda *a, **k: None)

check("a build that only fails ends 'stalled', not 'cap'",
      stall_outcome.ended == "stalled", stall_outcome.ended)
check("  ...after the measured threshold, not the full cap",
      stall_outcome.steps_used == pipeline.STALL_CONSECUTIVE_FAILURES,
      f"{stall_outcome.steps_used} steps, cap is {pipeline.MAX_BUILDER_STEPS}")
check("  ...so the agent calls stop there too — the call is what costs 60-1000 s",
      len(builder_calls) == pipeline.STALL_CONSECUTIVE_FAILURES,
      f"{len(builder_calls)} calls instead of {pipeline.MAX_BUILDER_STEPS}")
check("  ...and the reason is recorded, not just the fact",
      "in a row" in stall_outcome.stall_reason, stall_outcome.stall_reason)

# A stall reads differently from a cap to everyone downstream: a capped build
# was still working when the budget ran out, so its missing features might come
# good on a retry. A stalled one had stopped getting anywhere.
stall_reviewer = pipeline._build_outcome_block(stalling, "reviewer", "geometry")
stall_builder = pipeline._build_outcome_block(stalling, "builder", "geometry")
check("the reviewer is told the harness stopped it, not that it ran out",
      "STOPPED it early" in stall_reviewer and "ran out of steps" not in stall_reviewer)
check("  ...and that the missing feature could not be made to work",
      "could not be made to work" in stall_reviewer)
check("  ...and not to propose the same fix that already stalled",
      "same stall" in stall_reviewer)
check("the next builder is told to build what works first",
      "so a stop leaves a usable part behind" in stall_builder)
still_capped = pipeline.PipelineContext(brief="mug")
pipeline._record_outcome(
    still_capped, "geometry", "cap",
    [{"tool": "run_script", "status": "failure", "error": FILLET_ERR}] * 3, "")
check("a capped build still reads as having run out of budget, not stalled",
      "ran out of steps"
      in pipeline._build_outcome_block(still_capped, "reviewer", "geometry")
      and "STOPPED it early"
      not in pipeline._build_outcome_block(still_capped, "reviewer", "geometry"))

section("a script identical to the one that just failed is refused before Fusion")
# Fusion is deterministic and nothing else changes state between one agent
# turn and the next, so resending the exact script that just failed can only
# ever reproduce the same failure — there is no legitimate reason to spend a
# real round-trip on it. End-to-end, because the guard lives inside
# run_builder's own _execute closure and a unit test on a step-list fixture
# cannot exercise it.
repeat_fusion_calls: list[str] = []


def _repeat_fusion(script):
    repeat_fusion_calls.append(script)
    return {"status": "failure", "stdout": "", "state": STATE,
            "render_updated": False,
            "error": ('Traceback (most recent call last):\n'
                      '  File "<fusion_script>", line 1, in <module>\n'
                      'RuntimeError: 1 : always fails')}


# Turn 1: script A, fails for real. Turn 2: A again, unchanged — must be
# refused without a second Fusion call. Turn 3: A a THIRD time — must still
# be refused (the fix for the oscillation the first draft of this had, where
# the block's own refusal was mistaken for a heuristic preflight rejection
# and excluded itself from firing again). Turn 4: a genuinely different
# script B — must reach Fusion normally, proving this is not a general
# "no repeats ever" guard.
# Both scripts are ordinary, check_script-CLEAN Python (a bare print, the
# same shape _always_fails above uses) — "A" or "B" alone would be rejected
# as an undefined name before ever reaching this guard, which would prove
# nothing about it.
repeat_decisions = iter([
    _act("try the fillet", "op1"),
    _act("try again", "op1"),
    _act("once more", "op1"),
    _act("try something else", "op2"),
])
repeat_prompts_seen: list[str] = []


def _repeat_agent(agent, prompt, image_path=None, status=None):
    repeat_prompts_seen.append(prompt)
    return pipeline.parse_agent_output(json.dumps(next(repeat_decisions)), agent)


# Distinct names on purpose: this file reuses _saved_decision/_saved_run as
# shared mutable state across many later sections, and capturing into those
# same names here would overwrite what a LATER section expects to restore —
# exactly the bug that shipped in this test's first draft, caught by the
# cascade of unrelated failures it caused further down the file.
_repeat_saved_decision = pipeline.get_agent_decision
_repeat_saved_run = pipeline.run_script_in_fusion
pipeline.get_agent_decision = _repeat_agent
pipeline.run_script_in_fusion = _repeat_fusion

repeat_ctx = pipeline.PipelineContext(brief="mug")
repeat_ctx.plan, repeat_ctx.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
repeat_ctx.state = STATE
try:
    pipeline.run_builder("geometryAgent", repeat_ctx, "geometry", None,
                         lambda *a, **k: None, max_steps=4)
except StopIteration:
    pass  # the queue ran out — fine, everything worth checking already happened
pipeline.get_agent_decision = _repeat_saved_decision
pipeline.run_script_in_fusion = _repeat_saved_run

check("script op1 reaches Fusion exactly once, not on every identical resend",
      _tagged(repeat_fusion_calls, "op1") == 1, [c[:40] for c in repeat_fusion_calls])
check("  ...and a genuinely different script still reaches Fusion",
      _tagged(repeat_fusion_calls, "op2") == 1, [c[:40] for c in repeat_fusion_calls])
check("  ...the agent is still asked every turn — refusal is cheap, not silent",
      len(repeat_prompts_seen) >= 3, len(repeat_prompts_seen))
check("  ...and told plainly why its resend was refused",
      any("EXACT script that just failed" in p for p in repeat_prompts_seen[1:]),
      repeat_prompts_seen[1] if len(repeat_prompts_seen) > 1 else "")

# 20260911_131053 sent the same `cut_pocket` to Fusion THREE times — steps 18,
# 20 and 23 — because a preflight-rejected script sat between each pair, and
# the guard above compared against `_scripts(steps)[-1]`, which was the
# rejected one. A script that never reached Fusion changed nothing, so the
# comparison has to be with the last script that RAN. And a script that failed
# before a later SUCCESS is not refused: the design has moved since.
interleave_calls: list[str] = []


def _interleave_fusion(script):
    interleave_calls.append(script)
    if "'op1'" in script:
        return _repeat_fusion(script)
    # A success MOVES the design — one more feature on the timeline — which
    # is what lets the failed script through again afterwards.
    return {"status": "success", "stdout": "",
            "state": {**STATE, "timeline": STATE["timeline"] + [
                {"index": len(STATE["timeline"]), "name": "Op3",
                 "entity_type": "ExtrudeFeature"}]},
            "error": None, "render_updated": False}


interleave_decisions = iter([
    _act("cut the rim", "op1"),
    # Refused before Fusion: a slot the action rejects, which is the
    # actions-only builder's form of a preflight-rejected script.
    _act("bad slot", "1bad"),
    _act("back to the action", "op1"),
    _act("something else", "op3"),
    _act("the rim again", "op1"),
    _act("and again", "op1"),
])


def _interleave_agent(agent, prompt, image_path=None, status=None):
    return pipeline.parse_agent_output(json.dumps(next(interleave_decisions)),
                                       agent)


pipeline.get_agent_decision = _interleave_agent
pipeline.run_script_in_fusion = _interleave_fusion
interleave_ctx = pipeline.PipelineContext(brief="mug")
interleave_ctx.plan = PLAN_V2
interleave_ctx.requirements = SCRIPT["requirementsAgent"][0]["spec"]
interleave_ctx.state = STATE
try:
    pipeline.run_builder("geometryAgent", interleave_ctx, "geometry", None,
                         lambda *a, **k: None, max_steps=6)
except StopIteration:
    pass
pipeline.get_agent_decision = _repeat_saved_decision
pipeline.run_script_in_fusion = _repeat_saved_run

check("a preflight rejection in between does not let an identical resend "
      "through",
      _tagged(interleave_calls, "1bad") == 0
      and _tagged(interleave_calls, "op1") == 2, [c[:40] for c in interleave_calls])
check("  ...while the same script after a SUCCESS in between reaches Fusion",
      [next((t for t in ("op1", "op3") if f"'{t}'" in c), c)
       for c in interleave_calls[:3]] == ["op1", "op3", "op1"],
      [c[:40] for c in interleave_calls])

# 20261013_154755 failed a volume-button pocket at step 20, rewound, rebuilt
# the eight steps before it exactly, and sent the identical pocket again at
# step 40 for the identical error: other work in between, and the design put
# back where the first failure found it. The last-script test cannot see that.
# The fake here moves the design on `op3` and puts it BACK on `op4`, which is
# what a rewind and a faithful rebuild do.
back_calls: list[str] = []
_S1 = {**STATE, "timeline": STATE["timeline"] + [
    {"index": len(STATE["timeline"]), "name": "Op3", "entity_type": "ExtrudeFeature"}]}


def _back_fusion(script):
    back_calls.append(script)
    if "'op1'" in script:
        return _repeat_fusion(script)
    return {"status": "success", "stdout": "",
            "state": _S1 if "'op3'" in script else STATE,
            "error": None, "render_updated": False}


back_decisions = iter([
    _act("cut the button", "op1"),
    _act("something else", "op3"),
    _act("rebuilt back to where it was", "op4"),
    _act("the button again", "op1"),
    _act("and on the moved design it may run", "op3"),
    _act("there it reaches Fusion", "op1"),
])
back_prompts: list[str] = []


def _back_agent(agent, prompt, image_path=None, status=None):
    back_prompts.append(prompt)
    return pipeline.parse_agent_output(json.dumps(next(back_decisions)), agent)


pipeline.get_agent_decision = _back_agent
pipeline.run_script_in_fusion = _back_fusion
back_ctx = pipeline.PipelineContext(brief="mug")
back_ctx.plan = PLAN_V2
back_ctx.requirements = SCRIPT["requirementsAgent"][0]["spec"]
back_ctx.state = STATE
try:
    pipeline.run_builder("geometryAgent", back_ctx, "geometry", None,
                         lambda *a, **k: None, max_steps=6)
except StopIteration:
    pass
pipeline.get_agent_decision = _repeat_saved_decision
pipeline.run_script_in_fusion = _repeat_saved_run
check("a script that failed is refused on the SAME design, with work between",
      [next((t for t in ("op1", "op3", "op4") if f"'{t}'" in c), c)
       for c in back_calls] == ["op1", "op3", "op4", "op3", "op1"],
      [c[:40] for c in back_calls])
check("  ...and the builder is told it already failed on this design",
      any("already failed on this exact design" in p for p in back_prompts),
      "")
check("  ...while the design key tells apart a design that moved",
      pipeline._design_key(STATE) != pipeline._design_key(_S1)
      and pipeline._design_key(STATE) == pipeline._design_key(dict(STATE))
      and pipeline._design_key(None) is None)

section("a build whose scripts succeed and build nothing is stopped too")
# End-to-end, because `_stall_reason` returning a sentence is not evidence that
# run_builder acts on it — and this guard needs a baseline threaded from the
# context into the loop, which a unit test on the function cannot exercise.
#
# The fake holds the timeline still while reporting success, which is what a
# script guarded by a condition that can never be true actually does.
noop_calls: list[str] = []


def _noop_fusion(script):
    return {"status": "success", "stdout": "No bottom face found",
            "state": STATE, "error": None, "render_updated": False}


def _keeps_trying(agent, prompt, image_path=None, status=None):
    noop_calls.append(agent)
    NOOP_PROMPTS.append(prompt)
    return pipeline.parse_agent_output(json.dumps(
        _act("select the bottom face", "bottom")), agent)


NOOP_PROMPTS: list[str] = []


pipeline.get_agent_decision = _keeps_trying
pipeline.run_script_in_fusion = _noop_fusion

frozen_ctx = pipeline.PipelineContext(brief="mug")
frozen_ctx.plan = PLAN_V2
frozen_ctx.requirements = SCRIPT["requirementsAgent"][0]["spec"]
frozen_ctx.state = STATE
noop_outcome = pipeline.run_builder("geometryAgent", frozen_ctx, "geometry",
                                    None, lambda *a, **k: None)

check("a build that succeeds without building ends 'stalled'",
      noop_outcome.ended == "stalled", noop_outcome.ended)
check("  ...with every script recorded as a success, not a failure",
      noop_outcome.failures == 0 and noop_outcome.scripts_run > 0,
      f"{noop_outcome.failures} failures in {noop_outcome.scripts_run} scripts")
check("  ...which is why the other three guards could not see it",
      pipeline._idle_steps([{"tool": "run_script", "status": "success"}]) == 0)
check("  ...stopped at the threshold, not at the 40-step cap",
      noop_outcome.steps_used == pipeline.STALL_NO_PROGRESS_SCRIPTS,
      f"{noop_outcome.steps_used} steps, cap is {pipeline.MAX_BUILDER_STEPS}")
check("  ...so the agent calls stop there too",
      len(noop_calls) == pipeline.STALL_NO_PROGRESS_SCRIPTS,
      f"{len(noop_calls)} calls instead of {pipeline.MAX_BUILDER_STEPS}")
check("  ...and the reason names what was measured",
      "without changing the timeline" in noop_outcome.stall_reason,
      noop_outcome.stall_reason)
check("the builder was warned before it was stopped",
      "YOUR SCRIPTS ARE SUCCEEDING AND BUILDING NOTHING" in NOOP_PROMPTS[-1],
      "the last prompt it saw must carry the warning")
check("  ...and not on the first step, when there was nothing to warn about",
      "YOUR SCRIPTS ARE SUCCEEDING AND BUILDING NOTHING" not in NOOP_PROMPTS[0])

# And the false-positive half end-to-end: a builder that keeps adding features
# must run to its budget exactly as before. `fake_script` grows the timeline,
# so this is the same loop with a Fusion that builds.
pipeline.run_script_in_fusion = fake_script
building = pipeline.PipelineContext(brief="mug")
building.plan = PLAN_V2
building.requirements = SCRIPT["requirementsAgent"][0]["spec"]
building.state = STATE
built_outcome = pipeline.run_builder("geometryAgent", building, "geometry",
                                     None, lambda *a, **k: None, max_steps=8)
check("a build that keeps adding features is NOT stopped",
      built_outcome.ended == "cap", built_outcome.ended)
check("  ...and spends its whole budget",
      built_outcome.steps_used == 8, f"{built_outcome.steps_used} steps")

section("the materials phase is not a stall")
# Applying a material or an appearance adds no timeline entry, and the state
# export carries no material, so a CORRECT materials build is six successful
# scripts over a timeline that never moves — exactly what the no-progress guard
# reads as dead. 12 of the 13 logged materials phases ended "materials stalled
# ... 5 scripts in a row succeeded without changing the timeline". Driven
# through the real run_builder, because the fix is the baseline run_builder
# threads into the loop and a unit check on `_stall_reason` cannot see that.
#
# The SAME decisions and the SAME frozen Fusion run twice: once as materials
# (must reach `done`) and once as geometry (must still stall), so the guard is
# shown switched off for the one phase and left on for the other.
_APPLY_SCRIPTS = pipeline.STALL_NO_PROGRESS_SCRIPTS + 1


def _applies_then_done(prompts):
    count = {"n": 0}

    def decide(agent, prompt, image_path=None, status=None):
        prompts.append(prompt)
        count["n"] += 1
        if count["n"] > _APPLY_SCRIPTS:
            return pipeline.parse_agent_output(json.dumps(
                {"thought": "all applied", "tool": "done",
                 "summary": "PLA applied to every body."}), agent)
        if agent == "geometryAgent":     # the builder sends actions only
            return pipeline.parse_agent_output(json.dumps(
                _act(f"apply to body {count['n']}", f"b{count['n']}")), agent)
        return pipeline.parse_agent_output(json.dumps(
            {"thought": f"apply to body {count['n']}", "tool": "run_script",
             "script": f"print('appearance {count['n']}')"}), agent)
    return decide


pipeline.run_script_in_fusion = _noop_fusion

MAT_PROMPTS: list[str] = []
pipeline.get_agent_decision = _applies_then_done(MAT_PROMPTS)
mat_ctx = pipeline.PipelineContext(brief="mug")
mat_ctx.plan = PLAN_V2
mat_ctx.requirements = SCRIPT["requirementsAgent"][0]["spec"]
mat_ctx.materials_plan = {"material": "PLA Plastic", "process": "3d_print",
                          "rationale": "printed vessel"}
mat_ctx.state = STATE
mat_outcome = pipeline.run_builder("scriptBuilderAgent", mat_ctx, "materials",
                                   None, lambda *a, **k: None)
check(f"a materials build of {_APPLY_SCRIPTS} clean scripts over a still "
      f"timeline is NOT stopped",
      mat_outcome.ended == "done", f"{mat_outcome.ended}: "
      f"{mat_outcome.stall_reason}")
check("  ...every script reached Fusion and none failed",
      mat_outcome.scripts_run == _APPLY_SCRIPTS and mat_outcome.failures == 0,
      f"{mat_outcome.scripts_run} scripts, {mat_outcome.failures} failures")
check("  ...and the builder was never told its scripts build nothing",
      not any("YOUR SCRIPTS ARE SUCCEEDING AND BUILDING NOTHING" in p
              for p in MAT_PROMPTS))

GEO_PROMPTS: list[str] = []
pipeline.get_agent_decision = _applies_then_done(GEO_PROMPTS)
geo_ctx = pipeline.PipelineContext(brief="mug")
geo_ctx.plan = PLAN_V2
geo_ctx.requirements = SCRIPT["requirementsAgent"][0]["spec"]
geo_ctx.state = STATE
geo_outcome = pipeline.run_builder("geometryAgent", geo_ctx, "geometry",
                                   None, lambda *a, **k: None)
check("the SAME build in the geometry phase still stalls",
      geo_outcome.ended == "stalled"
      and "without changing the timeline" in geo_outcome.stall_reason,
      f"{geo_outcome.ended}: {geo_outcome.stall_reason}")
check("  ...at the threshold, before its done is ever reached",
      geo_outcome.steps_used == pipeline.STALL_NO_PROGRESS_SCRIPTS,
      f"{geo_outcome.steps_used} steps")
check("  ...having been warned first",
      "YOUR SCRIPTS ARE SUCCEEDING AND BUILDING NOTHING" in GEO_PROMPTS[-1])

# Put the failing Fusion back: the next section runs on it, and leaving a
# succeeding stub here made it measure a different build than it was written
# for — which is how this insertion first broke three checks below it.
pipeline.run_script_in_fusion = _fusion_fails

def _review_loop_gate_open(ctx):
    """Drive build_and_review with the rebuild gate held open.

    These sections test the LOOP's own limits (stall, step caps, an unchanged
    rebuild), which are only reachable by being allowed to rebuild. The gate
    itself has its own section below; `test_convergence` and
    `test_finish_summary` open it the same way for the same reason.
    """
    saved = pipeline._rebuild_warranted
    pipeline._rebuild_warranted = lambda c, issues: True
    try:
        return pipeline.build_and_review("geometryAgent", ctx, "geometry",
                                         lambda *a, **k: None)
    finally:
        pipeline._rebuild_warranted = saved


section("the review loop stops adding builders")
review_calls: list[str] = []


def _by_agent(agent, prompt, image_path=None, status=None):
    review_calls.append(agent)
    if agent in pipeline.BUILDER_AGENTS:
        return pipeline.parse_agent_output(json.dumps(
            _act("retry", "retry")), agent)
    if agent == "analysisAgent":
        return pipeline.parse_agent_output(json.dumps(
            {"thought": "unfinished", "tool": "verdict", "pass": False,
             "issues": ["D1: no fillets; fillet_radii_mm is empty."]}), agent)
    return pipeline.parse_agent_output(json.dumps(
        {"thought": "fix", "tool": "proposals",
         "proposals": ["Fillet the rim at R2."]}), agent)


asked: list[str] = []
_saved_ask = pipeline.ask_user
pipeline.get_agent_decision = _by_agent
pipeline.ask_user = lambda q: (asked.append(q), "accept")[1]

looping = pipeline.PipelineContext(brief="mug")
looping.plan, looping.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
looping.state = STATE
_review_loop_gate_open(looping)

builds = review_calls.count("geometryAgent")
check("a stalled build is NOT handed a critique and run again",
      review_calls.count("critiqueAgent") == 0,
      "the critique cannot help — the problem was never the design")
check("  ...so exactly one builder runs, not one per review iteration",
      builds == pipeline.STALL_CONSECUTIVE_FAILURES,
      f"{builds} builder calls in the whole phase")
check("  ...and the inspector still gets to see what was built",
      review_calls.count("analysisAgent") == 1,
      "stopping early is what finally lets the run REACH the inspector")
check("the user is asked, rather than the loop deciding for itself",
      len(asked) == 1)
check("  ...and told it stalled, not that it failed 5 reviews",
      asked and "stopped early" in asked[0] and "5 attempts" not in asked[0],
      asked[0].splitlines()[0] if asked else "(never asked)")

section("a phase cannot spend more than its whole budget on building")
# The other half: a builder that never fails but never finishes either. Each
# rebuild used to get a fresh MAX_BUILDER_STEPS regardless of what was already
# spent, so the worst case was 6 builders x 40 = 240 agent calls for one phase.
step_calls: list[str] = []


def _never_done(agent, prompt, image_path=None, status=None):
    step_calls.append(agent)
    if agent in pipeline.BUILDER_AGENTS:
        return pipeline.parse_agent_output(json.dumps(
            _act("more", "more")), agent)
    if agent == "analysisAgent":
        return pipeline.parse_agent_output(json.dumps(
            {"thought": "not yet", "tool": "verdict", "pass": False,
             "issues": ["D1: no fillets; fillet_radii_mm is empty."]}), agent)
    return pipeline.parse_agent_output(json.dumps(
        {"thought": "fix", "tool": "proposals", "proposals": ["Fillet R2."]}), agent)


pipeline.get_agent_decision = _never_done
pipeline.run_script_in_fusion = _saved_run       # every script succeeds again
endless = pipeline.PipelineContext(brief="mug")
endless.plan, endless.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
endless.state = STATE
_review_loop_gate_open(endless)

spent = step_calls.count("geometryAgent")
check("the phase's builder steps are capped across ALL attempts",
      spent == pipeline.MAX_PHASE_BUILDER_STEPS,
      f"{spent} steps; without this it was up to "
      f"{6 * pipeline.MAX_BUILDER_STEPS}")
check("  ...which is more than one build's worth, so a rebuild is still possible",
      pipeline.MAX_PHASE_BUILDER_STEPS > pipeline.MAX_BUILDER_STEPS)
check("  ...and no single attempt exceeds the per-build cap either",
      pipeline.MAX_BUILDER_STEPS < pipeline.MAX_PHASE_BUILDER_STEPS <= 2 * pipeline.MAX_BUILDER_STEPS)
check("the loop ends by asking the user, not by silently giving up",
      len(asked) == 2 and "budget" in asked[1], asked[-1].splitlines()[0])

pipeline.get_agent_decision = _saved_decision
pipeline.run_script_in_fusion = _saved_run
pipeline.ask_user = _saved_ask

section("run log")
logged = sorted(p.name.split("_", 1)[1] for p in tmp.iterdir() if p.is_dir())
check("the spec is recorded", "requirementsAgent" in logged)
check("the plan is recorded", "designPlannerAgent" in logged)
check("the design verdict is recorded", "designReviewAgent" in logged)
check("builder steps are recorded", "geometryAgent" in logged)

section("...and the log says how the run ENDED")
# CLAUDE.md calls self_correction_logs/ the primary debugging tool and records
# in the same breath that no run had ever written a summary.txt. Both were
# true, and they were the same fact: the write sat at the bottom of
# run_pipeline, past the materials review, so it happened only on the path this
# project's whole record says almost never runs. The runs worth debugging —
# cancelled at step 19, dead on a PipelineError — left a numbered pile of
# decision/response pairs with no verdict on it at all.
done_text = (tmp / "summary.txt").read_text()
check("a completed run records that it completed", "ended:  completed" in done_text)
check("  ...and how far it got", "reached: finished" in done_text)
check("  ...and the brief, so the file stands on its own",
      "make me a mug" in done_text)
check("  ...and every build attempt, not just the last",
      done_text.count("geometry ") >= 1 and "build attempts:" in done_text)


def outcome_of(fail_at, exc):
    """Run the pipeline again, raising *exc* from the *fail_at* stage.
    Returns the summary.txt it left behind."""
    where = Path(tempfile.mkdtemp(prefix="ai_cad_end_"))
    llm.create_run_log_dir = lambda brief: where
    real = getattr(pipeline, fail_at)

    def boom(*a, **k):
        raise exc

    setattr(pipeline, fail_at, boom)
    try:
        pipeline.run_pipeline("make me a mug")
    except BaseException:                       # noqa: BLE001 — re-raised below
        pass
    finally:
        setattr(pipeline, fail_at, real)
    path = where / "summary.txt"
    return path.read_text() if path.exists() else ""


cancelled = outcome_of("stage_plan",
                       pipeline.PipelineCancelled("stopped by user"))
check("a cancelled run still writes a summary", cancelled != "",
      "this is the case that never wrote one")
check("  ...saying it was cancelled, not that it finished",
      "ended:  cancelled" in cancelled and "completed" not in cancelled)
# "reached" is the stage the run was IN when it stopped, not the last one it
# finished — which is the useful reading: it names the stage that failed.
check("  ...and naming the stage it died in",
      "reached: plan" in cancelled, cancelled.splitlines()[1])

# Ctrl-C is how an unattended run is stopped, and it is not an Exception:
# 20261002_095255 was interrupted two hours in and left nothing behind.
interrupted = outcome_of("stage_plan", KeyboardInterrupt())
check("a run interrupted from the keyboard writes a summary too",
      "ended:  cancelled" in interrupted
      and "interrupted from the keyboard" in interrupted
      and "reached: plan" in interrupted, interrupted[:200])
llm.create_run_log_dir = lambda brief: Path(tempfile.mkdtemp(prefix="ai_cad_ki_"))
_plan = pipeline.stage_plan
pipeline.stage_plan = lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())
try:
    pipeline.run_pipeline("make me a mug")
    reached_caller = False
except KeyboardInterrupt:
    reached_caller = True
finally:
    pipeline.stage_plan = _plan
check("  ...and the interrupt still reaches the caller, which prints Stopped",
      reached_caller)

failed = outcome_of("stage_design_gate", llm.PipelineError("gate blew up"))
check("a failed run writes one too", failed != "")
check("  ...naming the exception type, which the pile of steps cannot show",
      "PipelineError" in failed)
check("  ...and the message", "gate blew up" in failed)
check("  ...and how far it got before that", "reached: design gate" in failed,
      failed.splitlines()[1])

# The exception must still reach the caller — the GUI turns it into the error
# banner, and swallowing it to write a file would be a worse bug than the one
# being fixed.
llm.create_run_log_dir = lambda brief: Path(tempfile.mkdtemp(prefix="ai_cad_re_"))
_broke = getattr(pipeline, "stage_requirements")
pipeline.stage_requirements = lambda *a, **k: (_ for _ in ()).throw(
    llm.PipelineError("still raised"))
try:
    pipeline.run_pipeline("make me a mug")
    reraised = ""
except llm.PipelineError as exc:
    reraised = str(exc)
finally:
    pipeline.stage_requirements = _broke
check("recording the failure does not swallow it", reraised == "still raised",
      reraised or "(the exception was swallowed)")

section("a run starts from a clean sheet")
# Nothing ever cleared the Fusion document between runs, and it is the largest
# error class in the logs: 74 of 217 Fusion failures are `param name is not
# valid`, which is what add() says about a name a PREVIOUS run defined. Worse
# is the silent half — run 20260728_224517 shelled the previous run's body
# because Fusion had quietly renamed the new one, and every measured check
# then passed a chimera of two runs' geometry. STATE here holds a body and a
# timeline, so this run must move before it builds anything.
check("the run moves to a new document before building",
      any("app.documents.add" in sc for sc in SCRIPTS))
# "Before any AGENT script" is what this has always meant and what the danger
# actually is — an agent building into the previous run's leftovers. It was
# expressed as `SCRIPTS[0]`, which also happened to be true while the harness
# sent nothing of its own; the add-in check now sends one probe ahead of it.
# So the assertion says the thing it is for: among the scripts that are not the
# harness's own, the document move is first.
_agent_scripts = [sc for sc in SCRIPTS if "MISSING:" not in sc]
check("  ...and does so FIRST, before any agent script",
      _agent_scripts and "app.documents.add" in _agent_scripts[0],
      _agent_scripts[0][:80] if _agent_scripts else "(no scripts at all)")
# And the probe comes before even that: a bridge that cannot build is not worth
# creating a document for.
check("  ...with the add-in check ahead of both",
      SCRIPTS and "MISSING:" in SCRIPTS[0], SCRIPTS[0][:80] if SCRIPTS else "")
check("  ...without deleting anything from the document it left",
      not any("deleteMe" in sc for sc in SCRIPTS))

# Non-empty state is the whole trigger: churning a fresh document on every run
# would leave the user with a tab per attempt for no benefit.
check("an already-empty document is left alone",
      pipeline.start_in_clean_document(
          pipeline.PipelineContext(brief="x")) == "")
check("  ...and an empty state reports no leftovers",
      llm.document_leftovers({"bodies": [], "timeline": [], "parameters": []}) == [])
check("leftovers are named for the user, since a new tab needs explaining",
      llm.document_leftovers(STATE) == ["1 body", "6 timeline features"])

# EMPTY IS NOT THE SAME AS USABLE. Fusion 2705 opens its startup document with
# Part intent, which refuses a second component; 20260915_164001 found it empty,
# made no new document, and make_component failed "Part Design documents can only
# contain one component". So an empty document is still left in place — no new
# tab — but its design intent is checked, and a Part design is switched to Hybrid.
_sent = []
_saved_intent_run = pipeline.run_script_in_fusion
pipeline.run_script_in_fusion = lambda script: (_sent.append(script) or {
    "status": "success", "stdout": "DESIGN INTENT: Part -> Hybrid, so parts can be filed",
    "state": {}, "error": None})
_switched = pipeline.start_in_clean_document(pipeline.PipelineContext(brief="x"))
check("an empty document still gets its design intent checked",
      _sent == [llm.HYBRID_INTENT_SCRIPT], [sc[:60] for sc in _sent])
check("  ...without creating a new document for it",
      not any("app.documents.add" in sc for sc in _sent))
check("  ...and a Part -> Hybrid switch is told to the user",
      "Part to Hybrid" in _switched, _switched)
pipeline.run_script_in_fusion = lambda script: {
    "status": "success",
    "stdout": "DESIGN INTENT STILL PART -- this document cannot hold a second component",
    "state": {}, "error": None}
_stuck = pipeline.start_in_clean_document(pipeline.PipelineContext(brief="x"))
check("a switch that did not take WARNS that filing parts will fail",
      "could not be switched" in _stuck and "will fail" in _stuck, _stuck)
pipeline.run_script_in_fusion = lambda script: {
    "status": "success", "stdout": "", "state": {}, "error": None}
check("  ...and a design that needed nothing says nothing",
      pipeline.start_in_clean_document(pipeline.PipelineContext(brief="x")) == "")
pipeline.run_script_in_fusion = _saved_intent_run

# documents.add() is not always synchronous — found live, against a real
# Fusion build: the identical call activated immediately on some runs and
# not on others, seconds apart. FRESH_DOCUMENT_SCRIPT now retries with a
# bound and reports the difference in its OWN stdout rather than trusting
# the call unconditionally, and this is the one place that report is read —
# a script that ran without raising ("status": "success") but never actually
# activated must NOT be told to the user as a clean start, which is the
# exact confusion this whole function exists to prevent.
_saved_fresh_run = pipeline.run_script_in_fusion
pipeline.run_script_in_fusion = lambda script: {
    "status": "success",
    "stdout": "COULD NOT ACTIVATE THE NEW DOCUMENT — left behind: 1 body",
    "state": {}, "error": None}
never_activated = pipeline.start_in_clean_document(
    pipeline.PipelineContext(brief="x", state=STATE))
pipeline.run_script_in_fusion = _saved_fresh_run
check("a script that ran but never activated is reported HONESTLY",
      "never made it active" in never_activated, never_activated)
check("  ...and NOT reported as a successful clean-sheet start",
      "Started a new Fusion document" not in never_activated, never_activated)
check("  ...and still names what the run will collide with",
      "1 body" in never_activated, never_activated)

section("history carries a state DIGEST, not a second full state dump")
# The full state is already in CURRENT FUSION STATE. Repeating it after every
# step made 57% of run 20260728_224517's builder history a duplicate of a block
# the model was being shown live, and that run's per-call latency went from
# about a minute to twelve as the prompt grew.
builder_prompt = PROMPTS["geometryAgent"][-1]
check("the live state is still shown in full, once",
      "CURRENT FUSION STATE" in builder_prompt)
digest = llm.state_digest(STATE)
check("the digest names the bodies and the counts",
      "MugBody" in digest and "6 timeline feature(s)" in digest, digest)
step = {"tool": "run_script", "thought": "t", "script": "x = 1",
        "status": "success", "state_digest": digest,
        "state_text": llm.format_state_for_prompt(STATE)}
rendered = llm._format_step_for_history(1, step)
check("a step's history entry uses the digest",
      "State after: " + digest in rendered)
check("  ...and not the full state block",
      "Bodies (1):" not in rendered)
check("  ...which is materially shorter",
      len(rendered) * 2 < len(llm._format_step_for_history(
          1, {k: v for k, v in step.items() if k != "state_digest"})))
# The pause step's "state_text" is the user's ANSWER, not a state, and steps
# recorded before digests existed have none — both must still render.
check("a step with no digest still shows what it has",
      "User answered: yes" in llm._format_step_for_history(
          1, {"tool": "pause", "thought": "t", "status": "answered",
              "state_text": "User answered: yes"}))

section("the critic writes builder instructions against the plan the builder has")
# critiqueAgent's own prompt says it receives "the spec/plan the build was meant
# to satisfy", and it did not: _intent_block carries the requirements and
# design_intent, and the plan's parameters and steps stopped at the builder. So
# the one agent whose entire output is instructions FOR the builder wrote them
# without the plan the builder is simultaneously holding — and its proposals
# arrive alongside that plan under "FIX EXACTLY THESE", with nothing to say
# which wins where they disagree.
critique_prompt = PROMPTS["critiqueAgent"][0]
check("the critic is shown the approved plan's steps",
      "THE APPROVED BUILD PLAN" in critique_prompt
      and "sweep handle joined" in critique_prompt)
check("  ...and its parameter names, so a fix can reuse them",
      "body_dia" in critique_prompt)
check("  ...and is told its proposals land beside that plan",
      "name the step number" in critique_prompt)
check("  ...and to flag a fix that contradicts a step rather than leave it",
      "build one of the two at random" in critique_prompt)
# Scoped: the materials plan is three fields and _intent_block already has it,
# so repeating the geometry plan there would be weight with no signal.
check("the materials critique is not handed the geometry plan",
      pipeline._approved_plan_block(ctx_flow := pipeline.PipelineContext(brief="m"),
                                    "materials") == "")
ctx_flow.plan = PLAN_V2
check("  ...even once a plan exists",
      pipeline._approved_plan_block(ctx_flow, "materials") == "")
check("a geometry critique with no plan yet degrades to silence",
      pipeline._approved_plan_block(pipeline.PipelineContext(brief="m"),
                                    "geometry") == "")


section("a rebuild that changed nothing does not buy another round")
# The design gate stopped paying for replans that changed nothing
# (_plan_substance). The review loop had no equivalent, and it needs one for
# the same reason: a rebuild that runs no run_script leaves the geometry
# byte-for-byte as it was, so the next analysis is guaranteed to reach the
# verdict it just reached. Both existing guards count STEPS, and a builder that
# answers a critique by calling `done` immediately spends none — so the phase
# budget never moves either, and the loop runs its full five rounds over one
# unchanged part, at three agent calls a round.
loop_calls: list[str] = []


def _never_builds(agent, prompt, image_path=None, status=None):
    loop_calls.append(agent)
    reply = {
        "geometryAgent": {"thought": "nothing to do", "tool": "done",
                          "summary": "left as-is"},
        "analysisAgent": {"thought": "still sharp", "tool": "verdict",
                          "pass": False, "issues": ["D1: no fillets; fillet_radii_mm is empty."]},
        "critiqueAgent": {"thought": "fix", "tool": "proposals",
                          "proposals": ["Fillet the rim at R2."]},
    }[agent]
    return pipeline.parse_agent_output(json.dumps(reply), agent)


stuck = pipeline.PipelineContext(brief="mug")
stuck.plan = PLAN_V2
stuck.requirements = SCRIPT["requirementsAgent"][0]["spec"]
stuck.state = STATE
_saved = pipeline.get_agent_decision
pipeline.get_agent_decision = _never_builds
_review_loop_gate_open(stuck)
pipeline.get_agent_decision = _saved

check("the loop stopped after the first unchanged REBUILD",
      loop_calls.count("analysisAgent") == 2,
      f"{loop_calls.count('analysisAgent')} reviews — "
      f"{pipeline.MAX_REVIEW_ITERATIONS} without the guard")
check("  ...so only one critique was ever bought",
      loop_calls.count("critiqueAgent") == 1)
check("  ...and only one rebuild",
      loop_calls.count("geometryAgent") == 2)
# The FIRST build is deliberately exempt: it had no critique to work from, so a
# zero-script attempt there is not evidence that the next one fails too. If the
# guard fired on it, the review above would have run exactly once.
check("the first build is not judged by this guard",
      loop_calls.count("analysisAgent") > 1)
check("the escalation names the real reason, not the review count",
      stuck.build_outcome is not None
      and stuck.build_outcome.scripts_run == 0)

section("a failed review buys a rebuild only when something is measured")
# A rebuild costs a critique and a builder phase. A verdict whose objections
# is an inspector's opinion, however many numbers it quotes, unless
# check_geometry holds a BLOCKING finding on the part; otherwise the part is
# accepted rather than rebuilt.


def _gate_run(issues, findings):
    calls: list[str] = []
    notes: list[str] = []

    def _decide(agent, prompt, image_path=None, status=None):
        calls.append(agent)
        reply = {
            "geometryAgent": {"thought": "x", "tool": "done", "summary": "ok"},
            "analysisAgent": {"thought": "x", "tool": "verdict",
                              "pass": False, "issues": issues},
            "critiqueAgent": {"thought": "x", "tool": "proposals",
                              "proposals": ["fix it"]},
        }[agent]
        return pipeline.parse_agent_output(json.dumps(reply), agent)

    ctx = pipeline.PipelineContext(brief="mug")
    ctx.plan = PLAN_V2
    ctx.requirements = SCRIPT["requirementsAgent"][0]["spec"]
    ctx.state = STATE
    saved = (pipeline.get_agent_decision, pipeline.design_checks.check_geometry,
             pipeline.emit)
    pipeline.get_agent_decision = _decide
    pipeline.design_checks.check_geometry = lambda *a, **k: list(findings)
    pipeline.emit = lambda kind, **kw: notes.append(str(kw.get("text", "")))
    try:
        pipeline.build_and_review("geometryAgent", ctx, "geometry",
                                  lambda *a, **k: None)
    finally:
        (pipeline.get_agent_decision, pipeline.design_checks.check_geometry,
         pipeline.emit) = saved
    return calls, notes


_F = pipeline.design_checks.Finding
calls, notes = _gate_run(["D3: the handle looks a little thin."],
                         [_F("D7", "advisory only", blocking=False)])
check("unmeasured issues and no blocking finding: no critique",
      calls.count("critiqueAgent") == 0, str(calls))
check("  ...and no rebuild", calls.count("geometryAgent") == 1, str(calls))
check("  ...and the user is told why the part was accepted",
      any("no measured check blocks" in n for n in notes), str(notes[-3:]))

calls, _ = _gate_run(["D3: the handle looks a little thin."],
                     [_F("D1", "no fillet in the timeline", blocking=True)])
check("a blocking measured finding still buys a rebuild",
      calls.count("critiqueAgent") == 1 and calls.count("geometryAgent") == 2,
      str(calls))

# 20261011_070636: the inspector quoted numbers, compared one body with the
# planned size of the whole, was wrong, and the rebuild it bought made a right
# part 24 mm tall. Quoting a number is no longer a reason to rebuild.
calls, notes = _gate_run(["D6: base_footprint_mm2 is 0, it balances on a point"], [])
check("an issue citing a state field alone buys no rebuild",
      calls.count("critiqueAgent") == 0 and calls.count("geometryAgent") == 1,
      str(calls))
check("  ...and the user is told it was accepted",
      any("no measured check blocks" in n for n in notes), str(notes[-3:]))
calls, _ = _gate_run(["the base is 20.0 mm high instead of the required "
                      "22.0 mm, causing it to lie on its side"], [])
check("an issue citing a number with a unit alone buys no rebuild",
      calls.count("critiqueAgent") == 0 and calls.count("geometryAgent") == 1,
      str(calls))
calls, _ = _gate_run(["the base is 20.0 mm high instead of 22.0 mm"],
                     [_F("D4", "solid, no cavity", blocking=True)])
check("the same objection WITH a blocking finding still buys a rebuild",
      calls.count("critiqueAgent") == 1 and calls.count("geometryAgent") == 2,
      str(calls))
check("the regex that made a quoted number sufficient is gone",
      not hasattr(pipeline, "_MEASURED_EVIDENCE"))

section("the agent boundary checks SHAPE, not just presence")
# AGENT_TOOL_SPECS used to record which fields were required and nothing about
# what they had to contain, and three bugs came out of that one gap — each
# found in a real run, each patched in whatever function downstream tripped
# over it rather than at the boundary they all cross:
#
#   design_intent as a STRING -> check_plan returned a clean sheet for every
#     check in the file, and _plan_substance raised AttributeError.
#   parameters as a DICT      -> iterating yields KEYS, which the isinstance
#     filter then drops, so every parameter vanished silently.
#   steps as PROSE            -> iterated character by character, failing D1
#     and D4 on a plan that was correct.
#
# The false-positive half comes first and matters most: this check sits in
# front of every agent call in the system, so a well-formed call being rejected
# would break the pipeline outright.
# `int` is here for `plan_step`, the first numeric field in either table.
# 1 rather than 0: it is a 1-based plan step, and `_plan_step_of` refuses
# anything below 1, so a 0 would test the rejection instead of the accept.
SAMPLE = {str: "text", dict: {"k": "v"}, list: ["a"], bool: True, int: 1}


def _valid(agent, tool):
    obj = {"thought": "t", "tool": tool}
    for f, kind in pipeline.AGENT_TOOL_SPECS[agent][tool].items():
        obj[f] = SAMPLE[kind]
    return json.dumps(obj)


for _agent, _tools in sorted(pipeline.AGENT_TOOL_SPECS.items()):
    for _tool in sorted(_tools):
        try:
            _got = pipeline.parse_agent_output(_valid(_agent, _tool), _agent)
            _ok = _got["tool"] == _tool
        except pipeline.PipelineError as exc:
            _ok, _got = False, exc
        check(f"  a well-formed {_agent}.{_tool} still parses", _ok, str(_got))

# ...and every optional field is accepted when present and correct, which is
# the half that would break a REAL analysisAgent verdict rather than a synthetic
# one — `issues` is on every failing verdict the system produces.
for _agent, _tools in sorted(pipeline.AGENT_OPTIONAL_FIELDS.items()):
    for _tool, _fields in sorted(_tools.items()):
        _obj = json.loads(_valid(_agent, _tool))
        _obj.update({f: SAMPLE[k] for f, k in _fields.items()})
        try:
            pipeline.parse_agent_output(json.dumps(_obj), _agent)
            _ok = True
        except pipeline.PipelineError:
            _ok = False
        check(f"  {_agent}.{_tool} accepts its optional fields", _ok)


def _rejected(agent, obj):
    """The error text, or "" if the object was accepted."""
    try:
        pipeline.parse_agent_output(json.dumps(obj), agent)
        return ""
    except pipeline.PipelineError as exc:
        return str(exc)


def _rejected_raw(agent, raw):
    """Like _rejected, but *raw* is already-serialized text, not a dict —
    for cases the object itself cannot express, like a malformed escape."""
    try:
        pipeline.parse_agent_output(raw, agent)
        return ""
    except pipeline.PipelineError as exc:
        return str(exc)


PLAN_OK = {"thought": "t", "tool": "plan", "parameters": [{"name": "w"}],
           "steps": ["1. base"], "design_intent": {"archetype": "Mug"}}
check("a good plan is accepted", _rejected("designPlannerAgent", PLAN_OK) == "")

intent_str = _rejected("designPlannerAgent",
                       {**PLAN_OK, "design_intent": "a tapered mug"})
check("design_intent as a string is rejected at the boundary", intent_str != "")
check("  ...naming the field and what it should have been",
      "design_intent" in intent_str and "JSON object" in intent_str, intent_str)
check("  ...and what it actually got, which is what makes it fixable",
      "got a string" in intent_str, intent_str)

params_dict = _rejected("designPlannerAgent",
                        {**PLAN_OK, "parameters": {"wall": 0.1}})
check("parameters as an object is rejected", params_dict != "")
check("  ...naming the array it should have been",
      "parameters" in params_dict and "JSON array" in params_dict, params_dict)

steps_prose = _rejected("designPlannerAgent",
                        {**PLAN_OK, "steps": "Shell it, then fillet R2."})
check("steps as one block of prose is rejected", steps_prose != "")
check("  ...which is what stopped it being iterated character by character",
      "steps" in steps_prose and "JSON array" in steps_prose, steps_prose)

# The verdict coercion, which is a live bug rather than a shape nicety: every
# reader does bool(verdict.get("pass")), and "false" is TRUE under that — so a
# reviewer answering "pass": "false" was recorded as approving the part it had
# just rejected.
check("a real bool verdict is accepted",
      _rejected("analysisAgent", {"thought": "t", "tool": "verdict",
                                  "pass": False, "issues": []}) == "")
for _agent in ("analysisAgent", "designReviewAgent"):
    _said = _rejected(_agent, {"thought": "t", "tool": "verdict",
                               "pass": "false"})
    check(f"  {_agent} cannot pass by sending the STRING \"false\"", _said != "",
          'bool("false") is True — this was a silent approval')
    check("  ...told to send true/false", "true/false" in _said, _said)
check("  ...and 1 is not a verdict either",
      _rejected("analysisAgent", {"thought": "t", "tool": "verdict",
                                  "pass": 1}) != "")

# Optional is not unchecked. `issues` is read straight into _merge_measured,
# so a string there gets iterated into ~200 single-letter "issues".
issues_str = _rejected("analysisAgent", {"thought": "t", "tool": "verdict",
                                         "pass": False, "issues": "D1: sharp"})
check("issues as a string is rejected", issues_str != "")
check("  ...even though the field is optional",
      "issues" not in pipeline.AGENT_TOOL_SPECS["analysisAgent"]["verdict"])
check("an absent optional field is still fine",
      _rejected("analysisAgent", {"thought": "t", "tool": "verdict",
                                  "pass": True}) == "")

# Choosing between candidates uses the same judgement as reporting on one.
# Presence alone cannot tell these two apart, and taking the first would hand
# the prose plan to the stage that reads it as design.
two = ('{"thought": "draft", "tool": "plan", "parameters": [], '
       '"steps": "shell it then fillet", "design_intent": {"archetype": "Mug"}}'
       '\n'
       '{"thought": "real", "tool": "plan", "parameters": [{"name": "w"}], '
       '"steps": ["1. base"], "design_intent": {"archetype": "Mug"}}')
try:
    picked = pipeline.parse_agent_output(two, "designPlannerAgent")["steps"]
except pipeline.PipelineError as exc:
    # Not an incidental guard: with presence-only selection this branch is
    # exactly what happens — the prose candidate is chosen, then rejected by
    # the very check that should have skipped it — and an uncaught raise here
    # takes the whole module down mid-run, so every check below it silently
    # stops running. A named failure is the point.
    picked = f"raised: {exc}"
check("with two candidates, the well-SHAPED one is picked",
      picked == ["1. base"], f"{picked!r}")

check("a bad tool name is still reported as a bad tool",
      "invalid tool" in _rejected("analysisAgent",
                                  {"thought": "t", "tool": "nope"}))

# Observed 2026-08-25 (`20260825_162528`, "Design a mug."): a designReviewAgent
# verdict carrying `"tool": {...}` instead of a string. `c.get("tool") in spec`
# hashes whatever it is handed against AGENT_TOOL_SPECS's keys, so this raised
# a raw `TypeError: unhashable type: 'dict'` straight out of the candidate
# generator — uncaught by the PipelineError handling both here and in
# get_agent_decision's repair pass, which killed the run instead of asking the
# model to reshape its answer. `_rejected` only catches PipelineError, so if
# this regresses, the raw TypeError propagates and takes the module down.
check("a non-string tool (dict) is reported as a bad tool, not a crash",
      "invalid tool" in _rejected("designReviewAgent",
                                  {"thought": "t", "tool": {"issue": "x"},
                                   "pass": False}))
check("  ...and a non-string tool (list) is caught the same way",
      "invalid tool" in _rejected("designReviewAgent",
                                  {"thought": "t", "tool": ["verdict"],
                                   "pass": False}))

section("a tool call nested under its own name is un-nested before validation")
# Observed 2026-09-05 (`20260905_182510`, "Design a lemon squeezer"): AFTER the
# 2026-08-25 crash above was fixed to a clean PipelineError, the harness's own
# repair prompt — which asks for exactly {"tool": "verdict", "pass": ...,
# "issues": [...]} — came back with the payload nested under the tool name
# instead, the shape Anthropic's and OpenAI's own tool-calling APIs actually
# use. The repair round is one-shot, so a second wrong shape ended the run.
nested = {"thought": "t", "tool": {"verdict": {"pass": False, "issues": ["D1"]}}}
got = pipeline.parse_agent_output(json.dumps(nested), "designReviewAgent")
check("the exact 2026-09-05 shape is recovered",
      got.get("tool") == "verdict" and got.get("pass") is False
      and got.get("issues") == ["D1"], got)

check("a field already at top level is never overridden by the nest",
      pipeline.parse_agent_output(
          json.dumps({"thought": "t", "tool": {"verdict": {"pass": True}},
                      "pass": False}),
          "designReviewAgent")["pass"] is False)

check("a multi-key dict under tool is left alone — not a nested call",
      "invalid tool" in _rejected(
          "designReviewAgent",
          {"thought": "t", "tool": {"verdict": {}, "pause": {}}, "pass": False}))
check("  ...and a nested payload that isn't a dict still can't fabricate fields",
      "missing required field" in _rejected(
          "designReviewAgent", {"thought": "t", "tool": {"verdict": "yes"}}),
      "the tool name is still recovered, but nothing invents the missing "
      "'pass' field out of a bare string payload")

section("a tool name differing only in case still resolves")
# Observed 2026-08-03 (`20260803_005214`, "Design a mug"): analysisAgent's
# repair attempt sent "tool": "Verdict" and the repair round had no third try.
check("a capitalised tool name resolves to the real one",
      pipeline.parse_agent_output(
          json.dumps({"thought": "t", "tool": "Verdict", "pass": True}),
          "analysisAgent")["tool"] == "verdict")
check("an unrelated bad name is still rejected, never guessed at",
      "invalid tool" in _rejected("analysisAgent",
                                  {"thought": "t", "tool": "verdicts",
                                   "pass": True}))

section("a stray backslash escape in a script string no longer kills a run")
# Observed 2026-08-03 (`20260803_175549`, "Design a mug"): geometryAgent's
# `script` field is Python source, which tolerates escapes JSON does not — a
# bare regex-flavoured \d here. json.loads refused the WHOLE object over that
# one character on both the first attempt AND the harness's own repair.
bad_escape_raw = ('{"thought": "t", "tool": "run_script", '
                   '"script": "import re\\ndef f(s):\\n'
                   '    return re.match(\\d+, s)"}')
# the test-only script builder: the one builder that writes scripts.
recovered = pipeline.parse_agent_output(bad_escape_raw, "scriptBuilderAgent")
check("the script survives with the intended backslash intact",
      recovered.get("tool") == "run_script"
      and "\\d+" in recovered.get("script", ""), recovered)

check("a genuinely broken object still fails, and still names the real error",
      "not valid JSON" in _rejected_raw(
          "scriptBuilderAgent",
          '{"thought": "t", "tool": "run_script", "script": "ok"'))  # no closing brace

check("a missing required field is still reported as missing",
      "missing required field" in _rejected(
          "designPlannerAgent", {"thought": "t", "tool": "plan",
                                 "parameters": [], "steps": []}))
check("both problems at once are reported together, not one per round",
      _rejected("designPlannerAgent",
                {"thought": "t", "tool": "plan", "parameters": {},
                 "steps": "prose"}).count(";") >= 2)

# The repair prompt has to say what shape to send, or the model is told only
# that something is wrong.
repair_src = (ROOT / "pipeline.py").read_text()
repair_src = repair_src[repair_src.index("def _repair_agent_output"):]
repair_src = repair_src[:repair_src.index("\ndef ")]
check("the repair prompt spells out the expected types",
      "_type_name(t)" in repair_src and "in exactly the types shown" in repair_src)
check("  ...and tells the model to RESHAPE rather than rewrite",
      "RESHAPE" in repair_src,
      "a repair that invents new content loses the answer it was fixing")

section("an identical lookup is answered with a notice, not re-served")
# A-RAG's context tracker, which `get_state` already applies to the state and
# this did not. Run 20260813_233134 asked `ShellFeatureInput` FOUR consecutive
# times and was served byte-identical text each time — four agent calls at a
# measured 50.8 s and ~88,000 tokens, with nothing anywhere telling it that it
# had already been told. Driven through the REAL run_builder, because every
# unit check of the notice text passes with the call site deleted.
repeat_prompts: list[str] = []


def _ask_twice(agent, prompt, image_path=None, status=None):
    turn = len(repeat_prompts)
    repeat_prompts.append(prompt)
    if turn >= 4:
        return pipeline.parse_agent_output(json.dumps(
            {"thought": "enough", "tool": "done", "summary": "built"}), agent)
    return pipeline.parse_agent_output(json.dumps(
        {"thought": "check the API", "tool": "lookup_api",
         "query": "ExtrudeFeatures"}), agent)


_saved_decision = pipeline.get_agent_decision
pipeline.get_agent_decision = _ask_twice
repeated = pipeline.PipelineContext(brief="mug")
repeated.plan, repeated.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
repeated.state = STATE
# the test-only script builder: the geometry builder no longer has lookup_api at all.
repeated.materials_plan = {"material": "PLA Plastic", "process": "3d_print", "rationale": "printed vessel"}
pipeline.run_builder("scriptBuilderAgent", repeated, "materials", None,
                     lambda *a, **k: None)
pipeline.get_agent_decision = _saved_decision

final = repeat_prompts[-1]
check("the repeated question is answered as already answered",
      "ALREADY ANSWERED" in final, final[-400:])
check("  ...naming the step that answered it, so it can be scrolled back to",
      re.search(r"ALREADY ANSWERED[^\n]*step \d", final) is not None,
      final[final.find("ALREADY ANSWERED"):][:160])
# The token saving is the point: three repeats that re-served the body would
# put the same answer in the prompt four times over.
check("  ...and the body is NOT served again",
      final.count("LOOKUP BUDGET SPENT") == 0
      and final.count("ALREADY ANSWERED") >= 2,
      f"{final.count('ALREADY ANSWERED')} notices")
check("  ...while the FIRST answer is still there in full",
      "lookup_api('ExtrudeFeatures') -> " in final)
# It still costs the budget. The agent call was spent whether or not new text
# came back, and a repeat that were free would let a loop run for nothing.
check("a repeat still counts against the lookup budget",
      "ALREADY ANSWERED" in final,
      "the counter increments before the answer is compared")


section("lookup_api is bounded — a lookup costs a build step like any other")

# Alternating lookup / script on purpose. A builder that ONLY looks things up
# is already stopped by the idle guard at STALL_IDLE_STEPS, several steps
# before the lookup cap could bite; interleaving real work resets that counter,
# which is the shape MAX_API_LOOKUPS exists for and the only one that reaches
# it. Without the cap this build spends half its phase reading documentation.
lookup_prompts: list[str] = []


def _lookup_then_build(agent, prompt, image_path=None, status=None):
    turn = len(lookup_prompts)
    lookup_prompts.append(prompt)
    if turn >= 2 * pipeline.MAX_API_LOOKUPS + 4:
        return pipeline.parse_agent_output(json.dumps(
            {"thought": "enough", "tool": "done", "summary": "built"}), agent)
    if turn % 2 == 0:
        return pipeline.parse_agent_output(json.dumps(
            {"thought": "check the API", "tool": "lookup_api",
             "query": "ExtrudeFeatures"}), agent)
    return pipeline.parse_agent_output(json.dumps(
        {"thought": "build it", "tool": "run_script",
         "script": "print('ok')"}), agent)


_saved_decision = pipeline.get_agent_decision
pipeline.get_agent_decision = _lookup_then_build
budgeted = pipeline.PipelineContext(brief="mug")
budgeted.plan, budgeted.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
budgeted.state = STATE
budgeted.materials_plan = {"material": "PLA Plastic", "process": "3d_print", "rationale": "printed vessel"}
budget_outcome = pipeline.run_builder("scriptBuilderAgent", budgeted, "materials",
                                      None, lambda *a, **k: None)
pipeline.get_agent_decision = _saved_decision

# The step history is what the next prompt is built from, so reading the
# refusal back out of a PROMPT proves the thing that matters: the agent is told
# its budget is gone. A refusal recorded but never rendered would leave the
# builder asking again every other step for the rest of the phase.
last_prompt = lookup_prompts[-1]
attempted = last_prompt.count("lookup_api('ExtrudeFeatures') -> ")
refused = last_prompt.count("LOOKUP BUDGET SPENT")
answered = attempted - refused

check("the builder tried to look things up more often than the cap allows",
      attempted > pipeline.MAX_API_LOOKUPS,
      f"{attempted} attempts against a cap of {pipeline.MAX_API_LOOKUPS} — "
      f"fewer would not exercise the cap at all")
check("  ...exactly MAX_API_LOOKUPS were answered",
      answered == pipeline.MAX_API_LOOKUPS,
      f"{answered} answered, {refused} refused, cap "
      f"{pipeline.MAX_API_LOOKUPS}")
check("  ...the rest were REFUSED, not quietly answered", refused >= 1,
      "answering past the cap would leave MAX_API_LOOKUPS describing nothing")
check("  ...and the refusal reaches the agent, telling it to build instead",
      "run_script" in last_prompt.split("LOOKUP BUDGET SPENT")[-1][:400],
      "a refusal recorded but never rendered leaves it asking every step")
check("  ...while the build kept running scripts throughout",
      budget_outcome.scripts_run >= pipeline.MAX_API_LOOKUPS,
      f"{budget_outcome.scripts_run} scripts")

section("run_action — the builder fills slots instead of writing code")

action_scripts: list[str] = []


def _fake_action_run(script):
    action_scripts.append(script)
    return {"status": "success", "stdout": "", "state": STATE,
            "render_updated": False}


ACTION_TURNS = [
    {"tool": "run_action", "action": "revolve_profile",
     "args": {"body_name": "MugBody", "rim_dia_mm": 85, "foot_dia_mm": 72,
              "height_mm": 95}},
    {"tool": "run_action", "action": "shell_bodies",           # typo
     "args": {"body_name": "MugBody", "wall_mm": 3.5, "open_face": "top"}},
    {"tool": "run_action", "action": "shell_body",
     "args": {"body_name": "MugBody", "wall_mm": -3, "open_face": "top"}},
    {"tool": "run_action", "action": "shell_body",
     "args": {"body_name": "MugBody", "wall_mm": 3.5, "open_face": "top"}},
    {"tool": "done", "summary": "built"},
]
action_prompts: list[str] = []


def _drive_actions(agent, prompt, image_path=None, status=None):
    action_prompts.append(prompt)
    turn = ACTION_TURNS[min(len(action_prompts) - 1, len(ACTION_TURNS) - 1)]
    return pipeline.parse_agent_output(
        json.dumps({"thought": "…", **turn}), agent)


_saved_decision, _saved_run = pipeline.get_agent_decision, pipeline.run_script_in_fusion
pipeline.get_agent_decision = _drive_actions
pipeline.run_script_in_fusion = _fake_action_run
acted = pipeline.PipelineContext(brief="mug")
acted.plan, acted.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
acted.state = STATE
action_errors: list[str] = []


def _log_actions(_agent, _decision, response):
    if isinstance(response, dict) and response.get("error"):
        action_errors.append(response["error"])


action_outcome = pipeline.run_builder("geometryAgent", acted, "geometry", None,
                                      _log_actions)
pipeline.get_agent_decision, pipeline.run_script_in_fusion = _saved_decision, _saved_run

check("a valid action reaches Fusion as a rendered script",
      len(action_scripts) == 2, f"{len(action_scripts)} scripts sent")
check("  ...rendered from the template, not the agent",
      action_scripts and "revolveFeatures" in action_scripts[0],
      (action_scripts[0][:80] if action_scripts else ""))
check("  ...with the slot value converted by the template, not the agent",
      action_scripts and "val_deg(360)" in action_scripts[0])

last = action_prompts[-1]
check("a mistyped action id is answered without a Fusion round-trip",
      "no action `shell_bodies`" in last, "")
check("  ...with the real action suggested",
      "Did you mean `shell_body`" in last,
      "`shell_body` alone is a SUBSTRING of the typo `shell_bodies`, so a bare containment check passes with no suggestion at all")
# AND IT HAS TO FIT. `llm._condense_error` truncates from the FRONT, because a
# Fusion traceback carries its meaning at the end — so a message the HARNESS
# writes, whose meaning is at the front, loses exactly its diagnosis once it
# outgrows ERROR_PREVIEW_CHARS. This one did: it used to append every action
# id, and at 32 actions the builder was handed `...(truncated) mean
# `shell_body`? The actions are: user_parameters, ...` — the sentence saying
# what was wrong with its call cut off and the list, which its own prompt
# already carries in full, kept. The two checks above read the real prompt and
# caught it, but only through what happened to be cut; this asserts the
# property, so the next action added cannot bring it back.
_typo_errors = [e for e in action_errors if "shell_bodies" in e]
check("  ...and the message is short enough that condensing cannot cut it",
      len(_typo_errors) == 1
      and len(_typo_errors[0]) <= llm.ERROR_PREVIEW_CHARS,
      f"{len(_typo_errors[0]) if _typo_errors else 0} chars against a "
      f"{llm.ERROR_PREVIEW_CHARS}-char preview — the diagnosis is at the "
      f"FRONT and truncation takes the front")
check("  ...which means not listing the whole catalog in it",
      _typo_errors
      and len([i for i in fusion_actions.ids() if i in _typo_errors[0]]) <= 2,
      "the message names every action again; the builder's own prompt "
      "already renders the catalog index on every call")
check("a bad slot value is answered naming the slot",
      "wall_mm" in last and "positive" in last, "")
check("  ...and neither wasted a Fusion call", len(action_scripts) == 2,
      "a slot error must cost no round-trip — that is the point of the engine")
check("the build still completed", action_outcome.ended == "done",
      action_outcome.ended)


section("unknown_action bounces the plan back to the planner")


def _bounce(agent, prompt, image_path=None, status=None):
    return pipeline.parse_agent_output(json.dumps(
        {"thought": "no action engraves text", "tool": "unknown_action",
         "action": "emboss_text", "why": "step 4 asks for engraved text"}), agent)


_saved_decision = pipeline.get_agent_decision
pipeline.get_agent_decision = _bounce
bouncing = pipeline.PipelineContext(brief="mug")
bouncing.plan, bouncing.requirements = PLAN_V2, SCRIPT["requirementsAgent"][0]["spec"]
bouncing.state = STATE
bounce_outcome = pipeline.build_and_review("geometryAgent", bouncing, "geometry",
                                           lambda *a, **k: None)
pipeline.get_agent_decision = _saved_decision

check("build_and_review hands the bounce straight back",
      bounce_outcome is not None and bounce_outcome.ended == "unknown_action",
      getattr(bounce_outcome, "ended", None))
check("  ...naming the action the plan needs",
      bounce_outcome.missing_action == "emboss_text")
check("  ...and why", "engraved text" in bounce_outcome.missing_action_why)
check("  ...WITHOUT reviewing or critiquing an unbuildable part",
      "analysisAgent" not in CALLS[-3:] if len(CALLS) >= 3 else True,
      "critiquing it is worse than useless — no instruction to the builder "
      "can conjure an action")


section("the replan loop is bounded")

for label, bounces_forever, expect_error in [
    ("a planner that fixes the step", False, False),
    ("a planner that keeps asking for it", True, True),
]:
    rounds = {"n": 0}

    def _bar(agent_name, ctx, phase, log, guidance=None, _forever=bounces_forever,
             _r=rounds):
        _r["n"] += 1
        if _forever or _r["n"] == 1:
            out = pipeline.BuildOutcome(phase=phase, ended="unknown_action")
            out.missing_action = "emboss_text"
            return out
        return None

    _saved = (pipeline.build_and_review, pipeline.stage_plan,
              pipeline.stage_design_gate)
    pipeline.build_and_review = _bar
    pipeline.stage_plan = lambda ctx, feedback=None, log=None: PLAN_V2
    pipeline.stage_design_gate = lambda ctx, log, light=False: {"pass": True}
    replanned = pipeline.PipelineContext(brief="mug")
    replanned.plan = PLAN_V2
    raised = None
    try:
        pipeline._build_geometry_with_replan(replanned, lambda *a, **k: None)
    except pipeline.PipelineError as exc:
        raised = str(exc)
    (pipeline.build_and_review, pipeline.stage_plan,
     pipeline.stage_design_gate) = _saved

    check(f"{label}: {'stops' if expect_error else 'proceeds'}",
          bool(raised) == expect_error, (raised or "no error")[:120])
    if expect_error:
        check("  ...after the bounce cap, not forever",
              rounds["n"] == pipeline.MAX_ACTION_BOUNCES + 1,
              f"{rounds['n']} builds, cap {pipeline.MAX_ACTION_BOUNCES}")
        check("  ...and says which action is missing",
              "emboss_text" in raised)
        check("  ...and lists what does exist", "revolve_profile" in raised)
    else:
        check("  ...having replanned exactly once", rounds["n"] == 2,
              f"{rounds['n']} builds")

section("a bounce tells the planner the truth, and rebuilds in a clean document")
# 20261002_145745: the builder bounced over `slot_cut`, and the planner was
# told it "is not one of the build actions this system has". It is; it cuts
# along Z and was asked for a side wall. The planner swapped in another action
# that could not do it either, and the rebuild then started step 1 of the new
# plan on top of the abandoned build's bodies and filed parts.
for _missing, _exists in (("slot_cut", True), ("emboss_hologram", False)):
    _events: list[str] = []
    _fed: list[list[str]] = []

    def _bounce_once(agent_name, ctx, phase, log, guidance=None, _m=_missing):
        _events.append("build")
        if _events.count("build") == 1:
            out = pipeline.BuildOutcome(phase=phase, ended="unknown_action")
            out.missing_action = _m
            out.missing_action_why = "step 4 asks for a slot in a side wall"
            return out
        return None

    def _plan(ctx, feedback=None, log=None):
        _events.append("plan")
        _fed.append(feedback)
        return PLAN_V2

    _saved = (pipeline.build_and_review, pipeline.stage_plan,
              pipeline.stage_design_gate, pipeline.start_in_clean_document)
    pipeline.build_and_review = _bounce_once
    pipeline.stage_plan = _plan
    pipeline.stage_design_gate = lambda ctx, log, light=False: _events.append("gate") or {"pass": True}
    pipeline.start_in_clean_document = lambda ctx: _events.append("clean") or ""
    _rp = pipeline.PipelineContext(brief="case")
    _rp.plan = PLAN_V2
    try:
        pipeline._build_geometry_with_replan(_rp, lambda *a, **k: None)
    finally:
        (pipeline.build_and_review, pipeline.stage_plan,
         pipeline.stage_design_gate, pipeline.start_in_clean_document) = _saved
    _said = " ".join(_fed[0]) if _fed else ""
    if _exists:
        check("an action that EXISTS is not reported to the planner as missing",
              "EXISTS" in _said and "is not one of the build actions" not in _said,
              _said)
        check("  ...and the builder's own reason travels with it",
              "slot in a side wall" in _said)
        check("  ...and the planner is told to keep the steps that were fine",
              "keep every other step as it is" in _said)
        check("the rebuild after a bounce starts in a clean document",
              _events == ["build", "plan", "gate", "clean", "build"], _events)
    else:
        check("an action that does not exist is still reported as missing",
              "is not one of the build actions this system has" in _said, _said)

section("a run checks the RUNNING add-in before it builds anything")
# `ensure_fusion_ready` only checks the add-in ran at some POINT. Fusion holds
# a loaded module until the add-in is stopped and re-run, so a correct file on
# disk changes nothing — and the record carries 18 `NameError: poly /
# profile_of` failures across 6 runs, each found one wasted build step at a
# time. The expensive half is silent: a stale bridge also omits `bbox_fill` and
# `base_footprint_mm2`, which makes D4 and D6 inert while the run goes on
# reporting a coverage it no longer has.
#
# Driven through the REAL `run_pipeline`, because every check written against
# `check_addin_current` alone passes with the call site deleted — the miss this
# suite records for `_settle`, `format_history` and `_drop_settled`.

_saved = (pipeline.run_script_in_fusion, pipeline.get_agent_decision,
          pipeline.CHECK_ADDIN)
PROBES: list[str] = []
AGENT_CALLS: list[str] = []


def _bridge(stdout, status="success", raises=False):
    def _run(script):
        if "MISSING:" in script:
            PROBES.append(script)
            if raises:
                raise pipeline.PipelineError("bridge is down")
            return {"status": status, "stdout": stdout, "state": STATE,
                    "error": None, "render_updated": False}
        return fake_script(script)
    return _run


def _watched_decision(agent, prompt, image_path=None, status=None):
    AGENT_CALLS.append(agent)
    return fake_decision(agent, prompt, image_path, status)


def _run_with(bridge):
    PROBES.clear(); AGENT_CALLS.clear()
    pipeline.run_script_in_fusion = bridge
    pipeline.get_agent_decision = _watched_decision
    llm.create_run_log_dir = lambda brief: Path(tempfile.mkdtemp(prefix="ai_cad_addin_"))
    try:
        pipeline.run_pipeline("make me a mug")
        return None
    except Exception as exc:            # noqa: BLE001 — the outcome IS the test
        return exc


try:
    raised = _run_with(_bridge("MISSING:poly,profile_of"))
    check("a stale bridge stops the run",
          isinstance(raised, pipeline.PipelineError), f"{type(raised).__name__}")
    check("  ...leading with the reload, which is what usually fixes it",
          "Stop, then Run" in str(raised), str(raised)[:200])
    check("  ...and it stops BEFORE any agent call is bought",
          AGENT_CALLS == [], str(AGENT_CALLS))
    check("  ...having actually asked the bridge", len(PROBES) == 1,
          f"{len(PROBES)} probes")
    check("  ...for the names this checkout claims are injected",
          all(n in PROBES[0] for n in ("poly", "profile_of", "val_mm")),
          PROBES[0][:120])

    # The whole point of the None/[] split. An older add-in that prints nothing
    # recognisable must not be read as a clean bill — but nor may it stop a run
    # on a guess, so both of these proceed.
    raised = _run_with(_bridge("MISSING:"))
    check("a current bridge does not stop the run", raised is None,
          f"{type(raised).__name__}: {raised}" if raised else "")
    check("  ...and the run went on to call agents", AGENT_CALLS != [])

    raised = _run_with(_bridge("some older add-in's output"))
    check("a bridge that reports nothing is NOT read as stale", raised is None,
          f"{type(raised).__name__}: {raised}" if raised else "")
    check("  ...which is why [] and None cannot be conflated",
          llm.missing_bridge_helpers("no marker here") is None
          and llm.missing_bridge_helpers("MISSING:") == [])

    # A bridge fault must be SWALLOWED here — `refresh_state` a moment later
    # says something more useful about it than this function could. Asserting
    # only that the message differs is too weak: an escaping PipelineError
    # also fails that way, and the mutation went undetected.
    raised = _run_with(_bridge("", raises=True))
    check("a bridge fault here does not stop the run", raised is None,
          f"{type(raised).__name__}: {raised}" if raised else "")

    # ...but a STOP request is not a bridge fault. Same distinction
    # `stage_research` draws, and the reason the except clause names
    # PipelineCancelled first.
    def _cancelling(script):
        if "MISSING:" in script:
            raise pipeline.PipelineCancelled("user pressed stop")
        return fake_script(script)

    raised = _run_with(_cancelling)
    check("  ...while a cancel during the probe still propagates",
          isinstance(raised, pipeline.PipelineCancelled),
          f"{type(raised).__name__}: {raised}" if raised else "(nothing raised)")

    raised = _run_with(_bridge("MISSING:poly", status="failure"))
    check("a failed probe does not stop the run either", raised is None,
          f"{type(raised).__name__}: {raised}" if raised else "")

    # The escape hatch, and the proof it reaches the bridge at all rather than
    # being skipped for some unrelated reason.
    pipeline.CHECK_ADDIN = False
    raised = _run_with(_bridge("MISSING:poly,profile_of"))
    check("AI_CAD_CHECK_ADDIN=0 sends no probe at all",
          PROBES == [] and raised is None, f"{len(PROBES)} probes")
finally:
    (pipeline.run_script_in_fusion, pipeline.get_agent_decision,
     pipeline.CHECK_ADDIN) = _saved


# ═══════════════════════════════════════════════════════════════════════════
section("independent model calls overlap: research beside requirements, "
        "materials planning beside the geometry review")
# ═══════════════════════════════════════════════════════════════════════════
# Each fake blocks on an Event the OTHER sets. Run in parallel, both waits
# return True at once; run one after the other, the first wait can only time
# out, which is how a revert of the parallelism is caught.
import threading as _th
import research as _research
import budget as _budget

_par_saved = (pipeline.get_agent_decision, pipeline._run_research,
              pipeline.stage_plan, pipeline.get_fusion_state,
              pipeline.run_builder, pipeline.stage_analysis)
WAIT = 2.0


def _restore_par():
    (pipeline.get_agent_decision, pipeline._run_research,
     pipeline.stage_plan, pipeline.get_fusion_state,
     pipeline.run_builder, pipeline.stage_analysis) = _par_saved


class _StopAfterRequirements(Exception):
    pass


def _drive_research_stages(research_fn):
    """Run the real `_run_stages` up to the plan with *research_fn* as the
    research pass, and return (ctx, waits, plan_reached)."""
    req_started, res_started = _th.Event(), _th.Event()
    waits: dict[str, bool] = {}
    seen: dict = {}

    def decision(agent, prompt, image=None, status=""):
        assert agent == "requirementsAgent", agent
        req_started.set()
        waits["requirements saw research running"] = res_started.wait(WAIT)
        return pipeline.parse_agent_output(json.dumps(
            {"thought": "spec", "tool": "requirements",
             "spec": {"part": "tape dispenser", "process": "3d_print",
                      "dimensions_mm": {"width": 60}, "features": []}}),
            agent)

    def fake_research(ctx, targets, log):
        res_started.set()
        waits["research saw requirements running"] = req_started.wait(WAIT)
        return research_fn(targets)

    def plan(ctx, log=None, **kw):
        seen["research at plan"] = ctx.research
        raise _StopAfterRequirements

    pipeline.get_agent_decision = decision
    pipeline._run_research = fake_research
    pipeline.stage_plan = plan
    ctx = pipeline.PipelineContext(brief="Design a tape dispenser")
    try:
        try:
            pipeline._run_stages(ctx, lambda *a, **k: None, None)
        except _StopAfterRequirements:
            pass
    finally:
        pipeline._abandon_background(ctx)
        _restore_par()
    return ctx, waits, seen


def _found(targets):
    return _research.Research(subject="tape dispenser", facts=[], sources=[],
                              photos=[], summary="found", skipped="")


try:
    ctx, waits, seen = _drive_research_stages(_found)
    check("research and requirements were in flight AT THE SAME TIME",
          waits == {"requirements saw research running": True,
                    "research saw requirements running": True}, waits)
    check("the plan sees the background research result (joined before it)",
          seen.get("research at plan") is not None
          and seen["research at plan"].summary == "found",
          seen.get("research at plan"))

    # A spent budget on the worker is a stop, not a research failure.
    def _spent(targets):
        raise _budget.BudgetExhausted("wall clock spent")
    raised = None
    try:
        _drive_research_stages(_spent)
    except pipeline.PipelineCancelled as exc:
        raised = exc
    check("a BudgetExhausted raised on the research worker propagates out "
          "of the run", isinstance(raised, _budget.BudgetExhausted), raised)

    def _cancelled(targets):
        raise pipeline.PipelineCancelled("stop")
    raised = None
    try:
        _drive_research_stages(_cancelled)
    except pipeline.PipelineCancelled as exc:
        raised = exc
    check("a PipelineCancelled raised on the research worker propagates",
          type(raised) is pipeline.PipelineCancelled, raised)

    # Any other failure is a note and the run goes on, exactly as in line.
    def _broken(targets):
        raise RuntimeError("no network")
    ctx, waits, seen = _drive_research_stages(_broken)
    check("an ordinary research failure on the worker is swallowed and the "
          "run reaches the plan with no research",
          "research at plan" in seen and seen["research at plan"] is None,
          seen)

    # A named product is load-bearing for the spec, so it is NOT backgrounded.
    check("a link, a product or a question still researches in line",
          not pipeline._research_can_wait(_research.Targets(
              urls=[], subjects=["IKEA Skadis"], unfamiliar=["pegboard"],
              question=""))
          and not pipeline._research_can_wait(_research.Targets(
              urls=["https://x.example"], subjects=[], unfamiliar=["clip"],
              question=""))
          and pipeline._research_can_wait(_research.Targets(
              urls=[], subjects=[], unfamiliar=["tape dispenser"],
              question="")))

    # ── materials planning beside the geometry review ─────────────────────
    _mat_state = {"state": json.loads(json.dumps(STATE))}

    def _drive_materials(decide_materials, change_state=False):
        analysis_started, mat_started = _th.Event(), _th.Event()
        waits: dict[str, bool] = {}
        calls: list[str] = []
        state = {"value": json.loads(json.dumps(STATE))}

        def decision(agent, prompt, image=None, status=""):
            assert agent == "materialsPlanningAgent", agent
            calls.append(agent)
            mat_started.set()
            if len(calls) == 1:
                waits["materials saw the review running"] = \
                    analysis_started.wait(WAIT)
            return decide_materials()

        def builder(agent_name, ctx, phase, **kw):
            return pipeline.BuildOutcome(phase=phase, ended="done",
                                         summary="built", steps_used=3,
                                         scripts_run=2)

        def analysis(ctx, phase, log, attempt=1, earlier=None):
            analysis_started.set()
            waits["review saw materials running"] = mat_started.wait(WAIT)
            if change_state:
                state["value"]["bodies"][0]["volume_cm3"] = 77.0
            return {"pass": True, "issues": []}

        pipeline.get_agent_decision = decision
        pipeline.get_fusion_state = lambda: {"state": state["value"]}
        pipeline.run_builder = builder
        pipeline.stage_analysis = analysis
        ctx = pipeline.PipelineContext(brief="a mug")
        ctx.requirements = {"part": "mug", "process": "3d_print"}
        ctx.plan = PLAN_V2
        ctx.prefetch_materials = True
        try:
            pipeline.build_and_review("geometryAgent", ctx, "geometry",
                                      lambda *a, **k: None)
            plan = pipeline.stage_materials_planning(ctx)
        finally:
            pipeline._abandon_background(ctx)
            _restore_par()
        return waits, calls, plan

    def _pla():
        return pipeline.parse_agent_output(json.dumps(
            {"thought": "pla", "tool": "materials_plan", "material": "PLA",
             "process": "3d_print", "rationale": "cheap"}),
            "materialsPlanningAgent")

    waits, calls, plan = _drive_materials(_pla)
    check("the materials plan was asked for WHILE the geometry was reviewed",
          waits == {"materials saw the review running": True,
                    "review saw materials running": True}, waits)
    check("materials planning used the prefetched answer: one model call",
          calls == ["materialsPlanningAgent"] and plan["material"] == "PLA",
          (calls, plan))

    waits, calls, plan = _drive_materials(_pla, change_state=True)
    check("a design that changed after the prefetch is asked again "
          "(stale prompt discarded)",
          len(calls) == 2 and plan["material"] == "PLA", calls)

    # Only the WORKER's call raises; a second, in-line call would answer.
    # Raising every time would let a prefetch that swallowed the stop pass,
    # because the in-line retry would raise it again.
    _mat_calls = {"n": 0}

    def _mat_spent():
        _mat_calls["n"] += 1
        if _mat_calls["n"] == 1:
            raise _budget.BudgetExhausted("tokens spent")
        return _pla()
    raised = None
    try:
        _drive_materials(_mat_spent)
    except pipeline.PipelineCancelled as exc:
        raised = exc
    check("a BudgetExhausted on the materials prefetch worker propagates",
          isinstance(raised, _budget.BudgetExhausted), raised)
finally:
    _restore_par()

print("\ncall order: " + " → ".join(CALLS))
# 334 -> 331: three checks iterate over AGENT_TOOL_SPECS, and geometryAgent
# no longer has run_script or lookup_api (the builder is actions-only).
raise SystemExit(report(min_checks=331))
