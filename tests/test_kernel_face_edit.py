"""Picked faces edited as numbers, in the real kernel (face_edit.py, MAX-50).

`test_face_edit` proves the arithmetic with a stand-in pipeline. This is where
it meets a document: parts are built in the real kernel, faces are picked from
the kernel's OWN mesh (the descriptors the Mac app would send), and the turn goes
through the real `pipeline.handle_input` -> `face_edit.serve` -> `run_from(rewind)`
-> replay. What is asserted is what the part is afterwards, read back from the
kernel.

Every model entry point raises in the cases that must not reach one, so a path
that reached for a model fails the case instead of passing by luck. The one
model call the ambiguous path is allowed is a scripted answer here.

It prints the wall time of each no-model turn: FRONTIER.md 6.10 gives an inline
edit "a few seconds".

SKIPS when no kernel is installed.
"""
import json
import os
import tempfile
import time
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"

import edit_record  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import session as design_session  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-face-edit-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL

EMITTED: list[dict] = []
pipeline.emit = lambda kind, **kw: EMITTED.append({"kind": kind, **kw})

BRACKET_PLAN = {
    "design_intent": {"archetype": "bracket", "stance": "plain", "key_move": "an L of sheet",
                      "finishing": "none"},
    "parameters": [],
    "steps": ["1. [extrude_rectangle] 'Bracket' 80 x 40 x 3 base.",
              "2. [extrude_rectangle] join a 3 x 40 x 40 leg at x = -38.5.",
              "3. [hole] two Ø8 holes at (-15, 0) and (25, 0)."]}
BRACKET = [
    {"plan_step": 1, "action": "extrude_rectangle",
     "args": {"body_name": "Bracket", "length_mm": 80, "width_mm": 40, "height_mm": 3}},
    {"plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "Bracket", "length_mm": 3, "width_mm": 40, "height_mm": 40,
              "center_x_mm": -38.5, "operation": "join"}},
    {"plan_step": 3, "action": "hole",
     "args": {"body_name": "Bracket", "center_x_mm": -15, "center_y_mm": 0, "dia_mm": 8,
              "more_centers_mm": "25,0"}}]
PLATE_PLAN = {
    "design_intent": {"archetype": "plate", "stance": "plain", "key_move": "a plate",
                      "finishing": "none"},
    "parameters": [],
    "steps": ["1. [extrude_rectangle] 'Plate' 80 x 40 x 10.",
              "2. [hole] one Ø6 hole at (20, 0)."]}
PLATE = [
    {"plan_step": 1, "action": "extrude_rectangle",
     "args": {"body_name": "Plate", "length_mm": 80, "width_mm": 40, "height_mm": 10}},
    {"plan_step": 2, "action": "hole",
     "args": {"body_name": "Plate", "center_x_mm": 20, "center_y_mm": 0, "dia_mm": 6}}]

MODEL_CALLS: list[str] = []


def no_model(*args, **kwargs):
    MODEL_CALLS.append("called")
    raise AssertionError("a model was reached")


def build(sid, plan, recipe, body):
    """A finished part as a session, with the part standing in the kernel."""
    pipeline._sessions.pop(sid, None)
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")
    state = llm.get_fusion_state()["state"]
    error, replayed, state = pipeline._replay_entries(
        [dict(e) for e in recipe], plan, state, render_last=False)
    assert not error, error
    sess = pipeline.get_session(sid)
    sess.brief, sess.requirements = "a part", {"part": body.lower()}
    sess.plan, sess.recipe = json.loads(json.dumps(plan)), replayed
    sess.gated = pipeline._plan_substance(sess.plan)
    sess.ended, sess.stage = "completed", "finished"
    sess.snapshot = design_session.snapshot(state)
    sess.sync = design_session.MATCH
    return sess


def faces_of(sid, body):
    """The kernel's own face descriptors for *body*, as the app sends them."""
    llm.use_design(sid)
    path = TMP / f"{sid}.mesh.json"
    KERNEL.request("mesh", path=str(path), design=sid)
    found = next(b for b in json.loads(path.read_text())["bodies"] if b["name"] == body)
    return [dict(f, body=body, index=i) for i, f in enumerate(found["faces"])]


