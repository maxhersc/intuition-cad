"""ISO 1207 slotted cheese head screws placed in the real kernel (parts library, flat-pan-heads family).

Only ISO 1207 of the family has a `body` (a cylinder head and a shank; the slot
is a box and is not modelled). Every size is built with `place_part` and its
volume and box are compared with ARITHMETIC from the entry's numbers; one is
mated into a plate hole and read with `fit`. SKIPS when no kernel is installed.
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
SIZES = ["2", "2.5", "3", "4", "5", "6", "8"]
REV = {f"iso-1207-m{s}": LIB.entries[f"iso-1207-m{s}"]["revision"] for s in SIZES}
TOP = 'faces(normal="+z", at="max z")'
UNDER = 'faces(normal="-z", at="min z")'
HOLE = 'faces(kind="cylinder", dia=3.4)'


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


SCREW_MATES = f'head_seat=Plate:{TOP}; shank=Plate:{HOLE}'
def val(eid, n):
    return LIB.entries[eid]["params"][n]["value"]

section("every ISO 1207 size is built from its entry's numbers")
for s in SIZES:
    eid = f"iso-1207-m{s}"
    new(f"fph-{s}")
    plate(hole_dia=val(eid, "thread_dia") + 0.4)
    hole = f'faces(kind="cylinder", dia={val(eid, "thread_dia") + 0.4})'
    L = 10.0
    reply = place(eid, "Screw", f'head_seat=Plate:{TOP}; shank=Plate:{hole}', length=L, role="reference")
    check(f"M{s}: placed", reply["status"] == "success", reply["error"])
    dk, k, d = val(eid, "head_dia"), val(eid, "head_height"), val(eid, "thread_dia")
    want = math.pi * (dk / 2) ** 2 * k + math.pi * (d / 2) ** 2 * L
    check(f"  volume {want:.2f} mm3 (head cylinder + shank)", near(mm3("Screw"), want, 0.01 * want + 0.05), mm3("Screw"))
    b = box("Screw")
    check(f"  box: z from {5 - L} to {5 + k}, head width {dk}",
          near(b["min"][2], 5 - L, 1e-3) and near(b["max"][2], 5 + k, 1e-3)
          and near(b["max"][0] - b["min"][0], dk, 1e-3), b)

section("an M4 cheese head screw in a plate: fit")
new("fph-fit")
plate(hole_dia=4.4)
reply = place("iso-1207-m4", "Screw", f'head_seat=Plate:{TOP}; shank=Plate:faces(kind="cylinder", dia=4.4)', length=8)
check("placed", reply["status"] == "success", reply["error"])
f = fit("Screw", min_engagement_mm=4)
check("it fits: no overlap, 5 mm in the 5 mm plate, a 0.2 mm gap all round",
      f["fits"] is True and f["interference"]["total_volume_mm3"] == 0.0
      and f["engagement"]["engagement_mm"] == 5.0 and f["clearance"]["axis_gap_mm"] == 0.2, f)

KERNEL.stop() if hasattr(KERNEL, "stop") else None
raise SystemExit(report(min_checks=23))
