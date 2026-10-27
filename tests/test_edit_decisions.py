"""Accept, reject and revert, in the real kernel: the part goes back by replay.

FRONTIER.md §6.10 step 1, and `edit_record` is the pure half (`test_edit_record`).
This is where a decision meets a document. A plate is built by the real builder
loop (the model scripted); the lead's three ways of changing it (a rewind, the
parametric fast path, and `undo`) are driven through `run_from` and
`try_parametric_edit`; and what is asserted is what the PART is afterwards:
its volume, its size, its recipe, and what the edit's record says happened.

Three properties run through every case. NO MODEL IS CALLED when a part is put
back: both model entry points raise. THE PART GOES BACK EXACTLY, the same
volume and the same feature log, because a rejected edit that leaves something
behind is worse than no editor. AND A DECISION THAT CANNOT BE CARRIED OUT IS
NOT RECORDED: the edit stays pending, and the user is told why.

SKIPS when no kernel is installed.
"""
import dataclasses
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

import edit_record  # noqa: E402
import ledger  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import session as design_session  # noqa: E402
from _harness import install_script_builder  # noqa: E402
install_script_builder()

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-edits-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"

KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd",
                              log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL

SID = "kernel-edits"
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
WIDER = {"change": "number", "entry": 3, "slot": "dia_mm", "to": 6}
NARROWER = {"change": "number", "entry": 3, "slot": "dia_mm", "to": 3}
COUNTERBORE = {"change": "add", "after": 4, "action": "counterbore",
               "slots": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
                         "clearance_dia_mm": 3.4, "head_dia_mm": 6,
                         "head_depth_mm": 2},
               "step": "[counterbore] 'Lid' M3 head at (20, 10)"}

MODEL_CALLS: list[str] = []
LAST: dict = {}
EMITTED: list[dict] = []
pipeline.emit = lambda kind, **kw: EMITTED.append({"kind": kind, **kw})


def no_model(*args, **kwargs):
    MODEL_CALLS.append("called")
    raise AssertionError("putting a part back reached for a model")


def body(state, name):
    return next((b for b in state["bodies"] if b["name"] == name), None)


def now():
    return llm.get_fusion_state()["state"]


def lid():
    return body(now(), "Lid")


def kinds():
    return [e["entity_type"] for e in now()["timeline"]]


def plate():
    """The plate, built from scratch by the real builder, as a session."""
    at = {"i": 0}

    def model(prompt, image_path=None, text_model=None):
        i = min(at["i"], len(BUILD) - 1)
        at["i"] += 1
        return json.dumps({"thought": "scripted", **BUILD[i]})

    real = pipeline.call_vision_model
    pipeline.call_vision_model = model
    try:
        llm.ensure_fusion_ready()
        llm.use_design(SID)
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
    sess = design_session.DesignSession(
        id=SID, brief="a lid plate", requirements={"part": "lid plate"},
        plan=json.loads(json.dumps(ctx.plan)), recipe=[dict(e) for e in ctx.recipe],
        build_outcome=dataclasses.asdict(outcome), ended="completed",
        sync=design_session.MATCH, snapshot=design_session.snapshot(ctx.state))
    pipeline._sessions[SID] = sess
    EMITTED.clear()
    return sess


def go(sess, instruction, *changes):
    """`run_from` with the lead's changes, no model reachable anywhere."""
    MODEL_CALLS.clear()
    real = (pipeline.call_vision_model, pipeline.get_agent_decision)
    pipeline.call_vision_model = pipeline.get_agent_decision = no_model
    try:
        return pipeline.run_from(sess, "rewind", instruction,
                                 user_words="in the user's words",
                                 changes=list(changes))
    finally:
        pipeline.call_vision_model, pipeline.get_agent_decision = real


def decide(*args, **kw):
    MODEL_CALLS.clear()
    real = (pipeline.call_vision_model, pipeline.get_agent_decision)
    pipeline.call_vision_model = pipeline.get_agent_decision = no_model
    try:
        return pipeline.decide_edit(SID, *args, **kw)
    finally:
        pipeline.call_vision_model, pipeline.get_agent_decision = real