def bores(sid, body):
    """(x, diameter) of every vertical bore, left to right."""
    out = [(round(f["axis_point_mm"][0], 3), round(f["radius_mm"] * 2, 3))
           for f in faces_of(sid, body)
           if f["kind"] == "cylinder" and f.get("concave") and abs(f["axis"][2]) > 0.98]
    return sorted(out)


def bbox(sid, body):
    llm.use_design(sid)
    state = llm.get_fusion_state()["state"]
    b = next(b for b in state["bodies"] if b["name"] == body)
    return b["bounding_box_mm"]


def top_of(faces, z):
    return next(f for f in faces if f["kind"] == "plane" and f["normal"][2] > 0.98
                and abs(f["bbox_mm"][2] - z) < 1e-3 and abs(f["bbox_mm"][5] - z) < 1e-3)


def turn(sid, text, picked, *, history=None):
    """handle_input with no model reachable. Returns (reply, seconds)."""
    MODEL_CALLS.clear()
    EMITTED.clear()
    real = (pipeline.call_vision_model, pipeline.get_agent_decision, pipeline.lead_turn)
    pipeline.call_vision_model = pipeline.get_agent_decision = no_model
    pipeline.lead_turn = no_model
    started = time.monotonic()
    try:
        reply = pipeline.handle_input(text, history if history is not None else [],
                                      session=sid, selection=picked)
    finally:
        took = time.monotonic() - started
        pipeline.call_vision_model, pipeline.get_agent_decision, pipeline.lead_turn = real
    return reply, took


SECONDS: list[float] = []

# ═════════════════════════════════════════════════════════════════════════════
section("one of two identical holes, 'make this hole 10 mm', no model")
sess = build("fe-bracket", BRACKET_PLAN, BRACKET, "Bracket")
faces = faces_of("fe-bracket", "Bracket")
holes = sorted([f for f in faces if f["kind"] == "cylinder" and f.get("concave")],
               key=lambda f: f["axis_point_mm"][0])
check("the bracket has two Ø8 bores", [d for _, d in bores("fe-bracket", "Bracket")] == [8.0, 8.0])
history: list[dict] = []
reply, took = turn("fe-bracket", "make this hole 10 mm", [holes[1]], history=history)
SECONDS.append(took)
after = bores("fe-bracket", "Bracket")
check("NO MODEL WAS CALLED, and the reply is a run (None), like any rewind",
      MODEL_CALLS == [] and reply is None, (MODEL_CALLS, reply))
check("only the picked hole is Ø10; the other is still Ø8 at its own place",
      after == [(-15.0, 8.0), (25.0, 10.0)], after)
check("the history records it as a face edit, with the run's summary",
      history and history[0]["assistant"].startswith("[face edit] Changed the part:")
      and "no further model call" in history[0]["assistant"], history)
check("  ...the recipe now has the split-out hole (3 actions -> 4)",
      [e["action"] for e in sess.recipe] == ["extrude_rectangle", "extrude_rectangle",
                                             "hole", "hole"], [e["action"] for e in sess.recipe])
live = edit_record.live(sess.edits)
check("it is recorded as an edit: one live record, pending, carrying the picked face",
      len(live) == 1 and live[0]["status"] == edit_record.PENDING
      and [f["index"] for f in live[0]["faces"]] == [holes[1]["index"]], live)
check("  ...whose diff names the action it changed",
      any("hole" in str(c) for c in live[0]["diff"]["actions"]), live[0]["diff"]["actions"])
check("the user was told how the words were read",
      any(e["kind"] == "note" and "centre 2" in str(e.get("text")) for e in EMITTED), EMITTED[:6])
outcome = pipeline.decide_edit("fe-bracket", live[0]["id"], "reject")
check("REJECT puts both holes back at Ø8, with no model",
      outcome.ok and bores("fe-bracket", "Bracket") == [(-15.0, 8.0), (25.0, 8.0)]
      and len(sess.recipe) == 3 and MODEL_CALLS == [], (outcome.message, bores("fe-bracket", "Bracket")))

