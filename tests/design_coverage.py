#!/usr/bin/env python3
"""Design-quality coverage: how each defect is caught, and how well.

    python tests/design_coverage.py

"Make it better at design" has no meaning without a way to tell. This is that
way. For each defect in the D1–D9 rubric it records HOW the system catches it,
graded by how much the catch can be trusted:

    MEASURED  the harness computes a verdict and acts on it. No model
              judgement, so it cannot be missed, and a regression shows up as
              a test failure.
    VISION    a reviewer must notice it in the render. Real, but it depends on
              the vision model and silently weakens when the render is missing
              or the model degrades to text-only.
    PROMPTED  only an instruction tells an agent to look for it. Weakest tier:
              nothing detects a miss.

Run it to see where design quality actually stands, and what moving a defect up
a tier would take. It also asserts the tiers do not regress, so a change that
downgrades a catch fails rather than quietly reducing coverage.

WHAT "MEASURED" REQUIRES, AND WHY IT IS NOW STRICTER
This file used to accept as proof that a number appeared in llm.py's state
formatter and that the word appeared in the inspector's prompt. That is the
definition of PROMPTED with better evidence attached: nothing computed a
verdict, so the score was really 0/9 while reporting 5/9. D1 was the clearest
case — the "signal" was that the timeline's tail is no longer elided, which
leaves a language model to notice the ABSENCE of a fillet in 24 entries, the
least reliable thing it does.

So a MEASURED claim is now proved by DRIVING the check: a defective input must
come back blocking, and a correct one must come back silent. Both halves
matter — a check that blocks everything detects nothing and would otherwise
score full marks.

This measures the DETECTION of bad design, which is what can be checked without
a live model. It does not measure whether the parts are good — only a real run
can show that.
"""

import re

from _harness import ROOT, check, report, section

import design_checks
import llm
import pipeline
from agents.design_knowledge import DESIGN_DEFECTS
from agents.designPlannerAgent import EXAMPLE_PLAN

MEASURED, VISION, PROMPTED = "MEASURED", "VISION ", "PROMPTED"

