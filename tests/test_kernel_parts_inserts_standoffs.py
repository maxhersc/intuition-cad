"""Heat-set inserts and hex standoffs placed in the real kernel (parts library step 4).

Each solid's volume and box are ARITHMETIC over the entry's numbers; an insert is
mated into a plate hole of its recommended size and `fit` is read. The knurl is
not modelled, so the insert is a plain cylinder of its outer diameter and the
overlap `fit` reports is the knurl interference's volume, by arithmetic. SKIPS
when no kernel is installed.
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
IDS = ("ruthex-insert-m3x5.7", "generic-heat-set-insert-m3", "cnc-kitchen-insert-m5x9.5",
       "wurth-wa-sstii-m3-sw5.5-ff", "wurth-wa-sstii-m2.5-sw5-ff")
REV = {i: LIB.entries[i]["revision"] for i in IDS}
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


def hole_sel(d):
    return f'faces(kind="cylinder", dia={d})'


section("inserts: built from the entry's numbers, mated into a plate hole of the recommended size")
new("pp-insert")
plate(hole_dia=4.0, thick=6.0)
reply = place("ruthex-insert-m3x5.7", "Ins", f"seat=Plate:{TOP}; body=Plate:{hole_sel(4.0)}", role="reference")
check("a ruthex M3 x 5.7 is placed flush in its Ø4.0 recommended hole", reply["status"] == "success", reply["error"])
want = math.pi / 4 * (4.6 ** 2 - 3.0 ** 2) * 5.7
check(f"  volume is the ring: {want:.2f} mm3", near(mm3("Ins"), want, 0.1), mm3("Ins"))
b = box("Ins")
check("  its top is flush with the plate (z 6) and it runs 5.7 down to z 0.3, centred on the hole",
      near(b["max"][2], 6.0, 1e-3) and near(b["min"][2], 0.3, 1e-3)
      and near((b["min"][0] + b["max"][0]) / 2, 7.0, 1e-3), b)
f = fit("Ins")
ring = math.pi / 4 * (4.6 ** 2 - 4.0 ** 2) * 5.7
got = f["interference"]["total_volume_mm3"]
check(f"  fit reads the knurl interference: the ring between Ø4.0 and Ø4.6 over 5.7 mm is {ring:.1f} mm3",
      near(got, ring, 0.5), f["interference"])
print("   knurl overlap read:", got, "arithmetic:", round(ring, 2))

new("pp-generic")
plate(hole_dia=4.0, thick=8.0)
reply = place("generic-heat-set-insert-m3", "Gen", f"seat=Plate:{TOP}; body=Plate:{hole_sel(4.0)}", length=5)
check("a generic M3 insert takes a length (5 mm)", reply["status"] == "success", reply["error"])
check("  volume ring Ø4.6/Ø3 x 5", near(mm3("Gen"), math.pi / 4 * (4.6 ** 2 - 9) * 5, 0.1), mm3("Gen"))
try:
    place("generic-heat-set-insert-m3", "Gen2", f"seat=Plate:{TOP}; body=Plate:{hole_sel(4.0)}")
    refused = ""
except fusion_actions.ActionError as exc:
    refused = str(exc)
check("  without a length it is refused, saying so", "takes a length" in refused, refused)

new("pp-m5")
plate(hole_dia=6.4, thick=12.0)
reply = place("cnc-kitchen-insert-m5x9.5", "M5", f"seat=Plate:{TOP}; body=Plate:{hole_sel(6.4)}")
check("a CNC Kitchen M5 x 9.5 goes in its Ø6.4 hole", reply["status"] == "success", reply["error"])
check("  volume ring Ø7.1/Ø5 x 9.5", near(mm3("M5"), math.pi / 4 * (7.1 ** 2 - 25) * 9.5, 0.2), mm3("M5"))

section("standoffs: a hexagon less the thread, standing on the plate")
new("pp-standoff")
plate(hole_dia=3.4, thick=5.0)
reply = place("wurth-wa-sstii-m3-sw5.5-ff", "SO", f"seat=Plate:{TOP}; bore=Plate:{hole_sel(3.4)}", length=10, role="component")
check("an M3 SW 5.5 standoff of 10 mm stands on the plate", reply["status"] == "success", reply["error"])
want = math.sqrt(3) / 2 * 5.5 ** 2 * 10 - math.pi / 4 * 9 * 10
check(f"  volume is the hexagon less the bore: {want:.2f} mm3", near(mm3("SO"), want, 0.15), mm3("SO"))
b = box("SO")
check("  it stands z 5 to 15 on the hole's axis", near(b["min"][2], 5.0, 1e-3) and near(b["max"][2], 15.0, 1e-3)
      and near((b["min"][0] + b["max"][0]) / 2, 7.0, 1e-3), b)
reply = place("wurth-wa-sstii-m2.5-sw5-ff", "SO25", f"seat=Plate:{TOP}; bore=Plate:{hole_sel(3.4)}", length=6)
check("an M2.5 SW 5 standoff of 6 mm is placed and its volume is the arithmetic",
      reply["status"] == "success" and near(mm3("SO25"), math.sqrt(3) / 2 * 25 * 6 - math.pi / 4 * 6.25 * 6, 0.15),
      reply["error"])
raise SystemExit(report(min_checks=13))
