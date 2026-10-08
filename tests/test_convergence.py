"""Redesign loops must END: they used to run to their caps on a reviewer's whim.

Every loop that sends a design back is driven by a reviewer's objections, and
nothing compared one round's with the last round's. `20261002_145745` is the
record — six reviews, six rejections, eleven different objections, none
repeated, and a bounce that re-ran the whole gate. Three mechanisms close it,
and each is driven through its REAL call site here, because every unit check on
a helper passes with the call deleted (the miss CLAUDE.md records for the
settled-row chip at `_settle`):

  * `stage_design_gate`: after the first review, an objection that is neither
    the reviewer's own earlier one nor a measurement is reported, not acted on;
  * the run-wide replan budget, and the arithmetic-only gate after a bounce;
  * `build_and_review`: the same rule for the inspector after a rebuild, and a
    stop for an issue that survived two rebuilds.
"""

import json
import tempfile
from pathlib import Path

from _harness import check, report, section

import convergence
import design_checks
import llm
import pipeline

# ═══════════════════════════════════════════════════════════════════════════
section("the matcher: a repeat is a repeat in other words, and only then")

A = "The handle opening is under the 45 mm needed for two fingers."
check("the same sentence matches", convergence.same_objection(A, A))
check("a paraphrase of it matches",
      convergence.same_objection(
          A, "Handle opening of 35 mm is still too small for two fingers."))
check("one objection with a clause added matches",
      convergence.same_objection(A, A + " Widen the arc to fix it."))
check("a different objection does not",
      not convergence.same_objection(
          A, "The foot ring is too shallow to keep the base from rocking."))
check("two different objections sharing one number do not",
      not convergence.same_objection(
          "Wall thickness 2 mm is below the printable floor of the process.",
          "Lid lip clearance 2 mm leaves the lid loose on the base."))
check("a text too short to match on is compared exactly, not fuzzily",
      convergence.same_objection("No shell.", "no  shell.")
      and not convergence.same_objection("No shell.", "No lid."))
check("an empty text matches only an empty one",
      convergence.same_objection("", "") and not convergence.same_objection("", A))
check("flute / fluted / flutes are one word",
      convergence.same_objection("flutes are too shallow to read as flutes",
                                 "the fluted band is too shallow"))
check("fresh() and repeated() partition a list",
      convergence.repeated([A, "unrelated foot ring wobble problem"], [A]) == [A]
      and convergence.fresh([A, "unrelated foot ring wobble problem"], [A])
      == ["unrelated foot ring wobble problem"])

HIST_X = "The lid does not sit flat on the box rim at the front edge."
check("recurring: needs a full window of earlier rounds",
      convergence.recurring([HIST_X], [[HIST_X]], 2) == [])
check("recurring: present in each of the last two rounds",
      convergence.recurring([HIST_X], [[HIST_X], [HIST_X]], 2) == [HIST_X])
check("recurring: absent from one of them is progress",
      convergence.recurring([HIST_X], [[HIST_X], ["something else entirely here"]],
                            2) == [])
check("recurring: only the window counts, not older rounds",
      convergence.recurring([HIST_X], [[HIST_X], ["other thing about wall"],
                                       [HIST_X]], 2) == [])

# ═══════════════════════════════════════════════════════════════════════════
# Scaffolding shared by the loop tests.

PLAN = {"thought": "p", "tool": "plan",
        "design_intent": {"archetype": "Mug",
                          "stance": "stands on XY, H95 x Ø85 (H/Ø 1.12)",
                          "key_move": "one continuous revolved taper",
                          "signature": "The rim is rolled to R2 so it drinks clean.",
                          "function": {"mode": "none", "holds": "none"},
                          "finishing": "R2 rim, 0.5x45 chamfer on the base",
                          "envelope_mm": {"width": 115, "depth": 85, "height": 95}},
        "parameters": [{"name": "handle_opening", "value_mm": 35,
                        "description": "clear opening"}],
        "steps": ["1. params", "2. revolve the half-profile", "3. shell it",
                  "4. sweep the handle joined to the body",
                  "5. fillet R2 and chamfer the base"]}


