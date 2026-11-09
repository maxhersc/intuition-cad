"""The motion family in the real kernel: the LM8UU linear bearing built from its entry.

`test_parts_motion` checks the numbers against themselves; this is where the one
entry with a `body` meets a kernel. Expected figures are ARITHMETIC (a tube's
volume), never read back from the code under test. Held: the solid is the
entry's 8 x 15 x 24 tube exactly; it is placed on a shaft by its bore and `fit`
reads it; the proposed and body-less motion entries are refused by `place_part`.

SKIPS when no kernel is installed.
"""
import math
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"

import fusion_actions  # noqa: E402
import llm  # noqa: E402
import parts_library  # noqa: E402
import pipeline  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-parts-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None

MODEL_CALLS: list[str] = []


def no_model(*args, **kwargs):
    MODEL_CALLS.append("called")
    raise AssertionError("a model was reached")


pipeline.call_vision_model = pipeline.get_agent_decision = pipeline.lead_turn = no_model

LIB = parts_library.library()
REV = {i: LIB.entries[i]["revision"] for i in ("iso-4762-m8", "lm8uu", "nema17-42-frame", "lm10uu")}
TOP = 'faces(normal="+z", at="max z")'
UNDER = 'faces(normal="-z", at="min z")'
HOLE = 'faces(kind="cylinder", dia=8.4)'


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")
    return sid


def run(script):
    return llm.run_script_in_fusion(script)


def act(action, **args):
    """Render a catalog action as the pipeline does, and run it."""
    return run(fusion_actions.render(fusion_actions.get(action), args))


def place(part, name, mates, length=None, **extra):
    args = {"part_id": part, "revision": REV[part], "result_name": name, "mates": mates, **extra}
    if length is not None:
        args["length_mm"] = length
    return act("place_part", **args)


def plate(hole_dia=3.4, thick=5.0, at=(7.0, -4.0)):
    assert act("extrude_rectangle", body_name="Plate", length_mm=40.0, width_mm=30.0,
               height_mm=thick)["status"] == "success"
    reply = run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[{at[0]}], "
                f"centers_v_mm=[{at[1]}], dia_mm={hole_dia})")
    assert reply["status"] == "success", reply["error"]


def state():
    return llm.get_fusion_state()["state"]


def info(name):
    return next((b for b in state()["bodies"] if b["name"] == name), None)


def mm3(name):
    return info(name)["volume_cm3"] * 1000.0


def box(name):
    return info(name)["bounding_box_mm"]


def fit(name, **kw):
    return llm.measure("fit", body=name, **kw)


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def last_line(reply):
    return (reply["error"] or "").strip().splitlines()[-1] if reply["error"] else ""


def near(a, b, tol=0.15):
    return a is not None and abs(a - b) <= tol



section("on an 8 mm shaft: an M8 screw's shank stands in for the rod")
new("mot-shaft")
assert act("extrude_rectangle", body_name="Plate", length_mm=40.0, width_mm=30.0, height_mm=5.0)["status"] == "success"
assert run("ops.drill(body_name='Plate', on_face='%s', centers_u_mm=[0.0], centers_v_mm=[0.0], dia_mm=8.4)" % TOP)["status"] == "success"
assert place("iso-4762-m8", "Rod", f'head_seat=Plate:{TOP}; shank=Plate:{HOLE}', length=40)["status"] == "success"
reply = place("lm8uu", "Bearing", f'seat_top=Plate:{UNDER}; bore=Rod:faces(kind="cylinder", dia=8)', role="reference")
check("the bearing hangs under the plate on the rod, by its far end face and its bore",
      reply["status"] == "success", reply["error"])
if reply["status"] == "success":
    b = box("Bearing")
    want = math.pi * (7.5 ** 2 - 4.0 ** 2) * 24.0
    check(f"  its volume is pi (7.5^2 - 4^2) x 24 = {want:.1f} mm3", near(mm3("Bearing"), want, 0.5), mm3("Bearing"))
    check("  one end on the plate's underside: z -24 to 0", near(b["min"][2], -24.0, 1e-3) and near(b["max"][2], 0.0, 1e-3), b)
    check("  24 long, Ø15 across", near(b["max"][2] - b["min"][2], 24.0, 1e-3)
          and near(b["max"][0] - b["min"][0], 15.0, 1e-3), b)
    check("  coaxial with the rod at the origin of the plate's hole (x, y centred on 0)",
          near((b["min"][0] + b["max"][0]) / 2, 0.0, 1e-3) and near((b["min"][1] + b["max"][1]) / 2, 0.0, 1e-3), b)
    f = fit("Bearing")
    check("  fit reads it: the bore (Ø8) is on the shank's Ø8, so nothing overlaps the rod",
          f["interference"]["total_volume_mm3"] < 0.5, f["interference"])
else:
    print("  note: refused:", last_line(reply))

section("an entry with no body, and a proposed one, cannot be placed")
new("mot-nobody")
for pid in ("nema17-42-frame", "lm10uu"):
    try:
        act("place_part", part_id=pid, revision=REV[pid], result_name="X", mates="bore=Plate:" + TOP)
        wrong = ""
    except fusion_actions.ActionError as exc:
        wrong = str(exc)
    check(f"{pid}: place_part is refused before any script runs, saying why", "cannot be placed" in wrong
          or "no solid" in wrong or "proposed" in wrong, wrong)

raise SystemExit(report(min_checks=8))
