"""Rewind, in the real kernel: change a built part by replaying its recipe.

REWIND.md is the note and `test_rewind_edit` proves the changes themselves.
This is where they meet a document: a plate is built by the real builder loop
(the model scripted), then changed through `rewind_edit.apply` and
`pipeline.build_rewind`, and what is asserted is what the part is afterwards.

Two properties run through every case. NO MODEL IS CALLED: the stand-ins for
both model entry points raise, so a replay that reached for a model fails the
case instead of passing by luck. And A CHANGE THAT CANNOT BUILD LEAVES THE
PART EXACTLY AS IT WAS — same volume, same holes, same feature log, same plan
and recipe — which is the only thing that makes it safe to try one.

SKIPS when no kernel is installed.
"""
import json
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"

import llm  # noqa: E402
import pipeline  # noqa: E402
import rewind_edit  # noqa: E402
from _harness import install_script_builder  # noqa: E402
install_script_builder()

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-rewind-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"

KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd",
                              log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL

PLATE = {"design_intent": {"archetype": "A lid plate"},
         "parameters": [{"name": "plate_t", "value_mm": 4, "description": ""}],
         "steps": ["1. [user_parameters] plate_t.",
                   "2. [extrude_rectangle] 'Lid' 60 x 40 x plate_t.",
                   "3. [hole] 'Lid' at (20, 10), Ø3.4.",
                   "4. [chamfer_edges] 'Lid' 0.5 on the top edges."]}
BUILD = [
    {"tool": "run_actions", "actions": [
        {"action": "user_parameters", "plan_step": 1,
         "args": {"names": "plate_t", "values_mm": "4"}},
        {"action": "extrude_rectangle", "plan_step": 2,
         "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40,
                  "height_mm": "plate_t"}},
        {"action": "hole", "plan_step": 3,
         "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
                  "dia_mm": 3.4}},
        {"action": "chamfer_edges", "plan_step": 4,
         "args": {"body_name": "Lid", "distance_mm": 0.5, "where": "top"}}]},
    {"tool": "done", "summary": "the plate"}]

MODEL_CALLS: list[str] = []
LAST: dict = {}


def no_model(*args, **kwargs):
    MODEL_CALLS.append("called")
    raise AssertionError("a rewind reached for a model")


def body(state, name):
    return next((b for b in state["bodies"] if b["name"] == name), None)


def plate():
    """The plate, built from scratch by the real builder: (ctx, plan, recipe)."""
    at = {"i": 0}

    def model(prompt, image_path=None, text_model=None):
        i = min(at["i"], len(BUILD) - 1)
        at["i"] += 1
        return json.dumps({"thought": "scripted", **BUILD[i]})

    real = pipeline.call_vision_model
    pipeline.call_vision_model = model
    try:
        llm.ensure_fusion_ready()
        # A request names its design, and `session_for` below is
        # "kernel-rewind": the plate is built in that design.
        llm.use_design("kernel-rewind")
        llm.send_request_to_fusion("new_document")
        ctx = pipeline.PipelineContext(brief="a lid plate")
        ctx.requirements = {"part": "lid plate"}
        ctx.plan = json.loads(json.dumps(PLATE))
        ctx.refresh_state()
        outcome = pipeline.run_builder("geometryAgent", ctx, "geometry", None,
                                       lambda *a: None, max_steps=12)
        ctx.refresh_state()
    finally:
        pipeline.call_vision_model = real
    assert outcome.ended == "done", outcome.final_error
    LAST["outcome"] = outcome
    return ctx, json.loads(json.dumps(ctx.plan)), [dict(e) for e in ctx.recipe]


def change(ctx, plan, recipe, *changes):
    """Apply *changes* and rewind-build them, with no model reachable."""
    rewound = rewind_edit.apply(recipe, plan, list(changes))
    assert not isinstance(rewound, str), rewound
    MODEL_CALLS.clear()
    real = (pipeline.call_vision_model, pipeline.get_agent_decision)
    pipeline.call_vision_model = pipeline.get_agent_decision = no_model
    try:
        ok, why = pipeline.build_rewind(ctx, plan, recipe, rewound)
    finally:
        pipeline.call_vision_model, pipeline.get_agent_decision = real
    return ok, why, rewound


