"""Stage entry points: a run started part-way, with an instruction.

Everything here drives the REAL `run_from` with only the model and the Fusion
bridge faked, and asserts on what actually happened — which agents were
called, which scripts reached Fusion, what the prompts carried and what the
ledger and the session recorded — because every check written against the
helpers alone passes with a call site deleted (the trap CLAUDE.md records for
the settled-row chip at `_settle`).

The four properties that make an entry safe:
  * a refused entry runs NOTHING (no run directory, no Fusion request);
  * every entry that builds opens a fresh document, and the two that act on
    the part as it stands never do;
  * a plan written this run, or changed since the gate last ran, is GATED
    before it is built;
  * the instruction reaches the stage it was meant for under its own heading,
    and the ledger row says where the run started and what it was told.
"""

import json
from pathlib import Path

from _harness import check, report, section

import ledger
import llm
import pipeline
import session as S

LOGS = Path(llm.LOG_DIR)

STATE = {
    "design_name": "T",
    "bodies": [{"name": "MugBody", "volume_cm3": 90.0, "is_solid": True,
                "face_count": 12, "edge_count": 20, "bbox_fill": 0.31,
                "base_footprint_mm2": 2827.4,
                "bounding_box_mm": {"min": [-42, -42, 0], "max": [42, 42, 95]}}],
    "sketches": [],
    "parameters": [{"name": "body_height", "value_mm": 95.0, "expression": "95 mm"}],
    "timeline": [{"index": i, "name": n, "entity_type": e} for i, (n, e) in enumerate(
        [("P", "Sketch"), ("R", "RevolveFeature"), ("S", "ShellFeature"),
         ("F", "FilletFeature"), ("C", "ChamferFeature")])],
}
SPEC = {"part": "mug", "process": "3d_print", "dimensions_mm": {"height": 95},
        "features": []}
PLAN = {"thought": "p", "tool": "plan",
        "design_intent": {"archetype": "Mug", "stance": "upright",
                          "key_move": "one revolve", "finishing": "R2 rim",
                          "signature": "A rim rolled to R2.",
                          "function": {"mode": "none", "holds": "none"},
                          "envelope_mm": {"width": 85, "depth": 85, "height": 95}},
        "parameters": [{"name": "body_height", "value_mm": 95, "description": "H"}],
        "steps": ["1. revolve", "2. shell", "3. fillet R2 / chamfer base"]}
PLAN_TALL = json.loads(json.dumps(PLAN))
PLAN_TALL["parameters"][0]["value_mm"] = 115
DECISIONS = {
    "requirementsAgent": [{"thought": "s", "tool": "requirements", "spec": SPEC}],
    "designPlannerAgent": [PLAN_TALL],
    "designReviewAgent": [{"thought": "ok", "tool": "verdict", "pass": True, "issues": []}],
    "geometryAgent": [{"thought": "b", "tool": "run_action", "action": "user_parameters", "args": {"names": "w", "values_mm": "10"}},
                      {"thought": "d", "tool": "done", "summary": "built"}],
    "analysisAgent": [{"thought": "ok", "tool": "verdict", "pass": True, "issues": []}],
    "critiqueAgent": [{"thought": "x", "tool": "proposals", "proposals": ["x"]}],
    "materialsPlanningAgent": [{"thought": "m", "tool": "materials_plan",
                                "material": "PETG", "process": "3d_print"}],
}
CURSOR = {k: 0 for k in DECISIONS}
PROMPTS: dict[str, list[str]] = {}
CALLS: list[str] = []
SCRIPTS: list[str] = []


def fake_decision(agent, prompt, image_path=None, status=None):
    PROMPTS.setdefault(agent, []).append(prompt)
    CALLS.append(agent)
    i = CURSOR[agent]
    CURSOR[agent] = min(i + 1, len(DECISIONS[agent]) - 1)
    return pipeline.parse_agent_output(json.dumps(DECISIONS[agent][i]), agent)


def fake_script(script):
    SCRIPTS.append(script)
    return {"status": "success", "stdout": "ok", "error": None,
            "render_updated": False,
            "state": {**STATE, "timeline": STATE["timeline"] + [{"name": "X"}]}}