def vary(n, base=None):
    out = json.loads(json.dumps(base or PLAN))
    out["parameters"].append({"name": f"aux{n}", "value_mm": n,
                              "description": "filler"})
    return out


CALLS: list[str] = []
SCRIPT: dict[str, list] = {}
EVENTS: list[tuple] = []


def fake_decision(agent, prompt, image_path=None, status=None):
    reply = SCRIPT[agent][min(CALLS.count(agent), len(SCRIPT[agent]) - 1)]
    CALLS.append(agent)
    return pipeline.parse_agent_output(json.dumps(reply), agent)


def verdict(*issues, ok=False):
    return {"thought": "v", "tool": "verdict", "pass": ok, "issues": list(issues)}


pipeline.get_agent_decision = fake_decision
pipeline.emit = lambda kind, **kw: EVENTS.append((kind, kw))
pipeline.ask_user = lambda q: "accept"


def new_ctx():
    c = pipeline.PipelineContext(brief="mug")
    c.requirements = {"part": "mug"}
    c.plan = {k: PLAN[k] for k in ("design_intent", "parameters", "steps")}
    return c


def gate(c, light=False):
    CALLS.clear()
    EVENTS.clear()
    return pipeline.stage_design_gate(c, lambda *a, **k: None, light=light)


def notes():
    return " | ".join(kw.get("text", "") for k, kw in EVENTS if k == "note")


OBJ_A = "The handle opening is under the 45 mm needed for two fingers."
OBJ_B = "The foot recess is too shallow, so the base will rock on a wet counter."
OBJ_B2 = "The base plate corners carry a zigzag texture nobody requested."

# ═══════════════════════════════════════════════════════════════════════════
section("the design gate: a NEW opinion in a later round is not acted on")

SCRIPT.update({"designPlannerAgent": [vary(1), vary(2), vary(3)],
               "designReviewAgent": [verdict(OBJ_A), verdict(OBJ_B)]})
c = new_ctx()
out = gate(c)
check("round 1 acts on everything the reviewer said (one replan)",
      CALLS.count("designPlannerAgent") == 1,
      f"{CALLS.count('designPlannerAgent')} planner calls")
check("round 2's brand-new objection did not buy a second replan",
      CALLS.count("designReviewAgent") == 2
      and CALLS.count("designPlannerAgent") == 1)
check("  ...so the plan is approved and nothing is left over for the builder",
      out.get("pass") is True and not c.design_notes, f"{c.design_notes}")
check("  ...and the user is told it was set aside, and what it was",
      "not acted on" in notes() and "foot recess" in notes())

SCRIPT.update({"designPlannerAgent": [vary(4), vary(5), vary(6)],
               "designReviewAgent": [verdict(OBJ_A), verdict(OBJ_A),
                                     verdict(OBJ_A)]})
c = new_ctx()
gate(c)
check("an objection the reviewer REPEATS still earns its round",
      CALLS.count("designReviewAgent") == pipeline.MAX_DESIGN_REVISIONS + 1,
      f"{CALLS.count('designReviewAgent')} reviews")
check("  ...up to the gate's own cap, plus the one that folds the last review in",
      CALLS.count("designPlannerAgent") == pipeline.MAX_DESIGN_REVISIONS + 1)

# A paraphrase of the first objection is a repeat, not a new one.
SCRIPT.update({"designPlannerAgent": [vary(7), vary(8), vary(9)],
               "designReviewAgent": [
                   verdict(OBJ_A),
                   verdict("Handle opening of 35 mm is still too small for "
                           "two fingers."),
                   verdict(ok=True)]})
c = new_ctx()
gate(c)
check("a paraphrase of an unfixed objection is treated as the same objection",
      CALLS.count("designPlannerAgent") >= 2,
      f"{CALLS.count('designPlannerAgent')} planner calls")

