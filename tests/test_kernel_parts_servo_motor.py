"""The SG90 servo and the NEMA 17 motor built from their entries in the real kernel.

`test_parts_servo_motor` checks the numbers against themselves; here each meets a kernel.
Expected figures are ARITHMETIC over the entry's stated values (a box's volume, a
cylinder's), never read back from the code under test. Held: the SG90 rests by its tab
underside on a plate's top with its spline axis on a hole of the spline's diameter, and
lands where the numbers say (box, shaft axis, volume); the NEMA 17 is bolted to a plate's
underside with its pilot in a 22 mm hole, the shaft through it, and lands likewise.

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
REV = {i: LIB.entries[i]["revision"] for i in ("towerpro-sg90", "nema17-42-frame")}
TOP = 'faces(normal="+z", at="max z")'
UNDER = 'faces(normal="-z", at="min z")'
HOLE = 'faces(kind="cylinder", dia=8.4)'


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




TOP4 = 'faces(normal="+z", at="max z")'


def plate(name, size, thick, hole_dia, at):
    assert act("extrude_rectangle", body_name=name, length_mm=size, width_mm=size,
               height_mm=thick)["status"] == "success"
    reply = run(f"ops.drill(body_name='{name}', on_face='{TOP}', centers_u_mm=[{at[0]}], "
                f"centers_v_mm=[{at[1]}], dia_mm={hole_dia})")
    assert reply["status"] == "success", reply["error"]


section("SG90: tab underside on the plate top, spline axis on a hole")
new("srv-sg90")
plate("Plate", 60.0, 5.0, 4.668, (7.0, -4.0))
reply = place("towerpro-sg90", "Servo", f'seat=Plate:{TOP}; shaft=Plate:faces(kind="cylinder", dia=4.668)')
check("place_part succeeds by the seat and the shaft", reply["status"] == "success", reply["error"])
if reply["status"] == "success":
    b = box("Servo")
    # shaft axis at x 7, y -4; tabs -21.7..10.6 about it; width 12.2; z 5 - 17 .. 5 + 13.3
    check("x spans the 32.3 tab span about the shaft: -14.7 to 17.6",
          near(b["min"][0], 7 - 21.7, 1e-3) and near(b["max"][0], 7 + 10.6, 1e-3), b)
    check("y is the 12.2 width centred on the shaft's y: -10.1 to 2.1",
          near(b["min"][1], -4 - 6.1, 1e-3) and near(b["max"][1], -4 + 6.1, 1e-3), b)
    check("z runs 17 below the tab underside (z 5) to 13.3 above it: -12 to 18.3, TowerPro's 30.3 tall",
          near(b["min"][2], 5 - 17, 1e-3) and near(b["max"][2], 5 + 13.3, 1e-3), b)
    r2, rb, rs = 2.032 / 2, 11.6 / 2, 4.668 / 2
    want = (22.7 * 12.2 * (17 + 7.01) + 9.6 * 12.2 * 1.524 - 2 * math.pi * r2 ** 2 * 1.524
            + math.pi * rb ** 2 * (10 - 7.01) + math.pi * rs ** 2 * 3.3)
    check(f"volume is case + tab ends - two holes + boss + spline = {want:.1f} mm3", near(mm3("Servo"), want, 0.5), mm3("Servo"))
    # the shaft's axis: the spline is the one Ø4.668 cylinder face; the box centre of the top slice sits on x 7
    top = run("import json\nb=model.get_body('Servo')\ns=model.shape_of(b)\n"
              "c=[f.Surface.Center for f in s.Faces if type(f.Surface).__name__=='Cylinder' and abs(f.Surface.Radius-2.334)<1e-3]\n"
              "print(json.dumps([[round(p.x,4),round(p.y,4)] for p in c]))")["stdout"]
    check("the spline's cylinder axis passes through (7, -4), the hole's axis", "[[7.0, -4.0]]" in top.replace(" ", " "), top)
else:
    print("  note: refused:", last_line(reply))

section("NEMA 17: mounting face on the plate's underside, pilot in a 22 hole, shaft through")
new("srv-nema")
plate("Plate", 60.0, 5.0, 22.0, (0.0, 0.0))
reply = place("nema17-42-frame", "Motor", f'mounting_face=Plate:{UNDER}; pilot=Plate:faces(kind="cylinder", dia=22)')
check("place_part succeeds by the mounting face and the pilot", reply["status"] == "success", reply["error"])
if reply["status"] == "success":
    b = box("Motor")
    check("x and y are the 42.3 square centred on the hole",
          near(b["min"][0], -21.15, 1e-3) and near(b["max"][0], 21.15, 1e-3)
          and near(b["min"][1], -21.15, 1e-3) and near(b["max"][1], 21.15, 1e-3), b)
    check("z runs from 25 below the plate's underside to the 20 mm shaft end: -25 to 20",
          near(b["min"][2], -25.0, 1e-3) and near(b["max"][2], 20.0, 1e-3), b)
    want = (42.3 ** 2 * 25 + math.pi * 11 ** 2 * 2 + math.pi * 2.5 ** 2 * 18 - 4 * math.pi * 1.5 ** 2 * 4.5)
    check(f"volume is body + pilot + shaft above the pilot - four M3 holes = {want:.1f} mm3",
          near(mm3("Motor"), want, 1.0), mm3("Motor"))
else:
    print("  note: refused:", last_line(reply))

raise SystemExit(report(min_checks=10))