pipeline.get_agent_decision = fake_decision
pipeline.ensure_fusion_ready = lambda: None
pipeline.get_fusion_state = lambda *a, **k: {"state": STATE}
pipeline.run_script_in_fusion = fake_script
# A new design is a `new_document` request to the kernel, not a script: stub
# the bridge so no real kernel is started, and record what was asked.
REQUESTS: list[str] = []
llm.send_request_to_fusion = lambda kind, *a, **k: REQUESTS.append(kind) or {
    "status": "success", "state": {}}
EVENTS: list[dict] = []
pipeline.emit = lambda kind, **kw: EVENTS.append({"kind": kind, **kw})
pipeline.ask_user = lambda q: "accept"
pipeline.review_image = lambda *a, **k: None


def reset():
    for k in CURSOR:
        CURSOR[k] = 0
    PROMPTS.clear()
    CALLS.clear()
    SCRIPTS.clear()
    REQUESTS.clear()
    EVENTS.clear()


def built_session(sid: str) -> S.DesignSession:
    """A session holding a finished, gated mug — what a full run leaves."""
    reset()
    sess = pipeline.get_session(sid)
    DECISIONS["designPlannerAgent"] = [PLAN]
    pipeline.run_pipeline("a mug", session=sess)
    DECISIONS["designPlannerAgent"] = [PLAN_TALL]
    reset()
    return sess


def fresh_document_sent() -> bool:
    return "new_document" in REQUESTS


def run_dirs() -> set:
    return {p.name for p in LOGS.iterdir() if p.is_dir()}


# ═══════════════════════════════════════════════════════════════════════════
section("entry_refusal: the harness's prerequisites, not the prompt's")

empty = S.DesignSession(id="e")
spec_only = S.DesignSession(id="s", brief="a mug", requirements=SPEC)
planned = S.DesignSession(id="p", brief="a mug", requirements=SPEC,
                          plan={k: PLAN[k] for k in ("design_intent", "parameters", "steps")})
built = S.DesignSession(id="b", brief="a mug", requirements=SPEC, plan=planned.plan,
                        snapshot=S.snapshot(STATE), sync=S.MATCH)
R = pipeline.entry_refusal
check("an unknown stage is refused", "no stage called" in R(empty, "nonsense"))
check("an unknown stop is refused", R(built, "plan", stop="materials"))
check("a lookup needs a question", R(empty, "research"))
check("  and runs with one on an empty session", R(empty, "research", "Pi 5 size?") == "")
check("requirements with no design and no instruction is refused",
      R(empty, "requirements"))
check("  but runs with an instruction to start from", R(empty, "requirements", "a mug") == "")
check("plan needs a spec", "no spec" in R(empty, "plan"))
check("  and runs with one", R(spec_only, "plan") == "")
check("geometry needs a plan", "no plan" in R(spec_only, "geometry"))
check("  and runs with one", R(planned, "geometry") == "")
check("review needs something built", "nothing has been built" in R(planned, "review"))
check("  and runs on the session's own document", R(built, "review") == "")
check("materials needs a spec", R(S.DesignSession(id="x", snapshot=built.snapshot,
                                                  sync=S.MATCH), "materials"))
for kind in (S.FOREIGN, S.UNKNOWN):
    other = S.DesignSession(**{**built.to_dict(), "sync": kind, "sync_detail": "elsewhere"})
    check(f"review is refused when the document is {kind}",
          "not this design" in R(other, "review"))
    check(f"  materials too ({kind})", "not this design" in R(other, "materials"))
    check(f"  but a rebuild is not — it opens its own document ({kind})",
          R(other, "geometry") == "")
div = S.DesignSession(**{**built.to_dict(), "sync": S.DIVERGED,
                         "sync_detail": "bodies added: Knob"})
for start in ("requirements", "plan", "geometry"):
    check(f"a hand-edited document refuses {start}",
          "changed by hand" in R(div, start) and "Knob" in R(div, start))
check("  until the user agrees to discard the changes",
      R(div, "geometry", discard_changes=True) == "")
check("  and review still runs on it — it changes nothing", R(div, "review") == "")

section("a refused entry runs nothing at all")
reset()
before = run_dirs()
try:
    pipeline.run_from(S.DesignSession(id="nothing"), "geometry", "thicker")
    check("the refusal raised", False)