section("both holes picked: one number on the action; and a relative size")
faces = faces_of("fe-bracket", "Bracket")
holes = sorted([f for f in faces if f["kind"] == "cylinder" and f.get("concave")],
               key=lambda f: f["axis_point_mm"][0])
reply, took = turn("fe-bracket", "2 mm bigger", holes)
SECONDS.append(took)
check("both holes bigger by 2: Ø10 and Ø10, still ONE hole action",
      bores("fe-bracket", "Bracket") == [(-15.0, 10.0), (25.0, 10.0)]
      and [e["action"] for e in sess.recipe].count("hole") == 1 and MODEL_CALLS == [],
      bores("fe-bracket", "Bracket"))
pipeline.run_from(sess, "undo")

section("moving one hole by a distance")
faces = faces_of("fe-bracket", "Bracket")
left = min((f for f in faces if f["kind"] == "cylinder" and f.get("concave")),
           key=lambda f: f["axis_point_mm"][0])
reply, took = turn("fe-bracket", "move this hole 5 mm to the right", [left])
SECONDS.append(took)
check("the left hole moved from -15 to -10; the other stayed at 25",
      bores("fe-bracket", "Bracket") == [(-10.0, 8.0), (25.0, 8.0)] and MODEL_CALLS == [],
      bores("fe-bracket", "Bracket"))
pipeline.run_from(sess, "undo")

section("a hole moved to a place the catalog refuses: said, and the part untouched")
history = []
reply, took = turn("fe-bracket", "move this hole to x 500 y 0", [left], history=history)
check("the run says it could not make the change and put the part back; the part and "
      "the recipe are exactly as they were, and no edit was recorded for it",
      history and "Could not make the change" in history[0]["assistant"]
      and "back as it was" in history[0]["assistant"]
      and bores("fe-bracket", "Bracket") == [(-15.0, 8.0), (25.0, 8.0)]
      and len(sess.recipe) == 3 and edit_record.live(sess.edits) == [],
      (history, bores("fe-bracket", "Bracket")))

# ═════════════════════════════════════════════════════════════════════════════
section("a plate: 3 mm thicker from the top, and from the bottom")
sess = build("fe-plate", PLATE_PLAN, PLATE, "Plate")
faces = faces_of("fe-plate", "Plate")
reply, took = turn("fe-plate", "3 mm thicker", [top_of(faces, 10.0)])
SECONDS.append(took)
box = bbox("fe-plate", "Plate")
check("the top moved up: z 0..13, and the hole still goes through",
      box["min"][2] == 0 and box["max"][2] == 13.0 and bores("fe-plate", "Plate") == [(20.0, 6.0)]
      and MODEL_CALLS == [], box)
pipeline.run_from(sess, "undo")
faces = faces_of("fe-plate", "Plate")
bottom = next(f for f in faces if f["kind"] == "plane" and f["normal"][2] < -0.98)
reply, took = turn("fe-plate", "3 mm thicker", [bottom])
SECONDS.append(took)
box = bbox("fe-plate", "Plate")
check("the bottom moved down: z -3..10, the top where it was",
      box["min"][2] == -3.0 and box["max"][2] == 10.0 and MODEL_CALLS == [], box)
pipeline.run_from(sess, "undo")
faces = faces_of("fe-plate", "Plate")
side = next(f for f in faces if f["kind"] == "plane" and f["normal"][0] > 0.98)
reply, took = turn("fe-plate", "10 mm longer", [side])
SECONDS.append(took)
box = bbox("fe-plate", "Plate")
check("a +X side out by 10: x -40..50, the other end where it was",
      box["min"][0] == -40.0 and box["max"][0] == 50.0 and MODEL_CALLS == [], box)
pipeline.run_from(sess, "undo")

# ═════════════════════════════════════════════════════════════════════════════
section("the ambiguous path: one scripted model call, validated, then a real rewind")
faces = faces_of("fe-bracket", "Bracket")
right = max((f for f in faces if f["kind"] == "cylinder" and f.get("concave")),
            key=lambda f: f["axis_point_mm"][0])
