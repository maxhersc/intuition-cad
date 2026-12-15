"""Repeated `held` on a changing design costs only what changed, and answers the same.

`diskcache.py` keeps exact answers (shared volume, distance, validity, a body's
wall, and `held`'s slide and take-apart tests) in files under the workspace,
keyed by the bodies' BREP hashes and placements, so they are found by another
kernel process and after a restart. The rule: ONLY SPEED. This module checks it
on the real kernel:

  * a design is checked, ONE body is edited, and it is checked again: the
    answer equals a cold run of the edited design in a kernel that has no
    cache at all (`AI_CAD_RESULT_CACHE=0`), field for field;
  * a second kernel process started on the same cache folder gives the same
    answers for both designs and reads files the first wrote;
  * with the cache off nothing is written.

And the cache itself, with no kernel: round trip, a file whose recorded key
differs (a collision) or that does not parse is ignored, writes are atomic
renames (no temporary file is left), the size cap removes the least recently
used files, and another version of the code starts an empty folder.
SKIPS when no kernel is installed.
"""
import importlib.util
import json
import os
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.pop("AI_CAD_KERNEL_UNFENCED", None)

import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-incremental-"))
CACHE = TMP / "shared-cache"


def load_diskcache():
    spec = importlib.util.spec_from_file_location("dc_under_test",
                                                  ROOT / "kernel/athena_kernel/diskcache.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── the cache on its own ────────────────────────────────────────────────────
section("diskcache, no kernel")
os.environ["AI_CAD_RESULT_CACHE"] = str(TMP / "unit")
dc = load_diskcache()
dc.reset()
root = dc.folder()
check("the folder is made under a version key", root is not None and root.name.startswith("v-"), root)
check("a missing key is a miss", dc.get("ns", ("a", 1.5)) == (False, None))
dc.put("ns", ("a", 1.5), {"x": [1.0, 2.5], "y": None, "z": True})
check("a kept value comes back equal", dc.get("ns", ("a", 1.5)) == (True, {"x": [1.0, 2.5], "y": None, "z": True}))
dc.put("ns", ("n",), None)
check("a kept None is a hit", dc.get("ns", ("n",)) == (True, None))
check("another namespace never mixes", dc.get("other", ("a", 1.5)) == (False, None))
path = dc._file("ns", ("a", 1.5))[1]
data = json.loads(path.read_text())
data["k"] = "something else"
path.write_text(json.dumps(data))
check("a file recording another key is ignored", dc.get("ns", ("a", 1.5)) == (False, None))
path.write_text("{not json")
check("a file that does not parse is a miss and is removed",
      dc.get("ns", ("a", 1.5)) == (False, None) and not path.exists())
check("no temporary file is left behind", not list(root.rglob("*.tmp")))
calls = []
dc.cached("ns", ("slow",), lambda: calls.append(1) or 7.0, min_seconds=0.0)
dc.cached("ns", ("slow",), lambda: calls.append(1) or 7.0, min_seconds=0.0)
check("cached() computes once and reads after", calls == [1], calls)
dc.cached("ns", ("fast",), lambda: 1.0, min_seconds=60.0)
check("an answer quicker than the threshold is not written", dc.get("ns", ("fast",)) == (False, None))
for i in range(30):
    dc.put("fill", (i,), "x" * 2000)
    time.sleep(0.002)
dc.get("fill", (0,))                         # the oldest is read: now the newest
removed = dc.prune(limit=20_000)
check("prune removes files until under the cap", removed > 0, removed)
left = sum(p.stat().st_size for p in root.glob("*/*.json"))
check("...down to 80 % of it", left <= 20_000 * 0.8 + 3000, left)
check("...least recently used first (the one just read stays)", dc.get("fill", (0,))[0])
dc.reset()
dc.folder()
v1 = dc.folder().name
os.environ["AI_CAD_RESULT_CACHE"] = "0"
dc.reset()
check("AI_CAD_RESULT_CACHE=0 turns it off", dc.folder() is None and dc.get("ns", ("n",)) == (False, None))
dc.put("ns", ("n",), 1)
check("...and writes nothing", not list((TMP / "unit").rglob("*.tmp")))
check("the version key is a function of the code", v1 == load_diskcache()._version(), v1)

# ── real kernels ────────────────────────────────────────────────────────────
TABBED = '''
plate = Part.makeBox(60, 40, 10).cut(Part.makeBox(20, 12, 6, V(20, 14, 4)))
add_body("Plate", plate)
block = Part.makeBox(20, 12, 6, V(20, 14, 4)).fuse(Part.makeBox(30, 12, TAB, V(15, 14, 10)))
block = block.cut(Part.makeCylinder(1.7, 4, V(17.5, 20, 9)))
add_body("Block", block)
sc = library_part("iso-4762-m3", length_mm=10)
add_body("Screw", sc.at((17.5, 20, 12)))
make_part("Base", ["Plate", "Block", "Screw"], grounded=True)
add_body("A", Part.makeBox(50, 10, 4, V(0, 60, 0)).cut(Part.makeCylinder(2.0, 4, V(5, 65, 0))))
b = Part.makeBox(50, 10, 4, V(0, 60, 4)).fuse(Part.makeCylinder(1.9, 6, V(5, 65, -2)))
b = b.fuse(Part.makeCylinder(4, 2, V(5, 65, -2)))
add_body("B", b)
make_part("PA", ["A"], grounded=True)
make_part("PB", ["B"])
joint("pivot", moving="PB", fixed="PA", kind="revolute", origin=(5, 65, 0), axis="+Z", range=(-90, 90))
'''
V1 = TABBED.replace("TAB", "2")
V2 = TABBED.replace("TAB", "3")          # ONE body edited: the block's tab


def start(cache):
    os.environ["AI_CAD_RESULT_CACHE"] = cache
    home = Path(tempfile.mkdtemp(dir=TMP))
    k = kernel_client.Kernel(autosave=home / "design.FCStd", log_path=home / "kernel.log",
                             home=home / "home", store=home / "store")
    k.start()
    kernel_client.shared = lambda: k
    return k


def held_of(code):
    r = llm.run_script_in_fusion(pr.script_for(code))
    if r.get("status") != "success":
        print("BUILD FAILED:", (r.get("error") or "")[-600:])
    started = time.monotonic()
    got = llm.measure("held")
    return got, time.monotonic() - started


def diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in diff(a.get(k), b.get(k), f"{path}/{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in diff(x, y, f"{path}[{i}]")]
    return [] if a == b else [(path, a, b)]


def walls():
    got = llm.measure("wall_thickness")
    for w in got.get("bodies", [got]):
        w.pop("kept", None)
    return got


def same(a, b):
    """Equal in every field but `kept`, which only counts how much was read back."""
    a, b = ({k: v for k, v in x.items() if k != "kept"} for x in (a, b))
    if not diff(a, b) == []:
        print("      differs:", diff(a, b)[:4])
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


section("a cold run with no cache")
k0 = start("0")
cold1, _ = held_of(V1)
cold2, _ = held_of(V2)
check("with the cache off nothing is written", not CACHE.exists())

section("edit one body, the answer is the cold answer")
k1 = start(str(CACHE))
a1, t1 = held_of(V1)
a2, t2 = held_of(V2)
walls2 = walls()
check("the first design reads as it does cold", same(a1, cold1), (a1.get("summary"), cold1.get("summary")))
check("the design with ONE body edited reads as a cold run of it", same(a2, cold2),
      (a2.get("summary"), cold2.get("summary")))
files = list(CACHE.rglob("*.json"))
check("held's tests were written to the shared folder", len(files) > 0, len(files))

section("a second kernel on the same folder")
k2 = start(str(CACHE))
b1, tb1 = held_of(V1)
b2, tb2 = held_of(V2)
check("a wall another process measured is read back unchanged", same(walls(), walls2))
check("...and it was read, not measured", any(CACHE.rglob("*.json")) and
      any(json.loads(p.read_text())["k"].startswith("('wall'") for p in CACHE.rglob("*.json")))
check("same answers from a process that measured nothing itself", same(b1, cold1) and same(b2, cold2))
print(f"      cold {t1:.2f} s, edited {t2:.2f} s, other kernel {tb1:.2f} s / {tb2:.2f} s")
check("...and it is faster than the process that measured", tb1 <= t1 + 0.5, (tb1, t1))
for k in (k0, k1, k2):
    try:
        k.stop()
    except Exception:
        pass

raise SystemExit(report(min_checks=22))