# Round 1 mixes a repeat with a new one: the repeat is acted on, the new one is
# not, and the replan prompt says only the first.
SCRIPT.update({"designPlannerAgent": [vary(10), vary(11), vary(12)],
               "designReviewAgent": [verdict(OBJ_A),
                                     verdict(OBJ_A, OBJ_B2),
                                     verdict(ok=True)]})
PLANNER_PROMPTS: list[str] = []


def fake_recording(agent, prompt, image_path=None, status=None):
    if agent == "designPlannerAgent":
        PLANNER_PROMPTS.append(prompt)
    return fake_decision(agent, prompt, image_path, status)


pipeline.get_agent_decision = fake_recording
c = new_ctx()
gate(c)
pipeline.get_agent_decision = fake_decision
check("a repeat travels in the replan and the new one does not",
      len(PLANNER_PROMPTS) >= 2 and "45 mm needed" in PLANNER_PROMPTS[1]
      and "zigzag" not in PLANNER_PROMPTS[1],
      f"{len(PLANNER_PROMPTS)} planner prompts")

# A MEASURED finding earns a round whatever the reviewer's history is.
BAD = json.loads(json.dumps(PLAN))
BAD["design_intent"]["finishing"] = "none"
BAD["steps"] = ["1. params", "2. revolve the half-profile", "3. name the body"]
SCRIPT.update({"designPlannerAgent": [vary(13, BAD), vary(14, BAD),
                                      vary(15, BAD)],
               "designReviewAgent": [verdict(OBJ_A), verdict(ok=True),
                                     verdict(ok=True)]})
c = new_ctx()
c.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
gate(c)
check("a measured finding is acted on in every round, reviewer silent or not",
      CALLS.count("designPlannerAgent") >= 2,
      f"{CALLS.count('designPlannerAgent')} planner calls")

# ═══════════════════════════════════════════════════════════════════════════
section("the run-wide replan budget")

check("stage_plan counts a replan when it is given objections",
      (lambda: (setattr(c, "replans", 0),
                SCRIPT.update({"designPlannerAgent": [PLAN]}),
                CALLS.clear(),
                pipeline.stage_plan(c, feedback=["fix it"]),
                c.replans)[-1])() == 1)
c.replans = 0
CALLS.clear()
pipeline.stage_plan(c)
check("  ...and does not count a first plan", c.replans == 0)
CALLS.clear()
pipeline.stage_plan(c, instruction="make the handle bigger")
check("  ...nor a change the user asked for", c.replans == 0)

SCRIPT.update({"designPlannerAgent": [vary(16), vary(17), vary(18)],
               "designReviewAgent": [verdict(OBJ_A)]})
c = new_ctx()
c.replans = pipeline.MAX_RUN_REPLANS
out = gate(c)
check("a run with no replans left reviews once and asks the planner nothing",
      CALLS.count("designReviewAgent") == 1
      and CALLS.count("designPlannerAgent") == 0,
      f"{CALLS}")
check("  ...and the unresolved objection still reaches the builder",
      c.design_notes == [OBJ_A], f"{c.design_notes}")

SCRIPT.update({"designPlannerAgent": [vary(19), vary(20), vary(21)],
               "designReviewAgent": [verdict(OBJ_A)]})
c = new_ctx()
c.replans = pipeline.MAX_RUN_REPLANS - 1
gate(c)
check("a run with one replan left gets a gate with one replan, not two",
      CALLS.count("designPlannerAgent") == 1
      and CALLS.count("designReviewAgent") == 2,
      f"{CALLS}")
check("  ...and it never spends past the budget",
      c.replans <= pipeline.MAX_RUN_REPLANS, f"replans={c.replans}")

c = new_ctx()
SCRIPT.update({"designPlannerAgent": [vary(22), vary(23), vary(24)],
               "designReviewAgent": [verdict(OBJ_A)]})
