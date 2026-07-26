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
      "fills 78%" in solid and "fills 31%" in shelled)
cone = state_text([body("MugBody", bbox_fill=0.26, base_footprint_mm2=0.0)])
check("a cone's fill ratio is visible", "fills 26%" in cone)

section("D5 DISJOINT — separate bodies that should be one")
two = state_text([body("MugBody"), body("Handle", volume_cm3=8.0)])
check("body count is visible", "Bodies (2)" in two)
check("each body is named", "MugBody" in two and "Handle" in two)

section("D6 WRONG STANCE — can it stand, and which way is up?")
check("no flat base is called out explicitly",
      "NO FLAT BASE" in state_text([body("Cone", base_footprint_mm2=0.0)]))
lying = state_text([body("MugBody",
                         bounding_box_mm={"min": [0, 0, 0], "max": [95, 85, 85]})])
check("a part lying down is readable from the bounding box",
      "95.0×85.0×85.0" in lying)
check("unmeasurable footprint is NOT reported as zero",
      "NO FLAT BASE" not in state_text([body("Odd", base_footprint_mm2=None)]))

section("D9 OFF-PROPORTION — dimensions against the family")
check("all three dimensions are shown", "84.0×84.0×95.0" in state_text([body()]))

section("vision-only defects have a delivery mechanism")
# D3 (unusable grip), D7 (unrelated radii) and D8 (unmakeable walls) cannot be
# seen in the state — no field carries a clear opening, a per-feature radius or
# a wall thickness. That is a real limit, not an oversight, so what has to hold
# is that the render actually reaches the reviewers and that they are told when
# it did not. Asserting the limit itself (rather than `check(..., True)`, which
# cannot fail) means adding such a field will trip this and prompt a rubric
# update.
rich = state_text([body("MugBody")], FULL_BUILD)
for absent, what in [("opening", "a grip's clear opening"),
                     ("radius", "a per-feature fillet radius"),
                     ("wall", "wall thickness")]:
    check(f"the state carries no {what} — still vision-only",
          absent not in rich.lower())

PIPELINE_SRC = (ROOT / "pipeline.py").read_text()
check("the inspector is handed the review image",
      "run_stage_with_pause(\"analysisAgent\", build, image_path=render" in PIPELINE_SRC)
check("the critic is handed it too",
      "run_stage_with_pause(\"critiqueAgent\", build, image_path=render" in PIPELINE_SRC)
check("both source it from review_image(), so they get the contact sheet",
      PIPELINE_SRC.count("render = review_image(") >= 2)
check("...with the user's reference photo composited in for comparison",
      PIPELINE_SRC.count("review_image(ctx.ref_photo())") >= 2)
check("the reviewer is told when it is judging from state alone",
      "no render available" in PIPELINE_SRC)

raise SystemExit(report(min_checks=18))