#: defect -> (tier, the signal, what would move it up a tier)
COVERAGE = {
    "D1 UNFINISHED": (
        MEASURED,
        "plan: no finishing step. built: no fillet/chamfer in the timeline",
        None,
    ),
    "D2 NOT AN OBJECT": (
        MEASURED,
        "plan: design_intent that was FILLED IN rather than written — the "
        "prompt's own worked example returned verbatim, or a key_move of "
        "'None' — is blocked, and an envelope within 10% of a cube is noted "
        "where no family range endorses it. Plus the SIGNATURE, the field that "
        "asks for a considered detail rather than a description: missing, a "
        "mood with no dimension in it, a refusal, or one whose words and "
        "numbers appear in none of the plan's own steps, are each blocked. "
        "built: a solid base body whose bbox_fill lands ON a primitive "
        "constant (π/4 cylinder, 1.0 block) while the plan declared a taper — "
        "the silhouette was not built — and a FINISHED part still carrying no "
        "more faces than a primitive while its plan declared a signature. And "
        "the plainest half of all: the spec's own `features` list, and the "
        "features a family cannot be without, checked against the steps — a "
        "part missing what was asked for is not the object that was requested "
        "however well everything present measures. Both advisory",
        "the quiet half of this defect is a part that is correct on every "
        "number and dull, and nothing measures dull. What is measured is that "
        "the plan COMMITTED to one differentiating feature and that the "
        "geometry gained something. Whether the feature was worth choosing is "
        "the judgement the vision review exists for; whether a HALF-built "
        "taper landed still needs an eye, since fill stops describing the "
        "outline once the body is shelled. The completeness half is advisory "
        "rather than blocking for a reason that is about the DETECTOR and not "
        "the rule: the rule is instruction-following, which is what lets the "
        "signature screen block with no runs behind it, but that screen was "
        "driven over 148 field/plan pairs from the real record and fired on "
        "none, and no equivalent replay could be made here because "
        "self_correction_logs/ is gitignored and absent. Replay it and promote "
        "it if it comes back silent",
    ),
    "D3 UNUSABLE": (
        MEASURED,
        "built: `through_holes` — Euler-Poincare over the BRep counts — is 0 on "
        "a part whose plan describes a handle, so the loop came out a slab. "
        "plan: an opening parameter is held to the 25 mm floor, and so is the "
        "opening the plan's OWN handle path builds (ends' separation less the "
        "swept section), which is also compared with what the parameter claims",
        "the built half answers 'is there a hole at all', not 'is it big "
        "enough'. Genus is a count, so no size comes out of it, and the loop "
        "topology `top_opening_mm2` uses cannot reach a hole through the solid "
        "— a handle's opening is not an inner loop on any face. Sizing it "
        "needs a section through the gap, which Fusion exposes no measurement "
        "for; the plan-side arithmetic covers it only when the steps state the "
        "path in numbers",
    ),
    "D4 HOLLOW MISSING": (
        MEASURED,
        "plan: no hollowing step for a vessel family, and a stated cavity that "
        "leaves more solid under it than the knowledge allows — a shallow dish "
        "in a nearly solid body. built: bbox_fill above the shelled/solid "
        "divide, AND top_opening_mm2 == 0 for a cavity that was shelled but "
        "never opened — the two are the same volume, so fill alone passes a "
        "sealed canister — plus the built volume against the one the plan's own "
        "interior implies",
        None,
    ),
    "D5 DISJOINT": (
        MEASURED,
        "built: body count, unless the plan or spec describes a multi-part "
        "object — AND `disjoint_lumps`, which is the half the count cannot "
        "see. plan: each attachment's stated radius against the wall's own "
        "radius at that height",
        # The body count was the whole of this and it misses the defect that
        # actually gets reported. Fusion does not FAIL a join between two
        # solids that never overlap: it returns ONE body holding two lumps
        # that never touch, so the count reads 1, the bounding box is the size
        # the handle makes it, and the volume went up by the whole swept tube.
        # The part is in two pieces and every check written before this one
        # passed it. `disjoint_lumps` is that fact directly, as a count rather
        # than a measurement, so there is no threshold to argue about.
        None,
    ),
    "D6 WRONG STANCE": (
        MEASURED,
        "plan: base/height under the tip-prone floor. built: base_footprint_mm2 "
        "for 'can it stand', base_span_mm for how far apart the feet are, "
        "envelope check for orientation",
        "the blocking half is still the near-zero footprint floor, and it "
        "stays there deliberately: a ratio test over the area would report a "
        "recessed foot ring, which is 18% of a flat base and a BETTER stance. "
        "base_span_mm separates a rim from a spike and reaches the reviewer "
        "through the state text rather than blocking, because no logged run "
        "has produced a part small in span that the floor did not already "
        "catch. Tighten it when one does.",
    ),
    "D7 INCOHERENT": (
        VISION,
        "every fillet radius is exported and compared with the ones the plan's "
        "finishing declared, and a set with no spec is checked for being one "
        "family; all advisory, so a reviewer weighs it",
        "this note used to read 'export each fillet's radius and check they "
        "form one family'. That was done, and it does NOT reach MEASURED: the "
        "check that would have to block — declared R2, built R1.5 — is the "
        "response design_knowledge and both builder prompts explicitly ask for "
        "('if a fillet fails, reduce the radius'). Blocking it would report a "
        "fault in work the system requested. Nothing short of measuring "
        "whether the reduction was FORCED, which needs the failure that "
        "caused it, upgrades this",
    ),
    "D8 UNMAKEABLE": (
        VISION,
        "a declared wall parameter is held to the process minimum, a "
        "load-bearing member's section is held to the larger of the "
        "structural minimum and half the wall x 3 it should be derived at "
        "— the check for the solid, where every other one here measures a "
        "space — and "
        "`max_overhang_deg` — the steepest down-facing planar surface, "
        "excluding the one on the build plate — is reported against the 45° "
        "PROCESS_RULES allows, on plans that say the part is printed",
        "the overhang half cannot block and should not: PROCESS_RULES says "
        "past 45° an overhang NEEDS SUPPORT, not that it is a defect, and the "
        "part may be oriented differently on the plate. The wall half is still "
        "unmeasured — minimum wall is a medial-axis or ray-cast distance "
        "between opposing faces, which Fusion exposes no measurement for, so "
        "it needs a sampled approximation whose error would have to be "
        "characterised before anything could rely on it. The member floor "
        "reads the parameter TABLE, so a member the plan never names a "
        "section for is invisible to it — and the built side cannot help, "
        "since a wire handle has the right envelope, genus and footprint",
    ),
    "D9 OFF-PROPORTION": (
        MEASURED,
        "plan: envelope H/Ø against the object family's own range. built: "
        "declared envelope_mm vs the bounding box",
        None,
    ),
}

# ── the tiers have to be true, not just asserted ─────────────────────────────
STATE_SRC = (ROOT / "llm.py").read_text()
PIPE_SRC = (ROOT / "pipeline.py").read_text()
INSPECTOR = __import__("agents").analysisAgent.INSTRUCTIONS


