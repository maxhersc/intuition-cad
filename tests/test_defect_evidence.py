"""Can a reviewer actually SEE each defect it is told to catch?

The rubric asks analysisAgent to fail a part for D1–D9, but a rubric is only
as good as the evidence reaching the reviewer. This builds the state a real
defective part would produce and asserts the evidence is present in the text
the reviewer is handed — no LLM involved, just information sufficiency.

It exists because one defect was undetectable by construction: fillets and
chamfers are built last, and the state text truncated the timeline's tail, so
D1 ("every edge sharp") was invisible on exactly the parts complex enough to
need checking, while both the inspector and the builder were told to verify
the fillet was in the timeline.

Where a defect genuinely needs the render, that is recorded as such rather
than asserted away — knowing which defects are state-detectable and which are
vision-only is the point.
"""

from _harness import ROOT, check, report, section

import llm

MUG_BOX = {"min": [-42, -42, 0], "max": [42, 42, 95]}


def body(name="Part", **over):
    base = {"name": name, "volume_cm3": 90.0, "is_solid": True,
            "face_count": 9, "edge_count": 12, "bbox_fill": 0.31,
            "base_footprint_mm2": 2827.4, "bounding_box_mm": MUG_BOX}
    base.update(over)
    return base


def state_text(bodies, timeline=(), **rest):
    return llm.format_state_for_prompt(
        {"design_name": "T", "bodies": bodies, "timeline": list(timeline), **rest})


def feature(name, kind):
    return {"name": name, "entity_type": kind}


# A realistic mug build: params, base, hollow, handle, then finishing LAST.
FULL_BUILD = (
    [feature(f"Param{i}", "Parameter") for i in range(5)]
    + [feature("BaseProfile", "Sketch"), feature("Revolve1", "RevolveFeature"),
       feature("Shell1", "ShellFeature"), feature("HandlePath", "Sketch"),
       feature("HandleProfile", "Sketch"), feature("Sweep1", "SweepFeature"),
       feature("Combine1", "CombineFeature")]
    + [feature("Fillet1", "FilletFeature"), feature("Chamfer1", "ChamferFeature")]
)

section("D1 UNFINISHED — is the finishing pass visible?")
check("a realistic build exceeds the old 12-entry cut-off", len(FULL_BUILD) > 12,
      f"{len(FULL_BUILD)} features")
finished = state_text([body("MugBody")], FULL_BUILD)
check("the fillet is visible in the state", "Fillet1" in finished)
check("the chamfer is visible in the state", "Chamfer1" in finished)
check("the base construction is still visible too", "Revolve1" in finished)
check("the true feature count is stated", f"({len(FULL_BUILD)})" in finished)

# The same build with finishing omitted must read differently — otherwise the
# reviewer has no signal either way.
unfinished = state_text([body("MugBody")], FULL_BUILD[:-2])
check("an unfinished part is distinguishable from a finished one",
      "Fillet1" not in unfinished and "Fillet1" in finished)

long_build = FULL_BUILD[:8] + [feature(f"Extra{i}", "ExtrudeFeature")
                               for i in range(30)] + FULL_BUILD[-2:]
long_text = state_text([body("MugBody")], long_build)
check("finishing survives even a 40-feature timeline", "Fillet1" in long_text
      and "Chamfer1" in long_text, f"{len(long_build)} features")
check("the middle is elided, not the end", "more …" in long_text)

section("D2 NOT AN OBJECT / D4 HOLLOW MISSING — fill ratio")
solid = state_text([body("MugBody", bbox_fill=0.78, volume_cm3=282.7)])
shelled = state_text([body("MugBody", bbox_fill=0.31)])
check("a never-shelled vessel reads differently from a shelled one",
      "fills 78.0%" in solid and "fills 31.0%" in shelled)
cone = state_text([body("MugBody", bbox_fill=0.26, base_footprint_mm2=0.0)])
# One decimal, because whole percents cannot separate a right cylinder
# (78.5%) from a shallow taper — the D2 discriminator.
check("a cone's fill ratio is visible", "fills 26.0%" in cone)