def kinds(ctx):
    return [e["entity_type"] for e in ctx.state["timeline"]]


def lid(ctx):
    return body(ctx.state, "Lid")


EMITTED: list[dict] = []
pipeline.emit = lambda kind, **kw: EMITTED.append({"kind": kind, **kw})

# ═════════════════════════════════════════════════════════════════════════════
section("A number changes one entry, and what follows it is replayed")
ctx, plan, recipe = plate()
base_volume, base_timeline = lid(ctx)["volume_cm3"], len(ctx.state["timeline"])
check("the plate is built, with one hole and a chamfer",
      lid(ctx)["through_holes"] == 1 and "ChamferFeature" in kinds(ctx), kinds(ctx))

ok, why, rewound = change(ctx, plan, recipe,
                          {"change": "number", "entry": 3, "slot": "dia_mm", "to": 6})
check("a wider hole is built", ok and why == "", why)
check("  ...with no model call", MODEL_CALLS == [])
check("  ...the plate lost material to it, and still has its one hole",
      lid(ctx)["volume_cm3"] < base_volume and lid(ctx)["through_holes"] == 1,
      (lid(ctx)["volume_cm3"], base_volume))
check("  ...the chamfer after it was replayed, so the log is as long as before",
      len(ctx.state["timeline"]) == base_timeline and "ChamferFeature" in kinds(ctx),
      (len(ctx.state["timeline"]), base_timeline))
check("  ...the recipe holds the change, under the same plan steps",
      ctx.recipe[2]["args"]["dia_mm"] == 6
      and [e["plan_step"] for e in ctx.recipe] == [1, 2, 3, 4], ctx.recipe)
check("  ...the entries before it are the ones the build recorded",
      ctx.recipe[0]["seq"] == recipe[0]["seq"] and ctx.recipe[:2] == recipe[:2])
check("  ...and every entry knows where the timeline stood before it, as it did "
      "(the parameters entry adds no feature, so two share a position)",
      [e["timeline_before"] for e in ctx.recipe]
      == [e["timeline_before"] for e in recipe] == [0, 0, 1, 2],
      ([e["timeline_before"] for e in ctx.recipe],
       [e["timeline_before"] for e in recipe]))
check("  ...the user was told what was replayed, and that no model was involved",
      any(e["kind"] == "note" and "no model call" in e.get("text", "")
          and "from entry 3 of 4" in e.get("text", "") for e in EMITTED),
      [e.get("text") for e in EMITTED if e["kind"] == "note"])
check("  ...and the new state and render were announced",
      {"state", "render"} <= {e["kind"] for e in EMITTED})
check("  ...the session's plan is the changed plan, and counts as checked",
      ctx.plan == rewound.plan and ctx.gated == pipeline._plan_substance(ctx.plan))

# A second change on the result: the recipe it left must itself replay.
ok, why, _r = change(ctx, rewound.plan, ctx.recipe,
                     {"change": "number", "entry": 3, "slot": "dia_mm", "to": 4})
check("the recipe a rewind leaves can be rewound again",
      ok and abs(lid(ctx)["volume_cm3"] - base_volume) < base_volume * 0.02
      and ctx.recipe[2]["args"]["dia_mm"] == 4, (why, lid(ctx)["volume_cm3"]))

# ═════════════════════════════════════════════════════════════════════════════
section("A parameter is a number on the entry that sets it")
ctx, plan, recipe = plate()
base_volume = lid(ctx)["volume_cm3"]
ok, why, rewound = change(ctx, plan, recipe,
                          {"change": "number", "parameter": "plate_t", "to": 6})
check("a thicker plate is built, the whole recipe replayed with no model call",
      ok and not MODEL_CALLS and lid(ctx)["volume_cm3"] > base_volume
      and lid(ctx)["through_holes"] == 1, (why, lid(ctx)["volume_cm3"], base_volume))
check("  ...the plate is 6 mm thick",
      abs(lid(ctx)["bounding_box_mm"]["max"][2] - lid(ctx)["bounding_box_mm"]["min"][2] - 6) < 0.01,
      lid(ctx)["bounding_box_mm"])