except pipeline.EntryRefused as exc:
    check("it raises EntryRefused naming what is missing", "no plan" in str(exc))
check("  no run directory was created", run_dirs() == before)
check("  no script reached Fusion", not SCRIPTS)
check("  no agent was called", not CALLS)
check("EntryRefused is a PipelineError, so front ends already handle it",
      issubclass(pipeline.EntryRefused, pipeline.PipelineError))


# ═══════════════════════════════════════════════════════════════════════════
section("replan: the instruction reaches the planner under its own heading")

sess = built_session("replan")
gated_before = sess.gated
rows_before = len(ledger.read(LOGS))
summary = pipeline.run_from(sess, "plan", "make it 115 tall",
                            user_words="make the mug 115 mm tall please")
plan_prompt = PROMPTS["designPlannerAgent"][0]
check("the planner was told the change",
      "THE USER ASKED FOR THIS CHANGE TO THE PLAN" in plan_prompt
      and "make it 115 tall" in plan_prompt)
check("  with the user's own words beside the paraphrase",
      "make the mug 115 mm tall please" in plan_prompt)
check("  and the plan it applies to", "THE CURRENT PLAN" in plan_prompt
      and '"value_mm": 95' in plan_prompt)
check("  never under the gate's rejection heading",
      "DESIGN REVIEW REJECTED" not in plan_prompt)
check("the new plan was GATED before the build",
      "designReviewAgent" in CALLS
      and CALLS.index("designReviewAgent") < CALLS.index("geometryAgent"))
check("the build ran in a fresh document", fresh_document_sent())
check("the materials chosen before were re-applied, not re-chosen",
      "materialsPlanningAgent" not in CALLS
      and any("set_material" in s and "PETG" in s for s in SCRIPTS))
check("the session holds the new plan", sess.plan["parameters"][0]["value_mm"] == 115)
check("  and the gate's record moved with it", sess.gated != gated_before
      and sess.gated == pipeline._plan_substance(sess.plan))
rows = ledger.read(LOGS)
check("one ledger row was added", len(rows) == rows_before + 1)
check("  it records where the run started", rows[-1].entry == "plan")
check("  and what it was told", rows[-1].instruction == "make it 115 tall")
summary_txt = (LOGS / sess.last_run / "summary.txt").read_text()
check("summary.txt says so too", "entered at: plan" in summary_txt
      and "instruction: make it 115 tall" in summary_txt)
start_events = [e for e in EVENTS if e["kind"] == "pipeline_start"]
check("the front end is told the entry", start_events and start_events[0].get("entry") == "plan")

section("replan, stopping at the gate: nothing is built and no tab is opened")
sess = built_session("replan-stop")
pipeline.run_from(sess, "plan", "a wider foot", stop="design gate")
check("the plan was written and gated",
      "designPlannerAgent" in CALLS and "designReviewAgent" in CALLS)
check("  nothing was built", "geometryAgent" not in CALLS)
check("  no fresh document was opened", not fresh_document_sent())
check("  and the ledger row still says where it started",
      ledger.read(LOGS)[-1].entry == "plan")


# ═══════════════════════════════════════════════════════════════════════════
section("rebuild: a gated plan goes straight to the builder, with the guidance")

sess = built_session("rebuild")
pipeline.run_from(sess, "geometry", "the handle is too thin, make it 12 mm",
                  user_words="handle feels flimsy")
check("the gated plan was not re-gated", "designReviewAgent" not in CALLS)
builder_prompt = PROMPTS["geometryAgent"][0]
check("the builder's FIRST prompt carries the instruction",
      "User guidance: the handle is too thin, make it 12 mm" in builder_prompt)
check("  and the user's own words", "handle feels flimsy" in builder_prompt)
check("it built in a fresh document", fresh_document_sent())
check("the ledger row records the geometry entry",
      ledger.read(LOGS)[-1].entry == "geometry")

section("rebuild of a plan that changed since the gate: gated first")
sess = built_session("rebuild-changed")
sess.plan = {**sess.plan, "parameters": [{"name": "body_height", "value_mm": 120}]}
pipeline.run_from(sess, "geometry", "rebuild it")
check("a changed plan is gated before it is built",
      "designReviewAgent" in CALLS
      and CALLS.index("designReviewAgent") < CALLS.index("geometryAgent"))

