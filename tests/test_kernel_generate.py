"""What `generate` needs of the kernel (docs/design/GENERATIVE_DESIGN.md): a space derived
from the connections, holes kept clear, `faces(on=...)`, and an unfinished solve not kept.

SKIPS when no kernel is installed. Small grids: the shapes are rough on purpose.
"""
import json
import os

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"     # the scripts import kernel modules

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402


def kernel_json(script, timeout=900):
    reply = K.request("execute_script", script=script, timeout=timeout)
    if reply["status"] != "success":
        return {"error": (reply.get("error") or "?").strip().splitlines()[-1]}
    lines = [ln for ln in (reply.get("stdout") or "").splitlines() if ln.startswith("{")]
    return json.loads(lines[-1]) if lines else {"error": "no answer printed"}


fresh()
ok('wall = Part.makeBox(6, 24, 40)\n'
   'wall = wall.cut(Part.makeCylinder(3, 6, V(0, 12, 8), V(1, 0, 0)))\n'
   'add_body("Wall", wall)\n'
   'add_body("Tip", Part.makeBox(8, 24, 6, V(44, 0, 34)))')

section("a part grown from two pads")
r = kernel_json('''
import json
from athena_kernel import topology, pick
shape = topology.topology(keep=["Wall", "Tip"], fixed=['Wall:faces(at="min x")'],
    loads=[{"at": 'Tip:faces(at="max z")', "force_n": [0, 0, -50]}], volume=0.3,
    cells=4000, triangles=3000, max_iterations=90, clear_holes=True)
pin = Part.makeCylinder(2.9, 80, V(-30, 12, 8), V(1, 0, 0))
model.add_body("Out", shape)
def on(sel):
    return len(pick.resolve(shape, 'faces(on=' + json.dumps(sel) + ')', "faces").ids)
missing = ""
try:
    pick.resolve(shape, 'faces(on="Tip:faces(at=\\\\"min x\\\\")")', "edges")
except Exception as exc:
    missing = str(exc)
print(json.dumps({"valid": shape.isValid(), "across": shape.common(pin).Volume,
    "info": topology.LAST, "fixed": on('Wall:faces(at="min x")'),
    "loaded": on('Tip:faces(at="max z")'), "wrong_kind": missing}))
''')
info = r.get("info", {})
check("with no space given it builds a valid part", r.get("valid") is True, r)
check("the derived space is said", any("no `space` given" in s for s in info.get("chosen", [])), info)
check("it is one piece holding both pads", info.get("pieces") == 1
      and info.get("unjoined_keeps") == [], info)
check("nothing grew across the hole, in front of it or behind it", r.get("across", 1) < 0.05, r)
check("`on` finds the held and the loaded faces on the new shape",
      r.get("fixed", 0) >= 1 and r.get("loaded", 0) >= 1, r)
check("`on` picks faces only", "must pick edges" in r.get("wrong_kind", ""), r)

section("an unfinished solve is not kept")
r = kernel_json('''
import json
from athena_kernel import topology
args = dict(space=Part.makeBox(60, 20, 30), fixed=[Part.makeBox(1, 20, 30)],
            loads=[{"at": Part.makeBox(1, 20, 2, V(59, 0, 0)), "force_n": [0, 0, -10]}],
            cell_mm=1.5)
pb = topology.Problem(**args, max_iterations=300, time_limit_s=5)
first, _ = topology.result(pb)
second, kept = topology.result(pb)
print(json.dumps({"stopped": first["stopped"], "kept": kept}))
''')
check("a solve the time limit cut is solved again, not read back",
      r.get("stopped") != "time" or r.get("kept") is False, r)

raise SystemExit(report(min_checks=7))
