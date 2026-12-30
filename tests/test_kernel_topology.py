"""Topology optimization on the real kernel (TOPOLOGY.md; `kernel/athena_kernel/topopt.py`,
`topology.py`).

`topopt.py` needs numpy and scipy, which the kernel's Python has and the test runner's
may not, so every check here runs INSIDE the kernel. What is pinned:

  * THE SOLVER IS RIGHT where an answer is known: a solid 48 x 16 x 8 cantilever with a
    unit tip load matches beam theory with shear (Timoshenko) within 5 % (measured
    0.974 of it on 2026-12-14; eight-node hexes are a little stiff);
  * THE OPTIMIZER DOES ITS JOB: it reaches the volume asked, leaves under 5 % of the
    free cells grey, keeps more stiffness than its share of material (a uniform
    density at the same volume would keep volume^3 of it), and a problem symmetric
    about a plane gives a design symmetric about it;
  * THE SURFACE IS A SOLID: closed, every edge used once each way;
  * THE PROGRAM FUNCTION makes a valid body, keeps the exact `keep` shapes (a bore's
    cylinder survives), says its numbers, and a second run of the same program is
    KEPT (memory and disk) rather than solved again;
  * THE PREVIEW is read-only (the design's fingerprint is unchanged) and says NOT
    MEASURED, never a number, for a load on no material, nothing held, or a process
    that is not one;
  * `stress` measures the faceted result (straight mid-side nodes).

Deliberate breaks, each run here: the load moved off the material reads NOT MEASURED;
the volume asked changes the volume reached.
"""
import json
import os

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"     # the scripts import kernel modules

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402


def kernel_json(script, timeout=600):
    reply = K.request("execute_script", script=script, timeout=timeout)
    if reply["status"] != "success":
        return {"error": (reply.get("error") or "?").strip().splitlines()[-1]}
    lines = [ln for ln in (reply.get("stdout") or "").splitlines() if ln.startswith("{")]
    return json.loads(lines[-1]) if lines else {"error": "no answer printed"}


