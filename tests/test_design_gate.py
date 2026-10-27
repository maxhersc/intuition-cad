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

from _harness import ROOT, check, report, section

import agents.designPlannerAgent
import design_checks
import llm
import fusion_actions
import pipeline
import research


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
                          # Named by step 5, so `_signature_findings` is silent
                          # on this fixture. Without one every case in this file
                          # carries a spurious blocking D2 and stops testing the
                          # behaviour it is about.
                          "signature": "The rim is rolled to R2 so it drinks clean.",
                          "function": {"mode": "none", "holds": "none"},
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
    # Successive calls consume successive scripted replies, holding on the last.
    # This matters since the gate stops as soon as a replan comes back with the
    # same buildable substance: a fake that returns one plan forever no longer
    # reaches the revision cap, and would silently test the stop instead.
    reply = SCRIPT[agent][min(CALLS.count(agent), len(SCRIPT[agent]) - 1)]
    CALLS.append(agent)
    return pipeline.parse_agent_output(json.dumps(reply), agent)


def vary(plan, n):
    """The same plan, differing only in a parameter no check looks at.

    Enough to clear the identical-replan guard, so a test about the revision
    cap still reaches it, without changing a single finding.
    """
    out = json.loads(json.dumps(plan))
    out["parameters"] = list(out.get("parameters") or []) + [
        {"name": f"aux{n}", "value_mm": n, "description": "filler"}]
    return out


pipeline.get_agent_decision = fake_decision
pipeline.emit = lambda kind, **kw: None


def gate(c, log, **kw):
    """The real gate, on a context with its run-wide replan budget refilled.

    One `ctx` is reused across many sections here, and a real run's budget
    (`MAX_RUN_REPLANS`) would be spent by the third of them. Each section is
    standing in for a separate run; the budget itself is tested in
    test_convergence.
    """
    c.replans = 0
    return pipeline.stage_design_gate(c, log, **kw)


ctx = pipeline.PipelineContext(brief="mug")
ctx.requirements = {"part": "mug"}
pipeline.stage_plan(ctx)
CALLS.clear()
#: Distinct replans (indexed from the cleared call count), so this first case
#: exercises the revision CAP rather than the identical-replan stop. Both are
#: real behaviours and each has its own section below; what must not happen is
#: one silently standing in for the other.
# One distinct replan per revision; the fold after the last review then gets
# the last one again, changes nothing, and keeps the review's notes.
SCRIPT["designPlannerAgent"] = [vary(PLAN, i)
                                for i in range(1, pipeline.MAX_DESIGN_REVISIONS + 1)]
gate(ctx, lambda *a, **k: None)

section("approving with issues is treated as rework")
check("pass-with-issues did not end the gate", CALLS.count("designReviewAgent") > 1,
      f"{CALLS.count('designReviewAgent')} gate calls")
# One planner call per revision, and ONE more after the final review: that
# review's findings are written into the plan rather than handed to the
# builder beside a plan that says otherwise. See the fold section below.
check("it forced replans up to the cap, plus the one that folds the last review in",
      CALLS.count("designPlannerAgent") == pipeline.MAX_DESIGN_REVISIONS + 1,
      CALLS.count("designPlannerAgent"))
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
gate(ctx, lambda *a, **k: None)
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
gate(ctx, lambda *a, **k: None)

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
SCRIPT["designPlannerAgent"] = [vary(BAD, 1), vary(BAD, 2)]  # never fixed
CALLS.clear()
ctx.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)
check("the cap still stops the loop",
      CALLS.count("designReviewAgent") == pipeline.MAX_DESIGN_REVISIONS + 1)
check("the measured findings are carried to the builder",
      any("D1:" in n for n in ctx.design_notes)
      and any("D4:" in n for n in ctx.design_notes),
      f"{len(ctx.design_notes)} notes")
check("the builder prompt shows them",
      "No step in this plan breaks any edge"
      in pipeline._plan_block(ctx, "geometry"))

section("the planner is shown the arithmetic, not a paraphrase of it")
# THE PLANNER WAS THE ONLY AGENT THAT NEVER SAW check_plan's output, and it is
# the only one that can act on a finding about a plan. 20260729_154924 was
# handed the reviewer's "Inconsistent taper in design intent and parameters"
# where the finding said "at 4° the foot would be Ø71.0", changed 4 deg to
# 3.5 deg, and was rejected again. This reads the replan prompt the cap section
# above actually sent.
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
check("nor the reviewer's, which tells it to pass or not pass",
      "do not pass while they stand" not in replan)
NOTE_ONLY = [design_checks.Finding("D9", "taper", blocking=False)]
check("a note tells the planner to fix it, not to weigh it",
      "Fixing one costs"
      in design_checks.render(NOTE_ONLY, "clean", "planner"))
check("  ...while the reviewer is still told to weigh it",
      "weigh them with everything else"
      in design_checks.render(NOTE_ONLY, "clean", "reviewer"))
check("an unknown audience still raises rather than defaulting",
      _raises(lambda: design_checks.render([], "clean", "nobody")))
check("a first plan, with nothing measured yet, gets no findings block",
      pipeline.DESIGN_CHECK_TITLE not in PROMPTS["designPlannerAgent"][0])

section("the gate rejects the planner's own example, handed back to it")
# The observed failure this exists for: six logged runs answered a mug brief
# with the worked example from designPlannerAgent's prompt, verbatim, and the
# gate approved every one — because the only measured field in design_intent
# was envelope_mm, and a copied envelope is arithmetically fine. Everything
# after the gate then built and reviewed a transcription.
# The whole example, not just its intent: the observed runs returned all of it,
# and a fixture that takes the example's intent while keeping this file's own
# steps is a plan whose signature nothing builds — a SECOND blocking D2, from a
# different check, which the "exactly one measured finding" assertions below
# would then be counting.
COPIED = json.loads(json.dumps(PLAN))
for field in ("design_intent", "parameters", "steps"):
    COPIED[field] = json.loads(json.dumps(
        agents.designPlannerAgent.EXAMPLE_PLAN[field]))
