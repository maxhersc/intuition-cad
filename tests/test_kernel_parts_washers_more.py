"""The flat washers of `washers-more` (ISO 7090, 7092, 7093-1) built in the real
kernel by `place_part`: each solid's volume and box against arithmetic from the
entry's own numbers, then one washer mated onto a plate and a screw and read by
`fit`. SKIPS when no kernel is installed. Lock washers have no body.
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

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-washers-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "f.png", "RIGHT": TMP / "r.png", "TOP": TMP / "t.png"}
llm.REVIEW_SHEET_PATH = TMP / "s.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None

LIB = parts_library.library()
UNDER = 'faces(normal="-z", at="min z")'
TOP = 'faces(normal="+z", at="max z")'


def run(script):
    return llm.run_script_in_fusion(script)


def act(action, **args):
    return run(fusion_actions.render(fusion_actions.get(action), args))


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")


def info(name):
    return next((b for b in llm.get_fusion_state()["state"]["bodies"] if b["name"] == name), None)


def near(a, b, tol=0.05):
    return a is not None and abs(a - b) <= tol


def plate(hole):
    assert act("extrude_rectangle", body_name="Plate", length_mm=80.0, width_mm=60.0,
               height_mm=5.0)["status"] == "success"
    r = run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[7.0], centers_v_mm=[-4.0], dia_mm={hole})")
    assert r["status"] == "success", r["error"]


flat = sorted(i for i, e in LIB.entries.items()
              if e.get("body") and i.startswith(("iso-7090-", "iso-7092-", "iso-7093-1-")))
check("23 flat washers carry a body", len(flat) == 23, len(flat))

section("every solid is its entry's annulus")
for eid in flat:
    e = LIB.entries[eid]
    d, D, t = (e["params"][n]["value"] for n in ("inner_dia", "outer_dia", "thickness"))
    new("w-" + eid)
    plate(d)
    r = act("place_part", part_id=eid, revision=e["revision"], result_name="W",
            mates=f'seat=Plate:{UNDER}; bore=Plate:faces(kind="cylinder", dia={d})')
    check(f"{eid}: placed", r["status"] == "success", r["error"])
    w = info("W")
    want = math.pi * (D ** 2 - d ** 2) / 4 * t
    check(f"{eid}: volume {want:.2f} mm3", near(w["volume_cm3"] * 1000, want, max(0.05, want * 2e-3)),
          w["volume_cm3"] * 1000)
    b = w["bounding_box_mm"]
    check(f"{eid}: {D} across, {t} thick, hanging below the plate, on the hole's axis",
          near(b["max"][0] - b["min"][0], D) and near(b["min"][2], -t) and near(b["max"][2], 0.0)
          and near((b["min"][0] + b["max"][0]) / 2, 7.0) and near((b["min"][1] + b["max"][1]) / 2, -4.0), b)

section("one washer on a plate and an M3 screw, read by fit")
new("w-fit")
plate(3.4)
sc = LIB.entries["iso-4762-m3"]
r = act("place_part", part_id="iso-4762-m3", revision=sc["revision"], result_name="Screw", length_mm=8,
        role="reference", mates=f'head_seat=Plate:{TOP}; shank=Plate:faces(kind="cylinder", dia=3.4)')
check("screw placed", r["status"] == "success", r["error"])
e = LIB.entries["iso-7093-1-m3"]
r = act("place_part", part_id="iso-7093-1-m3", revision=e["revision"], result_name="Washer",
        mates=f'seat=Plate:{UNDER}; bore=Screw:faces(kind="cylinder", dia=3)')
check("an ISO 7093-1 M3 washer goes under the plate on the shank", r["status"] == "success", r["error"])
f = llm.measure("fit", body="Screw", min_clearance_mm=0.1)
check("the screw still fits: no overlap with the washer", f["interference"]["total_volume_mm3"] == 0.0,
      f["interference"])
check("the washer's bore leaves 0.1 mm round the shank, the nearest thing",
      f["clearance"]["nearest"] == "Washer" and near(f["clearance"]["gap_mm"], 0.1, 1e-6), f["clearance"])

raise SystemExit(report(min_checks=50))
