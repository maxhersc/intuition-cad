"""The one-line result of a run says what was accepted unfinished.

20261008_144235: the geometry build stalled after a base and four loose bosses,
the review loop ended unpassed, and the user accepted it. The run's summary,
which is what the app shows as the result, was still

    Built Fully enclosed case for Raspberry Pi 5 with screw-on lid in ABS Plastic.

— because the part's NAME comes from the requirements, and nothing connected
the summary to how the review ended. There was no lid.

The sentence still opens the way it always did, so nothing that reads it
changes; what follows names the phase that was accepted unfinished and the
first thing the review had against it.
"""

from _harness import check, report, section

import pipeline


def _with(ctx, record, phase="geometry"):
    ctx.unpassed[phase] = record
    return ctx


def ctx_with(part="a mug", material="ABS Plastic", bodies=1):
    ctx = pipeline.PipelineContext(brief="x")
    ctx.requirements = {"part": part}
    ctx.materials_plan = {"material": material}
    ctx.state = {"bodies": [{"name": f"B{i}"} for i in range(bodies)]}
    return ctx


section("a clean run reads exactly as it always did")
check("no review left open: the old sentence, unchanged",
      pipeline._finish_summary(ctx_with()) ==
      "Built a mug in ABS Plastic. 1 body(ies) in the design.")
check("  ...a run with no requirements or plan still produces one",
      pipeline._finish_summary(pipeline.PipelineContext(brief="x")) ==
      "Built the part in unspecified. 0 body(ies) in the design.")

section("a review accepted unpassed is said so")
ctx = ctx_with(part="Fully enclosed case for Raspberry Pi 5 with screw-on lid",
               bodies=5)
ctx.unpassed["geometry"] = {
    "issues": ["Compliance: Missing lid. The design intent specifies a "
               "screw-on lid, but no lid body is present.",
               "Compliance: Missing port cutout (slot) on the front face."],
    "reason": "The geometry build was stopped early: 5 scripts in a row failed"}
text = pipeline._finish_summary(ctx)
check("it still opens with the sentence readers expect",
      text.startswith("Built Fully enclosed case for Raspberry Pi 5 with "
                      "screw-on lid in ABS Plastic. 5 body(ies)"), text)
check("  ...and names the phase that did not pass",
      "geometry review did not pass" in text and "may be unfinished" in text,
      text)
check("  ...with how many objections and the first of them",
      "2 open issue(s)" in text and "Missing lid" in text, text)
check("  ...and an issue list that is empty falls back to the reason",
      "stopped early" in pipeline._finish_summary(_with(ctx_with(), {
          "issues": [], "reason": "The geometry build was stopped early: x"})),
      "")
check("a long objection is clipped, not pasted whole",
      len(pipeline._finish_summary(_with(ctx_with(), {
          "issues": ["word " * 400], "reason": ""}))) < 600)
check("a phase that passed adds nothing",
      "did not pass" not in pipeline._finish_summary(ctx_with()))

section("the review loop records it when it ends unpassed")
# Driven through the real build_and_review: a stalled build, a failing review,
# and a user who answers "accept". Everything else it touches is stubbed.
events = []
pipeline.set_event_sink(events.append)
pipeline.raise_if_cancelled = lambda: None
pipeline.run_builder = lambda *a, **k: pipeline.BuildOutcome(
    phase="geometry", ended="stalled", steps_used=18, scripts_run=16,
    failures=5, stall_reason="5 scripts in a row failed with nothing built")
pipeline.stage_analysis = lambda *a, **k: {
    "pass": False, "issues": ["Compliance: Missing lid."]}
pipeline.stage_critique = lambda *a, **k: []
pipeline._rebuild_warranted = lambda *a, **k: True
pipeline._escalate_cap = lambda *a, **k: "accept"
pipeline._prefetch_materials_plan = lambda *a, **k: None
real = ctx_with(part="a case", bodies=5)
pipeline.build_and_review("geometryAgent", real, "geometry",
                          lambda *a, **k: None)
rec = real.unpassed.get("geometry")
check("an unpassed, accepted review is recorded against its phase",
      rec is not None, real.unpassed)
check("  ...with the objections the review made",
      rec and rec["issues"] == ["Compliance: Missing lid."], rec)
check("  ...and why the loop stopped",
      rec and "stopped early" in rec["reason"], rec)
check("  ...and the summary built from it says so",
      "geometry review did not pass" in pipeline._finish_summary(real),
      pipeline._finish_summary(real))

passing = ctx_with()
pipeline.stage_analysis = lambda *a, **k: {"pass": True, "issues": []}
pipeline.run_builder = lambda *a, **k: pipeline.BuildOutcome(
    phase="geometry", ended="done", steps_used=4, scripts_run=4)
pipeline.build_and_review("geometryAgent", passing, "geometry",
                          lambda *a, **k: None)
check("a review that passes records nothing",
      not passing.unpassed, passing.unpassed)

raise SystemExit(report(min_checks=13))