check("  ...and the parameter and the plan's say so",
      any(p["name"] == "plate_t" and p["value_mm"] == 6 for p in ctx.state["parameters"])
      and ctx.plan["parameters"][0]["value_mm"] == 6.0, ctx.state["parameters"])

# ═════════════════════════════════════════════════════════════════════════════
section("An entry added at the end is built onto the part, nothing rewound")
ctx, plan, recipe = plate()
base_timeline = len(ctx.state["timeline"])
WIDERHOLE = {"change": "number", "entry": 3, "slot": "dia_mm", "to": 6}
COUNTERBORE = {"change": "add", "after": 4, "action": "counterbore",
               "slots": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
                         "clearance_dia_mm": 3.4, "head_dia_mm": 6,
                         "head_depth_mm": 2},
               "step": "[counterbore] 'Lid' M3 head at (20, 10)"}
ok, why, rewound = change(ctx, plan, recipe, COUNTERBORE)
check("a counterbore is cut, with no model call",
      ok and not MODEL_CALLS and lid(ctx)["through_holes"] == 1, why)
check("  ...the timeline only grew by the new feature",
      len(ctx.state["timeline"]) == base_timeline + 1,
      (len(ctx.state["timeline"]), base_timeline))
check("  ...the recipe and the plan each have the new step last",
      ctx.recipe[-1]["action"] == "counterbore" and ctx.recipe[-1]["plan_step"] == 5
      and ctx.plan["steps"][-1].startswith("5. [counterbore]")
      and [e["action"] for e in ctx.recipe[:4]] == [e["action"] for e in recipe])

# ═════════════════════════════════════════════════════════════════════════════
section("An entry added before the finishing pass: the chamfer replays after it")
ctx, plan, recipe = plate()
ok, why, rewound = change(ctx, plan, recipe,
                          {"change": "add", "after": 3, "action": "hole",
                           "slots": {"body_name": "Lid", "center_x_mm": -20,
                                     "center_y_mm": -10, "dia_mm": 3},
                           "step": "[hole] 'Lid' a vent at (-20, -10), Ø3"})
check("a second hole is cut and the chamfer is still cut once, after it",
      ok and not MODEL_CALLS and lid(ctx)["through_holes"] == 2
      and kinds(ctx).count("ChamferFeature") == 1, (why, kinds(ctx)))
check("  ...the chamfer's entry is now plan step 5",
      [(e["action"], e["plan_step"]) for e in ctx.recipe][-2:]
      == [("hole", 4), ("chamfer_edges", 5)], [(e["action"], e["plan_step"]) for e in ctx.recipe])

# ═════════════════════════════════════════════════════════════════════════════
section("An entry removed: nothing after it needs a model either")
ctx, plan, recipe = plate()
ok, why, rewound = change(ctx, plan, recipe, {"change": "remove", "entry": 3})
check("with the hole removed the plate has none, and the chamfer is replayed",
      ok and not MODEL_CALLS and lid(ctx)["through_holes"] == 0
      and kinds(ctx).count("ChamferFeature") == 1, (why, kinds(ctx)))
check("  ...the recipe and the plan lost it together",
      [e["action"] for e in ctx.recipe] ==
      ["user_parameters", "extrude_rectangle", "chamfer_edges"]
      and len(ctx.plan["steps"]) == 3
      and [e["plan_step"] for e in ctx.recipe] == [1, 2, 3])

ctx, plan, recipe = plate()
ok, why, _r = change(ctx, plan, recipe, {"change": "remove", "entry": 4})
check("removing the LAST entry rewinds without replaying anything",
      ok and "ChamferFeature" not in kinds(ctx) and lid(ctx)["through_holes"] == 1,
      (why, kinds(ctx)))

# ═════════════════════════════════════════════════════════════════════════════
section("Several changes at once")
ctx, plan, recipe = plate()
ok, why, rewound = change(
    ctx, plan, recipe,
    {"change": "number", "entry": 3, "slot": "dia_mm", "to": 5},
    {"change": "add", "after": 3, "action": "hole",
     "slots": {"body_name": "Lid", "center_x_mm": -20, "center_y_mm": -10, "dia_mm": 3},
     "step": "[hole] 'Lid' a vent"},
    {"change": "remove", "entry": 4})