gate(c)
check("a whole gate on a fresh run stays inside the run budget",
      c.replans <= pipeline.MAX_RUN_REPLANS and c.replans >= 1,
      f"replans={c.replans}")

# ═══════════════════════════════════════════════════════════════════════════
section("the gate after a bounce is arithmetic only")

SCRIPT.update({"designPlannerAgent": [vary(25)],
               "designReviewAgent": [verdict(OBJ_A)]})
c = new_ctx()
out = gate(c, light=True)
check("a clean plan after a bounce is approved with NO agent call at all",
      CALLS == [] and out["pass"] is True, f"{CALLS}")
check("  ...and the verdict is still emitted, so the front end sees it",
      any(k == "design_verdict" and kw["passed"] for k, kw in EVENTS))

c = new_ctx()
c.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
SCRIPT.update({"designPlannerAgent": [vary(26)]})
out = gate(c, light=True)
check("a plan the arithmetic blocks gets ONE replan and no reviewer",
      CALLS == ["designPlannerAgent"], f"{CALLS}")

c = new_ctx()
c.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
SCRIPT.update({"designPlannerAgent": [{k: BAD[k] for k in BAD}]})
out = gate(c, light=True)
check("  ...and if it is still blocked the findings go to the builder as notes",
      out["pass"] is False and c.design_notes
      and any("D1:" in n for n in c.design_notes), f"{c.design_notes}")

c = new_ctx()
c.plan = {k: BAD[k] for k in ("design_intent", "parameters", "steps")}
c.replans = pipeline.MAX_RUN_REPLANS
out = gate(c, light=True)
check("  ...and with no budget left it asks nobody and builds with notes",
      CALLS == [] and c.design_notes, f"{CALLS}")
check("a light gate records the plan it ran on, like the full one",
      c.gated == pipeline._plan_substance(c.plan))

# The CALL SITE: a bounce must reach the light gate. Every check above passes
# with `light=True` deleted from `_build_geometry_with_replan`.
seen_light: list[bool] = []
_saved = (pipeline.build_and_review, pipeline.stage_plan,
          pipeline.stage_design_gate, pipeline.start_in_clean_document)
rounds = {"n": 0}


def _bounce_once(agent_name, ctx, phase, log, guidance=None):
    rounds["n"] += 1
    if rounds["n"] == 1:
        out = pipeline.BuildOutcome(phase=phase, ended="unknown_action")
        out.missing_action = "emboss_text"
        return out
    return None


pipeline.build_and_review = _bounce_once
pipeline.stage_plan = lambda ctx, feedback=None, log=None: PLAN
pipeline.stage_design_gate = lambda ctx, log, light=False: (
    seen_light.append(light) or {"pass": True})
pipeline.start_in_clean_document = lambda ctx: ""
_real_refresh = pipeline.PipelineContext.refresh_state
pipeline.PipelineContext.refresh_state = lambda self: {}
try:
    pipeline._build_geometry_with_replan(new_ctx(), lambda *a, **k: None)
finally:
    (pipeline.build_and_review, pipeline.stage_plan,
     pipeline.stage_design_gate, pipeline.start_in_clean_document) = _saved
pipeline.PipelineContext.refresh_state = _real_refresh
check("a builder bounce re-gates with the arithmetic-only gate",
      seen_light == [True], f"{seen_light}")

# ═══════════════════════════════════════════════════════════════════════════
section("the review loop: a new opinion after a rebuild is not acted on")

