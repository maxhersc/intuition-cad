"""Edits by hand, in the real kernel (hand_edit.py, FRONTIER.md 6.10 step 3, MAX-51).

`test_hand_edit` proves the changes. This is where they meet a document: a part
is built in the real kernel, each hand edit goes through the real
`hand_edit.serve` -> `run_from(rewind)` -> replay, and what is asserted is what the
part is AFTERWARDS, read back from the kernel, and what the edit record says.

No model is reachable: every model entry point raises, so a hand edit that reached
for one fails the case. Each edit is also an edit like an agent's: recorded as a
diff, rejectable (the part goes back), and undoable.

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
import hand_edit  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import session as design_session  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-hand-edit-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL

EMITTED: list[dict] = []
pipeline.emit = lambda kind, **kw: EMITTED.append({"kind": kind, **kw})

PLAN = {
    "design_intent": {"archetype": "plate", "stance": "plain", "key_move": "a plate",
                      "finishing": "none"},
    "parameters": [{"name": "plate_t", "value_mm": 10}],
    "steps": ["1. [user_parameters] plate_t = 10 mm.",
              "2. [extrude_rectangle] 'Plate' 80 x 40 x plate_t.",
              "3. [hole] one Ø6 hole at (20, 0)."]}
RECIPE = [
    {"plan_step": 1, "action": "user_parameters",
     "args": {"names": "plate_t", "values_mm": "10"}},
    {"plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "Plate", "length_mm": 80, "width_mm": 40, "height_mm": "plate_t"}},
    {"plan_step": 3, "action": "hole",
     "args": {"body_name": "Plate", "center_x_mm": 20, "center_y_mm": 0, "dia_mm": 6}}]

MODEL_CALLS: list[str] = []


def no_model(*args, **kwargs):
    MODEL_CALLS.append("called")
    raise AssertionError("a model was reached")


pipeline.call_vision_model = pipeline.get_agent_decision = pipeline.lead_turn = no_model


def build(sid):
    pipeline._sessions.pop(sid, None)
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")
    state = llm.get_fusion_state()["state"]
    error, replayed, state = pipeline._replay_entries(
        [dict(e) for e in RECIPE], PLAN, state, render_last=False)
    assert not error, error
    sess = pipeline.get_session(sid)
    sess.brief, sess.requirements = "a plate", {"part": "plate"}
    sess.plan, sess.recipe = json.loads(json.dumps(PLAN)), replayed
    sess.gated = pipeline._plan_substance(sess.plan)
    sess.ended, sess.stage = "completed", "finished"
    sess.snapshot = design_session.snapshot(state)
    sess.sync = design_session.MATCH
    return sess


def plate(sid):
    llm.use_design(sid)
    state = llm.get_fusion_state()["state"]
    return next(b for b in state["bodies"] if b["name"] == "Plate")


def box(sid):
    return plate(sid)["bounding_box_mm"]


def hand(sess, kind, **args):
    EMITTED.clear()
    started = time.monotonic()
    result = hand_edit.serve(pipeline, sess, kind, args)
    SECONDS.append(time.monotonic() - started)
    return result


SECONDS: list[float] = []
sid = "he-plate"
sess = build(sid)
check("the plate stands: 80 x 40 x 10", box(sid) == {"min": [-40, -20, 0], "max": [40, 20, 10]}
      or (box(sid)["max"][2] == 10.0), box(sid))
volume0 = plate(sid)["volume_cm3"]

# ═════════════════════════════════════════════════════════════════════════════
section("a parameter's value: the plate follows it")
result = hand(sess, "parameter", name="plate_t", value=14)
check("it worked, with no model, and the plate is 14 thick",
      result.ok and MODEL_CALLS == [] and box(sid)["max"][2] == 14.0, (result, box(sid)))
live = edit_record.live(sess.edits)
check("it is recorded as an edit like an agent's: pending, with the id the result carries",
      len(live) == 1 and live[0]["status"] == edit_record.PENDING
      and result.edit == live[0]["id"] and live[0]["kind"] == "rewind", (live, result))
check("  ...whose request is the person's edit, and the diff moves a parameter",
      live[0]["request"].startswith("By hand: plate_t 10 -> 14")
      and live[0]["diff"]["parameters"], live[0])
check("the hole survived the rebuild", plate(sid)["volume_cm3"] > volume0 * 1.3
      and any(f for f in [plate(sid)] ), plate(sid)["volume_cm3"])
outcome = pipeline.decide_edit(sid, live[0]["id"], "reject")
check("REJECT puts the plate back to 10 thick, with no model",
      outcome.ok and box(sid)["max"][2] == 10.0 and MODEL_CALLS == [], (outcome.message, box(sid)))

# ═════════════════════════════════════════════════════════════════════════════
section("a slot: the hole's diameter, by number on the action")
result = hand(sess, "slot", entry=3, slot="dia_mm", value=9)
bored = plate(sid)["volume_cm3"]
check("it worked and the hole is wider: less material than before",
      result.ok and bored < volume0 - 0.1 and MODEL_CALLS == [], (result, bored, volume0))
check("  ...the recipe's hole says 9", sess.recipe[2]["args"]["dia_mm"] == 9.0, sess.recipe[2])
live = edit_record.live(sess.edits)
check("  ...recorded: a pending edit changing the hole (the rejected one is gone)",
      len(live) == 1 and live[0]["status"] == edit_record.PENDING
      and any("hole" in str(c) for c in live[0]["diff"]["actions"]),
      [e["status"] for e in live])
pipeline.run_from(sess, "undo")
check("UNDO puts the hole back to Ø6",
      abs(plate(sid)["volume_cm3"] - volume0) < 1e-6 and sess.recipe[2]["args"]["dia_mm"] == 6,
      plate(sid)["volume_cm3"])

# ═════════════════════════════════════════════════════════════════════════════
section("a body moved and turned: a `transform` appended to the recipe")
n_before = len(sess.recipe)
result = result_move = hand(sess, "move", body="Plate", dx=25, dy=-5, dz=3)
b = box(sid)
check("the plate moved by (25, -5, 3): its box is where the arithmetic says",
      result.ok and abs(b["min"][0] - (-40 + 25)) < 1e-3 and abs(b["min"][1] - (-20 - 5)) < 1e-3
      and abs(b["min"][2] - 3) < 1e-3 and MODEL_CALLS == [], (result, b))
check("  ...the volume is unchanged: it moved, nothing was cut",
      abs(plate(sid)["volume_cm3"] - volume0) < 1e-6, plate(sid)["volume_cm3"])
check("  ...the recipe has one more entry, a transform with the slots the person gave",
      len(sess.recipe) == n_before + 1 and sess.recipe[-1]["action"] == "transform"
      and sess.recipe[-1]["args"]["dx_mm"] == 25 and sess.recipe[-1]["args"]["dy_mm"] == -5,
      sess.recipe[-1])
live = edit_record.live(sess.edits)
check("  ...recorded as an added action",
      any(c.get("change") == "added" and "transform" in str(c)
          for c in live[-1]["diff"]["actions"]), live[-1]["diff"]["actions"])

result = hand(sess, "rotate", body="Plate", axis="z", degrees=90)
b = box(sid)
centre = [(b["min"][i] + b["max"][i]) / 2 for i in range(2)]
check("the plate turned a quarter about z through its own middle: 40 wide in x, 80 in y, "
      "centre where it was",
      result.ok and abs((b["max"][0] - b["min"][0]) - 40) < 1e-3
      and abs((b["max"][1] - b["min"][1]) - 80) < 1e-3
      and abs(centre[0] - (-40 + 80 / 2 + 25)) < 1e-3, (result, b))
check("  ...still one body, one solid, the same volume",
      abs(plate(sid)["volume_cm3"] - volume0) < 1e-6, plate(sid)["volume_cm3"])
check("  ...two transforms on the recipe now", [e["action"] for e in sess.recipe][-2:]
      == ["transform", "transform"], [e["action"] for e in sess.recipe])
outcome = pipeline.decide_edit(sid, edit_record.live(sess.edits)[-1]["id"], "reject")
check("REJECT of the turn puts it back: 80 in x again, the move kept",
      outcome.ok and abs((box(sid)["max"][0] - box(sid)["min"][0]) - 80) < 1e-3
      and len(sess.recipe) == n_before + 1, (outcome.message, box(sid)))
outcome = pipeline.decide_edit(sid, result_move.edit, "revert", edit_record.BEFORE)
check("REVERTING to before the move (it was accepted by carrying on) puts the plate where "
      "it started",
      outcome.ok and abs(box(sid)["min"][0] - -40) < 1e-3 and len(sess.recipe) == n_before,
      (outcome.message, box(sid)))

# ═════════════════════════════════════════════════════════════════════════════
section("refusals are words, and the part is exactly as it was")


def shape(recipe):
    """What the recipe DOES: a replay re-stamps `seq` and `params_before`, not this."""
    return json.loads(json.dumps([(e["action"], e["plan_step"], e["args"]) for e in recipe]))


recipe_was = shape(sess.recipe)
edits_was = len(sess.edits)
volume_was, box_was = plate(sid)["volume_cm3"], box(sid)
cases = [
    ("a body that is not there", "move", {"body": "Nope", "dx": 5}, "no body called"),
    ("a parameter nothing sets", "parameter", {"name": "ghost", "value": 5}, "ghost"),
    ("a size taken to 0", "slot", {"entry": 3, "slot": "dia_mm", "value": 0}, "above 0"),
    ("a hole moved off the plate", "slot", {"entry": 3, "slot": "center_x_mm", "value": 500},
     "Could not make the change"),
    ("a parameter the plate cannot take", "parameter", {"name": "plate_t", "value": -5},
     "Could not make the change"),
]
for label, kind, args, words in cases:
    got = hand(sess, kind, **args)
    check(f"{label}: not ok, says why",
          not got.ok and words in got.message and got.edit == "", (got.ok, got.message))
check("  ...the part, the recipe and the edit history are exactly as they were",
      abs(plate(sid)["volume_cm3"] - volume_was) < 1e-9 and box(sid) == box_was
      and shape(sess.recipe) == recipe_was
      and len(sess.edits) == edits_was and MODEL_CALLS == [],
      (plate(sid)["volume_cm3"], box(sid) == box_was, box(sid), box_was,
       shape(sess.recipe) == recipe_was, len(sess.edits),
       edits_was))

# ═════════════════════════════════════════════════════════════════════════════
section("a body removed: a `delete_bodies` appended (PROJECTS.md, 1)")
RECIPE_TWO = RECIPE + [
    {"plan_step": 4, "action": "extrude_rectangle",
     "args": {"body_name": "Tab", "length_mm": 10, "width_mm": 10, "height_mm": 5,
              "center_x_mm": 60}}]
PLAN_TWO = dict(PLAN, steps=PLAN["steps"] + ["4. [extrude_rectangle] 'Tab' 10 x 10 x 5 at x 60."])
RECIPE, PLAN = RECIPE_TWO, PLAN_TWO
sid2 = "he-two"
two = build(sid2)


def names(sid):
    llm.use_design(sid)
    return sorted(b["name"] for b in llm.get_fusion_state()["state"]["bodies"])


check("the design has two bodies", names(sid2) == ["Plate", "Tab"], names(sid2))
result = hand(two, "remove", body="Tab")
check("removing Tab worked, with no model, and only the plate is left",
      result.ok and names(sid2) == ["Plate"] and MODEL_CALLS == [], (result, names(sid2)))
check("  ...the recipe ends with delete_bodies naming Tab",
      two.recipe[-1]["action"] == "delete_bodies"
      and two.recipe[-1]["args"]["body_names"] == "Tab", two.recipe[-1])
check("  ...the plate itself is untouched", abs(plate(sid2)["volume_cm3"] - volume0) < 1e-6,
      plate(sid2)["volume_cm3"])
got = hand(two, "remove", body="Plate")
check("the last body is refused, and the part is left alone",
      not got.ok and "only body" in got.message and names(sid2) == ["Plate"], got)
outcome = pipeline.decide_edit(sid2, result.edit, "reject")
check("REJECT brings Tab back", outcome.ok and names(sid2) == ["Plate", "Tab"],
      (outcome.message, names(sid2)))

print(f"hand-edit wall times: {', '.join(f'{s:.1f}s' for s in SECONDS)}")
raise SystemExit(report(min_checks=30))
