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

section("sized for strength, in load cases, solved ahead")
r = kernel_json('''
import json, time
from athena_kernel import topology
def call(stress):
    return dict(keep=["Wall", "Tip"], fixed=['Wall:faces(at="min x")'], volume=0.5,
        loads=[{"at": ["Tip"], "force_n": [0, 0, -300], "case": "down"},
               {"at": ["Tip"], "force_n": [0, 100, 0], "case": "side"}],
        max_stress_mpa=stress, cells=6000, beyond_keep=True, clear_holes=True)
ahead = topology.solve_ahead([call(5.0), call(40.0)])
# what a picture or a look at its validity leaves in a body
for name in ("Wall", "Tip"):
    s = model.get_body(name).Shape
    s.tessellate(0.1); s.isValid()
out = {}
for stress in (5.0, 40.0):
    s = topology.topology(triangles=3000, **call(stress))
    out[str(stress)] = {"mm3": s.Volume, "valid": s.isValid(), **{k: topology.LAST[k] for k in
        ("pieces", "kept", "estimated_peak_mpa", "free_share")}}
print(json.dumps({"ahead": ahead, "out": out, "chosen": topology.LAST["chosen"]}))
''')
strong, light = (r.get("out", {}).get(k, {}) for k in ("5.0", "40.0"))
check("both were solved ahead, and found by the programs that asked for them",
      r.get("ahead", {}).get("solved") == 2 and strong.get("kept") and light.get("kept"), r)
check("each is one valid piece", all(x.get("valid") and x.get("pieces") == 1
                                     for x in (strong, light)), r)
check("a higher allowed stress is a lighter part", light.get("mm3", 9e9) < strong.get("mm3", 0), r)
check("the load cases are said", any("2 load cases" in c for c in r.get("chosen", [])), r)

section("a surface that is several pieces")
r = kernel_json('''
import json
import numpy as np
from athena_kernel import topology
def box(x, size):
    s = Part.makeBox(size, size, size, V(x, 0, 0))
    pts, tris = s.tessellate(0.1)
    return [tuple(p) for p in pts], tris
points, triangles = [], []
for x, size in ((0, 10), (20, 8), (40, 1)):
    p, t = box(x, size)
    triangles += [tuple(k + len(points) for k in tri) for tri in t]
    points += p
s = topology._solids_of(points, triangles)
print(json.dumps({"solids": len(s.Solids), "mm3": s.Volume, "valid": s.isValid()}))
''')
check("each piece is a solid of its own, and a crumb is left out",
      r.get("solids") == 2 and r.get("valid") and abs(r.get("mm3", 0) - 1512) < 0.01, r)

section("other sizes and places")
r = kernel_json('''
import json
from athena_kernel import pick, topology
# material grows beside the pad, level with its held face
ring = Part.makeCylinder(9, 8, V(0, 0, 20), V(1, 0, 0))
blob = Part.makeBox(40, 40, 40, V(-5, -20, 0))
past = Part.makeBox(20, 80, 80, V(-20, -40, -20))
s = topology._joined(blob, [ring], [past])
model.add_body("Pad", ring); model.add_body("Joined", s)
ids = [i for i, f in enumerate(s.Faces) if abs(f.CenterOfMass.x) < 1e-6]
print(json.dumps({"skipped": topology.TRIM_SKIPPED, "valid": s.isValid(),
                  "areas": sorted(round(s.Faces[i].Area, 1) for i in ids)}))
''')
check("a held face keeps its own outline when material ends level with it",
      r.get("areas", [0])[0] == 254.5 and len(r["areas"]) == 2 and r.get("valid")
      and not r.get("skipped"), r)
def sized(k):
    return kernel_json('''
import json
from athena_kernel import topology
k = %s
base, knob = "Base%%g" %% k, "Knob%%g" %% k
model.add_body(base, Part.makeBox(4*k, 10*k, 2*k))
model.add_body(knob, Part.makeCylinder(3*k, 4*k, V(18*k, 3*k, 8*k), V(0, 1, 0)))
s = topology.topology(keep=[base, knob], fixed=[base + ':faces(at="min z")'],
    loads=[{"at": [knob], "force_n": [0, 0, 60]}], volume=0.15, cells=8000, triangles=4000,
    beyond_keep=True, clear_holes=True)
print(json.dumps({"valid": s.isValid(), "pieces": topology.LAST["pieces"],
                  "faces": len(s.Faces), "volume": round(s.Volume / k ** 3, 2)}))
''' % k)


large, small = sized(1.0), sized(0.1)
check("a part 2 mm long is the part 20 mm long, triangle for triangle (corners nearer than a "
      "fixed distance were welded, which tore small ones)",
      large.get("valid") and large.get("pieces") == 1 and large == small, (large, small))

raise SystemExit(report(min_checks=14))
