"""ISO 4014 / ISO 4017 hex head bolts placed in the real kernel (parts library, step 4).

Every new solid is built with `place_part` and compared with ARITHMETIC over the
entry's own numbers (a hexagon's area times its height, a cylinder's volume),
never read back from the code under test; one bolt is then mated into a plate
hole and `fit` is read. SKIPS when no kernel is installed.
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

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-hexbolts-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None

LIB = parts_library.library()
SIZES = ["m3", "m4", "m5", "m6", "m8", "m10", "m12"]
IDS = [f"iso-{std}-{s}" for std in ("4014", "4017") for s in SIZES]
TOP = 'faces(normal="+z", at="max z")'


def pv(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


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


def near(a, b, tol=0.15):
    return a is not None and abs(a - b) <= tol


hex_area = lambda flats: math.sqrt(3) / 2 * flats ** 2
LEN = 25.0

section("every new entry builds, and its volume and box are the entry's arithmetic")
for i in IDS:
    new("hb-" + i)
    d, af, k = pv(i, "thread_dia"), pv(i, "across_flats"), pv(i, "head_height")
    # a free-standing bolt needs mates; stand it on a plate with a hole
    assert act("extrude_rectangle", body_name="Plate", length_mm=60.0, width_mm=60.0, height_mm=5.0)["status"] == "success"
    hole = d + 0.4
    r = run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[0.0], centers_v_mm=[0.0], dia_mm={hole})")
    assert r["status"] == "success", r["error"]
    reply = act("place_part", part_id=i, revision=LIB.entries[i]["revision"], result_name="Bolt",
                mates=f'head_seat=Plate:{TOP}; shank=Plate:faces(kind="cylinder", dia={hole})',
                length_mm=LEN, role="reference")
    check(f"{i}: placed", reply["status"] == "success", reply["error"])
    b = info("Bolt")
    want = hex_area(af) * k + math.pi * (d / 2) ** 2 * LEN
    check(f"{i}: volume {want:.2f} mm3 (hexagon x k + shank)", near(b["volume_cm3"] * 1000.0, want, max(0.3, want * 0.002)),
          b["volume_cm3"] * 1000.0)
    bb = b["bounding_box_mm"]
    check(f"{i}: z from 5-{LEN:g} to 5+k", near(bb["min"][2], 5 - LEN, 1e-3) and near(bb["max"][2], 5 + k, 1e-3), bb)
    check(f"{i}: head across corners {af / math.cos(math.radians(30)):.3f} along x",
          near(bb["max"][0] - bb["min"][0], af / math.cos(math.radians(30)), 1e-3), bb)

section("a bolt in a clearance hole: fit reads no overlap and the engagement")
new("hb-fit")
i = "iso-4014-m8"
assert act("extrude_rectangle", body_name="Plate", length_mm=60.0, width_mm=60.0, height_mm=10.0)["status"] == "success"
assert run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[5.0], centers_v_mm=[-3.0], dia_mm=9.0)")["status"] == "success"
reply = act("place_part", part_id=i, revision=LIB.entries[i]["revision"], result_name="Bolt",
            mates=f'head_seat=Plate:{TOP}; shank=Plate:faces(kind="cylinder", dia=9)', length_mm=16.0)
check("M8 ISO 4014 bolt goes in a Ø9 hole", reply["status"] == "success", reply["error"])
f = llm.measure("fit", body="Bolt", min_engagement_mm=8)
check("it fits, with nothing overlapping", f["fits"] is True and f["interference"]["total_volume_mm3"] == 0.0, f)
check("  10 mm of the 16 are in the plate; 6 mm are past it",
      f["engagement"]["engagement_mm"] == 10.0 and f["engagement"]["beyond_hole_mm"] == 6.0, f["engagement"])
check("  the gap all round is (9 - 8) / 2 = 0.5", f["clearance"]["axis_gap_mm"] == 0.5, f["clearance"])

raise SystemExit(report(min_checks=50))
