"""An amendment to a known board's case, on a REAL build, in the real kernel.

20261014_004308: "use screws with counterbored holes" on a Pi 5 case was refused
as "7 steps changed (the most is 6): replan instead", with one edit from the
planner. Switching to screws puts bosses in the box's corners, so the harness
grows the box (92 x 62 -> 100 x 69), and the six port openings on its outer
walls, which it lays out from the drawing, move with it. They are derived, not
edited (`plan_diff.compare` no longer counts them toward the cap), and an edit
to a step the harness lays out is put back and refused, not reported as a change.

The plan and recipe are the ones a live run wrote (`fixtures/pi5_case_*.json`,
22 actions, 20 plan steps), replayed into a fresh kernel document with no model.
Only the planner, reviewer and builder are scripted. What this holds that the
unit tests cannot: that the BUILD of such an amendment works, not just that it
is allowed to start — the enclosure rebuilt, the kept posts replayed, the six
openings rebuilt in the grown box, and the GPIO slot (kept, 2 mm deep) handed to
the builder when the 4 mm lid it must now cut through breaks it.

SKIPS when no kernel is installed.
"""
import json
import os
import re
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
import session as design_session  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-board-amend-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd",
                              log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL

FIXTURE = json.loads((Path(__file__).parent / "fixtures"
                      / "pi5_case_20261014_000458.json").read_text())
healed, _n = rewind_edit.infer_plan_steps(FIXTURE["recipe"])
sess = design_session.DesignSession(
    id="kernel-board-amend", brief=FIXTURE["brief"], requirements=FIXTURE["requirements"],
    plan=json.loads(json.dumps(FIXTURE["plan"])), recipe=healed,
    materials_plan=FIXTURE["materials_plan"], ended="completed",
    sync=design_session.MATCH)

llm.ensure_fusion_ready()
llm.send_request_to_fusion("new_document")
state = llm.get_fusion_state()["state"]
error, _replayed, state = pipeline._replay_entries(healed, sess.plan, state,
                                                   render_last=False)
assert not error, error
# The real part had its material (an amend or an undo applies it again, and it is
# a feature on the log), so the baseline has it too.
assert pipeline._apply_material(pipeline._canonical_material(
    (sess.materials_plan or {}).get("material") or "")), "the material did not apply"
sess.snapshot = design_session.snapshot(llm.get_fusion_state()["state"])


def parts():
    st = llm.get_fusion_state()["state"]
    return {b["name"]: b for b in st["bodies"]}, st


section("the recorded Pi 5 build, replayed with no model")
before, st_before = parts()
check("the case is back: a Base with the ports and a Lid with its header slot",
      set(before) == {"Base", "Lid"} and before["Lid"]["through_holes"] == 1
      and before["Base"]["through_holes"] == 10, {n: b.get("through_holes") for n, b in before.items()})

PLAN = sess.plan
step2 = PLAN["steps"][1].split(". ", 1)[1]
EDITS = [{"op": "replace", "step": 2,
          "with": step2.replace("closure lip, closure=lip",
                                "closure screws, closure=screws, screw=M2.5, "
                                "screw_head=counterbore, lid_mm=4")}]
SAID: list[str] = []
SCOPES: list[list[int]] = []
AMENDED = {}


def builder_reply(prompt):
    scope = re.search(r"Build ONLY plan steps? ([0-9, and]+)", prompt).group(1)
    steps = [int(n) for n in re.findall(r"\d+", scope)]
    SCOPES.append(steps)
    actions = []
    for n in steps:
        if n == 2:
            old = next(e for e in sess.recipe if e["plan_step"] == 2)
            args = dict(old["args"], closure="screws", screw="M2.5",
                        screw_head="counterbore", lid_mm=4)
            actions.append({"action": "enclosure", "plan_step": 2, "args": args})
        elif n == 17:
            old = next(e for e in sess.recipe if e["plan_step"] == 17)
            actions.append({"action": old["action"], "plan_step": 17,
                            "args": dict(old["args"], depth_mm=4)})
        else:
            item = next(h for h in AMENDED["plan"]["harness_actions"]
                        if h["plan_step"] == n)
            actions.append({"action": item["action"], "plan_step": n,
                            "args": item["args"]})
    return {"tool": "run_actions", "actions": actions}


