"""Run by `freecadcmd` from `test_kernel_opcache.py`: exercises `opcache` on
real shapes and prints one JSON line (the module needs FreeCAD)."""
import json
import os
import sys

sys.path.insert(0, os.environ["ATHENA_KERNEL_HOME"])
import Part  # noqa: E402
import importlib  # noqa: E402

opcache = importlib.import_module("athena_kernel.opcache")

out = {}
calls = []


def make():
    calls.append(1)
    return Part.makeBox(10, 20, 30)


a = opcache.memo("probe", ("a",), make)
b = opcache.memo("probe", ("a",), make)
out["computed_once"] = len(calls) == 1
out["copy_not_same_object"] = a is not b and not a.isSame(b) if hasattr(a, "isSame") else a is not b
out["same_geometry"] = (opcache.shape_key(a) == opcache.shape_key(b)
                        and abs(a.Volume - b.Volume) < 1e-9)
b.translate(__import__("FreeCAD").Vector(5, 0, 0))
c = opcache.memo("probe", ("a",), make)
out["stored_unchanged_by_caller"] = opcache.shape_key(c) == opcache.shape_key(a)
# different arguments are different entries
opcache.memo("probe", ("b",), make)
out["other_key_recomputed"] = len(calls) == 2
# a raise is not remembered
state = {"n": 0}


def boom():
    state["n"] += 1
    raise ValueError("no")


for _ in range(2):
    try:
        opcache.memo("probe", ("boom",), boom)
    except ValueError:
        pass
out["raise_not_cached"] = state["n"] == 2
# a code change forgets
before = len(calls)
opcache.SALT = "changed"
opcache.memo("probe", ("a",), make)
out["code_version_invalidates"] = len(calls) == before + 1
opcache.SALT = ""
opcache.memo("probe", ("a",), make)
out["old_version_still_there"] = len(calls) == before + 1
# bounded
opcache.clear()
opcache.MAX_ENTRIES = 5
for i in range(20):
    opcache.memo("probe", (i,), make)
out["bounded_entries"] = len(opcache._STORE) <= 5
opcache.MAX_ENTRIES = 256
opcache.clear()
opcache.MAX_FACES = 20
for i in range(10):
    opcache.memo("probe", (i,), make)       # 6 faces each
out["bounded_faces"] = opcache._FACES[0] <= 20 and len(opcache._STORE) <= 3
opcache.MAX_FACES = 60000
# off switch
os.environ["AI_CAD_OPCACHE"] = "0"
n = len(calls)
opcache.memo("probe", ("off",), make)
opcache.memo("probe", ("off",), make)
out["off_switch"] = len(calls) == n + 2
os.environ.pop("AI_CAD_OPCACHE")
# the version is a function of the source it hashes
out["version_is_hex"] = len(opcache.code_version()) == 16
print("OPCACHE_PROBE " + json.dumps(out))