def _plan(steps, envelope=(85, 85, 95), archetype="Coffee mug"):
    width, depth, height = envelope
    # The signature names the rim and the R2 every one of these step lists puts
    # on it, so `_signature_findings` stays silent: this helper's job is to
    # produce plans that are CORRECT except for the one defect under test, and
    # a plan with no signature carries a blocking D2 of its own that would let
    # every "the defect is caught" half below pass without the defect.
    return {"design_intent": {"archetype": archetype, "stance": "stands upright",
                              "signature": "A rim rolled to R2 so it drinks clean.",
                              "function": {"mode": "none", "holds": "none"},
                              "envelope_mm": {"width": width, "depth": depth,
                                              "height": height}},
            "parameters": [], "steps": steps}


GOOD_STEPS = ["1. parameters", "2. revolve the half-profile", "3. shell it",
              "4. fillet the rim R2"]
GOOD_PLAN = _plan(GOOD_STEPS)

#: The same plan with the taper the logged runs declared and never built.
TAPER_PLAN = _plan(["1. parameters",
                    "2. revolve the half-profile, Ø85 rim tapering to a Ø72 foot",
                    "3. shell it", "4. fillet the rim R2"])
#: A plan that says outright there is a handle, which is what makes the
#: loop check apply at all — a part nothing describes as having one is never
#: judged for lacking a hole.
HANDLE_PLAN = _plan(["1. parameters", "2. revolve the half-profile",
                     "3. shell it", "4. sweep the handle as an arc, joined",
                     "5. fillet the rim R2"])
#: The same mug with its cavity stated — 30 deep in a 95 tall body, and then
#: to within one wall of the base. Only a plan that SAYS how deep its inside
#: goes can be checked on it, which is why designPlannerAgent now has to.
def _cavity_plan(depth):
    return dict(_plan(["1. parameters", "2. revolve the half-profile",
                       "3. shell it, top face removed", "4. fillet the rim R2"]),
                parameters=[{"name": "body_dia", "value_mm": 85},
                            {"name": "body_height", "value_mm": 95},
                            {"name": "wall", "value_mm": 3.5},
                            {"name": "cavity_depth", "value_mm": depth}])


SHALLOW_PLAN = _cavity_plan(30)
DEEP_PLAN = _cavity_plan(91.5)

#: A plan whose intent prose is the planner prompt's own worked example, which
#: is what six of the twelve logged plans returned.
COPIED_PLAN = dict(GOOD_PLAN,
                   design_intent=dict(GOOD_PLAN["design_intent"],
                                      **EXAMPLE_PLAN["design_intent"]))
GOOD_TIMELINE = [{"name": "Revolve1", "entity_type": "RevolveFeature"},
                 {"name": "Shell1", "entity_type": "ShellFeature"},
                 {"name": "Fillet1", "entity_type": "FilletFeature"}]


def _state(timeline=GOOD_TIMELINE, **body):
    return {"bodies": [dict({"name": "MugBody", "volume_cm3": 90.0,
                             "bbox_fill": 0.31, "base_footprint_mm2": 2827.4},
                            **body)],
            "timeline": list(timeline)}


def _codes(findings):
    return {f.code for f in findings if f.blocking}