SCRIPT["designPlannerAgent"] = [PLAN]          # the replan writes a real intent
SCRIPT["designReviewAgent"] = [{"thought": "looks well-structured",
                                "tool": "verdict", "pass": True, "issues": []}]
CALLS.clear()
PROMPTS["designReviewAgent"] = []
PROMPTS["designPlannerAgent"] = []
ctx.plan = {k: COPIED[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)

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
# so once the reviewer had copied the D2 finding back out in its own words it
# outlived the measurement and kept failing a plan that no longer had the
# defect. The reviewer cannot check that one itself — EXAMPLE_PLAN is not in
# its prompt — so it was being asked a question it had no evidence to answer,
# and it guessed conservatively, twice.
D2 = design_checks.blocking_texts(
    design_checks.check_plan({k: COPIED[k] for k in
                              ("design_intent", "parameters", "steps")}, None))
check("the transcription really does measure as blocking", len(D2) == 1,
      f"{len(D2)} blocking: {D2}")
check("a cleared finding is dropped from the issue list",
      pipeline._drop_settled(["something real", D2[0]], D2) == ["something real"])
check("  ...and one still firing is kept",
      pipeline._drop_settled([D2[0]], []) == [D2[0]])
check("  ...and a reviewer's own words for it are NOT dropped",
      pipeline._drop_settled(["The intent looks copied from the example."], D2)
      == ["The intent looks copied from the example."])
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
check("  ...and not also as resolved — match the VERDICT line, since the word "
      "'RESOLVED' also appears in the paragraph explaining it",
      "RESOLVED — the measurement" not in pipeline._gate_history_block(
          {"steps": []}, [D2[0]], [D2[0]], [D2[0]]))
check("no history at all when the first round found nothing",
      pipeline._gate_history_block(None, [], [], []) == "")

# EVERY CHECK ABOVE PASSES WITH `_drop_settled` NEVER CALLED — they drive the
# function, not the gate. Confirmed by mutation: dropping the call site,
# emptying `settled`, and never recording `previous_measured` were all missed
# by the unit half and are all caught here. So this drives the real
# stage_design_gate through the exact shape of 20260729_154924: round 1 the
# transcription fires and the reviewer copies it into its own issues verbatim;
# round 2 the planner has genuinely fixed it and the reviewer re-raises it
# anyway. The stale copy must not fail a plan that no longer has the defect.
SCRIPT["designPlannerAgent"] = [PLAN]          # the replan writes a real intent
SCRIPT["designReviewAgent"] = [
    {"thought": "copied", "tool": "verdict", "pass": False, "issues": [D2[0]]},
    {"thought": "still looks copied to me", "tool": "verdict", "pass": True,
     "issues": [D2[0]]},                       # re-raised after it stopped firing
]
CALLS.clear()
ctx.plan = {k: COPIED[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)
check("the fixed plan is approved instead of grinding to the cap",
      CALLS.count("designReviewAgent") == 2,
      f"{CALLS.count('designReviewAgent')} gate calls")
check("  ...on one replan, not two",
      CALLS.count("designPlannerAgent") == 1,
      f"{CALLS.count('designPlannerAgent')} replans")
check("  ...and the withdrawn finding is not carried to the builder as fact",
      not ctx.design_notes, f"{ctx.design_notes}")

# ...and the case above is the EASY one. The reviewer there said pass=true, so
# the withdrawal only had to clear `issues`. The shape actually observed in
# 20260729_154924 is a rejection — the reviewer FAILED the plan on the finding
# — and there `passed` still read the reviewer's flag after the arithmetic had
# taken every reason for it away. The round then replans on `feedback=[]`,
# which `_design_feedback_block` renders as NOTHING, so the planner is asked to
# redo a plan the harness has just cleared with no reason given, and the gate
# can end up returning a failed verdict carrying no issues at all.
VERDICTS: list[tuple] = []
_emit = pipeline.emit
pipeline.emit = lambda kind, **kw: (
    VERDICTS.append((kw.get("passed"), kw.get("issues")))
    if kind == "design_verdict" else None)
SCRIPT["designPlannerAgent"] = [PLAN]
SCRIPT["designReviewAgent"] = [
    {"thought": "copied", "tool": "verdict", "pass": False, "issues": [D2[0]]},
    {"thought": "still looks copied", "tool": "verdict", "pass": False,
     "issues": [D2[0]]},                       # rejects on the settled finding
]
CALLS.clear()
ctx.plan = {k: COPIED[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)
pipeline.emit = _emit
check("a REJECTION resting entirely on a settled finding clears the gate",
      VERDICTS[-1][0] is True, f"{VERDICTS}")
check("  ...rather than spending a replan with an empty feedback block",
      CALLS.count("designPlannerAgent") == 1,
      f"{CALLS.count('designPlannerAgent')} replans")
check("  ...and the gate never ends rejected with nothing to say",
      all(passed or issues for passed, issues in VERDICTS), f"{VERDICTS}")

# The narrow half of that rule, and it was unasserted until a mutation walked
# straight through: `passed = not issues` alone also fixes the case above, and
# additionally clears the gate on a bare pass=false with NO issues — a reviewer
# rejecting while citing nothing. That is a different defect, no logged run has
# shown it, and turning it into an approval here would be this file's own
# false-positive failure. It must still replan.
SCRIPT["designPlannerAgent"] = [vary(PLAN, 5), vary(PLAN, 6)]
SCRIPT["designReviewAgent"] = [{"thought": "no", "tool": "verdict",
                                "pass": False, "issues": []}]
CALLS.clear()
ctx.plan = {k: PLAN[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)
check("a rejection that never raised anything is NOT read as an approval",
      CALLS.count("designReviewAgent") == pipeline.MAX_DESIGN_REVISIONS + 1,
      f"{CALLS.count('designReviewAgent')} gate calls")


section("a replan that changed nothing buildable stops the loop")
# Observed 2026-07-29 (20260729_154924): three rounds, six agent calls, 54
# minutes. The planner answered the same two findings by adding a comma clause
# and changing "4 deg" to "3.5 deg" while every parameter and step stayed
# byte-identical. A further round runs the same arithmetic on the same numbers.
COSMETIC = json.loads(json.dumps(BAD))
COSMETIC["design_intent"]["stance"] = BAD["design_intent"]["stance"] + ", balanced"
SCRIPT["designPlannerAgent"] = [COSMETIC]      # the "replan" only edits prose
SCRIPT["designReviewAgent"] = [{"thought": "no", "tool": "verdict",
                                "pass": False, "issues": ["fix the finishing"]}]
CALLS.clear()
ctx.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)

check("the gate stopped BEFORE spending the second replan",
      CALLS.count("designPlannerAgent") == 1,
      f"{CALLS.count('designPlannerAgent')} replans")
check("  ...and did not pay for a review of the identical plan",
      CALLS.count("designReviewAgent") == 1,
      f"{CALLS.count('designReviewAgent')} gate calls")
check("the findings still reach the builder", ctx.design_notes)
check("  ...including the measured ones",
      any("D1:" in n for n in ctx.design_notes), f"{ctx.design_notes}")

# The guard must not fire on a replan that changed something real, or it would
# cut the loop short on exactly the plans that were converging.
section("a replan that changed a real number still gets its round")
REAL = json.loads(json.dumps(BAD))
REAL["parameters"] = [{"name": "wall", "value_mm": 3.5, "description": "w"}]
SCRIPT["designPlannerAgent"] = [vary(REAL, 3), vary(REAL, 4)]
CALLS.clear()
ctx.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)
check("the loop ran to the cap as before",
      CALLS.count("designReviewAgent") == pipeline.MAX_DESIGN_REVISIONS + 1,
      f"{CALLS.count('designReviewAgent')} gate calls")

section("_plan_substance reads numbers, not prose")
check("prose-only edits compare equal",
      pipeline._plan_substance(BAD) == pipeline._plan_substance(COSMETIC))
check("a changed parameter does not",
      pipeline._plan_substance(BAD) != pipeline._plan_substance(REAL))
ENVELOPE = json.loads(json.dumps(BAD))
ENVELOPE["design_intent"]["envelope_mm"] = {"width": 120, "depth": 85,
                                            "height": 95}
check("a changed envelope does not — the built part is measured against it",
      pipeline._plan_substance(BAD) != pipeline._plan_substance(ENVELOPE))
check("a missing plan does not raise", pipeline._plan_substance(None))

# ...with ONE prose field excepted, and for envelope_mm's reason rather than as
# an exception to the rule: `signature` is measured by the harness, against the
# plan's own steps. Everything else here reads parameters, steps or envelope, so
# "a further round runs the same arithmetic on the same numbers" held for all of
# them. It does not hold for a plan answering a missing-signature block by
# naming a detail its steps ALREADY build — nothing else moves, and excluding
# the field would stop the gate on the round the planner got it right.
SIGNED = json.loads(json.dumps(BAD))
SIGNED["design_intent"]["signature"] = "A 1 mm chamfer on one edge only, so it "\
                                       "always sits the same way up."
check("a changed signature does NOT compare equal",
      pipeline._plan_substance(BAD) != pipeline._plan_substance(SIGNED),
      "a planner that fixes only the signature has still changed the plan")
KEY_MOVE = json.loads(json.dumps(BAD))
KEY_MOVE["design_intent"]["key_move"] = "an entirely different organising idea"
check("  ...while the other prose fields still do",
      pipeline._plan_substance(BAD) == pipeline._plan_substance(KEY_MOVE),
      "rewriting those is the behaviour this key exists to see through")

# design_checks.check_plan was hardened to treat a non-dict design_intent as a
# blocking finding rather than silently passing (see design_checks.py), but
# _plan_substance reads the same field first — before check_plan ever runs,
# at the top of stage_design_gate — and `intent = plan.get("design_intent")
# or {}` only replaces a FALSY value. A non-empty STRING (the actual observed
# shape) passed straight through, and `intent.get("envelope_mm")` two lines
# later raised AttributeError: the whole design gate died instead of
# replanning, on the very shape the check_plan fix exists to handle.
for wrong in ("A mug, prose instead of an object.", ["a", "list"], 42):
    check(f"design_intent={wrong!r} does not crash _plan_substance",
          isinstance(pipeline._plan_substance(
              {"design_intent": wrong, "parameters": [], "steps": []}), str))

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

section("a replica's evidence comes from the RUN, not from the plan saying so")
# THE CALL SITE, which every check in test_design_checks passes without: they
# all pass `evidenced=` themselves, so reverting `stage_design_gate` to the
# default False leaves the whole module green while the mechanism is dead.
# This drives the real gate and reads the finding it actually produced.
#
# A Vase whose H/Ø is 5.0 against a 2.00–2.86 band, so the ratio check BLOCKS
# unless something outranks it — the height and diameter notes are advisory
# whatever happens, so a fixture built on those would prove nothing.
REPLICA_PLAN = json.loads(json.dumps(PLAN))
REPLICA_PLAN["design_intent"].update({
    "archetype": "A Coca-Cola contour bottle, reproduced",
    "fidelity": "replica",
    "envelope_mm": {"width": 60, "depth": 60, "height": 300}})


def _gate_findings(*, photo=None, research=None, fidelity="replica"):
    """Run the real gate once and return what the arithmetic said."""
    seen = []
    real_check = design_checks.check_plan

    def spy(plan, requirements=None, **kw):
        out = real_check(plan, requirements, **kw)
        seen.append((kw.get("evidenced"), out))
        return out

    started = json.loads(json.dumps(REPLICA_PLAN))
    if fidelity is None:
        started["design_intent"].pop("fidelity", None)
    else:
        started["design_intent"]["fidelity"] = fidelity
    local = pipeline.PipelineContext(brief="make me a Coca-Cola bottle")
    local.requirements = {"part": "bottle"}
    local.plan = started
    local.reference_image = photo
    local.research = research
    design_checks.check_plan = spy
    try:
        SCRIPT["designReviewAgent"] = [{"thought": "t", "tool": "verdict",
                                        "pass": True, "issues": []}]
        SCRIPT["designPlannerAgent"] = [started, started]
        gate(local, lambda *a, **k: None)
    finally:
        design_checks.check_plan = real_check
    return seen[0] if seen else (None, [])


_flag, _found = _gate_findings()
check("the gate tells check_plan what the run actually holds",
      _flag is False, f"evidenced={_flag!r} — the parameter must be passed, "
                      f"and for an empty run it is False")
check("  ...so an unevidenced replica still meets the family band",
      any("H/Ø" in f.text and f.blocking for f in _found),
      str([f.text[:50] for f in _found]))

# A PHOTOGRAPH THE HARNESS HOLDS is evidence. Pointed at a file that exists,
# because `ref_photo` checks — a path to a file that has since gone must not
# count, which is the same care `_attach_researched_photo` already takes.
_here = ROOT / "requirements.txt"
_flag, _found = _gate_findings(photo=_here)
check("an attached reference photograph is evidence",
      _flag is True, f"evidenced={_flag!r}")
check("  ...and it softens the band, naming the reason",
      any("H/Ø" in f.text and not f.blocking
          and "outranks the family table" in f.text for f in _found),
      str([f.text[-60:] for f in _found]))
_flag, _found = _gate_findings(photo=ROOT / "no-such-photo.png")
check("a photo path pointing at nothing is not evidence",
      _flag is False, f"evidenced={_flag!r}")

# A RESEARCH FACT is evidence only in the two statuses the harness can stand
# behind. RECALLED is a model answering from memory, which `research.py` says
# outright is worse than an admitted guess — counting it here would make the
# escape from the family bands purchasable with a sentence.
for _status, _want, _why in ((research.VERIFIED, True, "checked against the page"),
                             (research.OBSERVED, True, "read off a fetched photo"),
                             (research.RECALLED, False, "answered from memory"),
                             (research.MISQUOTED, False, "quote did not check out"),
                             (research.UNSUPPORTED, False, "nothing supports it")):
    _res = research.Research(subject="Coca-Cola contour bottle", facts=[
        research.Fact(field="height_mm", value="193", value_mm=193.0,
                      status=_status)])
    _flag, _ = _gate_findings(research=_res)
    check(f"a {_status} fact is {'evidence' if _want else 'NOT evidence'} "
          f"({_why})", _flag is _want, f"evidenced={_flag!r}")
check("a run whose research stage never ran is not evidence",
      _gate_findings(research=None)[0] is False)

# FIDELITY IS PART OF THE PLAN'S SUBSTANCE, and it is the sharpest case for
# that key. `_plan_substance` stops the gate paying for a replan that changed
# nothing, on the argument that a further round cannot do what the last one
# failed to do — the same arithmetic on the same numbers. Fidelity breaks that
# argument outright: it does not add a finding, it decides WHICH RULES the plan
# is judged by, so a replan whose only change is original -> replica genuinely
# is a different plan. Leaving it out stops the gate on exactly the round the
# planner got it right.
_as_original = json.loads(json.dumps(REPLICA_PLAN))
_as_original["design_intent"]["fidelity"] = "original"
check("a replan that changes only the fidelity is not 'the same plan again'",
      pipeline._plan_substance(REPLICA_PLAN)
      != pipeline._plan_substance(_as_original),
      "the identical-replan guard would stop the gate on the round the "
      "planner switched modes")
_reworded = json.loads(json.dumps(REPLICA_PLAN))
_reworded["design_intent"]["stance"] = "a completely different sentence"
check("  ...while rewriting the prose alone still is",
      pipeline._plan_substance(REPLICA_PLAN)
      == pipeline._plan_substance(_reworded),
      "rewriting prose is what a planner does INSTEAD of redesigning, and "
      "seeing through that is the whole point of the key")

# ...and the mode is still half of it. Evidence alone must not soften the band,
# or the check would be reading the flag and ignoring the plan.
_flag, _found = _gate_findings(photo=_here, fidelity="original")
check("an ORIGINAL plan in a run with a photo is still judged by the table",
      _flag is True and any("H/Ø" in f.text and f.blocking for f in _found),
      str([f.text[:60] for f in _found]))
_flag, _found = _gate_findings(photo=_here, fidelity=None)
check("  ...and so is a plan that names no mode at all",
      any("H/Ø" in f.text and f.blocking for f in _found),
      str([f.text[:60] for f in _found]))

section("the gate hands the USER'S BRIEF to the arithmetic, not just the spec")
# `_dims_pinned` decides whether the family proportion band can BLOCK, and it
# used to answer yes on any number anywhere in the spec — which
# `requirementsAgent`'s contract guarantees there will be, because it is told to
# fill the numbers in from the same table this check measures against. So the
# one blocking check on the part's overall proportion was a note on every run
# that has ever happened, and the note said "the brief pins the size" about
# briefs that had never mentioned size.
#
# Every unit check for that lives in test_design_checks and passes with
# `ctx.brief` dropped from the call site here, which is the miss CLAUDE.md
# records for the settled-row chip at `_settle`. This drives the real gate.
OVERSIZE = json.loads(json.dumps(PLAN))
OVERSIZE["design_intent"]["envelope_mm"] = {"width": 300, "depth": 300,
                                            "height": 95}
SCRIPT["designReviewAgent"] = [{"thought": "looks fine", "tool": "verdict",
                                "pass": True, "issues": []}]
SCRIPT["designPlannerAgent"] = [PLAN]
CALLS.clear()
PROMPTS["designReviewAgent"] = []
ctx.brief = "design a mug"                       # says nothing about size
ctx.requirements = {"part": "mug",
                    "dimensions_mm": {"dia": 300, "height": 95}}
ctx.plan = {k: OVERSIZE[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)
_seen = PROMPTS["designReviewAgent"][0] if PROMPTS["designReviewAgent"] else ""
check("a 300 mm mug is BLOCKED when the brief never asked for a size",
      "FAIL  D9" in _seen and "H/Ø" in _seen,
      [ln for ln in _seen.splitlines() if "D9" in ln][:1])
check("  ...and the reviewer's approval did not end the gate",
      CALLS.count("designReviewAgent") > 1,
      f"{CALLS.count('designReviewAgent')} gate calls")

# ...and the other direction, which is what the softening exists for: the same
# plan when the user asked for it by name must NOT be refused.
SCRIPT["designReviewAgent"] = [{"thought": "looks fine", "tool": "verdict",
                                "pass": True, "issues": []}]
CALLS.clear()
PROMPTS["designReviewAgent"] = []
ctx.brief = "design a really big mug"
ctx.plan = {k: OVERSIZE[k] for k in ("design_intent", "parameters", "steps")}
ctx.design_notes = []
gate(ctx, lambda *a, **k: None)
_soft = PROMPTS["designReviewAgent"][0] if PROMPTS["designReviewAgent"] else ""
check("the same plan is only a NOTE when the brief asks for a big one",
      "NOTE  D9" in _soft and "FAIL  D9" not in _soft,
      [ln for ln in _soft.splitlines() if "D9" in ln][:1])
check("  ...so one gate call settles it", CALLS.count("designReviewAgent") == 1,
      f"{CALLS.count('designReviewAgent')} gate calls")


section("the gate is shown the action catalog")
# THE CALL-SITE TRAP, the one this file records for the settled-row chip at
# `_settle`: every check written against `reviewer_view()` passes with the
# block left out of `stage_design_gate`'s prompt. These read the prompt the
# fake reviewer was actually handed.
_GATE = "\n".join(PROMPTS.get("designReviewAgent") or [])
check("a real gate prompt carries the catalog heading",
      "THE ACTION CATALOG — WHAT THIS SYSTEM CAN BUILD" in _GATE,
      "the block is not wired into stage_design_gate")
check("  ...and every action in it", all(
      f"[{a.id}]" in _GATE for a in fusion_actions.available()),
      str([a.id for a in fusion_actions.available() if f"[{a.id}]" not in _GATE]))
check("  ...and what [hinge] already applies, the number three verdicts "
      "asked a correct plan to add",
      "clearance_mm=0.35" in _GATE)
check("  ...and that [joint] works on FILED parts",
      "[joint] (part)" in _GATE)
check("  ...and it reaches the reviewer BEFORE the plan it judges",
      _GATE.index("THE ACTION CATALOG") < _GATE.index("THE PLAN UNDER REVIEW"))


section("a review that asks for an action this system lacks is answered")
check("no note when every action named is real",
      pipeline._invented_action_note(
          ["Move the [joint] after [make_component]"]) == [])
check("no note when the review names no action at all",
      pipeline._invented_action_note(["The wall is too thin"]) == [])
_NOTE = pipeline._invented_action_note(
    ["Add a [translate] step", "and a [cylinder] boss, then [join] them"])
check("a note when one does not exist", len(_NOTE) == 1)
check("  ...naming every invented action, once each",
      all(f"[{a}]" in _NOTE[0] for a in ("translate", "cylinder", "join"))
      and _NOTE[0].count("[translate]") == 1)
check("  ...and saying it is the HARNESS, not the review",
      _NOTE[0].startswith("FROM THE HARNESS"))
check("  ...and that the rest of the review still stands",
      "still stands" in _NOTE[0])
# THE NEAR MISS IS OFFERED ONLY WHEN IT IS NEAR. join->joint scores 0.89 and
# is worth printing; cylinder->combine scores 0.53 and would have the planner
# add a boolean it does not need.
check("a close near-miss is offered", "did the review mean [joint]?" in _NOTE[0])
check("  ...and a distant one is not", "[combine]" not in _NOTE[0])
# IT CAN NEVER ADD A ROUND: an issue list is only non-empty on a round that is
# already reworking, and `passed` is computed before this runs.
check("it is never reached with an empty issue list",
      pipeline._invented_action_note([]) == [])
# THE CALL SITE, and the half that matters: the note must reach the PLANNER
# and must NOT come back to the reviewer next round as its own words.
_SEEN = {"planner": False, "reviewer": False}
_real_plan = pipeline.stage_plan


def _watch_plan(c, feedback=None, log=None, findings=None, **kw):
    if any(str(f).startswith("FROM THE HARNESS") for f in (feedback or [])):
        _SEEN["planner"] = True
    return _real_plan(c, feedback=feedback, log=log, findings=findings, **kw)


CALLS.clear(); PROMPTS.clear()
SCRIPT["designReviewAgent"] = [
    {"thought": "needs a move", "tool": "verdict", "pass": False,
     "issues": ["Add a [translate] step to position the lid"]}]
SCRIPT["designPlannerAgent"] = [vary(PLAN, 11), vary(PLAN, 12), vary(PLAN, 13)]
pipeline.stage_plan = _watch_plan
try:
    _c = pipeline.PipelineContext(brief="mug")
    _c.requirements = {"part": "mug"}
    _c.plan = json.loads(json.dumps(PLAN))
    gate(_c, lambda *a, **k: None)
finally:
    pipeline.stage_plan = _real_plan
check("the replan is told the action does not exist", _SEEN["planner"],
      "the note is not wired into stage_design_gate's feedback")
check("  ...and the reviewer is never shown it as its own objection",
      not any("FROM THE HARNESS" in p for p in
              PROMPTS.get("designReviewAgent", [])),
      "the harness's words came back attributed to the reviewer")



section("an unreadable replan builds the last plan — 20260923_174445")
# That gate asked for one change to a buildable 4-step plan, the planner's
# answer failed to parse twice, and the PipelineError ended the whole run.
_saved = pipeline.get_agent_decision
_rejecting = {"thought": "no", "tool": "verdict", "pass": False,
              "issues": ["Move the fillet before the gear train."]}


def _garbled(agent, prompt, image_path=None, status=None):
    if agent == "designPlannerAgent":
        raise pipeline.PipelineError(
            "designPlannerAgent failed to produce valid output after repair")
    return pipeline.parse_agent_output(json.dumps(_rejecting), agent)


pipeline.get_agent_decision = _garbled
_ctx = pipeline.PipelineContext(brief="mug")
_ctx.requirements = {"part": "mug"}
_ctx.plan = json.loads(json.dumps({k: PLAN[k] for k in
                                   ("design_intent", "parameters", "steps")}))
_kept = json.dumps(_ctx.plan, sort_keys=True)
try:
    _out = gate(_ctx, lambda *a, **k: None)
    _raised = None
except pipeline.PipelineError as exc:
    _out, _raised = None, exc
finally:
    pipeline.get_agent_decision = _saved
check("the run survives an unreadable replan", _raised is None, str(_raised))
check("  ...keeping the plan it had", json.dumps(_ctx.plan, sort_keys=True)
      == _kept)
check("  ...and handing the builder the gate's findings",
      _ctx.design_notes == _rejecting["issues"] and _out
      and _out["pass"] is False, str(_out))


def _cancelled(agent, prompt, image_path=None, status=None):
    if agent == "designPlannerAgent":
        raise pipeline.PipelineCancelled("stopped")
    return pipeline.parse_agent_output(json.dumps(_rejecting), agent)


pipeline.get_agent_decision = _cancelled
try:
    gate(_ctx, lambda *a, **k: None)
    _stopped = False
except pipeline.PipelineCancelled:
    _stopped = True
finally:
    pipeline.get_agent_decision = _saved
check("  ...while a /stop during the replan still stops the run", _stopped)


# ═══════════════════════════════════════════════════════════════════════════
section("the last review's findings go INTO the plan — 20261002_145745")
# ═══════════════════════════════════════════════════════════════════════════
# They used to go to the builder as notes beside a plan that said otherwise.
# That run's builder cut its lid's grooves where the plan put them, deleted
# the lid, cut them where the notes put them, and rebuilt the lid three times;
# its second build applied a note in an order the kernel cannot do and tore
# the whole part down four times.
_REJECT = {"thought": "no", "tool": "verdict", "pass": False,
           "issues": ["The lid is created at Z=0, inside the base."]}
_BASE = {k: PLAN[k] for k in ("design_intent", "parameters", "steps")}


def _gate(planner_replies, reviewer=_REJECT, plan=_BASE):
    """Run the real gate over scripted replans. Returns (ctx, call list)."""
    SCRIPT["designPlannerAgent"] = planner_replies
    SCRIPT["designReviewAgent"] = [reviewer]
    CALLS.clear()
    PROMPTS.clear()
    c = pipeline.PipelineContext(brief="mug")
    c.requirements = {"part": "mug"}
    c.plan = json.loads(json.dumps(plan))
    gate(c, lambda *a, **k: None)
    return c, list(CALLS)


#: One distinct replan per revision the cap allows, then the fold's reply.
_ROUNDS = [vary(PLAN, i) for i in range(1, pipeline.MAX_DESIGN_REVISIONS + 1)]
_LAST = pipeline.MAX_DESIGN_REVISIONS
_c, _calls = _gate(_ROUNDS + [vary(PLAN, _LAST + 1)])
check("the cap is still MAX_DESIGN_REVISIONS + 1 reviews",
      _calls.count("designReviewAgent") == pipeline.MAX_DESIGN_REVISIONS + 1)
check("  and the final review is followed by one planner call, not a builder note",
      _calls[-1] == "designPlannerAgent"
      and _calls.count("designPlannerAgent") == pipeline.MAX_DESIGN_REVISIONS + 1,
      _calls)
check("  that call was shown the final review's finding",
      "created at Z=0" in PROMPTS["designPlannerAgent"][-1])
check("the builder gets the REVISED plan",
      any(p.get("name") == f"aux{_LAST + 1}" for p in _c.plan["parameters"]))
check("  and no notes contradicting it", _c.design_notes == [], _c.design_notes)
check("  with the gate recorded as having run on THAT plan",
      _c.gated == pipeline._plan_substance(_c.plan))
check("the builder's prompt has no review-notes heading at all",
      "UNRESOLVED DESIGN-REVIEW NOTES" not in pipeline._plan_block(_c, "geometry"))

_c, _calls = _gate(_ROUNDS + [vary(PLAN, _LAST)])
check("a last replan that changed nothing keeps the reviewed plan AND its notes",
      _c.design_notes == _REJECT["issues"]
      and any(p.get("name") == f"aux{_LAST}" for p in _c.plan["parameters"]))

#: BAD is the same mug with no finishing step and no shell: two blocking
#: findings the reviewed plan did not have.
_c, _calls = _gate(_ROUNDS + [vary(BAD, _LAST + 1)])
check("a last replan that FAILS a check the reviewed plan passed is not built",
      any(p.get("name") == f"aux{_LAST}" for p in _c.plan["parameters"])
      and not any(p.get("name") == f"aux{_LAST + 1}" for p in _c.plan["parameters"]),
      [p.get("name") for p in _c.plan["parameters"]])
check("  and the notes travel with the plan that is", _c.design_notes == _REJECT["issues"])

_c, _calls = _gate([vary(BAD, 1), vary(BAD, 2), vary(BAD, 3)], plan={
    k: BAD[k] for k in ("design_intent", "parameters", "steps")})
check("arithmetic that still blocks after the fold reaches the builder as it always did",
      any("D1:" in n for n in _c.design_notes), _c.design_notes)

# THE FOLD GETS MORE THAN ONE PASS WHILE IT IS MAKING PROGRESS. It used to
# get one, and a Pi 5 case whose last replan cleared most of what the gate
# measured but not all went to the builder with the rest as notes and spent
# all 60 builder steps there (20261011_080957, 20261011_103849).
#: BAD with its shell put back: D4 cleared, D1 (no finishing) still blocks.
HALF = json.loads(json.dumps(PLAN))
HALF["design_intent"]["finishing"] = "none"
HALF["steps"] = PLAN["steps"][:4]
_BAD_PLAN = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
#: One unfixed replan per review round, so the fold is what fixes it, however
#: many rounds the gate has.
_REVS = [vary(BAD, i) for i in range(1, pipeline.MAX_DESIGN_REVISIONS + 1)]
_c, _calls = _gate(_REVS + [vary(HALF, 3), vary(PLAN, 4)], plan=_BAD_PLAN)
check("a fold that clears some of what blocks gets another pass, and finishes",
      any(p.get("name") == "aux4" for p in _c.plan["parameters"])
      and _c.design_notes == [] and _calls.count("designPlannerAgent")
      == pipeline.MAX_DESIGN_REVISIONS + 2,
      ([p.get("name") for p in _c.plan["parameters"]], _calls))
check("  ...and its second pass is shown only what still blocked",
      "FAIL  D1" in PROMPTS["designPlannerAgent"][-1]
      and "FAIL  D4" not in PROMPTS["designPlannerAgent"][-1])
_c, _calls = _gate(_REVS + [vary(HALF, 3), vary(BAD, 4)], plan=_BAD_PLAN)
check("a pass that goes backwards stops the fold on the best plan so far",
      any(p.get("name") == "aux3" for p in _c.plan["parameters"])
      and not any(p.get("name") == "aux4" for p in _c.plan["parameters"])
      and len(_c.design_notes) == 1 and "D1" in _c.design_notes[0],
      ([p.get("name") for p in _c.plan["parameters"]], _c.design_notes))
# 20261011_175555: the fold's first replan was worse than the reviewed plan,
# the fold stopped there, and a case with no port openings was built. A worse
# pass is now followed by another, and the best plan is what gets built.
_c, _calls = _gate(_REVS[:-1] + [vary(HALF, 7), vary(BAD, 8), vary(PLAN, 9)],
                   plan=_BAD_PLAN)
check("a worse pass is followed by another, and the plan that clears it is built",
      any(p.get("name") == "aux9" for p in _c.plan["parameters"])
      and _c.design_notes == [],
      ([p.get("name") for p in _c.plan["parameters"]], _c.design_notes))
check("a finding that a whole part is missing outweighs two flaws",
      pipeline._fold_score({"D9: The brief wants the device's connectors "
                            "reachable and no step cuts an opening for them."})
      > pipeline._fold_score({"D9: openings overlap", "D9: hangs off its end"}))
check("the fold never spends more than MAX_FOLD_ROUNDS planner calls",
      _gate([vary(BAD, i) for i in range(1, 10)], plan=_BAD_PLAN)[1].count(
          "designPlannerAgent") <= pipeline.MAX_DESIGN_REVISIONS
      + pipeline.MAX_FOLD_ROUNDS)

section("the gate remembers what it asked for across a builder bounce")
# 20261002_145745's first gate asked for a lip and groove to hold the lid on.
# The builder then sent the plan back, the gate ran again with no memory of
# itself, and its first verdict asked for the lips to be REMOVED.
_c = pipeline.PipelineContext(brief="mug")
_c.requirements = {"part": "mug"}
_c.plan = json.loads(json.dumps(_BASE))
SCRIPT["designPlannerAgent"] = [vary(PLAN, 4)]
SCRIPT["designReviewAgent"] = [
    {"thought": "no", "tool": "verdict", "pass": False,
     "issues": ["No mating feature: add a lip and groove to locate the lid."]},
    {"thought": "ok", "tool": "verdict", "pass": True, "issues": []}]
CALLS.clear()
PROMPTS.clear()
gate(_c, lambda *a, **k: None)
check("a reviewer's request is recorded on the run",
      _c.gate_requests == ["No mating feature: add a lip and groove to locate the lid."])
check("  and is not shown as 'earlier' inside the gate that made it",
      all("WHAT YOU ALREADY ASKED FOR IN THIS RUN" not in p
          for p in PROMPTS["designReviewAgent"]))
SCRIPT["designReviewAgent"] = [{"thought": "ok", "tool": "verdict",
                                "pass": True, "issues": []}]
CALLS.clear()
PROMPTS.clear()
gate(_c, lambda *a, **k: None)
_later = PROMPTS["designReviewAgent"][0]
check("a LATER gate in the same run is shown it, and told not to reverse it",
      "WHAT YOU ALREADY ASKED FOR IN THIS RUN" in _later
      and "add a lip and groove" in _later
      and "Do NOT ask for the opposite" in _later)
check("a measured finding is the harness's, and is never recorded as the reviewer's request",
      pipeline._gate_earlier_block([]) == "")
check("the reviewer is told to report every defect at once, and to check the catalog",
      "REPORT EVERY DEFECT YOU FIND, IN THIS ONE VERDICT"
      in pipeline.agents.INSTRUCTIONS["designReviewAgent"]
      and "EVERY ACTION DOES ONLY WHAT ITS CATALOG ENTRY SAYS"
      in pipeline.agents.INSTRUCTIONS["designReviewAgent"])


# ═══════════════════════════════════════════════════════════════════════════
section("a reviewer whose answer cannot be read does not end the run")
# ═══════════════════════════════════════════════════════════════════════════
# Live 2026-10-10: the gate's reviewer answered with no tool, then a verdict
# with no `pass`, and the PipelineError took the whole run down.
_notes: list[str] = []
_saved_emit, _saved_dec = pipeline.emit, pipeline.get_agent_decision


def _unreadable(agent, prompt, image_path=None, status=None):
    CALLS.append(agent)
    if agent in ("designReviewAgent", "analysisAgent"):
        raise pipeline.PipelineError(
            f"{agent} failed to produce valid output after repair.")
    return pipeline.parse_agent_output(json.dumps(
        SCRIPT[agent][min(CALLS.count(agent) - 1, len(SCRIPT[agent]) - 1)]),
        agent)


pipeline.get_agent_decision = _unreadable
pipeline.emit = lambda kind, **kw: _notes.append(kw.get("text", ""))
try:
    CALLS.clear()
    SCRIPT["designPlannerAgent"] = [vary(PLAN, 1)]
    _clean = pipeline.PipelineContext(brief="mug")
    _clean.requirements = {"part": "mug"}
    _clean.plan = json.loads(json.dumps(
        {k: PLAN[k] for k in ("design_intent", "parameters", "steps")}))
    _v = gate(_clean, lambda *a, **k: None)
    check("an unreadable reviewer on a plan the arithmetic clears: it PASSES",
          _v["pass"] is True, _v)
    check("  ...and the user is told the review was not read",
          any("could not be read" in n for n in _notes), _notes)
    CALLS.clear()
    SCRIPT["designPlannerAgent"] = [vary(PLAN, 2)]
    _bad = pipeline.PipelineContext(brief="mug")
    _bad.requirements = {"part": "mug"}
    _bad.plan = json.loads(json.dumps(
        {k: BAD[k] for k in ("design_intent", "parameters", "steps")}))
    gate(_bad, lambda *a, **k: None)
    check("  ...while a plan the ARITHMETIC blocks is still replanned",
          CALLS.count("designPlannerAgent") >= 1, CALLS)
    _a = pipeline.PipelineContext(brief="mug")
    _a.requirements = {"part": "mug"}
    _a.plan = _clean.plan
    _saved_fs, _saved_ri = pipeline.get_fusion_state, pipeline.review_image
    pipeline.get_fusion_state = lambda: {"state": {"bodies": [], "timeline": []},
                                         "render_updated": False}
    pipeline.review_image = lambda *a, **k: None
    try:
        _av = pipeline.stage_analysis(_a, "geometry", lambda *a, **k: None)
    finally:
        pipeline.get_fusion_state, pipeline.review_image = _saved_fs, _saved_ri
    check("the post-build inspector degrades the same way, not by raising",
          isinstance(_av, dict) and "issues" in _av, _av)
    # 20261012_124230: a Pi 4 case that passed 92/92 against its drawing was
    # failed for "base and lid ... no joint" and a D6 that "is not violated";
    # the rebuild left it at 20. Neither is acted on now.
    _box = pipeline.PipelineContext(brief="a box with a lid")
    _box.requirements = {"part": "box"}
    _box.plan = {"design_intent": {"archetype": "a box"}, "parameters": [],
                 "steps": ["1. [enclosure] Build base and lid: length_mm=60, "
                           "width_mm=40, height_mm=30, closure='screws'."]}
    _lid_joint = ("D5: The base and lid are two separate bodies with no stated "
                  "joint relationship")
    _stance = "D6: base_span is 60 mm, so D6 (wrong stance) is not violated"
    _real = "D2: the front opening is 4 mm narrower than the USB plug"
    SCRIPT["analysisAgent"] = [{"thought": "x", "tool": "verdict", "pass": False,
                                "issues": [_lid_joint, _stance, _real]}]
    _notes.clear()
    pipeline.get_agent_decision = fake_decision
    pipeline.get_fusion_state = lambda: {"state": {"bodies": [], "timeline": []},
                                         "render_updated": False}
    pipeline.review_image = lambda *a, **k: None
    try:
        _bv = pipeline.stage_analysis(_box, "geometry", lambda *a, **k: None)
    finally:
        pipeline.get_fusion_state, pipeline.review_image = _saved_fs, _saved_ri
    check("an objection the plan itself answers is not acted on",
          _lid_joint not in _bv["issues"] and _stance not in _bv["issues"]
          and _real in _bv["issues"], _bv["issues"])
    check("  ...and the user is told which, and why",
          any("the plan itself answers" in n and "lid lifts off" in n
              for n in _notes), _notes)
finally:
    pipeline.emit, pipeline.get_agent_decision = _saved_emit, _saved_dec


section("a gate objection the plan itself answers does not buy a replan")
# 20261012_212825 and _231545: the reviewer asked for fields the plan held
# ("does not state cavity_mm", "closed_by omits +Z" where +Z is the access),
# and each such round cost a replan and a review. The build's inspector has
# set these aside since #318; the gate now does the same.
_answered = json.loads(json.dumps(PLAN))
_answered["design_intent"]["function"]["cavity_mm"] = [75, 75, 88]
_NO_CAV = ("The design_intent.function does not state cavity_mm, so the fit "
           "cannot be checked; add it.")
_REAL = "The handle is 20 mm too short for four fingers; lengthen it to 95 mm."
_gate_notes: list[str] = []
_saved_gate_emit = pipeline.emit
pipeline.emit = lambda kind, **kw: _gate_notes.append(kw.get("text") or "")
try:
    _ans = pipeline.PipelineContext(brief="mug")
    _ans.requirements = {"part": "mug"}
    _ans.plan = json.loads(json.dumps(_answered))
    SCRIPT["designPlannerAgent"] = [vary(_answered, 1)]
    SCRIPT["designReviewAgent"] = [{"thought": "x", "tool": "verdict",
                                   "pass": False, "issues": [_NO_CAV]}]
    CALLS.clear()
    _av = gate(_ans, lambda *a, **k: None)
    check("a rejection resting only on an answered claim passes, with no replan",
          _av["pass"] and CALLS.count("designPlannerAgent") == 0
          and CALLS.count("designReviewAgent") == 1, (_av, CALLS))
    check("  ...and the user is told which objection, and why",
          any("the plan itself answers" in n and "[75, 75, 88]" in n
              for n in _gate_notes), _gate_notes)
    _ans.plan = json.loads(json.dumps(_answered))
    _ans.gate_requests = []
    SCRIPT["designReviewAgent"] = [{"thought": "x", "tool": "verdict",
                                   "pass": False, "issues": [_NO_CAV, _REAL]}]
    CALLS.clear()
    _mv = gate(_ans, lambda *a, **k: None)
    _asked = PROMPTS["designPlannerAgent"][-1] if CALLS.count(
        "designPlannerAgent") else ""
    check("  ...beside a real objection, the real one still earns its replan",
          CALLS.count("designPlannerAgent") >= 1 and _REAL in _asked
          and _NO_CAV not in _asked, CALLS)
    check("  ...and the answered one is not remembered as something the gate asked",
          _NO_CAV not in _ans.gate_requests and _REAL in _ans.gate_requests,
          _ans.gate_requests)
finally:
    pipeline.emit = _saved_gate_emit


raise SystemExit(report(min_checks=130))
