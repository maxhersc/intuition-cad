"""The faster renderer draws the SAME pictures (`kernel/athena_kernel/render.py`,
SPEED_BUILDS.md): every view, a section, a pose, labels and a small size are
drawn by the reference rasteriser (`AI_CAD_RENDER_REFERENCE=1`, one triangle at
a time) and by the batched one, in two kernels, and the PNG files are
byte-for-byte equal; a second picture of an unchanged design (tessellation
remembered) is equal to the first.

SKIPS when no kernel is installed.
"""
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-render-speed-"))
CODE = '''
P = {"module": 1.5}
ops.gear_train(teeth="12, 36/12, 36", module_mm=P["module"], thickness_mm=6,
               frame_thickness_mm=4, angles_deg="0, 0", name_prefix="Gear")
'''
CASES = {
    "views": ({v: None for v in ("iso", "front", "back", "left", "right", "top", "bottom")}, None),
    "section": ({"iso": None, "front": None}, {"section": {"axis": "z"}}),
    "pose": ({"iso": None}, {"pose": {"Gear1 axle": 30}}),
    "labels_small": ({"iso": None}, {"labels": True, "size": [400, 300]}),
    "one_body": ({"iso": None}, {"bodies": ["GearFrame"]}),
}


def start(reference):
    os.environ["AI_CAD_RENDER_REFERENCE"] = "1" if reference else "0"
    home = Path(tempfile.mkdtemp(dir=TMP))
    k = kernel_client.Kernel(autosave=home / "a.FCStd", log_path=home / "k.log",
                             home=home / "home", store=home / "store")
    k.start()
    k.request("new_document")
    reply = pr.run(CODE, lambda s: k.request("execute_script", script=s, timeout=300))
    assert reply.get("status") == "success", reply.get("error")
    return k


def draw(k, tag, views, options):
    paths = {v: str(TMP / f"{tag}-{v}.png") for v in views}
    reply = k.request("render", render=paths, timeout=300, **({"options": options} if options else {}))
    return reply, {v: Path(p).read_bytes() if Path(p).exists() else None for v, p in paths.items()}


ref, new = start(True), start(False)
section("reference and batched rasteriser")
for name, (views, options) in CASES.items():
    r1, a = draw(ref, f"ref-{name}", views, options)
    r2, b = draw(new, f"new-{name}", views, options)
    check(f"{name}: drew {len(views)} picture(s)", all(v is not None for v in a.values())
          and all(v is not None for v in b.values()), r2.get("error"))
    check(f"{name}: every PNG is byte-for-byte the reference's", a == b)
    if name == "views":
        _, again = draw(new, "new-views-again", views, options)
        check("a second picture of an unchanged design (tessellation remembered) is the same", again == b)
for k in (ref, new):
    k.stop() if hasattr(k, "stop") else None
raise SystemExit(report(min_checks=11))