#: defect -> (a defective input that MUST come back blocking,
#:            a correct input that MUST come back silent,
#:            the word the inspector is pointed at).
#:
#: The pair is the whole point. Proving only that a defect is caught would let
#: a check that blocks every part score as full coverage, which detects
#: nothing; proving only that good parts pass would let a check that blocks
#: nothing do the same. The third element is separate: a measurement the
#: reviewer is never told to read still leaves it inventing its own verdict.
MEASURED_PROOF = {
    "D1 UNFINISHED": (
        lambda: _codes(design_checks.check_plan(_plan(GOOD_STEPS[:-1])))
                & _codes(design_checks.check_geometry(GOOD_PLAN,
                                                      _state(GOOD_TIMELINE[:-1]))),
        lambda: _codes(design_checks.check_plan(GOOD_PLAN))
                | _codes(design_checks.check_geometry(GOOD_PLAN, _state())),
        "timeline"),
    # Both forms of the defect, because they are independent: a solid lump
    # (fill above the divide) and a cavity that was shelled and never opened
    # (fill fine, no opening). The second passes the first check entirely —
    # 0.17 against a correct 0.15 — so proving only the lump would claim
    # coverage the harness does not have.
    "D4 HOLLOW MISSING": (
        # INTERSECTION, not union. With `|`, removing either check still
        # leaves the other supplying D4 and the proof passes vacuously —
        # confirmed by deleting the opening check and watching this still go
        # green. `&` demands that EACH form is caught on its own.
        #
        # Three independent forms now: a solid lump, a cavity sealed shut, and
        # a cavity that stops far short of the base. The third passes both of
        # the others — a mug hollowed 30 deep into a 95 tall body fills 0.44 of
        # its box and is genuinely open at the top — and it is the one that
        # produced a mug nobody could drink from.
        lambda: _codes(design_checks.check_geometry(GOOD_PLAN,
                                                    _state(bbox_fill=0.78)))
                & _codes(design_checks.check_geometry(
                    GOOD_PLAN, _state(top_opening_mm2=0.0)))
                & _codes(design_checks.check_plan(SHALLOW_PLAN)),
        lambda: _codes(design_checks.check_geometry(
            GOOD_PLAN, _state(top_opening_mm2=4778.4)))
                | _codes(design_checks.check_plan(DEEP_PLAN)),
        "bbox_fill"),
    # INTERSECTION again, and for the same reason as D4: the two halves are
    # independent defects. A plan whose intent was transcribed from the prompt's
    # own example, and a plan whose declared taper never reached the geometry —
    # proving either alone would claim the other for free.
    "D2 NOT AN OBJECT": (
        lambda: _codes(design_checks.check_plan(COPIED_PLAN))
                & _codes(design_checks.check_geometry(
                    TAPER_PLAN, _state(bbox_fill=0.785, face_count=3))),
        # The same taper, actually built and then shelled: fill 0.31 is nowhere
        # near a primitive constant, so nothing is reported.
        lambda: _codes(design_checks.check_plan(TAPER_PLAN))
                | _codes(design_checks.check_geometry(
                    TAPER_PLAN, _state(bbox_fill=0.31, face_count=8))),
        "0.785"),
    # A handle swept into a loop and a slab stuck on the side are the same
    # body count, the same bounding box and a similar volume, so every other
    # measured check passes either. Topology is what separates them.
    "D3 UNUSABLE": (
        lambda: _codes(design_checks.check_geometry(
            HANDLE_PLAN, _state(through_holes=0))),
        lambda: _codes(design_checks.check_geometry(
            HANDLE_PLAN, _state(through_holes=1))),
        "through_holes"),
    "D5 DISJOINT": (
        lambda: _codes(design_checks.check_geometry(
            GOOD_PLAN, {"bodies": [{"name": "A", "volume_cm3": 9, "bbox_fill": 0.3,
                                    "base_footprint_mm2": 2827.4},
                                   {"name": "B", "volume_cm3": 1, "bbox_fill": 0.3,
                                    "base_footprint_mm2": 10.0}],
                        "timeline": GOOD_TIMELINE})),
        lambda: _codes(design_checks.check_geometry(GOOD_PLAN, _state())),
        "Bodies"),
    "D6 WRONG STANCE": (
        lambda: _codes(design_checks.check_geometry(
            GOOD_PLAN, _state(base_footprint_mm2=0.0))),
        lambda: _codes(design_checks.check_geometry(GOOD_PLAN, _state())),
        "base_footprint_mm2"),
    # DRIVEN WITH A SPEC AND A BRIEF, which is the shape a run produces and the
    # shape this proof used to miss entirely. `check_plan(plan)` alone happens
    # on no run: `stage_design_gate` always has `ctx.requirements`, and
    # `requirementsAgent`'s contract makes `dimensions_mm` mandatory. For as
    # long as `_dims_pinned` read any number there as the user pinning the
    # size, this D9 was blocking in the proof and a NOTE in every run there had
    # ever been — the proof and the runtime never met. The defective case now
    # carries a realistic spec and a brief that says nothing about size.
    "D9 OFF-PROPORTION": (
        # INTERSECTION, not union, and for the reason D4 above uses one: two
        # independent narrowings keep this blocking on a real spec, and with `|`
        # removing either one leaves the other supplying D9 and the proof passes
        # vacuously. Confirmed by putting each back.
        #   left  — a spec whose only number is a WALL THICKNESS, which pins no
        #           proportion. No brief, so only that narrowing is in play.
        #   right — overall dimensions, and a brief that never mentions size, so
        #           only the "the user has to have asked" narrowing is in play.
        lambda: _codes(design_checks.check_plan(
            _plan(GOOD_STEPS, (85, 85, 240)),
            {"part": "mug", "dimensions_mm": {"wall_thickness": 3.5}}))
        & _codes(design_checks.check_plan(
            _plan(GOOD_STEPS, (85, 85, 240)),
            {"part": "mug", "dimensions_mm": {"dia": 85, "height": 240}},
            "design a coffee mug")),
        lambda: _codes(design_checks.check_plan(
            GOOD_PLAN,
            {"part": "mug", "dimensions_mm": {"dia": 85, "height": 95,
                                              "wall_thickness": 3.5}},
            "design a coffee mug")),
        "envelope"),
}

