"""Pins from the parts library placed in the real kernel (MAX-22, step 4).

`test_parts_pins_retainers` proves the entries' numbers; this is where the ones
that carry a solid (the ISO 8734 and ISO 2338 dowel pins and the ISO 8752
slotted spring pins) meet a kernel. The rings and clips have no body and are
checked there to be REFUSED by `place_part` with the reason, not built wrong.
The expected figures are ARITHMETIC from the entry's numbers (a cylinder, a
tube), never read back from the code under test:

* each pin is built at a length chosen per use: volume and box;
* a dowel is mated into a blind hole in a plate by its tip and its axis and
  `fit` reads how deep it is, the gap all round and that nothing overlaps;
* a mate set with only an axis, or an entry with no solid, changes nothing.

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

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-parts-pins-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None

LIB = parts_library.library()
E = LIB.entries
DOWEL = [2, 3, 4, 5, 6, 8, 10]
SPRING = ["1", "1.5", "2", "2.5", "3", "3.5", "4", "4.5", "5", "6", "8", "10"]
SOLID = ([f"iso-8734-d{d}" for d in DOWEL] + [f"iso-2338-d{d}" for d in DOWEL]
         + [f"iso-8752-d{n}" for n in SPRING])
check("the entries with a body are exactly the pins (no ring and no clip has one)",
      sorted(i for i in E if E[i].get("body") and i.startswith(("iso-8734-", "iso-2338-", "iso-8752-", "din-47", "din-6799-")))
      == sorted(SOLID))
TOP = 'faces(normal="+z", at="max z")'
HOLE_BOTTOM = 'faces(normal="+z", at="z=4")'    # the plate is 10 thick, the blind hole 6 deep


def run(script):
    return llm.run_script_in_fusion(script)


def act(action, **args):
    return run(fusion_actions.render(fusion_actions.get(action), args))


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")


def place(part, name, mates, length=None, **extra):
    args = {"part_id": part, "revision": E[part]["revision"], "result_name": name, "mates": mates, **extra}
    if length is not None:
        args["length_mm"] = length
    try:
        return act("place_part", **args)
    except fusion_actions.ActionError as exc:      # refused before it reaches the kernel
        return {"status": "error", "error": str(exc)}


def info(name):
    return next((b for b in llm.get_fusion_state()["state"]["bodies"] if b["name"] == name), None)


def near(a, b, tol=0.05):
    return a is not None and abs(a - b) <= tol


def plate(hole_dia, depth=6.0, thick=10.0):
    assert act("extrude_rectangle", body_name="Plate", length_mm=40.0, width_mm=30.0,
               height_mm=thick)["status"] == "success"
    reply = run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[7.0], "
                f"centers_v_mm=[-4.0], dia_mm={hole_dia}, depth_mm={depth})")
    assert reply["status"] == "success", reply["error"]


MATES = f'tip_seat=Plate:{HOLE_BOTTOM}; shank=Plate:faces(kind="cylinder", dia={{dia}})'

# ═════════════════════════════════════════════════════════════════════════════
section("every pin's solid is its entry's numbers, at the length chosen per use")
LENGTH = 12.0
for eid in SOLID:
    new("pins-" + eid)
    p = E[eid]["params"]
    d = p["dia"]["value"]
    # a blind hole 6 deep, a hair wider than the pin, so the tip rests on its bottom
    plate(hole_dia=round(d + 0.1, 3))
    reply = place(eid, "Pin", MATES.format(dia=round(d + 0.1, 3)), length=LENGTH)
    if reply["status"] != "success":
        check(f"{eid}: placed", False, reply["error"])
        continue
    if eid.startswith("iso-8752"):
        want = math.pi * ((d / 2) ** 2 - ((d - 2 * p["wall"]["value"]) / 2) ** 2) * LENGTH
        what = "a tube of outside dia and wall"
    else:
        want = math.pi * (d / 2) ** 2 * LENGTH
        what = "a cylinder"
    got = info("Pin")["volume_cm3"] * 1000.0
    check(f"{eid}: volume is {what}, {want:.3f} mm3", near(got, want, max(0.06, want * 0.002)), got)
    b = info("Pin")["bounding_box_mm"]
    check(f"  box: tip on the hole bottom (z 4), {LENGTH:g} mm up to z {4 + LENGTH:g}, centred on (7, -4), width {d:g}",
          near(b["min"][2], 4.0, 1e-3) and near(b["max"][2], 4.0 + LENGTH, 1e-3)
          and near(b["max"][0] - b["min"][0], d, 1e-3) and near((b["min"][0] + b["max"][0]) / 2, 7.0, 1e-3)
          and near((b["min"][1] + b["max"][1]) / 2, -4.0, 1e-3), b)

# ═════════════════════════════════════════════════════════════════════════════
section("a 6 mm ISO 8734 dowel in a blind hole: fit reads depth and gap")
new("pins-fit")
plate(hole_dia=6.1)
reply = place("iso-8734-d6", "Dowel", MATES.format(dia=6.1), length=10, role="reference")
check("the dowel is placed by its tip and its axis", reply["status"] == "success", reply["error"])
check("  it is a placed library part with its entry id", (info("Dowel") or {}).get("placed", {}).get("id") == "iso-8734-d6")
f = llm.measure("fit", body="Dowel", min_engagement_mm=5, min_clearance_mm=0.01)
check("it fits: no overlap", f["fits"] is True and f["interference"]["total_volume_mm3"] == 0.0, f)
check("  6 mm of its 10 are in the hole, 4 mm stand proud", f["engagement"]["engagement_mm"] == 6.0
      and f["engagement"]["beyond_hole_mm"] == 4.0, f["engagement"])
check("  the gap all round is the hole's radius less the pin's: 0.05 mm", f["clearance"]["axis_gap_mm"] == 0.05, f["clearance"])
check("  it rests on the plate", f["resting_on"] == ["Plate"], f["resting_on"])
f = llm.measure("fit", body="Dowel", min_engagement_mm=8)
check("a minimum engagement of 8 mm is not met by a 6 mm hole depth", f["fits"] is False and f["engagement"]["meets"] is False, f)

# ═════════════════════════════════════════════════════════════════════════════
section("what cannot be placed is refused and changes nothing")
new("pins-refuse")
plate(hole_dia=6.1)
fp = run("import json\nprint(json.dumps({k: str(v) for k, v in model.fingerprint().items()}, sort_keys=True))")["stdout"]
reply = place("iso-8734-d6", "Bad", 'shank=Plate:faces(kind="cylinder", dia=6.1)', length=10)
check("an axis with no seat is refused: under-constrained", reply["status"] != "success"
      and "under-constrained" in (reply["error"] or ""), reply["error"])
reply = place("iso-8734-d6", "Bad", MATES.format(dia=6.1))
check("a dowel with no length is refused and told to give length_mm", reply["status"] != "success"
      and "length_mm" in (reply["error"] or ""), reply["error"])
reply = place("din-471-d8", "Ring", f'x=Plate:{TOP}')
check("a DIN 471 ring has no solid: refused with the reason", reply["status"] != "success"
      and "no solid defined" in (reply["error"] or ""), reply["error"])
reply = place("din-6799-g5", "Clip", f'x=Plate:{TOP}')
check("so is a DIN 6799 E-clip", reply["status"] != "success" and "no solid defined" in (reply["error"] or ""), reply["error"])
fp2 = run("import json\nprint(json.dumps({k: str(v) for k, v in model.fingerprint().items()}, sort_keys=True))")["stdout"]
check("none of that changed the design", fp == fp2 and fp != "")

raise SystemExit(report(min_checks=60))
