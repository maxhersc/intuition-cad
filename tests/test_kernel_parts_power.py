"""Library batteries built in the real kernel (parts library, power family).

Every solid is checked against ARITHMETIC (a cylinder's volume and box from the
entry's own numbers, read through `parts_library.solid_spec`, never from the code
under test), then a CR2032 is seated in a hole of a plate and `fit` is read.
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

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-parts-power-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "f.png", "RIGHT": TMP / "r.png", "TOP": TMP / "t.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None

LIB = parts_library.library()
CELLS = ["iec-cr2032", "iec-cr2025", "iec-cr2016", "iec-cr1220", "iec-cr2450", "iec-lr44",
         "iec-lr6-aa", "iec-lr03-aaa", "iec-lr14-c", "iec-lr20-d",
         "panasonic-ncr18650b", "molicel-inr21700-p42a"]
TOP = 'faces(normal="+z", at="max z")'


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")


def act(action, **args):
    return llm.run_script_in_fusion(fusion_actions.render(fusion_actions.get(action), args))


def state():
    return llm.get_fusion_state()["state"]


def info(name):
    return next((b for b in state()["bodies"] if b["name"] == name), None)


def near(a, b, tol=0.05):
    return a is not None and abs(a - b) <= tol


def dims(eid):
    e = LIB.entries[eid]
    d = e["params"]["dia"]["value"]
    h = e["params"]["height" if "height" in e["params"] else "overall_length"]["value"]
    return d, h


section("every cell is a cylinder of its own numbers")
new("pw-all")
for eid in CELLS:
    d, h = dims(eid)
    name = "C_" + eid.replace("-", "_").replace(".", "_")
    # a cell rests on the plate's top, lined up with a hole through it
    reply = None
    new("pw-" + eid)
    assert act("extrude_rectangle", body_name="Plate", length_mm=60.0, width_mm=60.0, height_mm=5.0)["status"] == "success"
    assert llm.run_script_in_fusion(f"ops.hole(body_name='Plate', center_x_mm=0.0, center_y_mm=0.0, dia_mm={d + 0.4})")["status"] == "success"
    reply = act("place_part", part_id=eid, revision=LIB.entries[eid]["revision"], result_name="Cell",
                mates=f'seat=Plate:{TOP}; shaft=Plate:faces(kind="cylinder", dia={d + 0.4})', role="reference")
    check(f"{eid}: placed on a plate over a hole", reply["status"] == "success", reply["error"])
    if reply["status"] != "success":
        continue
    b = info("Cell")
    want = math.pi * (d / 2) ** 2 * h
    check(f"{eid}: volume is pi r^2 h = {want:.1f} mm3", near(b["volume_cm3"] * 1000, want, max(0.2, want * 1e-3)), b["volume_cm3"] * 1000)
    bb = b["bounding_box_mm"]
    check(f"{eid}: sits on the plate top (z 5) and is {h} mm tall, {d} mm across",
          near(bb["min"][2], 5.0, 1e-3) and near(bb["max"][2], 5.0 + h, 1e-3)
          and near(bb["max"][0] - bb["min"][0], d, 0.02), bb)

section("a CR2032 in a pocket: fit")
new("pw-fit")
assert act("extrude_rectangle", body_name="Base", length_mm=40.0, width_mm=40.0, height_mm=2.0)["status"] == "success"
assert act("extrude_rectangle", body_name="Ring", length_mm=40.0, width_mm=40.0, height_mm=5.0)["status"] == "success"
assert llm.run_script_in_fusion("ops.transform(body_name='Ring', dz_mm=2.0)")["status"] == "success"
assert llm.run_script_in_fusion("ops.hole(body_name='Ring', center_x_mm=0.0, center_y_mm=0.0, dia_mm=20.4)")["status"] == "success"
eid = "iec-cr2032"
reply = act("place_part", part_id=eid, revision=LIB.entries[eid]["revision"], result_name="Cell",
            mates='seat=Base:faces(normal="+z", at="max z"); shaft=Ring:faces(kind="cylinder", dia=20.4)')
check("a CR2032 is seated on the floor of the Ø20.4 pocket", reply["status"] == "success", reply["error"])
f = llm.measure("fit", body="Cell", min_clearance_mm=0.05)
check("it fits: nothing overlaps", f["fits"] is True and f["interference"]["total_volume_mm3"] == 0.0, f)
check("  the gap all round is the pocket's radius less the cell's: 0.2 mm",
      near(f["clearance"].get("axis_gap_mm"), 0.2, 1e-3), f["clearance"])
bb = info("Cell")["bounding_box_mm"]
check("  its top is 3.2 above the floor (z 2 to 5.2), below the ring's top (z 7)",
      near(bb["min"][2], 2.0, 1e-3) and near(bb["max"][2], 5.2, 1e-3), bb)

new("pw-tight")
assert act("extrude_rectangle", body_name="Base", length_mm=40.0, width_mm=40.0, height_mm=2.0)["status"] == "success"
assert act("extrude_rectangle", body_name="Ring", length_mm=40.0, width_mm=40.0, height_mm=5.0)["status"] == "success"
assert llm.run_script_in_fusion("ops.transform(body_name='Ring', dz_mm=2.0)")["status"] == "success"
assert llm.run_script_in_fusion("ops.hole(body_name='Ring', center_x_mm=0.0, center_y_mm=0.0, dia_mm=19.0)")["status"] == "success"
reply = act("place_part", part_id=eid, revision=LIB.entries[eid]["revision"], result_name="Cell",
            mates='seat=Base:faces(normal="+z", at="max z"); shaft=Ring:faces(kind="cylinder", dia=19)')
f = llm.measure("fit", body="Cell")
want = (math.pi * (10.0 ** 2 - 9.5 ** 2)) * 3.2
check(f"a Ø19 pocket is too small: overlap {want:.1f} mm3 found", f["fits"] is False
      and near(f["interference"]["total_volume_mm3"], want, 0.5), f["interference"])

raise SystemExit(report(min_checks=30))
