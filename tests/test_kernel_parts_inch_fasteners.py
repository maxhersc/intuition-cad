"""The inch fastener entries built in the real kernel (parts-library step 4, inch-fasteners).

Every new ASME B18.3 screw and B18.2.2 nut is placed with `place_part` against a
plate whose hole is the entry's own free-fit clearance sheet, and its volume and
box are compared with ARITHMETIC over the entry's numbers (a cylinder, a hexagon
less its socket or bore), never read back from the code under test. One screw is
read with `fit` for the depth it goes into its hole and the gap round it.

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
SIZES = ["no2-56", "no4-40", "no6-32", "no8-32", "no10-24", "1-4-20", "5-16-18", "3-8-16", "1-2-13"]
TOP = 'faces(normal="+z", at="max z")'
UNDER = 'faces(normal="-z", at="min z")'
hex_area = lambda flats: math.sqrt(3) / 2 * flats ** 2


def val(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


def run(script):
    return llm.run_script_in_fusion(script)


def act(action, **args):
    return run(fusion_actions.render(fusion_actions.get(action), args))


def info(name):
    return next((b for b in llm.get_fusion_state()["state"]["bodies"] if b["name"] == name), None)


def near(a, b, tol):
    return a is not None and abs(a - b) <= tol


for slug in SIZES:
    section(f"{slug}: screw, nut and the plate hole of its own sheet")
    sid, nid, hid = f"asme-b18.3-{slug}", f"asme-b18.2.2-{slug}", f"asme-b1.1-{slug}-holes"
    llm.ensure_fusion_ready()
    llm.use_design("inch-" + slug)
    llm.send_request_to_fusion("new_document")
    free = val(hid, "clearance_free")
    maj = val(sid, "thread_dia")
    assert act("extrude_rectangle", body_name="Plate", length_mm=40.0, width_mm=30.0, height_mm=5.0)["status"] == "success"
    r = run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[7.0], centers_v_mm=[-4.0], dia_mm={free})")
    check(f"{slug}: the plate takes the sheet's free-fit hole {free} mm", r["status"] == "success", r["error"])
    hole = f'faces(kind="cylinder", dia={free})'
    L = 12.0
    r = act("place_part", part_id=sid, revision=LIB.entries[sid]["revision"], result_name="Screw",
            mates=f"head_seat=Plate:{TOP}; shank=Plate:{hole}", length_mm=L, role="reference")
    check(f"{slug}: the screw is placed", r["status"] == "success", r["error"])
    hd, hh = val(sid, "head_dia"), val(sid, "head_height")
    key, depth = val(sid, "hex_socket_size"), val(sid, "socket_depth_min")
    want = math.pi * (hd / 2) ** 2 * hh - hex_area(key) * depth + math.pi * (maj / 2) ** 2 * L
    got = info("Screw")["volume_cm3"] * 1000.0
    check(f"{slug}: screw volume is the arithmetic {want:.2f} mm3", near(got, want, 0.01 * want + 0.05), got)
    b = info("Screw")["bounding_box_mm"]
    check(f"{slug}: head sits on the plate top (z 5), tip L below, head width = head_dia",
          near(b["min"][2], 5 - L, 1e-2) and near(b["max"][2], 5 + hh, 1e-2)
          and near(b["max"][0] - b["min"][0], hd, 1e-2), b)
    r = act("place_part", part_id=nid, revision=LIB.entries[nid]["revision"], result_name="Nut",
            mates=f'seat=Plate:{UNDER}; bore=Screw:faces(kind="cylinder", dia={maj})', role="component")
    check(f"{slug}: the nut is placed on the plate underside, on the shank", r["status"] == "success", r["error"])
    af, th = val(nid, "across_flats"), val(nid, "thickness")
    want = hex_area(af) * th - math.pi * (maj / 2) ** 2 * th
    got = info("Nut")["volume_cm3"] * 1000.0
    check(f"{slug}: nut volume is the arithmetic {want:.2f} mm3", near(got, want, 0.01 * want + 0.05), got)
    b = info("Nut")["bounding_box_mm"]
    check(f"{slug}: nut is `thickness` thick below z 0", near(b["max"][2], 0.0, 1e-2) and near(b["min"][2], -th, 1e-2), b)
    f = llm.measure("fit", body="Screw", min_engagement_mm=4)
    check(f"{slug}: fit finds 5 mm of the screw in the hole and it fits",
          f["fits"] is True and f["engagement"]["engagement_mm"] == 5.0, f)

raise SystemExit(report(min_checks=60))