STATE = {
    "design_name": "Test",
    "bodies": [{"name": "MugBody", "volume_cm3": 90.0, "is_solid": True,
                "face_count": 12, "edge_count": 20, "bbox_fill": 0.31,
                "base_footprint_mm2": 2827.4,
                "bounding_box_mm": {"min": [-42, -42, 0], "max": [42, 42, 95]}}],
    "sketches": [], "parameters": [],
    "timeline": [{"index": 0, "name": "BaseProfile", "entity_type": "Sketch"},
                 {"index": 1, "name": "Revolve1", "entity_type": "RevolveFeature"},
                 {"index": 2, "name": "Shell1", "entity_type": "ShellFeature"},
                 {"index": 3, "name": "Sweep1", "entity_type": "SweepFeature"},
                 {"index": 4, "name": "Fillet1", "entity_type": "FilletFeature"},
                 {"index": 5, "name": "Chamfer1", "entity_type": "ChamferFeature"}],
}
BUILT = {"n": 0}


def fake_script(script):
    BUILT["n"] += 1
    grown = STATE["timeline"] + [
        {"index": 6 + i, "name": f"Extrude{i + 1}", "entity_type": "ExtrudeFeature"}
        for i in range(BUILT["n"])]
    return {"status": "success", "stdout": "ok", "state": {**STATE, "timeline": grown},
            "error": None, "render_updated": True}


pipeline.run_script_in_fusion = fake_script
pipeline.get_fusion_state = lambda: {"state": STATE, "render_updated": False}
llm.create_run_log_dir = lambda brief: Path(tempfile.mkdtemp(prefix="conv_"))
ASKED: list[str] = []
pipeline.ask_user = lambda q: (ASKED.append(q), "accept")[1]

BUILDER = [{"thought": "b", "tool": "run_action", "action": "user_parameters",
            "args": {"names": "w", "values_mm": "10"}},
           {"thought": "d", "tool": "done", "summary": "built"}]


CRITIQUE_PROMPTS: list[str] = []


def by_agent(agent, prompt, image_path=None, status=None):
    CALLS.append(agent)
    if agent == "critiqueAgent":
        CRITIQUE_PROMPTS.append(prompt)
    if agent in pipeline.BUILDER_AGENTS:
        # run_script, then done, alternating — one script per build.
        built = sum(1 for a in CALLS if a in pipeline.BUILDER_AGENTS)
        step = BUILDER[(built - 1) % 2]
        return pipeline.parse_agent_output(json.dumps(step), agent)
    if agent == "analysisAgent":
        n = CALLS.count("analysisAgent")
        return pipeline.parse_agent_output(
            json.dumps(REVIEWS[min(n - 1, len(REVIEWS) - 1)]), agent)
    return pipeline.parse_agent_output(json.dumps(
        {"thought": "fix", "tool": "proposals", "proposals": ["Fix it."]}), agent)


def review_ctx():
    c = pipeline.PipelineContext(brief="mug")
    c.plan = {k: PLAN[k] for k in ("design_intent", "parameters", "steps")}
    c.plan["steps"] = ["1. params", "2. revolve a tapered profile", "3. shell",
                       "4. sweep handle joined", "5. fillet R2 / chamfer base"]
    c.requirements = {"part": "mug"}
    c.state = STATE
    return c


def run_review(reviews):
    global REVIEWS
    REVIEWS = reviews
    CALLS.clear()
    ASKED.clear()
    EVENTS.clear()
    BUILT["n"] = 0
    pipeline.get_agent_decision = by_agent
    # These fixtures test the CONVERGENCE logic over several rounds, so they
    # need the loop open: opinion-only issues would otherwise be accepted by
    # the rebuild gate (`_rebuild_warranted`), and the shipped cap of 2 allows
    # a single rebuild, which is too few to tell "same issue twice" apart.
    saved_gate = pipeline._rebuild_warranted
    saved_cap = pipeline.MAX_REVIEW_ITERATIONS
    pipeline._rebuild_warranted = lambda ctx, issues: True
    pipeline.MAX_REVIEW_ITERATIONS = 5
    try:
        pipeline.build_and_review("geometryAgent", review_ctx(), "geometry",
                                  lambda *a, **k: None)
    finally:
        pipeline.get_agent_decision = fake_decision
        pipeline._rebuild_warranted = saved_gate
        pipeline.MAX_REVIEW_ITERATIONS = saved_cap