calls: list[str] = []
answer = {"decision": "edit", "changes": [{"change": "split", "entry": 3, "centre": 2,
                                           "set": {"center_x_mm": 12.5}}]}


def scripted(prompt, image=None, text_model=None):
    calls.append(prompt)
    return json.dumps(answer)


real = (pipeline.call_vision_model, pipeline.get_agent_decision, pipeline.lead_turn)
pipeline.call_vision_model, pipeline.get_agent_decision = scripted, no_model
pipeline.lead_turn = no_model
started = time.monotonic()
try:
    reply = pipeline.handle_input("move this hole to the port", [], session="fe-bracket",
                                  selection=[right])
finally:
    model_took = time.monotonic() - started
    pipeline.call_vision_model, pipeline.get_agent_decision, pipeline.lead_turn = real
check("EXACTLY ONE model call, and the part has the hole where the model's numbers put it",
      len(calls) == 1 and bores("fe-bracket", "Bracket") == [(-15.0, 8.0), (12.5, 8.0)]
      and reply is None, (len(calls), bores("fe-bracket", "Bracket")))
pipeline.run_from(sess := pipeline.get_session("fe-bracket"), "undo")

answer = {"decision": "edit", "changes": [{"change": "number", "entry": 3,
                                           "slot": "dia_mm", "to": 20}]}
asked: list[str] = []
real_ask = pipeline.ask_user
pipeline.ask_user = lambda q: asked.append(q) or "move it to x 5"
pipeline.call_vision_model, pipeline.get_agent_decision = scripted, no_model
pipeline.lead_turn = no_model
calls.clear()
try:
    reply = pipeline.handle_input("move this hole to the port", [], session="fe-bracket",
                                  selection=[right])
finally:
    pipeline.ask_user = real_ask
    pipeline.call_vision_model, pipeline.get_agent_decision, pipeline.lead_turn = real
check("a model answer that would change the hole the user did NOT pick is not applied; "
      "the user is asked, and their answer is read without a second model call",
      len(calls) == 1 and len(asked) == 1
      and bores("fe-bracket", "Bracket") == [(-15.0, 8.0), (5.0, 8.0)],
      (len(calls), asked, bores("fe-bracket", "Bracket")))
pipeline.run_from(pipeline.get_session("fe-bracket"), "undo")

# ═════════════════════════════════════════════════════════════════════════════
section("a face no action claims goes to the lead, unchanged")
faces = faces_of("fe-bracket", "Bracket")
leg = next(f for f in faces if f["kind"] == "plane" and f["normal"][0] > 0.98
           and f["bbox_mm"][0] < -36)
reached: list[str] = []
real = (pipeline.call_vision_model, pipeline.get_agent_decision, pipeline.lead_turn)
pipeline.call_vision_model = pipeline.get_agent_decision = no_model
pipeline.lead_turn = lambda text, hist, sess_, ref=None: reached.append(text) or \
    pipeline.LeadResult("chat", "lead's reply", tool="chat")
try:
    reply = pipeline.handle_input("3 mm thicker", [], session="fe-bracket", selection=[leg])
finally:
    pipeline.call_vision_model, pipeline.get_agent_decision, pipeline.lead_turn = real
check("the joined leg's face is not placed, so the lead got the user's own words and no model "
      "was called here",
      reached == ["3 mm thicker"] and reply == "lead's reply" and MODEL_CALLS == [],
      (reached, reply))
check("  ...and the part is untouched",
      bores("fe-bracket", "Bracket") == [(-15.0, 8.0), (25.0, 8.0)])

# ═════════════════════════════════════════════════════════════════════════════
section("the wall time of the no-model path")
print("   no-model turns (selection -> placed -> rewind replay -> recorded), seconds:",
      ", ".join(f"{s:.2f}" for s in SECONDS))
check("every no-model turn took a few seconds, not a lead call (budget 6 s on this part)",
      all(s < 6.0 for s in SECONDS), SECONDS)

raise SystemExit(report(min_checks=19))