section("D4 SEALED — the half fill ratio provably cannot reach")
# The measurement existed and reached nobody. `top_opening_mm2` was exported by
# the add-in and read by design_checks, and the state text — the only thing the
# builder sees after its own shell, and the only numbers the inspector gets
# when the vision call degrades — never printed it. Volume cannot substitute:
# a Ø85x95 mug with a 3.5 wall fills 0.148 of its box open and 0.173 sealed,
# against the 0.55 that blocks a solid, so both read as correctly hollowed.
sealed = state_text([body("MugBody", bbox_fill=0.173, top_opening_mm2=0.0)])
open_top = state_text([body("MugBody", bbox_fill=0.148, top_opening_mm2=4778.4)])
check("a sealed vessel says so in the state", "TOP SEALED" in sealed)
check("  ...naming the cause, which is one line of the shell script",
      "top face left on" in sealed)
check("an open vessel reports its opening instead",
      "top opening 4778 mm²" in open_top and "TOP SEALED" not in open_top)
check("  ...and fill ratio alone could NOT have separated them",
      abs(0.173 - 0.148) < 0.05 and "fills 17.3%" in sealed
      and "fills 14.8%" in open_top)
check("an add-in that cannot measure it stays silent, rather than 'sealed'",
      "TOP SEALED" not in state_text([body("Odd", top_opening_mm2=None)])
      and "top opening" not in state_text([body("Odd", top_opening_mm2=None)]))
# The builder is the audience that matters most: it reads the state
# immediately after its own shell, when the fix is one line and nothing has
# been built on top of the mistake yet.
GEOM_SRC = (ROOT / "agents" / "geometryAgent.py").read_text()
check("the builder's state-field list documents it",
      "top_opening_mm2" in GEOM_SRC)
check("  ...and its SHELL recipe points at the same words the state prints",
      "TOP SEALED" in GEOM_SRC)
check("the inspector's state-field list documents it too",
      "top_opening_mm2" in (ROOT / "agents" / "analysisAgent.py").read_text())

section("D5 DISJOINT — separate bodies that should be one")
two = state_text([body("MugBody"), body("Handle", volume_cm3=8.0)])
check("body count is visible", "Bodies (2)" in two)
check("each body is named", "MugBody" in two and "Handle" in two)
# AND THE HALF THE BODY COUNT CANNOT SEE. Fusion does not fail a join between
# two solids that never overlap — it hands back ONE body holding two lumps
# that do not touch. The count reads 1, the box is the size the handle makes
# it, the volume went up by the whole tube, and the part is in two pieces. A
# reviewer told to check the part is one piece needs that number in the state
# it is shown, or the check reaches nobody.
apart = state_text([body("MugBody", disjoint_lumps=2)])
check("a body in disconnected pieces says so in the state",
      "DISCONNECTED" in apart, apart)
check("  ...and one connected piece adds no noise",
      "DISCONNECTED" not in state_text([body("MugBody", disjoint_lumps=1)]))
check("  ...and an unreported count is silent, not a false all-clear",
      "DISCONNECTED" not in state_text([body("MugBody", disjoint_lumps=None)]))

section("D6 WRONG STANCE — can it stand, and which way is up?")
check("no flat base is called out explicitly",
      "NO FLAT BASE" in state_text([body("Cone", base_footprint_mm2=0.0)]))
lying = state_text([body("MugBody",
                         bounding_box_mm={"min": [0, 0, 0], "max": [95, 85, 85]})])
check("a part lying down is readable from the bounding box",
      "95.0×85.0×85.0" in lying)
check("unmeasurable footprint is NOT reported as zero",
      "NO FLAT BASE" not in state_text([body("Odd", base_footprint_mm2=None)]))

# A RECESSED FOOT RING is a feature design_knowledge asks for by name, and it
# rests on a rim: 1018 mm² on a Ø85 mug where a flat disc is 5675 — 18% of the
# area, and a better base, since a rim cannot rock. Judged on area alone the
# reviewer sees a number five times smaller than a flat base and calls the
# stance defective, which is what a reported run did. The span is the evidence
# that separates the two, so it has to REACH the reviewer.
ring = state_text([body("MugBody", base_footprint_mm2=1017.9, base_span_mm=84.0)])
check("a foot ring's span reaches the reviewer", "spanning 84 mm" in ring, ring)
check("  ...named as a rim, not left to be inferred", "stands on a rim" in ring)
check("  ...and the wrong reading is contradicted outright",
      "NOT an unstable base" in ring)
