"""The nuts-more family placed in the real kernel (PARTS_LIBRARY.md step 4).

Every entry that has a body (ISO 4035, ISO 7040, DIN EN 1661: 19 nuts) is built
with `place_part` onto a plate with a hole, and its volume and box are compared
with ARITHMETIC from the entry's own numbers (a hexagon less the bore; for a
flange, the disc under the hexagon). One nut is then mated on a screw and read by
`fit`. SKIPS when no kernel is installed.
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
import hand_edit  # noqa: E402
import llm  # noqa: E402
import parts_library  # noqa: E402
import pipeline  # noqa: E402
import session as design_session  # noqa: E402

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
REV = {i: LIB.entries[i]["revision"] for i in ("iso-4762-m3", "iso-4032-m3", "iso-7089-m3")}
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



IDS = sorted(i for i, e in LIB.entries.items() if i.startswith(("iso-4035-", "iso-7040-", "din-en-1661-")))
hex_area = lambda flats: math.sqrt(3) / 2 * flats ** 2
V = lambda i, n: LIB.entries[i]["params"][n]["value"]
REV = {i: LIB.entries[i]["revision"] for i in IDS + ["iso-4762-m3"]}

section("every nut with a body is built from its numbers")
check("19 nuts have a body", len(IDS) == 19, IDS)
for n, pid in enumerate(IDS):
    d = V(pid, "thread_dia")
    h = V(pid, "height") if pid.startswith("iso-7040") else V(pid, "thickness")
    hole = d + 0.2
    new(f"nm-{n}")
    plate(hole_dia=hole, thick=5.0, at=(0.0, 0.0))
    reply = place(pid, "Nut", f'seat=Plate:{TOP}; bore=Plate:faces(kind="cylinder", dia={hole})')
    if reply["status"] != "success":
        check(f"{pid} is placed", False, reply["error"])
        continue
    want = hex_area(V(pid, "across_flats")) * h - math.pi * (d / 2) ** 2 * h
    if pid.startswith("din-en-1661"):
        c = V(pid, "flange_thickness")
        want = (math.pi * (V(pid, "flange_dia") / 2) ** 2 * c + hex_area(V(pid, "across_flats")) * (h - c)
                - math.pi * (d / 2) ** 2 * h)
    b = box("Nut")
    check(f"{pid}: volume {want:.2f} mm3 and z 5 to {5 + h:g}",
          near(mm3("Nut"), want, 0.01 * want) and near(b["min"][2], 5.0, 1e-3) and near(b["max"][2], 5 + h, 1e-3),
          (mm3("Nut"), want, b))

section("a thin nut on a screw: it fits")
new("nm-fit")
plate()
assert act("place_part", part_id="iso-4762-m3", revision=REV["iso-4762-m3"], result_name="Screw",
           mates=f'head_seat=Plate:{TOP}; shank=Plate:{HOLE}', length_mm=8)["status"] == "success"
reply = place("iso-4035-m3", "Jam", f'seat=Plate:{UNDER}; bore=Screw:faces(kind="cylinder", dia=3)')
check("an ISO 4035 M3 nut goes on the screw's shank, under the plate", reply["status"] == "success", reply["error"])
f = fit("Jam")
check("  it fits: no overlap with the plate or the screw", f["fits"] is True
      and f["interference"]["total_volume_mm3"] == 0.0, f)
b = box("Jam")
check("  1.8 thick below the plate: z -1.8 to 0", near(b["min"][2], -1.8, 1e-3) and near(b["max"][2], 0.0, 1e-3), b)

raise SystemExit(report(min_checks=23))