check("a number, an add and a remove are one rewind",
      ok and lid(ctx)["through_holes"] == 2 and "ChamferFeature" not in kinds(ctx)
      and ctx.recipe[2]["args"]["dia_mm"] == 5 and not MODEL_CALLS, (why, kinds(ctx)))

# ═════════════════════════════════════════════════════════════════════════════
section("A change that cannot build leaves the part exactly as it was")
ctx, plan, recipe = plate()
volume, holes, log = lid(ctx)["volume_cm3"], lid(ctx)["through_holes"], kinds(ctx)
ok, why, _r = change(ctx, plan, recipe,
                     {"change": "add", "after": 3, "action": "hole",
                      "slots": {"body_name": "Lid", "center_x_mm": 200,
                                "center_y_mm": 0, "dia_mm": 3},
                      "step": "[hole] 'Lid' at (200, 0), off the plate"})
check("a hole off the plate is reported, not left half done",
      not ok and "hole" in why and "back as it was" in why, why)
check("  ...and said as the `hole` the lead added, not as a step in a recipe it never saw",
      "the `hole` you added would not build" in why and "recipe step" not in why.split(":")[0], why)
check("  ...the plate has the same volume, the same hole and the same log",
      lid(ctx)["volume_cm3"] == volume and lid(ctx)["through_holes"] == holes
      and kinds(ctx) == log, (lid(ctx), kinds(ctx), log))
check("  ...the user was told it did not build and the part was put back",
      any(e["kind"] == "note" and "putting the part back" in e.get("text", "")
          for e in EMITTED))
check("  ...and the plan and the recipe are the old ones",
      ctx.plan == plan
      and [(e["action"], e["plan_step"], e["args"]) for e in ctx.recipe]
      == [(e["action"], e["plan_step"], e["args"]) for e in recipe])
check("  ...which still replay: the recipe it restored can be changed again",
      change(ctx, plan, ctx.recipe,
             {"change": "number", "entry": 3, "slot": "dia_mm", "to": 5})[0])

ctx, plan, recipe = plate()
volume, log = lid(ctx)["volume_cm3"], kinds(ctx)
ok, why, _r = change(ctx, plan, recipe,
                     {"change": "add", "after": 4, "action": "counterbore",
                      "slots": {"body_name": "Lid", "center_x_mm": 20,
                                "center_y_mm": 10},
                      "step": "[counterbore] with no sizes"})
check("a change the catalog refuses is refused BEFORE anything is rewound",
      not ok and "entry 5 would not build" in why and "as it was" in why, why)
check("  ...so the part was never touched",
      lid(ctx)["volume_cm3"] == volume and kinds(ctx) == log)

ctx, plan, recipe = plate()
volume = lid(ctx)["volume_cm3"]
ok, why, _r = change(ctx, plan, recipe,
                     {"change": "number", "entry": 2, "slot": "height_mm", "to": 0.3})
check("a change that breaks a LATER entry (a chamfer wider than the plate is thick) "
      "is rolled back too",
      not ok and "back as it was" in why and lid(ctx)["volume_cm3"] == volume, why)