REVIEWS: list = []
I1 = "The thumb rest is flat where it should be dished for the thumb."
I2 = "The foot recess is too shallow, so the base will rock on a wet counter."

run_review([verdict(I1), verdict(I2)])
check("a fresh complaint after a rebuild does not buy another rebuild",
      CALLS.count("critiqueAgent") == 1,
      f"{CALLS.count('critiqueAgent')} critiques, "
      f"{CALLS.count('analysisAgent')} reviews")
check("  ...so the loop ends without asking the user anything",
      ASKED == [], f"{ASKED}")
check("  ...and the user is told what was set aside",
      "not acted on" in notes() and "foot recess" in notes())

run_review([verdict(I1), verdict(I1)])
check("an issue the rebuild did NOT fix earns the second rebuild",
      CALLS.count("critiqueAgent") >= 2,
      f"{CALLS.count('critiqueAgent')} critiques")

run_review([verdict(I1), verdict(I1), verdict(I1), verdict(I1)])
check("an issue that survives two rebuilds is put to the user, not a third",
      CALLS.count("critiqueAgent") == 2
      and CALLS.count("analysisAgent") == 3,
      f"{CALLS.count('critiqueAgent')} critiques, "
      f"{CALLS.count('analysisAgent')} reviews")
check("  ...and the user is told which issue and why",
      len(ASKED) == 1 and "survived two rebuilds" in ASKED[0]
      and "thumb rest" in ASKED[0], ASKED[0][:200] if ASKED else "(never asked)")

# A measured finding is never set aside, and never counts as an opinion.
_real = design_checks.check_geometry
MEASURED = design_checks.Finding("D1", "MEASURED: no edge is broken", blocking=True)
design_checks.check_geometry = lambda *a, **k: [MEASURED]
try:
    run_review([verdict(), verdict()])
finally:
    design_checks.check_geometry = _real
check("a measured finding fails the part in every round, whatever else is said",
      CALLS.count("analysisAgent") >= 2 and CALLS.count("critiqueAgent") >= 1,
      f"{CALLS.count('analysisAgent')} reviews")

# A measured finding whose TEXT changes between rounds (its numbers moved) is
# new to the matcher and must still fail the part: only the harness's own
# wording is exempt from being set aside, and it is exempt by being measured.
_TEXTS = ["MEASURED: the wall is 0.3 mm, under the 0.8 mm floor.",
          "MEASURED: the handle opening is 12 mm, under the 25 mm floor.",
          "MEASURED: no edge on the rim has been broken anywhere.",
          "MEASURED: the base footprint is under the minimum stable area."]
_seen = {"n": 0}


def _changing(*a, **k):
    # The prompt builders call this too, so key the text on the review count.
    n = CALLS.count("analysisAgent")
    return [design_checks.Finding("D1", _TEXTS[min(n, len(_TEXTS) - 1)],
                                  blocking=True)]


design_checks.check_geometry = _changing
CRITIQUE_PROMPTS.clear()
try:
    run_review([verdict(), verdict(), verdict(), verdict()])
finally:
    design_checks.check_geometry = _real
check("a measured finding whose wording changed is not set aside as new",
      CALLS.count("critiqueAgent") >= 2
      and len(CRITIQUE_PROMPTS) >= 2
      and "no edge on the rim has been broken"
      in CRITIQUE_PROMPTS[1].rpartition("INSPECTOR'S ISSUES")[2],
      f"{CALLS.count('critiqueAgent')} critiques")

# The inspector approving does not outrank a measurement — the property the
# source-text check in design_coverage pins, driven rather than grepped.
design_checks.check_geometry = lambda *a, **k: [MEASURED]
try:
    run_review([verdict(ok=True), verdict(ok=True)])
finally:
    design_checks.check_geometry = _real
