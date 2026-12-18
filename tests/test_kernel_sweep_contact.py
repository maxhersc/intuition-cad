"""The sweep's quick contact answers give the same answers as the slow ones.

`contact.crossing` sections only the facets of two meshes that can meet (the
ones inside the other's box), and `contact.farther_than` proves from the
meshes, facet to facet, that two solids are farther apart than a sweep's
`min_gap_mm`, so the exact distance (a second or more between two gears) is
measured only for a pair that may be closer (2026-12-18). What this module
keeps true:

* THE FACET DISTANCE IS RIGHT: `_tri_distance` against a dense sampling of
  random triangles (crossing, coplanar, degenerate), never more than the
  sampled distance and never less by more than the sampling's spacing.
* THE CUT SECTION ANSWERS AS THE WHOLE ONE: over a turn of two meshed gears
  and a housing, every pair's `crossing` on the cut meshes equals
  `Mesh.section` on the whole moved meshes.
* THE BOUND NEVER CLEARS A PAIR THAT IS CLOSER: wherever `clear_of` says a
  pair is at least the gap apart, `distToShape` agrees.
* A SWEEP WITH `min_gap_mm` ANSWERS THE SAME with the bound and without it
  (`GAP_BOUND_FACES` set beyond reach), for a gap the gears clear and for one
  they do not.

Every check was broken on purpose (the bound's margin set negative, a crossing
facet dropped, the edge-through-triangle test removed) and failed.

SKIPS when no kernel is installed.
"""
import json
import os
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"   # calls mechanics and contact directly (server.UNFENCED)

from _harness import check, report, section  # noqa: E402

import kernel_client  # noqa: E402

# ═════════════════════════════════════════════════════════════════════════════
if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-sweep-contact-"))
os.environ["AI_CAD_RESULT_CACHE"] = "off"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL

GEARS = '''
add_body("Box", Part.makeBox(140, 80, 20, V(-40, -40, -7)).cut(
    Part.makeBox(136, 76, 16, V(-38, -38, -5))))
ops.spur_gear(body_name="G1", module_mm=2, teeth=20, thickness_mm=6, bore_dia_mm=5.7)
ops.spur_gear(body_name="G2", module_mm=2, teeth=30, thickness_mm=6, bore_dia_mm=5.7,
              mesh_with="G1")
make_part("Frame", ["Box"], grounded=True)
make_part("P1", ["G1"])
make_part("P2", ["G2"])
joint("j1", moving="P1", fixed="Frame", kind="revolute", origin=(0, 0, 0), axis="+Z",
      range=(-180, 180))
joint("j2", moving="P2", fixed="Frame", kind="revolute", origin=(50, 0, 0), axis="+Z",
      range=(-180, 180))
link("mesh", "j1", "j2", -20 / 30)
'''
reply = llm.run_script_in_fusion(pr.script(GEARS))
check("two meshed gears in a housing are built", reply["status"] == "success",
      reply.get("error"))


def inside(code):
    reply = KERNEL.request("execute_script", script=code, timeout=600)
    if reply["status"] != "success":
        print("   unexpected failure:", (reply.get("error") or "")[-400:])
        return None
    return json.loads(reply["stdout"].strip().splitlines()[-1])


# ═════════════════════════════════════════════════════════════════════════════
section("The facet-to-facet distance, against a dense sampling")

# numpy is the kernel's (FreeCAD's bundle), not a dependency of the product.
got = inside('''
import json
import numpy as np
from athena_kernel import contact
rng = np.random.default_rng(1)
n = 200
t1 = rng.normal(size=(n, 3, 3))
t2 = rng.normal(size=(n, 3, 3)) * 0.7 + rng.normal(size=(n, 1, 3)) * 1.2
t2[:20] = t1[:20] + np.array([0, 0, 0.3])                 # parallel, offset
t2[20:30, 2] = t2[20:30, 1]                               # degenerate
t2[30:40] = t1[30:40] * 0.5 + t1[30:40].mean(axis=1, keepdims=True) * 0.5  # coplanar, inside
got = contact._tri_distance(t1, t2)

def samples(t, k=40):
    u, v = np.meshgrid(np.linspace(0, 1, k), np.linspace(0, 1, k))
    m = (u + v) <= 1
    return t[0] + np.outer(u[m], t[1] - t[0]) + np.outer(v[m], t[2] - t[0])

def span(t):
    return max(np.linalg.norm(t[i] - t[j]) for i in range(3) for j in range(3))

bad = []
for k in range(n):
    a, b = samples(t1[k]), samples(t2[k])
    ref = np.sqrt(((a[:, None, :] - b[None, :, :]) ** 2).sum(-1)).min()
    h = (span(t1[k]) + span(t2[k])) / 39
    if got[k] > ref + 1e-9 or got[k] < ref - h - 1e-9:
        bad.append([k, float(got[k]), float(ref)])
print(json.dumps({"bad": bad, "inside": got[30:40].tolist(),
                  "zeros": int((got < 1e-9).sum())}))
''')
check("never more than the sampled distance, never less than it by more than "
      "the sampling's spacing, over 200 pairs", got and not got["bad"], got and got["bad"][:3])