def by_prompt(prompt, image_path=None, text_model=None):
    if "THE CURRENT PLAN — ALL OF IT IS BUILT" in prompt:
        SAID.append("planner")
        reply = {"tool": "amend", "edits": EDITS}
    elif "THE CHANGE UNDER REVIEW" in prompt:
        SAID.append("reviewer")
        reply = {"tool": "verdict", "pass": True, "issues": []}
    elif "THIS BUILD IS A CHANGE TO A PART THAT IS ALREADY BUILT" in prompt:
        SAID.append("builder")
        reply = builder_reply(prompt)
    else:
        SAID.append("inspector")
        reply = {"tool": "verdict", "pass": True, "issues": []}
    return json.dumps({"thought": "scripted", **reply})


_real_stage = pipeline.stage_amend_plan


def spy(*args, **kwargs):
    out = _real_stage(*args, **kwargs)
    if not isinstance(out, str):
        AMENDED["plan"], AMENDED["amended"] = out.plan, out
    return out


section("\"use screws\" on the Pi 5 case is one amendment, and it builds")
pipeline.emit = lambda kind, **kw: None
pipeline.stage_amend_plan = spy
_real_model = pipeline.call_vision_model
pipeline.call_vision_model = by_prompt
try:
    summary = pipeline.run_from(
        sess, "amend", "Change the enclosure step to use screws with counterbored "
                       "holes for M2.5 screws")
finally:
    pipeline.call_vision_model = _real_model
    pipeline.stage_amend_plan = _real_stage
after, st_after = parts()
amended = AMENDED["amended"]
check("one edit from the planner is allowed through, with the box's six ports and "
      "its own step as the changed steps",
      amended.changed() == [2, 11, 12, 13, 14, 15, 16], amended.changed())
check("  ...the box's growth is set as parameters: 92 x 62 -> 100 x 69",
      amended.parameters.get("outer_length") == 100.0
      and amended.parameters.get("outer_width") == 69.0, amended.parameters)
check("  ...the enclosure, the six openings and the kept GPIO slot the thicker lid "
      "broke were each built by the builder, in that order",
      SCOPES == [[2], [11, 12, 13, 14, 15, 16], [17]], SCOPES)
check("  ...and it ended as a change, not as a refusal or a rollback",
      summary.startswith("Changed the part:") and "back as it was" not in summary, summary)
check("  ...the lid has its four screw holes and the slot: five through-holes",
      after["Lid"]["through_holes"] == 5, after["Lid"].get("through_holes"))
check("  ...the box is bigger, and the base still has its ten openings",
      after["Base"]["volume_cm3"] > before["Base"]["volume_cm3"]
      and after["Base"]["through_holes"] == 10, (after["Base"]["volume_cm3"],
                                                  before["Base"]["volume_cm3"]))
rj45 = next(e for e in sess.recipe if e["plan_step"] == 11)
check("  ...the ports were rebuilt on the grown box's wall: the RJ45 is further out",
      rj45["args"]["center_x_mm"] > 46, rj45["args"])
check("  ...with the session holding the changed recipe, and the one before it",
      len(sess.recipe) == 22 and sess.previous
      and len(sess.previous["recipe"]) == 22, (len(sess.recipe), bool(sess.previous)))

undone = pipeline.run_from(sess, "undo")
back, _ = parts()
check("undo puts the case back exactly, with no model call",
      undone.startswith("Undid the last change")
      and back["Lid"]["volume_cm3"] == before["Lid"]["volume_cm3"]
      and back["Base"]["volume_cm3"] == before["Base"]["volume_cm3"]
      and back["Lid"]["through_holes"] == 1, (undone, {n: b["volume_cm3"] for n, b in back.items()}))

section("an edit to a step the harness lays out is refused, and changes nothing")
SAID.clear()
gpio = next(n for n, st in enumerate(sess.plan["steps"], 1) if "GPIO header slot" in st)
EDITS[:] = [{"op": "replace", "step": gpio, "with": sess.plan["steps"][gpio - 1]
             .split(". ", 1)[1].replace("length_mm=51.8", "length_mm=60")}]
pipeline.call_vision_model = by_prompt
try:
    summary = pipeline.run_from(sess, "amend", "Make the header slot wider")
finally:
    pipeline.call_vision_model = _real_model
now, st_now = parts()
check("the harness puts it back, and the run says so instead of 'changed the part'",
      summary.startswith("I could not make that as a change to the part")
      and f"lays out step {gpio} from the board's drawing" in summary
      and "would do nothing" in summary, summary)
check("  ...nothing was built: no builder, and the part is as it was",
      "builder" not in SAID
      and now["Lid"]["volume_cm3"] == before["Lid"]["volume_cm3"]
      and len(st_now["timeline"]) == len(st_before["timeline"]), (SAID, len(st_now["timeline"])))

KERNEL.stop()
raise SystemExit(report(min_checks=12))