check("  ...without claiming it has no base", "NO FLAT BASE" not in ring)
# A hinge pin lies on its side and a lid's lowest point is a knuckle. In two
# live runs the inspector read their zero as the BOX having no base.
HINGED = {"bodies": [
    dict(body("HingePin", base_footprint_mm2=0), component=None),
    dict(body("Base", base_footprint_mm2=4796.57), component="BasePart"),
    dict(body("Lid", base_footprint_mm2=0), component="LidPart")],
    "components": [{"name": "BasePart", "is_grounded": True},
                   {"name": "LidPart", "is_grounded": False}]}
hinged_text = llm.format_state_for_prompt(HINGED)
check("with a grounded part, a pin and a lid are not told they cannot stand",
      "NO FLAT BASE" not in hinged_text
      and hinged_text.count("does not stand on its own") == 2
      and "BasePart is the part that stands" in hinged_text, hinged_text)
SUNK = {"bodies": [dict(body("Base", base_footprint_mm2=0),
                        component="BasePart")],
        "components": [{"name": "BasePart", "is_grounded": True}]}
check("the grounded part itself is still told when it has no base",
      "NO FLAT BASE" in llm.format_state_for_prompt(SUNK))
LOOSE = dict(HINGED, components=[{"name": "BasePart", "is_grounded": False},
                                 {"name": "LidPart", "is_grounded": False}])
check("with nothing grounded every body is still judged, as before",
      llm.format_state_for_prompt(LOOSE).count("NO FLAT BASE") == 2)

# The false-positive direction, which matters more: an ORDINARY flat base must
# never be described as a rim. It spans the same full width — only the area
# separates them — so a span-only test would relabel every flat-bottomed part.
flat = state_text([body("MugBody", base_footprint_mm2=5541.8, base_span_mm=84.0)])
check("a plain flat base is NOT called a rim", "stands on a rim" not in flat, flat)
check("  ...though its span is identical to the ring's", "spanning 84 mm" in flat)

# A narrow pedestal is the real D6, and the fixture has to be a narrow RING
# (a hollow stem, Ø20 wall 2) rather than a narrow disc. A disc is solid for
# its own span, so it fails the area test on its own and the case passes even
# with the span comparison deleted — it was written that way first and the
# mutation went straight through it. A ring is small on area AND on span, so
# only the span keeps it from being excused as a foot.
pedestal = state_text([body("Trophy", base_footprint_mm2=113.1, base_span_mm=20.0)])
check("a narrow pedestal under a wide body is not excused as a foot ring",
      "stands on a rim" not in pedestal, pedestal)

# An add-in predating the field must read exactly as it did before it existed.
stale = state_text([body("MugBody", base_footprint_mm2=1017.9)])
check("a stale add-in degrades to the old line, not to a claim",
      "spanning" not in stale and "base 1018 mm²" in stale, stale)
check("a spike still reports no base even with a span reported",
      "NO FLAT BASE" in state_text([body("Cone", base_footprint_mm2=0.0,
                                         base_span_mm=0.0)]))

section("D9 OFF-PROPORTION — dimensions against the family")
check("all three dimensions are shown", "84.0×84.0×95.0" in state_text([body()]))

section("the declared envelope is measured, not eyeballed")
# design_intent was advisory: it states proportions in prose and the reviewer
# had to compare them to a bounding box by eye — the comparison a language
# model does least reliably. The harness now does the arithmetic.
import pipeline  # noqa: E402


def ctx_with(envelope, box):
    c = pipeline.PipelineContext(brief="mug")
    c.requirements = {"part": "mug"}
    c.plan = {"design_intent": {"archetype": "Mug", "envelope_mm": envelope},
              "parameters": [], "steps": []}
    c.state = {"bodies": [{"name": "MugBody", "bounding_box_mm": box}]}
    return c


GOOD_BOX = {"min": [-42.5, -42.5, 0], "max": [72.5, 42.5, 95]}   # 115x85x95
DECLARED = {"width": 115, "depth": 85, "height": 95}

ok_text = pipeline._envelope_check(ctx_with(DECLARED, GOOD_BOX))
check("a matching envelope is confirmed", "Within tolerance" in ok_text)
check("  ...and says not to raise size as an issue",
      "Do not raise size as an issue" in ok_text)