check("  ...and the entry that broke is named by the number the lead was shown",
      "entry 4 ([chamfer_edges], plan step 4) would not build" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("The whole of run_from(sess, \"rewind\"): no model call at all, and undo with none")
import dataclasses  # noqa: E402

import ledger  # noqa: E402
import session as design_session  # noqa: E402


def session_for(ctx, plan, recipe):
    return design_session.DesignSession(
        id="kernel-rewind", brief="a lid plate", requirements={"part": "lid plate"},
        plan=json.loads(json.dumps(plan)), recipe=[dict(e) for e in recipe],
        build_outcome=dataclasses.asdict(LAST["outcome"]), ended="completed",
        sync=design_session.MATCH, snapshot=design_session.snapshot(ctx.state))


def go(sess, instruction, *changes):
    """`run_from` with the lead's changes, and no model reachable anywhere."""
    MODEL_CALLS.clear()
    real = (pipeline.call_vision_model, pipeline.get_agent_decision)
    pipeline.call_vision_model = pipeline.get_agent_decision = no_model
    try:
        return pipeline.run_from(sess, "rewind", instruction,
                                 user_words="in the user's words",
                                 changes=list(changes))
    finally:
        pipeline.call_vision_model, pipeline.get_agent_decision = real


def now():
    return llm.get_fusion_state()["state"]


ctx, plan, recipe = plate()
sess = session_for(ctx, plan, recipe)
before, tl_before = body(now(), "Lid"), llm.timeline_len(now())
summary = go(sess, "Add an M3 counterbore to the hole.", COUNTERBORE)
state = now()
check("the whole change calls no model",
      MODEL_CALLS == [], MODEL_CALLS)
check("  ...and the part has its counterbore, the log one feature longer",
      body(state, "Lid")["through_holes"] == 1
      and body(state, "Lid")["volume_cm3"] < before["volume_cm3"]
      and llm.timeline_len(state) == tl_before + 1, (body(state, "Lid"), state.get("timeline")))
check("  ...the summary says what changed, that no model rebuilt it, and how to undo",
      summary.startswith("Changed the part: added [counterbore] as plan step 5")
      and "no further model call" in summary and "undo" in summary, summary)
check("  ...the session holds the changed plan and recipe, and the one before them",
      len(sess.plan["steps"]) == 5
      and [e["plan_step"] for e in sess.recipe] == [1, 2, 3, 4, 5]
      and sess.previous and len(sess.previous["plan"]["steps"]) == 4
      and sess.ended == "completed", (sess.plan["steps"], sess.previous))
rows = ledger.read()
check("  ...the ledger records it as a rewind, with the instruction",
      rows and rows[-1].entry == "rewind" and "counterbore" in rows[-1].instruction,
      rows[-1:] if rows else None)

undone = pipeline.run_from(sess, "undo")
back = now()
check("undo puts the part back exactly, with no model call",
      undone.startswith("Undid the last change")
      and body(back, "Lid")["volume_cm3"] == before["volume_cm3"]
      and llm.timeline_len(back) == tl_before, (undone, body(back, "Lid")))
check("  ...and the plan and the recipe with it",
      sess.plan["steps"] == PLATE["steps"] and len(sess.recipe) == 4
      and sess.previous is None)

summary = go(sess, "Make the hole 6 mm.", WIDERHOLE)
state = now()
check("a wider hole takes no model, and the part lost the material",
      MODEL_CALLS == [] and body(state, "Lid")["volume_cm3"] < before["volume_cm3"]
      and sess.recipe[2]["args"]["dia_mm"] == 6
      and "dia_mm 3.4 -> 6" in summary, (MODEL_CALLS, summary))
pipeline.run_from(sess, "undo")
check("  ...and undo sets the old size back",
      sess.recipe[2]["args"]["dia_mm"] == 3.4
      and body(now(), "Lid")["volume_cm3"] == before["volume_cm3"])

summary = go(sess, "Make the plate 6 mm thick.",
             {"change": "number", "parameter": "plate_t", "to": 6})
state = now()
check("a parameter takes no model, and the plate is 6 mm",
      MODEL_CALLS == [] and body(state, "Lid")["bounding_box_mm"]["max"][2] == 6.0
      and body(state, "Lid")["through_holes"] == 1, (MODEL_CALLS, body(state, "Lid")))
pipeline.run_from(sess, "undo")
back = now()
check("  ...and undo sets the parameter back and the plate is 4 mm again",
      body(back, "Lid")["bounding_box_mm"]["max"][2] == 4.0
      and next(p["value_mm"] for p in back["parameters"] if p["name"] == "plate_t") == 4.0,
      (body(back, "Lid"), back.get("parameters")))

section("a change that does not happen leaves the session as it was")
recipe_before = [dict(e) for e in sess.recipe]
plan_before = json.loads(json.dumps(sess.plan))
rows_before = len(ledger.read())
try:
    go(sess, "Move the hole.", {"change": "remove", "entry": 99})
    refused = ""
except pipeline.EntryRefused as exc:
    refused = str(exc)
check("changes naming an entry that does not exist are refused with the reason, "
      "before any run opens",
      "there is no entry 99" in refused and len(ledger.read()) == rows_before
      and MODEL_CALLS == [], refused)
check("  ...the part, the plan, the recipe and the undo state are untouched",
      body(now(), "Lid")["volume_cm3"] == before["volume_cm3"]
      and sess.plan == plan_before and sess.recipe == recipe_before
      and sess.previous is None)

try:
    go(sess, "Add a counterbore.", {"change": "add", "after": 4, "action": "counterbore",
                                    "slots": {"body_name": "Lid", "center_x_mm": 20,
                                              "center_y_mm": 10},
                                    "step": "[counterbore] with no sizes"})
    refused = ""
except pipeline.EntryRefused as exc:
    refused = str(exc)
check("an add the catalog would not render is refused the same way",
      "entry 5 would not build" in refused and len(ledger.read()) == rows_before, refused)

summary = go(sess, "Add a hole off the plate.",
             {"change": "add", "after": 3, "action": "hole",
              "slots": {"body_name": "Lid", "center_x_mm": 200, "center_y_mm": 0,
                        "dia_mm": 3}, "step": "[hole] 'Lid' at (200, 0)"})
check("a change that will not replay is reported, and the part is back as it was",
      summary.startswith("Could not make the change") and "back as it was" in summary
      and body(now(), "Lid")["volume_cm3"] == before["volume_cm3"], summary)
check("  ...with the session as it was, and nothing to undo",
      sess.plan == plan_before and sess.previous is None
      and [(e["action"], e["plan_step"], e["args"]) for e in sess.recipe]
      == [(e["action"], e["plan_step"], e["args"]) for e in recipe_before],
      (sess.plan == plan_before, sess.previous is None))

sess.sync = design_session.DIVERGED
try:
    go(sess, "make it wider", WIDERHOLE)
    refused = False
except pipeline.EntryRefused as exc:
    refused = "not this design's last build" in str(exc)
check("a document that is not this design's last build refuses the entry", refused)

section("The lead, over a real part: look, write the change, and it is built")
ctx, plan, recipe = plate()
sess = session_for(ctx, plan, recipe)
before, tl_before = body(now(), "Lid"), llm.timeline_len(now())
LEAD_ASKED: list[str] = []
LEAD_SAYS = [
    {"thought": "look", "tool": "recipe", "actions": ["counterbore"]},
    {"thought": "write it", "tool": "rewind", "instruction": "Counterbore the hole.",
     "changes": [{"change": "number", "entry": 9, "slot": "dia_mm", "to": 6}]},
    {"thought": "again", "tool": "rewind", "instruction": "Counterbore the hole.",
     "changes": [COUNTERBORE]},
]


def lead_says(agent, prompt, image_path=None, status=None):
    if agent != "leadAgent":
        raise AssertionError(f"{agent} was asked; only the lead writes a change")
    LEAD_ASKED.append(prompt)
    reply = LEAD_SAYS[len(LEAD_ASKED) - 1]
    return pipeline.parse_agent_output(json.dumps(reply), agent)


_real_decision, _real_vision = pipeline.get_agent_decision, pipeline.call_vision_model
pipeline.get_agent_decision, pipeline.call_vision_model = lead_says, no_model
try:
    result = pipeline.lead_turn("counterbore the screw hole", [], sess)
finally:
    pipeline.get_agent_decision, pipeline.call_vision_model = _real_decision, _real_vision
state = now()
check("the lead is the only model asked, three times: look, a wrong change, the right one",
      len(LEAD_ASKED) == 3 and MODEL_CALLS == [], (len(LEAD_ASKED), MODEL_CALLS))
check("  ...and the part has its counterbore, built onto it",
      result.kind == "run" and result.tool == "rewind"
      and body(state, "Lid")["volume_cm3"] < before["volume_cm3"]
      and llm.timeline_len(state) == tl_before + 1, (result, body(state, "Lid")))
check("  ...the protocol reached the lead with the look, and not before it",
      "HOW TO WRITE A REWIND" not in LEAD_ASKED[0]
      and "HOW TO WRITE A REWIND" in LEAD_ASKED[1])
check("  ...the wrong change was refused with its reason before the right one",
      "there is no entry 9" in LEAD_ASKED[2], LEAD_ASKED[2][-700:])

KERNEL.stop()

raise SystemExit(report(min_checks=55))