check("triangles that cross or lie one in the other are at distance 0",
      got and max(got["inside"]) < 1e-9 and got["zeros"] >= 10, got)


# ═════════════════════════════════════════════════════════════════════════════
section("The cut section and the distance bound, pose by pose")

got = inside('''
import json
import FreeCAD as App
from athena_kernel import contact, mechanics
scene = mechanics.Scene()
meshes = contact.Meshes()
names = [o.Label for o in scene.bodies]
pairs = [(a, b) for i, a in enumerate(names) for b in names[i + 1:]]
out = {"poses": 0, "pairs": 0, "differ": [], "crossing": 0, "cleared": 0,
       "wrong": [], "closest_cleared": None}
for k in range(13):
    shapes = scene.at({"j1": -9 + 1.5 * k}).shapes()
    out["poses"] += 1
    for a, b in pairs:
        pa, pb = meshes.of(a, shapes[a]), meshes.of(b, shapes[b])
        whole = bool(pa.mesh.section(pb.mesh, ConnectLines=False, MinDist=1e-4))
        cut = contact.crossing(pa, pb)
        out["pairs"] += 1
        out["crossing"] += whole
        if whole != cut:
            out["differ"].append([k, a, b, whole, cut])
        if k % 3 == 0:
            need = 0.1
            if contact.clear_of(shapes[a], pa, shapes[b], pb, need):
                d = shapes[a].distToShape(shapes[b])[0]
                out["cleared"] += 1
                c = out["closest_cleared"]
                out["closest_cleared"] = d if c is None else min(c, d)
                if d < need:
                    out["wrong"].append([k, a, b, d])
# Half a tooth out of phase the gears dig in: G2 turned 6 deg on its own.
shapes = scene.at({}).shapes()
g2 = shapes["G2"]
g2.rotate(App.Vector(50, 0, 0), App.Vector(0, 0, 1), 6.0)
pa, pb = meshes.of("G1", shapes["G1"]), meshes.of("G2", g2)
whole = bool(pa.mesh.section(pb.mesh, ConnectLines=False, MinDist=1e-4))
out["dug_in"] = [whole, contact.crossing(pa, pb)]
print(json.dumps(out))
''')
check("the cut meshes cross exactly where the whole meshes do, over 13 poses "
      "of every pair", got and got["pairs"] == 39 and not got["differ"], got)
check("...and gears half a tooth out of phase cross on both, so the comparison "
      "is not vacuous", got and got["dug_in"] == [True, True], got and got["dug_in"])
check("the bound never clears a pair closer than the gap: distToShape agrees "
      "wherever it cleared one", got and got["cleared"] >= 3 and not got["wrong"], got)

# ═════════════════════════════════════════════════════════════════════════════
section("A sweep with min_gap_mm answers the same with the bound and without")

for gap in (0.05, 0.6):
    got = inside(f'''
import json, time
from athena_kernel import mechanics
args = dict(joints=[{{"joint": "j1", "from": 0, "to": 1}}], steps=1, min_gap_mm={gap},
            time_limit_s=60)
answers = []
for faces in (mechanics.GAP_BOUND_FACES, 10 ** 12):
    keep = mechanics.GAP_BOUND_FACES
    mechanics.GAP_BOUND_FACES = faces
    t0 = time.monotonic()
    try:
        a = mechanics.sweep(**args)
    finally:
        mechanics.GAP_BOUND_FACES = keep
    a.pop("kept", None)
    answers.append([a, time.monotonic() - t0])
print(json.dumps(answers, default=str))
''')
    fast, slow = (got or [[None, 0], [None, 0]])
    differ = sorted(k for k in set(fast[0] or {}) | set(slow[0] or {})
                    if (fast[0] or {}).get(k) != (slow[0] or {}).get(k))
    check(f"min_gap {gap} mm: the same answer, field for field "
          f"({fast[1]:.1f} s with the bound, {slow[1]:.1f} s without)",
          got and not differ and fast[0]["complete"],
          [(k, (fast[0] or {}).get(k), (slow[0] or {}).get(k)) for k in differ])
    if gap == 0.05:
        check("the gears clear 0.05 mm over the range", got and fast[0]["ok"] is True,
              (fast[0] or {}).get("summary"))
    else:
        check("the gears come closer than 0.6 mm: a gap hit, found the same way",
              got and fast[0]["ok"] is False
              and fast[0]["sequences"][0]["collisions"][0]["kind"] == "gap",
              (fast[0] or {}).get("summary"))

KERNEL.stop()
raise SystemExit(report(min_checks=10))