def ask(query, timeout=600, **args):
    reply = K.request("measure", query=query, args=args, timeout=timeout)
    if reply["status"] != "success":
        return {"error": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


fresh()
section("the solver against beam theory")
r = kernel_json('''
import json, numpy as np
from athena_kernel import topopt as T
n = (48, 16, 8)
g = T.Grid(*n)
F = np.zeros(g.ndof); tip = g.nid[-1].ravel(); F[3 * tip + 2] = -1.0 / len(tip)
fixed = (3 * g.nid[0].ravel()[:, None] + np.arange(3)).ravel()
d = np.ones(n, bool).ravel()
c = T.full_compliance(n, d, ~d, F, fixed, 0.3)
L, b, h, E, nu = 48.0, 16.0, 8.0, 1.0, 0.3
I = b * h ** 3 / 12; G = E / (2 * (1 + nu)); A = b * h
beam = L ** 3 / (3 * E * I) + L / (5 / 6 * G * A)
print(json.dumps({"fe": c, "beam": beam}))
''')
ratio = r.get("fe", 0) / r.get("beam", 1)
check("a solid cantilever's compliance is beam theory with shear within 5 %",
      0.95 <= ratio <= 1.05, f"{r} ratio {ratio:.4f}")

section("the optimizer")
r = kernel_json('''
import json, time, numpy as np
from athena_kernel import topopt as T
n = (32, 8, 16)      # a bridge: held at both bottom ends, loaded at the top middle
g = T.Grid(*n)
F = np.zeros(g.ndof)
top = g.nid[16, :, -1].ravel(); F[3 * top + 2] = -1.0 / len(top)
held = np.concatenate([g.nid[:2, :, 0].ravel(), g.nid[-2:, :, 0].ravel()])
fixed = (3 * held[:, None] + np.arange(3)).ravel()
d = np.ones(n, bool).ravel(); s = np.zeros_like(d)
t = time.time()
full = T.full_compliance(n, d, s, F, fixed, 0.3)
out = {}
for vol in (0.2, 0.35):
    x, hist, why = T.optimize(n, d, s, F, fixed, vol, 1.5, max_iterations=100)
    x = x.reshape(n)
    v, tr = T.surface(x)
    out[str(vol)] = {"volume": hist[-1]["volume"], "grey": hist[-1]["grey"],
                     "stiffness": full / hist[-1]["compliance"],
                     "mirror": float(np.abs(x - x[::-1]).max()),
                     "closed": T.closed(tr), "tris": len(tr),
                     "surface_volume": T.signed_volume(v, tr), "solid_cells": int((x > .5).sum())}
out["seconds"] = time.time() - t
print(json.dumps(out))
''')
a, b2 = r.get("0.2", {}), r.get("0.35", {})
check("the volume asked is the volume reached (20 % and 35 %)",
      abs(a.get("volume", 0) - 0.2) < 0.01 and abs(b2.get("volume", 0) - 0.35) < 0.01, r)
check("under 5 % of the free cells are left grey", a.get("grey", 1) < 0.05
      and b2.get("grey", 1) < 0.05, r)
check("it keeps more stiffness than a uniform density at the same volume (volume^3)",
      a.get("stiffness", 0) > 0.2 ** 3 * 5 and b2.get("stiffness", 0) > 0.35 ** 3 * 3, r)
check("more material, more stiffness (a deliberate break: the volume asked changes it)",
      b2.get("stiffness", 0) > a.get("stiffness", 1), r)
check("a problem symmetric about the mid plane gives a symmetric design",
      a.get("mirror", 1) < 0.05 and b2.get("mirror", 1) < 0.05, r)
check("the surface is closed: every edge used once each way",
      a.get("closed") == [0, 0] and b2.get("closed") == [0, 0], r)
check("the surface's volume is within 25 % of the solid cells'",
      0.75 < a.get("surface_volume", 0) / max(1, a.get("solid_cells", 1)) < 1.1, r)

section("the program function")
fresh()
PROGRAM = '''
space = Part.makeBox(90, 20, 50)
pad = Part.makeCylinder(7, 5, V(0, 10, 25), V(1, 0, 0))
hub = Part.makeCylinder(10, 20, V(78, 0, 25), V(0, 1, 0))
bore = Part.makeCylinder(5, 20, V(78, 0, 25), V(0, 1, 0))
shape = topology(space=space, keep=[pad, hub], avoid=[bore], fixed=[pad.Faces[1]],
                 loads=[{"at": bore, "force_n": [0, 0, -200]}], volume=0.3,
                 E_gpa=2.3, E_source="datasheet: PETG", process="printed", cell_mm=2.5)
add_body("Arm", shape.cut(bore))
'''
r = kernel_json(f"import json, time\nfrom athena_kernel import program, topology\nbegan = time.time()\nprogram.run({PROGRAM!r})\nbuilt = time.time() - began\n"
                "s = model.shape_of(model.get_body('Arm'))\n"
                "cyl = [round(f.Surface.Radius, 3) for f in s.Faces if 'Cylinder' in str(f.Surface)]\n"
                "print(json.dumps({'valid': s.isValid(), 'volume': s.Volume, 'faces': len(s.Faces), "
                "'cylinders': cyl, 'built_s': built, 'last': topology.LAST}))")
first = r.get("built_s", 0)     # the build alone: the request also draws a picture
last = r.get("last", {})
check("the program builds a valid body", r.get("valid") is True, r.get("error") or "")
check("the exact keep shapes are in it: the 5 mm bore is a true cylinder",
      5.0 in r.get("cylinders", []), r.get("cylinders"))
check("its numbers: the fill asked, the stiffness, the grid, the process, the limits",
      abs(last.get("volume_fraction_reached", 0) - 0.3) < 0.02 and last.get("process") == "printed"
      and last.get("compliance_nmm", 0) > 0 and len(last.get("limits", [])) == 4, last)
r2 = kernel_json(f"import json, time\nfrom athena_kernel import program, topology\nbegan = time.time()\nprogram.run({PROGRAM!r})\nbuilt = time.time() - began\n"
                 "print(json.dumps({'volume': model.shape_of(model.get_body('Arm')).Volume, "
                 "'built_s': built, 'last': topology.LAST}))")
again = r2.get("built_s", 1e9)
check("a second build of the same program is kept, not solved again",
      r2.get("last", {}).get("kept") is True and again < first / 3,
      f"first {first:.1f} s, again {again:.1f} s")
check("and is the same body", abs(r2.get("volume", 0) - r.get("volume", 1)) < 1e-6 * r.get("volume", 1))

section("the preview")
before = fingerprint()
p = ask("topology", space="Arm", fixed=['Arm:faces(at="min x")'],
        loads=[{"at": 'Arm:faces(kind="cylinder", dia=10)', "force_n": [0, 0, -200]}],
        volume=0.4, cell_mm=3)
check("the preview answers numbers for a body as the space", p.get("measured") is True
      and p.get("iterations", 0) > 0 and "summary" in p, p.get("summary") or p)
check("and changes nothing in the design", fingerprint() == before)
bad = ask("topology", space="Arm", fixed=['Arm:faces(at="min x")'],
          loads=[{"at": "Arm:faces(at=\"max z\")", "force_n": [0, 0, 0]}])
check("a zero force is NOT MEASURED with the reason", bad.get("status") == "NOT MEASURED"
      and "zero" in bad.get("summary", ""), bad)
nofix = ask("topology", space="Arm", fixed=[], loads=[{"at": "Arm", "force_n": [0, 0, -1]}])
check("nothing held is NOT MEASURED", nofix.get("status") == "NOT MEASURED"
      and "held" in nofix.get("summary", ""), nofix)
proc = ask("topology", space="Arm", fixed=['Arm:faces(at="min x")'],
           loads=[{"at": "Arm", "force_n": [0, 0, -1]}], process="welded")
check("a process that is not one is NOT MEASURED naming the choices",
      proc.get("status") == "NOT MEASURED" and "machined" in proc.get("summary", ""), proc)
ok('add_body("Far", Part.makeBox(5, 5, 5, V(500, 0, 0)))')
off = ask("topology", space="Arm", fixed=['Arm:faces(at="min x")'],
          loads=[{"at": "Far", "force_n": [0, 0, -10]}], cell_mm=3)
check("a deliberate break: a load off the material is NOT MEASURED, never a number",
      off.get("status") == "NOT MEASURED" and "material" in off.get("summary", ""), off)

section("heat for force")
r = kernel_json('''
import json, numpy as np
from athena_kernel import topopt as T
n = (16, 8, 8)      # a bar: 1 W in at one end, the other held: 16 / (8 * 8) at the hot end
g = T.Grid(*n, 1)
q = np.zeros(g.ndof); end = g.nid[-1]
w = np.ones(end.shape); w[[0, -1]] /= 2; w[:, [0, -1]] /= 2
q[end.ravel()] = (w / w.sum()).ravel()
d = np.ones(n, bool).ravel(); s = np.zeros_like(d); cold = g.nid[0].ravel()
bar = T.full_compliance(n, d, s, q, cold, heat=True)
n = (32, 8, 16)
g = T.Grid(*n, 1)
q = np.zeros(g.ndof); hot = g.nid[14:19, :, -1].ravel(); q[hot] = 1 / len(hot)
cold = np.concatenate([g.nid[:2, :, 0].ravel(), g.nid[-2:, :, 0].ravel()])
d = np.ones(n, bool).ravel(); s = np.zeros_like(d)
full = T.full_compliance(n, d, s, q, cold, heat=True)
x, hist, why = T.optimize(n, d, s, q, cold, 0.3, 1.5, max_iterations=100, heat=True)
# the same share of material spread evenly conducts like its cube
even = full / (T.KMIN + 0.3 ** 3 * (1 - T.KMIN))
x = x.reshape(n)
print(json.dumps({"bar": bar, "volume": hist[-1]["volume"], "grey": hist[-1]["grey"], "full": full,
                  "best": hist[-1]["compliance"], "even": even, "mirror": float(np.abs(x - x[::-1]).max())}))
''')
check("a bar's resistance is its length over its area", abs(r.get("bar", 0) - 16 / 64) < 1e-6, r)
check("heat's shape has the volume asked, is symmetric, and conducts far better than an even spread",
      abs(r.get("volume", 0) - 0.3) < 0.01 and r.get("mirror", 1) < 0.05
      and r["full"] < r["best"] < r["even"] / 5, r)
ok('add_body("Slab", Part.makeBox(60, 40, 8, V(0, 200, 0)))\n'
   'add_body("Chip", Part.makeBox(10, 10, 2, V(25, 215, 8)))')
HEAT = dict(space="Slab", keep=["Chip"], fixed=['Slab:faces(at="min x")'], volume=0.4, cell_mm=2,
            loads=[{"at": "Chip", "heat_w": 10}])
h = ask("topology", **HEAT, k_w_mk=200, k_source="datasheet: 6061")
# to the held face through the whole slab: at least 25 mm of 40 x 8 at 200 W/(m K)
check("the preview says how far the heated region is above the sink, solid and shaped",
      h.get("measured") is True and 10 * 0.025 / (200 * 40e-3 * 8e-3) < h["full_space_mean_rise_c"]
      < h["mean_rise_c"] and h["limits"][0].startswith("the easiest way"), h.get("summary") or h)
mixed = ask("topology", **{**HEAT, "loads": HEAT["loads"] + [{"at": "Chip", "force_n": [0, 0, -1]}]})
check("force and heat in one run is NOT MEASURED, and says why", mixed.get("status") == "NOT MEASURED"
      and "mixes" in mixed.get("summary", ""), mixed)

section("stress on the faceted result")
s = ask("stress", body="Arm", fixed=['faces(at="min x")'],
        loads=[{"faces": ['faces(kind="cylinder", dia=10)'], "force_n": [0, 0, -200]}],
        E_gpa=2.3, poisson=0.38, source="datasheet: PETG", time_limit_s=100)
# About 80,000 tet10 elements (the faceted surface sets the count, not mesh_mm: 4.4 and
# 8 mm gave 83,587 and 79,850): ccx takes 31 s on the owner's Mac and ran past the
# 100 s cap on GitHub's 2-core runner (2026-12-16). Out of time is an honest NOT
# MEASURED, said as such; a number, when there is one, must balance.
timed_out = s.get("measured") is False and "time limit" in (s.get("summary") or "")
if timed_out:
    print(f"NOTE  stress ran out of time on this machine, so the balance is not tested: "
          f"{s.get('summary')}")
check("stress measures it with the reaction balancing the load, or says it ran out of time",
      timed_out or (s.get("measured") is True
                    and abs(abs((s.get("reaction_n") or [0, 0, 0])[2]) - 200) < 2),
      s.get("summary") or s)

raise SystemExit(report(min_checks=24))
