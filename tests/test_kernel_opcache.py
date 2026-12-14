"""The operation cache (`kernel/athena_kernel/opcache.py`, SPEED_BUILDS.md) on
the real kernel: remembered operations give EXACTLY what computing them gives.

  the cache itself      a hit is a copy, a raise is not remembered, a changed
                        code version forgets, memory is bounded (a probe run
                        by freecadcmd, `_opcache_probe.py`)
  identical geometry    the same programs built with the cache off and on, and
                        built twice with it on (the second from the cache),
                        have the same bodies, volumes, boxes, face counts and
                        exact BREP files
  it does get used      the second build of a gear train is faster

SKIPS when no kernel is installed.
"""
import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
import program_recipe as pr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="athena-opcache-"))

section("the cache itself")
env = dict(os.environ, ATHENA_KERNEL_HOME=str(ROOT / "kernel"),
           FREECAD_USER_HOME=str(TMP / "probe-home"))
done = subprocess.run([str(kernel_client.find_kernel()), str(ROOT / "tests" / "_opcache_probe.py")],
                      capture_output=True, text=True, env=env, timeout=120)
line = next((ln for ln in done.stdout.splitlines() if ln.startswith("OPCACHE_PROBE ")), "")
probe = json.loads(line.split(" ", 1)[1]) if line else {}
check("the probe ran", bool(probe), done.stdout[-400:] + done.stderr[-400:])
for name in ("computed_once", "copy_not_same_object", "same_geometry",
             "stored_unchanged_by_caller", "other_key_recomputed", "raise_not_cached",
             "code_version_invalidates", "old_version_still_there", "bounded_entries",
             "bounded_faces", "off_switch", "version_is_hex"):
    check(f"cache: {name}", probe.get(name) is True)

PROGRAMS = {
    "gears": '''
P = {"module": 1.5, "plate": 4}
ops.gear_train(teeth="12, 36/12, 36", module_mm=P["module"], thickness_mm=6,
               frame_thickness_mm=P["plate"], angles_deg="0, 0", name_prefix="Gear")
ops.set_material("PLA")
''',
    "finish": '''
P = {"w": 60, "r": 3, "d": 1.0}
b = Part.makeBox(P["w"], 40, 20)
b = round_edges(b, P["r"], "vertical")
b = chamfer_edges(b, P["d"], "top")
b = hole(b, (30, 20, 20), 6)
add_body("Block", b)
''',
    "thread": '''
P = {"r": 4.0, "pitch": 1.5}
rod = Part.makeCylinder(P["r"], 30)
add_body("Rod", rod)
ops.helix("Thread", radius_mm=P["r"], pitch_mm=P["pitch"], turns=6, profile_size_mm=1.0,
          profile="triangle", operation="new")
''',
}


def build(kernel, code):
    reply = pr.run(code, lambda s: kernel.request("execute_script", script=s, timeout=300))
    return reply


def fingerprint(kernel, folder):
    state = kernel.request("get_state")["state"]
    bodies = [(b["name"], b.get("volume_cm3"), json.dumps(b.get("bounding_box_mm")),
               b.get("faces", b.get("face_count"))) for b in state.get("bodies", [])]
    kernel.request("export_bodies", dir=str(folder))
    breps = sorted(hashlib.sha1(Path(p).read_bytes()).hexdigest()
                   for p in Path(folder).glob("*.brep"))
    return bodies, breps


def kernel_with(cache):
    os.environ["AI_CAD_OPCACHE"] = "1" if cache else "0"
    home = Path(tempfile.mkdtemp(dir=TMP))
    k = kernel_client.Kernel(autosave=home / "a.FCStd", log_path=home / "k.log",
                             home=home / "home", store=home / "store")
    k.start()
    return k


section("identical geometry, cache off and on")
off, on = kernel_with(False), kernel_with(True)
seconds = {}
for name, code in PROGRAMS.items():
    results = {}
    for label, k in (("off", off), ("on", on), ("on again", on)):
        k.request("new_document")
        started = time.monotonic()
        reply = build(k, code)
        seconds[(name, label)] = time.monotonic() - started
        results[label] = (reply.get("status"), fingerprint(k, TMP / f"{name}-{label.replace(' ', '')}"))
    check(f"{name}: builds with the cache off", results["off"][0] == "success", results["off"][0])
    check(f"{name}: cache on = cache off (bodies, volumes, boxes, faces, BREP files)",
          results["on"][1] == results["off"][1])
    check(f"{name}: built again from the cache = cache off", results["on again"][1] == results["off"][1])
    check(f"{name}: has bodies and BREP files", bool(results["off"][1][0]) and bool(results["off"][1][1]))

section("an edit of one number")
edited = PROGRAMS["gears"].replace('"plate": 4', '"plate": 5')
for label, k in (("off", off), ("on", on)):
    k.request("new_document")
    reply = build(k, edited)
    results[label] = fingerprint(k, TMP / f"edit-{label}")
check("gears edited: cache on = cache off", results["on"] == results["off"])

section("it is used")
check("the second gear-train build with the cache is faster than the first",
      seconds[("gears", "on again")] < seconds[("gears", "on")] * 0.85,
      f"{seconds[('gears', 'on')]:.2f}s then {seconds[('gears', 'on again')]:.2f}s")
for k in (off, on):
    k.stop() if hasattr(k, "stop") else None
raise SystemExit(report(min_checks=27))
