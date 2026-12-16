"""The set screws and DIN 7984 screws placed in the real kernel (parts library, step 4).

Every solid is built with `place_part` and its volume and box compared with
ARITHMETIC over the entry's own numbers (never read back from the code under
test); a DIN 7984 screw is mated into a plate hole and `fit` is read; a set
screw is stood on a block and lined up with a plate's hole. SKIPS without a kernel.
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

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-set-screws-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png", "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None

LIB = parts_library.library()
SIZES = ["2", "2.5", "3", "4", "5", "6", "8"]
TOP = 'faces(normal="+z", at="max z")'


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")


def act(action, **args):
    return llm.run_script_in_fusion(fusion_actions.render(fusion_actions.get(action), args))


def place(part, name, mates, length, role="reference"):
    return act("place_part", part_id=part, revision=LIB.entries[part]["revision"], result_name=name,
               mates=mates, length_mm=length, role=role)


def info(name):
    return next((b for b in llm.get_fusion_state()["state"]["bodies"] if b["name"] == name), None)


def mm3(name):
    return info(name)["volume_cm3"] * 1000.0


def box(name):
    return info(name)["bounding_box_mm"]


def near(a, b, tol):
    return a is not None and abs(a - b) <= tol


def p(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


hexa = lambda flats: math.sqrt(3) / 2 * flats ** 2

# ═════════════════════════════════════════════════════════════════════════════
section("every new solid is built from the entry's numbers: volume and box")
LEN = 12.0
n = 0
for fam, point in ((4026, "point_dia"), (4027, "tip_flat_dia_max"), (4029, "cup_dia")):
    for s in SIZES:
        eid = f"iso-{fam}-m{s}"
        # A design of its own per screw: one design holding every block and
        # screw made each state read walk all of them, and the module took
        # 35 minutes (2026-12-16, the suite four at a time).
        new(f"ss-{fam}-{s}")
        # the tip seat is the plane Z=0; mate it to a face of its own block, the axis to nothing else is
        # needed for the solid: build it where the mates say, on a block beside the others
        name = f"B{fam}_{s}"
        assert act("extrude_rectangle", body_name=f"Block{n}", length_mm=30.0, width_mm=30.0, height_mm=5.0)["status"] == "success"
        top = 'faces(normal="+z", at="max z")'
        reply = llm.run_script_in_fusion(
            f"ops.drill(body_name='Block{n}', on_face='{top}', centers_u_mm=[7.0], centers_v_mm=[-4.0], "
            f"dia_mm={p(eid, 'thread_dia') + 0.4})")
        n += 1
        if reply["status"] != "success":
            check(f"{eid}: a hole for it", False, reply["error"])
            continue
        r = place(eid, name, f'tip_seat=Block{n-1}:{top}; '
                             f'shank=Block{n-1}:faces(kind="cylinder", dia={p(eid, "thread_dia") + 0.4})', LEN)
        check(f"{eid}: placed", r["status"] == "success", r["error"])
        if r["status"] != "success":
            continue
        d, sock, depth = p(eid, "thread_dia"), p(eid, "hex_socket_size"), p(eid, "socket_depth_min")
        want = math.pi * (d / 2) ** 2 * LEN - hexa(sock) * depth
        got = info(name)  # one state read for the volume and the box
        vol, b = got["volume_cm3"] * 1000.0, got["bounding_box_mm"]
        check(f"{eid}: volume {want:.3f} mm3 (cylinder less socket)", near(vol, want, 0.01 * want + 0.02), vol)
        check(f"{eid}: {LEN} mm long along the axis and the thread's diameter across",
              near(b["max"][2] - b["min"][2], LEN, 1e-3) and near(b["max"][0] - b["min"][0], d, 1e-3), b)

# ═════════════════════════════════════════════════════════════════════════════
section("a set screw stood on a block, lined up with a plate's hole, and fit")
new("ss-fit")
assert act("extrude_rectangle", body_name="Plate", length_mm=40.0, width_mm=30.0, height_mm=6.0)["status"] == "success"
assert act("extrude_rectangle", body_name="Block", length_mm=40.0, width_mm=30.0, height_mm=10.0)["status"] == "success"
assert llm.run_script_in_fusion("ops.transform(body_name='Block', dz_mm=-10.0)")["status"] == "success"
r = llm.run_script_in_fusion(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[7.0], centers_v_mm=[-4.0], dia_mm=4.2)")
check("a Ø4.2 hole in a 6 mm plate that sits on the block", r["status"] == "success", r["error"])
HOLE = 'faces(kind="cylinder", dia=4.2)'
BLOCK_TOP = 'faces(normal="+z", at="max z")'
r = place("iso-4026-m4", "Set", f"tip_seat=Block:{BLOCK_TOP}; shank=Plate:{HOLE}", 5.0)
check("an M4 flat point set screw 5 mm long bottoms on the block's top inside the plate's hole",
      r["status"] == "success", r["error"])
if r["status"] == "success":
    want = math.pi * 2 ** 2 * 5.0 - hexa(p("iso-4026-m4", "hex_socket_size")) * p("iso-4026-m4", "socket_depth_min")
    check(f"  its volume is the entry's arithmetic: {want:.3f} mm3", near(mm3("Set"), want, 0.05), mm3("Set"))
    b = box("Set")
    check("  its tip is on the block's top (z 0) and its drive end 5 mm up, on the hole's axis (7, -4)",
          near(b["min"][2], 0.0, 1e-3) and near(b["max"][2], 5.0, 1e-3)
          and near((b["min"][0] + b["max"][0]) / 2, 7.0, 1e-3) and near((b["min"][1] + b["max"][1]) / 2, -4.0, 1e-3), b)
    f = llm.measure("fit", body="Set", min_engagement_mm=4.0)
    check("  fit: it overlaps nothing, 5 mm of it are in the plate's hole (6 mm thick, screw 5 long)",
          f["fits"] is True and f["interference"]["total_volume_mm3"] == 0.0 and f["engagement"]["engagement_mm"] == 5.0, f)
    check("  the gap all round is the hole's radius less the shank's: 0.1 mm",
          near(f["clearance"]["axis_gap_mm"], 0.1, 1e-3), f["clearance"])

# ═════════════════════════════════════════════════════════════════════════════
section("a DIN 7984 screw in a plate hole: lower than an ISO 4762 head, and fit")
new("ss-din")
assert act("extrude_rectangle", body_name="Plate", length_mm=40.0, width_mm=30.0, height_mm=5.0)["status"] == "success"
r = llm.run_script_in_fusion(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[7.0], centers_v_mm=[-4.0], dia_mm=4.5)")
assert r["status"] == "success", r["error"]
eid = "din-7984-m4"
r = place(eid, "Low", f'head_seat=Plate:{TOP}; shank=Plate:faces(kind="cylinder", dia=4.5)', 8.0)
check("an M4 DIN 7984 screw 8 mm long goes in a Ø4.5 hole", r["status"] == "success", r["error"])
if r["status"] == "success":
    hd, hh, d = p(eid, "head_dia"), p(eid, "head_height"), p(eid, "thread_dia")
    want = math.pi * (hd / 2) ** 2 * hh - hexa(p(eid, "hex_socket_size")) * p(eid, "socket_depth_min") + math.pi * (d / 2) ** 2 * 8.0
    check(f"  its volume is the entry's arithmetic: {want:.3f} mm3", near(mm3("Low"), want, 0.1), mm3("Low"))
    b = box("Low")
    check("  the head is only 2.8 mm high: it spans z -3 to 7.8", near(b["min"][2], -3.0, 1e-3) and near(b["max"][2], 7.8, 1e-3), b)
    f = llm.measure("fit", body="Low", min_engagement_mm=4.0)
    check("  fit: it fits, with 5 mm in the hole and 3 mm past it",
          f["fits"] is True and f["engagement"]["engagement_mm"] == 5.0 and f["engagement"]["beyond_hole_mm"] == 3.0, f)
try:
    act("place_part", part_id="din-7984-m8", revision=LIB.entries["din-7984-m8"]["revision"], result_name="NoBody",
        mates=f'head_seat=Plate:{TOP}; shank=Plate:faces(kind="cylinder", dia=4.5)', length_mm=8.0, role="reference")
    why = ""
except fusion_actions.ActionError as exc:
    why = str(exc)
check("DIN 7984 M8 has no body (its socket depth is in dispute): it is refused at render, in words",
      "no solid defined" in why, why)

raise SystemExit(report(min_checks=60))