check("  ...showing declared and built side by side",
      "declared 115 mm" in ok_text and "built 115.0 mm" in ok_text)

# The failure this catches: built at the wrong scale.
half = pipeline._envelope_check(
    ctx_with(DECLARED, {"min": [0, 0, 0], "max": [57.5, 42.5, 47.5]}))
check("a part built at half size is flagged", "OFF by" in half)
check("  ...named as a real deviation", "NOT the size" in half)
check("  ...with the axis and both numbers", "height 47.5 vs 95 mm" in half)

# The other failure: right dimensions, wrong orientation — the cone/lying-down
# class, which a bounding box alone does not reveal.
swapped = pipeline._envelope_check(
    ctx_with(DECLARED, {"min": [0, 0, 0], "max": [95, 85, 115]}))
check("a swapped axis is flagged even though the numbers all appear",
      "OFF by" in swapped, "95x85x115 built vs 115x85x95 declared")
check("  ...and the orientation reading is offered",
      "wrong orientation" in swapped)

# THE TOLERANCE IS ASYMMETRIC, because the two directions are not the same
# claim. This case used to read "a 10% difference is tolerated — fillets move
# the box", with the part 6% OVER, and the premise was simply false: a fillet
# and a chamfer only remove material, so neither can grow a bounding box. The
# 10% budget exists for the part being SHORT mid-build, where a feature is not
# built yet; spending it on the over side is what let a mug whose handle stood
# 7.2 mm above its own rim be reported as within tolerance on every axis.
check("6% short is tolerated — a feature still to come explains it",
      "OFF by" not in pipeline._envelope_check(
          ctx_with(DECLARED, {"min": [0, 0, 0], "max": [115, 85, 89]})))
check("  ...6% OVER on the same axis is not",
      "OFF by" in pipeline._envelope_check(
          ctx_with(DECLARED, {"min": [0, 0, 0], "max": [115, 85, 101]})))

# Both halves against the record, which is where the 2% came from. 306 axis
# measurements across every logged build's successful steps, 164 of them over,
# and one clean gap: nothing at all lands between +0.3% and +6.3%.
proud = pipeline._envelope_check(ctx_with(
    {"width": 130, "depth": 87, "height": 97},
    {"min": [-43.5, -43.5, 0], "max": [97.9, 43.5, 104.2]}))
check("20260803_225901's handle-proud mug is no longer 'within tolerance'",
      "OFF by" in proud and "Within tolerance" not in proud,
      "built 141.4 x 87 x 104.2 against a declared 130 x 87 x 97")
check("  ...but 20260803_005214's 0.3 mm of planner rounding still is",
      "OFF by" not in pipeline._envelope_check(ctx_with(
          {"width": 125, "depth": 85, "height": 100},
          {"min": [0, 0, 0], "max": [125, 85, 100.3]})),
      "the only overshoot below +6.3% anywhere in the record")

# The millimetre floor. 2% of a 20 mm cube is 0.4 mm, finer than the planner
# states its own envelopes to — every declared figure in the record is a whole
# or half millimetre — so without it small parts are graded on rounding.
CUBE = {"width": 20, "depth": 20, "height": 20}
check("a 20 mm cube 0.8 mm over is inside the millimetre floor",
      "OFF by" not in pipeline._envelope_check(
          ctx_with(CUBE, {"min": [0, 0, 0], "max": [20, 20, 20.8]})))
check("  ...but 2 mm over is not",
      "OFF by" in pipeline._envelope_check(
          ctx_with(CUBE, {"min": [0, 0, 0], "max": [20, 20, 22]})))

# The builder's marching orders differ by DIRECTION, not only by degree. It
# read the under-wording on an over part for as long as one tolerance covered
# both — "carry on if the missing size is a feature still ahead of you", said
# to a builder whose part is already too big.
big = pipeline._envelope_check(
    ctx_with(DECLARED, {"min": [0, 0, 0], "max": [115, 85, 108]}), "builder")
check("an oversize builder is told it will NOT clear itself",
      "DOES NOT CLEAR ITSELF" in big)
check("  ...and is NOT told an unbuilt feature explains it",
      "still to come" not in big)