check("an inspector's pass is overridden by a measured finding, in any round",
      CALLS.count("analysisAgent") >= 2 and CALLS.count("critiqueAgent") >= 1,
      f"{CALLS.count('analysisAgent')} reviews")
# ...and a set-aside opinion must not turn a measured failure into a pass.
design_checks.check_geometry = lambda *a, **k: [MEASURED]
try:
    run_review([verdict(I1), verdict(I2)])
finally:
    design_checks.check_geometry = _real
check("setting aside every new opinion does not pass a part that is MEASURED wrong",
      CALLS.count("critiqueAgent") >= 2, f"{CALLS.count('critiqueAgent')} critiques")

run_review([verdict(I1), verdict(ok=True)])
check("a rebuild that fixed it still ends in a plain pass",
      CALLS.count("analysisAgent") == 2 and ASKED == [])

# The inspector is told the truth about what a re-review is.
PROMPTS_A: list[str] = []


def by_agent_recording(agent, prompt, image_path=None, status=None):
    if agent == "analysisAgent":
        PROMPTS_A.append(prompt)
    return by_agent(agent, prompt, image_path, status)


REVIEWS = [verdict(I1), verdict(ok=True)]
CALLS.clear()
BUILT["n"] = 0
pipeline.get_agent_decision = by_agent_recording
_gate, _cap = pipeline._rebuild_warranted, pipeline.MAX_REVIEW_ITERATIONS
pipeline._rebuild_warranted = lambda ctx, issues: True    # see run_review
pipeline.MAX_REVIEW_ITERATIONS = 5
try:
    pipeline.build_and_review("geometryAgent", review_ctx(), "geometry",
                              lambda *a, **k: None)
finally:
    pipeline.get_agent_decision = fake_decision
    pipeline._rebuild_warranted, pipeline.MAX_REVIEW_ITERATIONS = _gate, _cap
check("the first review is told nothing about earlier passes",
      "RE-REVIEW" not in PROMPTS_A[0])
check("a re-review is told what was raised, and that new ones are not acted on",
      "RE-REVIEW" in PROMPTS_A[1] and "thumb rest" in PROMPTS_A[1]
      and "NOT acted on" in PROMPTS_A[1])

# ═══════════════════════════════════════════════════════════════════════════
section("the run keeps a TRAIL of its loop decisions, and summary.txt prints it")
# "It kept redesigning" was only answerable by reading numbered step folders
# backwards. Driven through the real gate and the real _write_outcome: a
# helper-level check passes with either call site deleted.
SCRIPT.clear()
SCRIPT["designReviewAgent"] = [verdict(OBJ_A), verdict(OBJ_A)]
SCRIPT["designPlannerAgent"] = [{"thought": "p", "tool": "plan", **vary(1)},
                                {"thought": "p", "tool": "plan", **vary(2)}]
c = new_ctx()
gate(c)
joined = " | ".join(c.trail)
check("each gate round leaves a line", joined.count("design gate round") >= 2,
      joined)
check("each replan leaves a line", "planner called again" in joined, joined)
check("a line carries the run clock", c.trail and c.trail[0].startswith("["))
with tempfile.TemporaryDirectory() as tmp:
    run_dir = Path(tmp) / "20260101_000009"
    run_dir.mkdir()
    pipeline._write_outcome(run_dir, c, "completed")
    text = (run_dir / "summary.txt").read_text(encoding="utf-8")
check("summary.txt prints the trail", "loop trail" in text
      and "design gate round 1" in text, text[:300])
quiet = pipeline.PipelineContext(brief="x")
with tempfile.TemporaryDirectory() as tmp:
    run_dir = Path(tmp) / "20260101_000010"
    run_dir.mkdir()
    pipeline._write_outcome(run_dir, quiet, "completed")
    text = (run_dir / "summary.txt").read_text(encoding="utf-8")
check("a run with no loop decisions prints no empty heading",
      "loop trail" not in text)

raise SystemExit(report(min_checks=40))