def shape(recipe):
    return [(e["action"], e.get("plan_step"), e["args"]) for e in recipe]


# ═════════════════════════════════════════════════════════════════════════════
section("A rewind is recorded as a diff the user can judge, and the app is sent it")
sess = plate()
base = lid()
base_timeline, base_recipe = kinds(), shape(sess.recipe)
base_plan = json.loads(json.dumps(sess.plan))
go(sess, "Make the hole 6 mm.", WIDER)
check("the edit is on the session, pending", len(sess.edits) == 1
      and sess.edits[0]["id"] == "e1" and sess.edits[0]["status"] == "pending"
      and sess.edits[0]["kind"] == "rewind", sess.edits)
diff = sess.edits[0]["diff"]
check("it says which action changed, and the number that moved",
      [(a["change"], a["action"]) for a in diff["actions"]] == [("changed", "hole")]
      and diff["actions"][0]["slots"] == [{"slot": "dia_mm", "from": 3.4, "to": 6}],
      diff["actions"])
check("it measures the part before and after: the same size, less material",
      diff["measured"]["changed"]
      and diff["measured"]["size_mm"]["before"] == diff["measured"]["size_mm"]["after"]
      and diff["measured"]["volume_cm3"]["after"] < diff["measured"]["volume_cm3"]["before"]
      and diff["measured"]["volume_cm3"]["before"] == base["volume_cm3"], diff["measured"])
check("the sentence says it", "1 changed" in diff["summary"]
      and "size unchanged at 60 × 40 × 4 mm" in diff["summary"]
      and "volume" in diff["summary"], diff["summary"])
check("the user's own words are the request", sess.edits[0]["request"] == "in the user's words")
events = [e for e in EMITTED if e["kind"] == "edit"]
check("an `edit` event reaches the front end, with the diff and the whole history",
      len(events) == 1 and events[0]["edit"]["id"] == "e1"
      and events[0]["edit"]["diff"] == diff and len(events[0]["edits"]) == 1
      and events[0]["edit"]["restorable"] is True, events)
check("  ...and not the snapshot, which is the app's to never see",
      "before" not in events[0]["edit"] and "before" not in events[0]["edits"][0])
changed_volume = lid()["volume_cm3"]
check("the rewind itself made the hole wider", changed_volume < base["volume_cm3"])

# ═════════════════════════════════════════════════════════════════════════════
section("Reject: the part and the recipe go back, by replay, with no model")
rows_before = len(ledger.read())
result = decide("e1", "reject")
check("rejecting is accepted", result.ok and "Rejected edit e1" in result.message, result)
check("no model was called", MODEL_CALLS == [], MODEL_CALLS)
check("the part is exactly as it was: volume and feature log",
      lid()["volume_cm3"] == base["volume_cm3"] and kinds() == base_timeline,
      (lid(), kinds()))
check("the recipe and the plan are the ones before the edit",
      shape(sess.recipe) == base_recipe and sess.plan == base_plan)
check("the lead's `undo` has nothing to take back any more", sess.previous is None)
check("the record says rejected, explicitly, and when",
      sess.edits[0]["status"] == "rejected" and sess.edits[0]["how"] == "explicit"
      and sess.edits[0]["decided_at"])
check("the record keeps its diff, as the edit stream", sess.edits[0]["diff"] == diff)
rows = ledger.read()
check("the replay is a metered run in the ledger, as a `reject`",
      len(rows) == rows_before + 1 and rows[-1].entry == "reject", rows[-1:])
check("the front end is sent the new history", any(
    e["kind"] == "edit_history" and e["edits"][0]["status"] == "rejected"
    for e in EMITTED))
again = decide("e1", "reject")
check("it cannot be rejected twice, and nothing replays", not again.ok
      and len(ledger.read()) == rows_before + 1 and lid()["volume_cm3"] == base["volume_cm3"],
      again)