section("Design-quality coverage by defect")
rubric_codes = {f"D{n}" for n in range(1, 10)}
for name, (tier, signal, upgrade) in COVERAGE.items():
    print(f"  {tier}  {name:<20} {signal}")
    if upgrade:
        print(f"            {'':<20} → to upgrade: {upgrade}")

tiers = [t for t, _, _ in COVERAGE.values()]
measured = tiers.count(MEASURED)
vision = tiers.count(VISION)
prompted = tiers.count(PROMPTED)

section("Score")
print(f"  MEASURED  {measured}/9   — harness computes it; cannot be missed")
print(f"  VISION    {vision}/9   — reviewer must notice it in the render")
print(f"  PROMPTED  {prompted}/9   — only an instruction; nothing detects a miss")
print(f"\n  Deterministic coverage: {measured}/9 ({measured / 9:.0%})")

section("the scorecard describes the system as it actually is")
check("every rubric code is accounted for",
      {n.split()[0] for n in COVERAGE} == rubric_codes,
      f"missing: {sorted(rubric_codes - {n.split()[0] for n in COVERAGE})}")
for name, (defective, correct, word) in MEASURED_PROOF.items():
    code = name.split()[0]
    caught, quiet = defective(), correct()
    check(f"{name} is really MEASURED — a defective input comes back blocking",
          code in caught, f"blocking: {sorted(caught) or 'nothing'}")
    check("  ...and a CORRECT one comes back silent, so it detects rather "
          "than rejects", not quiet, f"blocking: {sorted(quiet)}")
    check(f"  ...and the inspector is pointed at `{word}`",
          word.lower() in INSPECTOR.lower())
    check(f"  ...and the scorecard agrees {name} is MEASURED",
          COVERAGE[name][0] == MEASURED)
# Claiming MEASURED without driving the check would be the easiest way to
# inflate this score, so every such claim must appear in MEASURED_PROOF above.
for name, (tier, _, upgrade) in COVERAGE.items():
    if tier == MEASURED:
        check(f"{name}: MEASURED is backed by a check that was actually run",
              name in MEASURED_PROOF)
    else:
        check(f"{name}: a non-MEASURED tier says what would upgrade it",
              bool(upgrade))

section("a measured finding is enforced, not merely reported")
# The gap this whole file exists to close: the numbers were in the state and
# the prompts named them, but nothing refused a pass over them, so every
# verdict was still the model's alone.
check("the design gate merges measured findings into its issue list",
      "_merge_measured(measured, verdict.get" in PIPE_SRC)
check("the inspector's pass is overridden by a measured finding",
      'passed = (bool(verdict.get("pass")) or cleared) and not measured'
      in PIPE_SRC)
check("the plan checks run before the reviewer is asked",
      PIPE_SRC.index("design_checks.check_plan")
      < PIPE_SRC.index('run_stage_with_pause("designReviewAgent"'))
# Named audience, not the bare call: `_geometry_check_block(ctx)` also appears
# in the REVIEWERS' block, so the loose form kept passing with the builder's
# call deleted — an assertion weaker than its own label.
check("the builder is handed the measured geometry facts too",
      '_geometry_check_block(ctx, "builder")' in PIPE_SRC)
check("  ...worded as something a builder can do, not as a verdict",
      "AS IT STANDS RIGHT NOW" in design_checks._BLOCKING_ACTION["builder"]
      and "Report each one as an issue"
          in design_checks._BLOCKING_ACTION["reviewer"])
check("materials reviews are exempt — they cannot change the shape",
      'if phase == "geometry" else []' in PIPE_SRC)

section("coverage must not regress")
# A change that downgrades a catch should fail here rather than quietly
# reducing what the system can detect.
check("at least 7 of 9 defects are deterministically measured", measured >= 7,
      f"{measured}/9")
check("no defect is entirely uncovered",
      all(t in (MEASURED, VISION, PROMPTED) for t in tiers))
check("the rubric still defines all nine",
      len({m for m in re.findall(r"\bD(\d)\b", DESIGN_DEFECTS)}) == 9)
check("the state text that feeds the measurements is still built",
      hasattr(llm, "TIMELINE_SHOWN") and "bbox_fill" in STATE_SRC
      and "base_footprint_mm2" in STATE_SRC)
check("the built-envelope arithmetic is still wired in",
      hasattr(pipeline, "_envelope_check") and "_envelope_check(ctx)" in PIPE_SRC)

raise SystemExit(report(min_checks=40))