section("a hand-edited document: refused, then allowed once discarded")
sess = built_session("diverged")
sess.sync, sess.sync_detail = S.DIVERGED, "bodies added: Knob"
try:
    pipeline.run_from(sess, "geometry", "rebuild it")
    check("the rebuild was refused", False)
except pipeline.EntryRefused:
    check("the rebuild was refused", not CALLS and not SCRIPTS)
pipeline.run_from(sess, "geometry", "rebuild it", discard_changes=True)
check("with discard_changes it builds", "geometryAgent" in CALLS)
check("  and a rebuild clears the flag", sess.sync == S.MATCH)


# ═══════════════════════════════════════════════════════════════════════════
section("review and materials act on the part as it stands")

sess = built_session("review")
sess.sync, sess.sync_detail = S.DIVERGED, "bodies added: Knob"
summary = pipeline.run_from(sess, "review")
check("review calls the inspector and nothing else",
      CALLS == ["analysisAgent"], CALLS)
check("  it never opens a fresh document", not fresh_document_sent())
check("  its summary says what it found", summary.startswith("Reviewed the part"))
check("  and a hand-made change stays flagged — review replaced nothing",
      sess.sync == S.DIVERGED)

sess = built_session("materials")
pipeline.run_from(sess, "materials", "make it glossy black PETG")
mp = PROMPTS["materialsPlanningAgent"][0]
check("materials was told the change",
      "THE USER ASKED FOR THIS CHANGE TO THE MATERIALS PLAN" in mp
      and "glossy black PETG" in mp)
check("  and it stayed on the open document", not fresh_document_sent())
check("  no geometry was built", "geometryAgent" not in CALLS)


# ═══════════════════════════════════════════════════════════════════════════
section("requirements: the change applies to the current spec, then flows on")

sess = built_session("respec")
pipeline.run_from(sess, "requirements", "it should hold 400 ml")
rp = PROMPTS["requirementsAgent"][0]
check("the requirements agent sees the current spec and the change",
      "THE CURRENT SPEC" in rp and "hold 400 ml" in rp)
check("  then the plan is rewritten and gated and built",
      CALLS.index("designPlannerAgent") < CALLS.index("designReviewAgent")
      < CALLS.index("geometryAgent"))
check("  the planner writes FROM the new spec, not a change to the old plan",
      "THE USER ASKED FOR THIS CHANGE TO THE PLAN"
      not in PROMPTS["designPlannerAgent"][0])
check("  and a new spec may mean a new material", "materialsPlanningAgent" in CALLS)


# ═══════════════════════════════════════════════════════════════════════════
section("research on request: bounded, saved, not a pipeline run")

sess = built_session("lookup")
sess.sync, sess.sync_detail = S.DIVERGED, "timeline +1 feature(s)"
asked = []
real_requested = pipeline.stage_requested_research
pipeline.stage_requested_research = lambda ctx, q, log=None: asked.append(q) or "VERIFIED: 85 mm"
rows_before = len(ledger.read(LOGS))
try:
    outcome = pipeline.run_from(sess, "research", "how wide is a Pi 5?")
finally:
    pipeline.stage_requested_research = real_requested
check("the question reached the research stage", asked == ["how wide is a Pi 5?"])
check("  the outcome comes back", outcome == "VERIFIED: 85 mm")
check("  it is recorded on the session",
      ["how wide is a Pi 5?", "VERIFIED: 85 mm"] in sess.research_requests)
check("  and saved", (LOGS / sess.last_run / "context.json").exists())
check("  a lookup is not a run: no ledger row", len(ledger.read(LOGS)) == rows_before)
check("  touches no Fusion", not SCRIPTS)
check("  and does not clear a hand-made change", sess.sync == S.DIVERGED)

section("a full run records its entry too")
reset()
pipeline.run_pipeline("a mug", session=pipeline.get_session("full"))
check("run_pipeline's row says it started at the first stage",
      ledger.read(LOGS)[-1].entry == "research")

raise SystemExit(report(min_checks=70))