check("an edit that does not exist is refused with its id",
      "e7" in decide("e7", "reject").message)

# ═════════════════════════════════════════════════════════════════════════════
section("Accept: recorded, and the part is not touched")
go(sess, "Make the hole 6 mm.", WIDER)
n = len(ledger.read())
check("the second edit is e2", sess.edits[-1]["id"] == "e2"
      and sess.edits[-1]["status"] == "pending")
volume = lid()["volume_cm3"]
result = decide("e2", "accept")
check("accepting is recorded as an explicit accept", result.ok
      and sess.edits[-1]["status"] == "accepted" and sess.edits[-1]["how"] == "explicit")
check("  ...with no replay, no ledger row and the same part",
      len(ledger.read()) == n and lid()["volume_cm3"] == volume)
check("an accepted edit cannot be rejected, and the reason points at revert",
      "revert" in decide("e2", "reject").message and lid()["volume_cm3"] == volume)

# ═════════════════════════════════════════════════════════════════════════════
section("Revert: to any earlier edit, after it or before it")
sess = plate()
base = lid()
base_recipe = shape(sess.recipe)
go(sess, "Make the hole 3 mm.", NARROWER)
after_a, recipe_a = lid(), shape(sess.recipe)
go(sess, "Counterbore the hole.", COUNTERBORE)
after_b = lid()
check("two edits: the first was accepted by carrying on, and says so",
      [e["status"] for e in sess.edits] == ["accepted", "pending"]
      and sess.edits[0]["how"] == "implicit", sess.edits)
check("the second edit's diff is the counterbore alone",
      [(a["change"], a["action"]) for a in sess.edits[1]["diff"]["actions"]]
      == [("added", "counterbore")], sess.edits[1]["diff"]["actions"])
check("and the plate lost more material", after_b["volume_cm3"] < after_a["volume_cm3"])

result = decide("e1", "revert", to="after")
check("reverting to AFTER edit 1 puts the plate as edit 1 left it", result.ok
      and abs(lid()["volume_cm3"] - after_a["volume_cm3"]) < 1e-9
      and shape(sess.recipe) == recipe_a and MODEL_CALLS == [],
      (result, lid(), MODEL_CALLS))
check("  ...edit 2 is reverted, edit 1 is still accepted",
      [e["status"] for e in sess.edits] == ["accepted", "reverted"])
check("  ...and the history can still go further back",
      [e["id"] for e in edit_record.live(sess.edits)] == ["e1"])
check("the part is already there, so the same revert is refused",
      not decide("e1", "revert", to="after").ok)

result = decide("e1", "revert", to="before")
check("reverting to BEFORE edit 1 puts the plate back as built", result.ok
      and lid()["volume_cm3"] == base["volume_cm3"] and shape(sess.recipe) == base_recipe
      and sess.plan["steps"] == PLATE["steps"], (result, lid()))
check("  ...and nothing is live", edit_record.live(sess.edits) == []
      and [e["status"] for e in sess.edits] == ["reverted", "reverted"])
check("a new edit after a revert starts from where the part is",
      go(sess, "Make the hole 6 mm.", WIDER) and sess.edits[-1]["id"] == "e3"
      and sess.edits[-1]["diff"]["measured"]["volume_cm3"]["before"]
      == base["volume_cm3"])

# ═════════════════════════════════════════════════════════════════════════════
section("The fast path is an edit too, and so is undo")
sess = plate()
base = lid()
base_recipe = shape(sess.recipe)
answer = pipeline.try_parametric_edit("set plate_t to 6 mm", sess.requirements,
                                      session=sess)
check("a one-parameter edit goes through the fast path", answer is not None
      and "no model call" in answer, answer)
check("it is recorded as a fast edit, with the dimension that moved",
      len(sess.edits) == 1 and sess.edits[0]["kind"] == "fast"
      and sess.edits[0]["diff"]["parameters"]
      == [{"name": "plate_t", "from": "4", "to": "6.0"}], sess.edits)