check("  ...but is told the scratch-body case is the innocent one",
      "scratch body" in big)
check("  ...and with no hinge in the plan, nothing is said about one",
      "hinge" not in big)
# 20261002_071405: a correct hinge was trimmed off two steps after it was
# built, because the plan's envelope was the box alone and this paragraph told
# the builder something was too big.
hinged = ctx_with({"width": 80, "depth": 60, "height": 45},
                  {"min": [-40, -30, 0], "max": [40, 37.8, 46.7]})
hinged.plan["steps"] = [
    "1. [extrude_rectangle] the box -> solid 'Box'",
    "2. [hinge] Hinge 'Box' and 'Lid' on the back edge, pin 3 mm"]
told = pipeline._envelope_check(hinged, "builder")
check("a plan with a [hinge] is told its knuckles are the innocent overshoot",
      "DOES NOT CLEAR ITSELF" in told and "PLAN'S [hinge]" in told
      and "Do NOT trim" in told, told[-400:])
hinged.plan["steps"] = ["1. [joint] revolute, at the axis the [hinge] "
                        "action printed"]
check("  ...read off the action a step RUNS or names, and a plan with no "
      "hinge marker at all gets no such excuse",
      "PLAN'S [hinge]" in pipeline._envelope_check(hinged, "builder")
      and "PLAN'S [hinge]" not in big)
short = pipeline._envelope_check(
    ctx_with(DECLARED, {"min": [0, 0, 0], "max": [84, 85, 95]}), "builder")
check("a short builder still gets the unbuilt-feature reading",
      "still to come" in short and "DOES NOT CLEAR ITSELF" not in short)
check("the reviewer is told an overshoot has no such excuse",
      "cannot be excused" in pipeline._envelope_check(
          ctx_with(DECLARED, {"min": [0, 0, 0], "max": [115, 85, 108]}),
          "reviewer"))
# A gross overshoot is still a scale error first — that branch names the unit
# mistake, which is the more useful reading at a factor of four.
check("a gross overshoot still takes the scale-error branch",
      "factor of several" in pipeline._envelope_check(
          ctx_with(DECLARED, {"min": [0, 0, 0], "max": [115, 85, 400]}),
          "builder"))

section("the envelope check degrades rather than breaks")
check("no envelope declared → silent", pipeline._envelope_check(
    ctx_with(None, GOOD_BOX)) == "")
check("a body with no bounding box → silent, not a crash",
      pipeline._envelope_check(ctx_with(DECLARED, None)) == "")
mixed = pipeline.PipelineContext(brief="x")
mixed.plan = {"design_intent": {"envelope_mm": DECLARED}}
mixed.state = {"bodies": [{"name": "NoBox"},
                          {"name": "MugBody", "bounding_box_mm": GOOD_BOX}]}
check("one measurable body among unmeasurable ones is still used",
      "Within tolerance" in pipeline._envelope_check(mixed))
empty = pipeline.PipelineContext(brief="x")
empty.plan = {"design_intent": {"envelope_mm": DECLARED}}
check("no state at all → silent", pipeline._envelope_check(empty) == "")

# A body with NO EXTENT on an axis. The `boxed` filter above already exists so
# an unmeasurable body cannot take the run down from inside a block that is
# only ever advisory — and the same arithmetic then divided by the measurement
# on its other side, so a zero-extent axis raised ZeroDivisionError mid-review.
# A surface body is the ordinary way to get one: the add-in serialises every
# bRepBody, not only the solids, and reports `bbox_fill: None` for exactly this
# reason.
for label, box in [
    ("a flat surface body", {"min": [0, 0, 0], "max": [115, 85, 0]}),
    ("a body with no extent at all", {"min": [0, 0, 0], "max": [0, 0, 0]}),
]:
    for audience in ("reviewer", "builder"):
        try:
            degenerate = pipeline._envelope_check(ctx_with(DECLARED, box), audience)
        except Exception as exc:  # noqa: BLE001 — the bug being pinned
            degenerate = f"RAISED {type(exc).__name__}"
        check(f"{label} is reported to the {audience}, not raised",
              "OFF by" in degenerate,
              degenerate.strip().splitlines()[-1][:70] if degenerate else "(silent)")
