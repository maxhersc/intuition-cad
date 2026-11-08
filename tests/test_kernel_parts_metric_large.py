"""Library parts of family `metric-large` (M1.6, M10, M12 screws, nuts, washers) in the real kernel.

For each size a plate with the ISO 273 medium clearance hole is made, an ISO 4762
screw, an ISO 7089 washer and an ISO 4032 nut are placed by `place_part`, and the
solids are compared with ARITHMETIC on the entries' numbers (never read back from
the code under test); `fit` then reads the gap round the shank. SKIPS when no
kernel is installed.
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
    raise AssertionError("a model was reached")


pipeline.call_vision_model = pipeline.get_agent_decision = pipeline.lead_turn = no_model

LIB = parts_library.library()
TOP = 'faces(normal="+z", at="max z")'
UNDER = 'faces(normal="-z", at="min z")'


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")


def run(script):
    return llm.run_script_in_fusion(script)


def act(action, **args):
    return run(fusion_actions.render(fusion_actions.get(action), args))


def v(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


def place(eid, name, mates, length=None, **extra):
    args = {"part_id": eid, "revision": LIB.entries[eid]["revision"], "result_name": name,
            "mates": mates, **extra}
    if length is not None:
        args["length_mm"] = length
    return act("place_part", **args)


def info(name):
    return next((b for b in llm.get_fusion_state()["state"]["bodies"] if b["name"] == name), None)


def mm3(name):
    return info(name)["volume_cm3"] * 1000.0


def near(a, b, tol):
    return a is not None and abs(a - b) <= tol


hex_area = lambda flats: math.sqrt(3) / 2 * flats ** 2

# size: (plate thickness, screw length)
CASES = {"1.6": (3.0, 8.0), "10": (12.0, 30.0), "12": (14.0, 35.0)}
for n, (T, L) in CASES.items():
    section(f"M{n}: screw, washer, nut from the entries' numbers, in the ISO 273 medium hole")
    scr, nut, wsh, holes = (f"iso-4762-m{n}", f"iso-4032-m{n}", f"iso-7089-m{n}", f"iso-273-m{n}-holes")
    d = v(scr, "thread_dia")
    hole = v(holes, "clearance_medium")
    new(f"pp-ml-{n}")
    assert act("extrude_rectangle", body_name="Plate", length_mm=60.0, width_mm=60.0,
               height_mm=T)["status"] == "success"
    r = run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[0.0], centers_v_mm=[0.0], "
            f"dia_mm={hole})")
    check(f"a Ø{hole} hole in the plate", r["status"] == "success", r["error"])
    HOLE = f'faces(kind="cylinder", dia={hole})'
    r = place(scr, "Screw", f"head_seat=Plate:{TOP}; shank=Plate:{HOLE}", length=L, role="reference")
    check(f"the M{n} screw is placed", r["status"] == "success", r["error"])
    dk, k, s, t = (v(scr, x) for x in ("head_dia", "head_height", "hex_socket_size", "socket_depth_min"))
    want = math.pi * (dk / 2) ** 2 * k - hex_area(s) * t + math.pi * (d / 2) ** 2 * L
    check(f"  its volume is the arithmetic: {want:.2f} mm3", near(mm3("Screw"), want, max(0.01 * want, 0.02)), mm3("Screw"))
    b = info("Screw")["bounding_box_mm"]
    check(f"  head on the plate's top (z {T}), tip {L} below: z {T - L} to {T + k}",
          near(b["min"][2], T - L, 1e-3) and near(b["max"][2], T + k, 1e-3), b)
    check(f"  head diameter {dk} across x", near(b["max"][0] - b["min"][0], dk, 1e-2), b)
    r = place(wsh, "Washer", f'seat=Plate:{UNDER}; bore=Screw:faces(kind="cylinder", dia={d})')
    check("a washer on the plate's underside, on the shank", r["status"] == "success", r["error"])
    di, do, h = (v(wsh, x) for x in ("inner_dia", "outer_dia", "thickness"))
    want = math.pi * ((do / 2) ** 2 - (di / 2) ** 2) * h
    check(f"  its volume is the annulus: {want:.3f} mm3", near(mm3("Washer"), want, max(0.01 * want, 0.01)), mm3("Washer"))
    b = info("Washer")["bounding_box_mm"]
    check(f"  {h} thick below the plate: z {-h} to 0", near(b["min"][2], -h, 1e-3) and near(b["max"][2], 0.0, 1e-3), b)
    r = place(nut, "Nut", f'seat=Washer:{UNDER}; bore=Screw:faces(kind="cylinder", dia={d})', role="component")
    check("a nut on the washer's far face", r["status"] == "success", r["error"])
    af, m = v(nut, "across_flats"), v(nut, "thickness")
    want = hex_area(af) * m - math.pi * (d / 2) ** 2 * m
    check(f"  its volume is the hexagon less the bore: {want:.2f} mm3", near(mm3("Nut"), want, max(0.01 * want, 0.02)), mm3("Nut"))
    b = info("Nut")["bounding_box_mm"]
    check(f"  {m} thick below the washer: z {-h - m} to {-h}",
          near(b["min"][2], -h - m, 1e-3) and near(b["max"][2], -h, 1e-3), b)
    f = llm.measure("fit", body="Screw", min_clearance_mm=0.0)
    check("fit: no overlap with the plate, washer or nut", f["interference"]["total_volume_mm3"] == 0.0, f["interference"])
    check(f"  the gap round the shank is (hole - d)/2 = {(hole - d) / 2:.3f}",
          near(f["clearance"]["axis_gap_mm"], (hole - d) / 2, 1e-3), f["clearance"])

raise SystemExit(report(min_checks=36))
