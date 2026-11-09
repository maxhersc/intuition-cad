"""Library bearings built and mated in the real kernel (PARTS_LIBRARY.md, step 4, family `bearings`).

Modelled on `test_kernel_parts`. Every one of the 25 bearings is placed with
`place_part` on a plate over a pin of its own bore, and the solid is compared
with ARITHMETIC, never with the code under test: the ring's volume
pi/4 (D^2 - d^2) B and its box (D across, B high, sitting on the plate). Then a
608 is read by `fit`: on a snug 8 mm pin nothing overlaps; on a 8.2 mm pin the
overlap is the pin's extra ring through the bore, 7 mm long. Balls and races are
not modelled, so the ring is all there is to compare.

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

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-bearings-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None

LIB = parts_library.library()
IDS = sorted(i for i in LIB.entries if i.startswith("bearing-"))
TOP = 'faces(normal="+z", at="max z")'


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")


def run(script):
    return llm.run_script_in_fusion(script)


def act(action, **args):
    return run(fusion_actions.render(fusion_actions.get(action), args))


def state():
    return llm.get_fusion_state()["state"]


def info(name):
    return next((b for b in state()["bodies"] if b["name"] == name), None)


def near(a, b, tol=0.05):
    return a is not None and abs(a - b) <= tol


def setup(pin_dia):
    """A plate (top at z 5) with a pin of *pin_dia* standing on it at (20, 15)."""
    assert act("extrude_rectangle", body_name="Plate", length_mm=60.0, width_mm=40.0,
               height_mm=5.0)["status"] == "success"
    top = run(f"ops.rod(body_name='Pin', axis='z', start_x_mm=20, start_y_mm=15, start_z_mm=5, "
              f"length_mm=30, dia_mm={pin_dia}, operation='new')")
    assert top["status"] == "success", top["error"]


def place(pid, name="Bearing", role="reference"):
    return act("place_part", part_id=pid, revision=LIB.entries[pid]["revision"], result_name=name,
               mates=f'seat=Plate:{TOP}; bore=Pin:faces(kind="cylinder", dia={LIB.entries[pid]["params"]["bore_dia"]["value"]})',
               role=role)


section("every bearing, built from its entry and put on a pin of its bore")
check("there are 25 bearings to build", len(IDS) == 25, IDS)
for pid in IDS:
    p = LIB.entries[pid]["params"]
    d, D, B = (p[k]["value"] for k in ("bore_dia", "outer_dia", "width"))
    new("bearing-" + pid)
    setup(d)
    reply = place(pid)
    if reply["status"] != "success":
        check(f"{pid} is placed", False, reply["error"])
        continue
    b = info("Bearing")
    want = math.pi / 4 * (D * D - d * d) * B
    vol = b["volume_cm3"] * 1000.0
    box = b["bounding_box_mm"]
    ok = (near(vol, want, max(0.2, want * 1e-3))
          and near(box["max"][2] - box["min"][2], B, 1e-3) and near(box["min"][2], 5.0, 1e-3)
          and near(box["max"][0] - box["min"][0], D, 1e-2) and near((box["min"][0] + box["max"][0]) / 2, 20.0, 1e-2)
          and near((box["min"][1] + box["max"][1]) / 2, 15.0, 1e-2))
    check(f"{pid}: ring {D} x {d} x {B} is {want:.1f} mm3 and sits on the plate (z 5 to {5 + B}) on the pin's axis",
          ok, (vol, want, box))

section("a 608 on a snug pin fits; on a pin 0.2 mm too fat it overlaps by arithmetic")
new("bearing-fit")
setup(8.0)
check("a 608 is placed on the 8 mm pin", place("bearing-608")["status"] == "success")
f = llm.measure("fit", body="Bearing")
check("it fits: no overlap", f["fits"] is True and f["interference"]["total_volume_mm3"] == 0.0, f)
check("it rests on the plate", "Plate" in f["resting_on"], f["resting_on"])
new("bearing-fat")
setup(8.2)
rep = run(fusion_actions.render(fusion_actions.get("place_part"), dict(
    part_id="bearing-608", revision=LIB.entries["bearing-608"]["revision"], result_name="Bearing",
    mates=f'seat=Plate:{TOP}; bore=Pin:faces(kind="cylinder", dia=8.2)', role="reference")))
check("the mate is by the pin's own face, so it is placed", rep["status"] == "success", rep["error"])
f = llm.measure("fit", body="Bearing")
want = math.pi / 4 * (8.2 ** 2 - 8.0 ** 2) * 7
check(f"the 8.2 pin through the 8 bore overlaps by {want:.2f} mm3 and does not fit",
      f["fits"] is False and near(f["interference"]["total_volume_mm3"], want, 0.05), f["interference"])

raise SystemExit(report(min_checks=30))