# ...and it lands on the branch that stops the build, since no unbuilt feature
# explains an axis of zero.
flat_builder = pipeline._envelope_check(
    ctx_with(DECLARED, {"min": [0, 0, 0], "max": [115, 85, 0]}), "builder")
check("  ...as a scale error the builder must fix now",
      "factor of several" in flat_builder)
# The ordinary cases must grade exactly as before — this is a guard against
# "fixed the crash, changed the verdicts".
check("a half-size part is still OFF but not a scale error",
      "OFF by" in (h := pipeline._envelope_check(
          ctx_with(DECLARED, {"min": [0, 0, 0], "max": [57.5, 42.5, 47.5]}),
          "builder")) and "factor of several" not in h)
check("a tenth-size part is still a scale error",
      "factor of several" in pipeline._envelope_check(
          ctx_with(DECLARED, {"min": [0, 0, 0], "max": [11.5, 8.5, 9.5]}),
          "builder"))
partial = pipeline._envelope_check(
    ctx_with({"height": 95}, GOOD_BOX))
check("a partly declared envelope still reports the rest",
      "none declared" in partial and "declared 95 mm" in partial)

check("the reviewers receive the measurement",
      "_envelope_check(ctx)" in (ROOT / "pipeline.py").read_text())

section("D3 UNUSABLE — is the handle a loop or a slab?")
# A swept loop and a slab against the side are one joined body either way, with
# the same body count, a sensible bounding box and a similar volume. Only
# topology separates them, so the count has to reach the reviewer.
slab = state_text([body("MugBody", through_holes=0)])
check("a part with no hole through it says so", "0 hole(s) through it" in slab)
check("  ...and spells out what that means for a handle",
      "SLAB, not a loop" in slab)
check("a genuine loop reads differently",
      "1 hole(s) through it" in state_text([body("MugBody", through_holes=1)]))
check("unreadable topology is not printed as zero",
      "hole(s) through it" not in state_text([body("Odd", through_holes=None)]))

section("D7 INCOHERENT — are the radii comparable?")
# The timeline says a FilletFeature EXISTS; only this says how big, which is
# the whole of "do these form one family".
radii = state_text([body("MugBody")], FULL_BUILD, fillet_radii_mm=[0.5, 2.0, 2.0])
check("the radii are listed", "Fillet radii: R0.5, R2" in radii)
check("  ...de-duplicated, so a family reads as one",
      radii.count("R2") == 1)
check("an add-in that cannot read them prints nothing rather than 'none'",
      "Fillet radii" not in state_text([body("MugBody")], FULL_BUILD,
                                       fillet_radii_mm=None))

section("D8 UNMAKEABLE — the overhang half, at least")
steep = state_text([body("MugBody", max_overhang_deg=62.5)])
check("the worst overhang is reported", "worst overhang 62.5°" in steep)
check("  ...against the rule, so the number means something",
      "needs support to print" in steep)
check("an overhang inside the rule is reported without the warning",
      "needs support" not in state_text([body("MugBody", max_overhang_deg=20.0)]))
# The half that is still genuinely absent. Asserting the limit (rather than
# `check(..., True)`, which cannot fail) means adding a wall measurement will
# trip this and prompt a rubric update — which is exactly what happened to the
# radius and opening entries that used to sit here.
rich = state_text([body("MugBody")], FULL_BUILD)
check("the state still carries no wall thickness — that half is vision-only",
      "wall" not in rich.lower())

section("vision-only defects have a delivery mechanism")

PIPELINE_SRC = (ROOT / "pipeline.py").read_text()
check("the inspector is handed the review image",
      "run_stage_with_pause(\"analysisAgent\", build, image_path=render" in PIPELINE_SRC)
check("the critic is handed it too",
      "run_stage_with_pause(\"critiqueAgent\", build, image_path=render" in PIPELINE_SRC)
check("both source it from review_image(), so they get the contact sheet",
      PIPELINE_SRC.count("render = review_image(") >= 2)
check("...with the user's reference photo composited in for comparison",
      PIPELINE_SRC.count("review_image(ctx.wanted_photo())") >= 2)
check("the reviewer is told when it is judging from state alone",
      "no render available" in PIPELINE_SRC)

raise SystemExit(report(min_checks=72))