check("  ...and the size before and after, which is what a user judges it by",
      sess.edits[0]["diff"]["measured"]["size_mm"]["before"] == [60, 40, 4]
      and sess.edits[0]["diff"]["measured"]["size_mm"]["after"] == [60, 40, 6]
      and "size 60 × 40 × 4 mm → 60 × 40 × 6 mm" in sess.edits[0]["diff"]["summary"],
      sess.edits[0]["diff"]["measured"])
check("  ...and an `edit` event, so the app shows it",
      any(e["kind"] == "edit" and e["edit"]["kind"] == "fast" for e in EMITTED))
result = decide("e1", "reject")
back = lid()
check("rejecting it sets the parameter back: the plate is 4 mm again", result.ok
      and back["bounding_box_mm"]["max"][2] - back["bounding_box_mm"]["min"][2] == 4
      and back["volume_cm3"] == base["volume_cm3"] and shape(sess.recipe) == base_recipe,
      (result, back))
check("  ...the session's plan has the old value too",
      next(p["value_mm"] for p in sess.plan["parameters"] if p["name"] == "plate_t") == 4)

sess = plate()
go(sess, "Make the hole 6 mm.", WIDER)
pipeline.run_from(sess, "undo")
check("the lead's own `undo` is the edit stream's `undone`, by the lead",
      sess.edits[0]["status"] == "undone" and sess.edits[0]["how"] == "lead"
      and sess.edits[0]["before"] is None, sess.edits)

# ═════════════════════════════════════════════════════════════════════════════
section("A decision that cannot be carried out is not recorded")
sess = plate()
go(sess, "Make the hole 6 mm.", WIDER)
changed = lid()["volume_cm3"]
# Somebody cuts a hole by hand in the open document, which is no longer the
# design the recipe describes.
import fusion_actions  # noqa: E402
by_hand = fusion_actions.render(
    fusion_actions.get("hole"),
    {"body_name": "Lid", "center_x_mm": -20, "center_y_mm": -10, "dia_mm": 3})
check("the hand-made hole was cut", llm.run_script_in_fusion(by_hand).get("status") == "success")
changed = lid()["volume_cm3"]
n = len(ledger.read())
result = decide("e1", "reject")
check("a document that is not this design refuses, with why", not result.ok
      and "not this design" in result.message, result)
check("  ...the edit is still pending, and the part is as the edit left it",
      sess.edits[0]["status"] == "pending" and lid()["volume_cm3"] == changed
      and len(ledger.read()) == n)
sess = plate()
go(sess, "Make the hole 6 mm.", WIDER)
sess.edits[0]["before"] = None
check("an edit with no snapshot cannot be put back, and says so",
      "cannot be put back" in decide("e1", "reject").message)

section("A design built from scratch leaves nothing to put back")
sess = plate()
go(sess, "Make the hole 6 mm.", WIDER)
ctx = pipeline._context_from_session(sess, "a new plate")
ctx.clean_start = True
ctx.recipe = [dict(e) for e in sess.recipe]
pipeline._absorb(sess, ctx, "completed")
check("the edit is superseded, by the newer design",
      sess.edits[0]["status"] == "superseded" and sess.edits[0]["how"] == "newer"
      and sess.edits[0]["before"] is None, sess.edits)

section("The edits survive the session file")
sess = plate()
go(sess, "Make the hole 6 mm.", WIDER)
twin = design_session.DesignSession.from_dict(json.loads(json.dumps(sess.to_dict())))
check("a session written with edits reads back with them", twin is not None
      and twin.edits == sess.edits)
old = sess.to_dict()
del old["edits"]
check("a session written before edits existed reads with none",
      design_session.DesignSession.from_dict(old).edits == [])
bad = sess.to_dict()
bad["edits"] = {"not": "a list"}
check("edits that are not a list are not a session we can read",
      design_session.DesignSession.from_dict(bad) is None)

raise SystemExit(report(min_checks=46))
