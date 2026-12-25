"""Wings and propeller blades on the real kernel (`lifting_build.py`, `lifting_shape.py`): solids
against the sections they were built from, their volume, a STEP written and read back, the hard
shapes, control surfaces on their hinges, the stations through state, save, reload, replay and
placing in an assembly, and a sliced solid against the stations it was built from.

SKIPS when no kernel is installed."""
import json
import os

from _harness import check, report, section

os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"   # this module measures through the kernel's modules (server.UNFENCED)
from _kernel_harness import K, TMP, body, fresh, run  # noqa: E402

import kernel_client  # noqa: E402
import program_recipe as pr  # noqa: E402

TOOLS = '''
import json, math, numpy as np
import Part
from athena_kernel import lifting_build as lb, lifting_shape as ls, airfoil_shape as af, model, sandbox
V = App.Vector
def far(shape, pts):
    shell = Part.makeCompound(shape.Faces)
    return max(shell.distToShape(Part.Vertex(V(*p)))[0] for p in pts)
def meshed(shape, d):
    pts, tris = shape.tessellate(d)
    p = np.array([tuple(v) for v in pts])[np.array(tris)]
    return float(np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6)
def plain(x):
    if isinstance(x, dict): return {k: plain(v) for k, v in x.items() if k != "coords"}
    if isinstance(x, (list, tuple)): return [plain(v) for v in x]
    return x.tolist() if hasattr(x, "tolist") else x
def say(x): print("ANSWER=" + json.dumps(plain(x)))
'''


def ask(code):
    r = run(TOOLS + code, timeout=300)
    if r["status"] != "success":
        print("   the kernel said:", r["error"][-600:])
        return {"error": r["error"]}
    return json.loads(r["stdout"].split("ANSWER=")[-1].splitlines()[0])


def build(code, **more):
    r = run(pr.script(code, **more), timeout=300)
    return r, (r.get("state") or {}), "\n".join([r.get("stdout") or "", *(r.get("notes") or [])])


def failed(code):
    r, _, _ = build(code)
    return "" if r["status"] == "success" else r["error"].strip().splitlines()[-1]


#: What is asked of every solid built: sound, closed, one piece, volume by its mesh.
SOUND = '''
out = {}
for o in model.bodies():
    s = model.shape_of(o)
    out[o.Label] = {"ok": s.isValid() and s.isClosed() and len(s.Solids) == 1 and s.Volume > 0,
                    "volume": s.Volume, "mesh": meshed(s, %s), "faces": len(s.Faces)}
say(out)
'''


def sound(what, code, mesh=0.02, tol=0.004, **more):
    r, st, out = build(code, **more)
    if r["status"] != "success":
        check(what, False, r["error"][-400:])
        return {}, out
    got = ask(SOUND % mesh)
    check(f"{what}: valid, closed, one piece each", got and all(v["ok"] for v in got.values()), got)
    off = max(abs(v["volume"] / v["mesh"] - 1) for v in got.values())
    check(f"  ...its volume is its own mesh's within {tol:.1%}", off < tol,
          {k: (round(v["volume"], 1), round(v["mesh"], 1)) for k, v in got.items()})
    return got, out


section("a 1 m wing against its sections")
fresh()
got, _ = sound("1 m, 200 to 120 mm, swept 10, 3 deg up, 2 deg of washout", '''
wing("Wing", span_mm=1000, root_mm=200, tip_mm=120, sweep_deg=10, dihedral_deg=3, twist_deg=-2, te_mm=0.8)
''')
r = ask('''
s = model.shape_of("Wing")
rec = model.stamp_of(model.get_body("Wing"), "lifting")
exact = af.with_te(af.section("naca2412", 1000).coords, 0.8 / 200)
tip = af.with_te(af.section("naca2412", 1000).coords, 0.8 / 120)
a, b = rec["stated"]
rows = [lb.place(a, exact)[::9], lb.place(b, tip)[::9], 0.5 * (lb.place(a, exact) + lb.place(b, tip))[::9]]
box = model.bbox(s)
area = lambda c: abs(np.sum(c[:, 0] * np.roll(c[:, 1], -1) - np.roll(c[:, 0], -1) * c[:, 1])) / 2
say({"off": [far(s, p) for p in rows], "left": far(s, rows[2] * [1, -1, 1]), "span": box.YLength,
     "stated": rec["stated"], "true": rec["stations"], "tip_area": area(tip) * 120 ** 2,
     "tip_face": min(f.Area for f in s.Faces if abs(f.CenterOfMass.y - 500) < 1e-6)})
''')
print("   deviation from the exact section, mm: root %.4f, tip %.4f, half way %.4f" % tuple(r["off"]))
check("the solid is within 0.01 mm of the exact sections at the root, the tip and half way, both sides",
      max(r["off"] + [r["left"]]) < 0.01, r)
check("1000 mm across, its tip face the section's area", abs(r["span"] - 1000) < 1e-6
      and abs(r["tip_face"] / r["tip_area"] - 1) < 2e-4, r)
check("the quarter chord sweeps 10 deg and rises 3", abs((r["stated"][1]["x_le_mm"] + 30 - 50) / 500 - 0.17633) < 2e-3
      and abs(r["stated"][1]["z_mm"] - 26.2 + 1.05) < 0.2, r["stated"])
check("the record says how the twist really runs (not evenly: -0.75 deg half way, not -1)",
      any(abs(s["twist_deg"] + 0.75) < 0.01 and abs(s["y_mm"] - 250) < 1 for s in r["true"]), r["true"])

section("the trailing edge, and what the process cannot make")
for te, word in ((1.0, ""), (0.2, "under the 0.4 mm")):
    r, st, out = build(f'wing("W", span_mm=400, root_mm=100, te_mm={te}, process="printed")')
    g = ask('''
s = model.shape_of("W"); f = min(s.Faces, key=lambda f: -f.CenterOfMass.x)
say({"high": f.Area / 200, "x": f.CenterOfMass.x})''')
    check(f"a {te} mm trailing edge is {te} mm" + (", said to be too thin to print, and built" if word else ", nothing said"),
          abs(g["high"] - te) < 1e-3 and (word in out if word else "under the" not in out), (g, out[-300:]))
_, _, out = build('wing("W", span_mm=400, root_mm=100, te_mm=0.4, process="molded")')
check("a process with no known least wall: said to be unchecked", "was not checked" in out, out[-300:])
_, _, out = build('wing("W", span_mm=400, root_mm=100, te_mm=0.8, min_mm=1.2, min_source="measured: my printer")')
check("the person's own least, with its source", "under the 1.2 mm" in out and "measured: my printer" in out, out[-300:])
sound("a sharp trailing edge", 'wing("W", span_mm=400, root_mm=100, section={"section": "naca0012", "te_thickness": 0})')

section("hollow, with ribs, spars and a sleeve")
sound("a 1.2 mm shell, 4 ribs, a 8 mm tube and a 3 x 6 mm slot", '''
wing("Wing", span_mm=1000, root_mm=200, tip_mm=120, te_mm=0.8, shell_mm=1.2, ribs={"count": 4, "mm": 1.5},
     spars=[{"at": 0.3, "d_mm": 8, "to_mm": 400}, {"at": 0.6, "w_mm": 6, "h_mm": 3, "to_mm": 300}])
''', mesh=0.05, tol=0.01)
r = ask('''
s = model.shape_of("Wing")
outer = Part.Shape(s)
hole = [f for f in s.Faces if type(f.Surface).__name__ == "Cylinder"]
# straight through the middle of the top skin, half way along a bay
ray = Part.makeLine(V(80, 60, -50), V(80, 60, 50)).common(s)
say({"walls": sorted(e.Length for e in ray.Edges), "radii": sorted({round(f.Surface.Radius, 4) for f in hole})})
''')
check("the skin is 1.2 mm where a line goes through it (over a hair, being aslant)",
      len(r["walls"]) == 2 and all(1.199 < w < 1.23 for w in r["walls"]), r)
check("the tube's hole is 8 mm, its sleeve 1.2 mm thick", 4.0 in r["radii"] and 5.2 in r["radii"], r["radii"])
_, _, out = build('''wing("W", [{"y_mm": 0, "chord_mm": 200}, {"y_mm": 250, "chord_mm": 190, "x_le_mm": 6},
    {"y_mm": 500, "chord_mm": 110, "x_le_mm": 45, "twist_deg": -3}], smooth=True, te_mm=0.8, shell_mm=1.2, symmetric=False)''')
r = ask('''
s = model.shape_of("W")
say(min(e.Length for y in (37, 125, 200, 310, 400, 450) for x in (60, 90, 130)
        for e in Part.makeLine(V(x, y, -50), V(x, y, 50)).common(s).Edges))''')
check("a curved skin keeps its 1.2 mm between stations too, within 0.02", isinstance(r, float) and 1.18 < r < 1.21, r)
check("  ...and nothing is said of its sweep", "swept" not in out, out)
_, _, out = build('wing("W", span_mm=600, root_mm=150, sweep_deg=35, te_mm=0.8, shell_mm=1.2)')
check("a 35 deg swept nose: how thin the shell can be is said", "as thin as 0.98 mm" in out, out[-300:])
_, _, out = build('wing("W", span_mm=600, root_mm=150, tip_mm=20, te_mm=0.5, shell_mm=1.5)')
check("where the tip is too thin to hollow it stays solid, and it is said", "hollow to" in out, out[-300:])
_, _, out = build('wing("W", span_mm=600, root_mm=100, te_mm=0.5, spars={"at": 0.3, "d_mm": 14, "to_mm": 200})')
check("a spar thicker than the wing: built, and by how much it comes out is said", "comes out through the skin" in out, out[-300:])

section("control surfaces")
CTRL = '''
wing("Wing", span_mm=1000, root_mm=200, tip_mm={tip}, te_mm=0.8, shell_mm=1.2, controls=[
    {{"name": "aileron", "y_from": 300, "y_to": 450, "hinge": 0.75, "gap_mm": 0.6, "range": (-20, 20){more}}}])
'''
got, _ = sound("ailerons cut out of a straight wing", CTRL.format(tip=200, more=""), mesh=0.05, tol=0.01)
_, st, _ = build(CTRL.format(tip=200, more=""))
check("the wing and an aileron each side, each a part, each on its hinge",
      [b["name"] for b in st["bodies"]] == ["Wing", "Wing.aileron.R", "Wing.aileron.L"]
      and len(st["components"]) == 3 and [j["motion"] for j in st["joints"]] == ["revolute"] * 2, st["joints"])
r = ask('''
from athena_kernel import plus, assembly, mechanics
gap = plus.clearance("Wing", "Wing.aileron.R")
# its own time limit: a sweep cut short on a busy computer is not clear either
went = [plus.Sweep(mechanics.sweep(joints=[{"joint": "hinge_Wing.aileron.R", "from": a, "to": b}], steps=9,
                                   time_limit_s=60)) for a, b in ((0, 20), (0, -20))]
clear = [bool(s) for s in went]
low = model.bbox(model.shape_of("Wing.aileron.R")).ZMin
assembly.drive_joint("hinge_Wing.aileron.R", 20) if hasattr(assembly, "drive_joint") else None
say({"gap": gap, "clear": clear, "words": [s.summary for s in went], "hinge": assembly.find_joint("hinge_Wing.aileron.R")})
''')
check("0.6 mm apart, and free from -20 to 20 deg", "error" not in r and abs(r["gap"] - 0.6) < 0.02 and all(r["clear"]), r)
_, st, out = build(CTRL.format(tip=120, more=""))
check("on a tapered wing the hinge line is aslant: a part, no joint, and why", not st["joints"]
      and "deg off y" in out and len(st["components"]) == 3, out[-400:])
_, st, out = build(CTRL.format(tip=120, more=', "straight": True'))
check("  ...laid straight along y it has its joint", len(st["joints"]) == 2, out[-400:])

section("the hard shapes")
HARD = {
    "35 deg swept, 25 deg of twist, 250 to 20 mm": '''
wing("W", span_mm=1000, root_mm=250, tip_mm=20, sweep_deg=35, twist_deg=-25, te_mm=0.3)''',
    "a 6% section to a 2 mm tip with a 0.05 mm trailing edge": '''
wing("W", span_mm=600, root_mm=100, tip_mm=2, section="naca0006", te_mm=0.05)''',
    "smooth, hollow, with a rounded tip": '''
wing("W", [{"y_mm": 0, "chord_mm": 200}, {"y_mm": 250, "chord_mm": 180, "x_le_mm": 5},
           {"y_mm": 500, "chord_mm": 100, "x_le_mm": 40, "twist_deg": -3}], smooth=True, tip_round_mm=40,
     te_mm=0.6, shell_mm=1)''',
    "a winglet turned up 80 deg": '''
wing("W", [{"y_mm": 0, "chord_mm": 200}, {"y_mm": 400, "chord_mm": 120, "x_le_mm": 40},
           {"y_mm": 430, "chord_mm": 100, "x_le_mm": 55, "z_mm": 15, "roll_deg": 45},
           {"y_mm": 445, "chord_mm": 50, "x_le_mm": 100, "z_mm": 90, "roll_deg": 80}], te_mm=0.6, smooth=True)''',
    "a fin with a rudder": '''
wing("Fin", span_mm=150, root_mm=100, tip_mm=60, sweep_deg=25, dihedral_deg=90, symmetric=False, section="naca0009",
     te_mm=0.6, at=(600, 0, 10), controls=[{"name": "rudder", "y_from": 20, "y_to": 120, "hinge": 0.65, "straight": True}])''',
    "a section with its flap down": '''
wing("W", span_mm=500, root_mm=100, section={"section": "naca2412", "flap": {"hinge": 0.7, "deg": 20}}, te_mm=0.5)''',
    "a turbine blade from a round root": '''
blade("B", [{"r_mm": 100, "chord_mm": 60, "pitch_deg": 0, "section": "circle"},
            {"r_mm": 160, "chord_mm": 70, "pitch_deg": 18, "section": "naca4421"},
            {"r_mm": 250, "chord_mm": 100, "pitch_deg": 12, "section": "naca4418"},
            {"r_mm": 600, "chord_mm": 40, "pitch_deg": 1}], count=3, mode="turbine", te_mm=1)''',
    "5 swept blades, 65 to 18 deg, filleted, away from the origin": '''
blade("P", [{"r_mm": 10, "chord_mm": 12, "pitch_deg": 65}, {"r_mm": 25, "chord_mm": 16, "pitch_deg": 38},
            {"r_mm": 40, "chord_mm": 13, "pitch_deg": 24, "sweep_mm": 4},
            {"r_mm": 50, "chord_mm": 4, "pitch_deg": 18, "sweep_mm": 12}], count=5, hub_mm=9, bore_mm=5, te_mm=0.3,
      tip_round_mm=3, root_fillet_mm=0.8, at=(10, 20, 30))''',
}
for what, code in HARD.items():
    sound(what, code, mesh=0.02, tol=0.01)
    name = ask('say([o.Label for o in model.bodies()][0])')
    r = ask(f'say(ls.stations({name!r}))')
    check("  ...and its record lies on it", r.get("source") == "record" and r.get("on_solid", 0) > 0.99,
          (r.get("on_solid"), r.get("warnings"), r.get("reasons"), r.get("error")))

section("propellers of 100 mm")
PROP = '''
blade("Prop", [{{"r_mm": 8, "chord_mm": 9, "pitch_mm": 45}}, {{"r_mm": 20, "chord_mm": 13, "pitch_mm": 45}},
               {{"r_mm": 35, "chord_mm": 11, "pitch_mm": 45}}, {{"r_mm": 50, "chord_mm": 5, "pitch_mm": 45, "sweep_mm": 2}}],
      count={count}, hub_mm=7, hub_height_mm=9, bore_mm=5, te_mm=0.4, hand="{hand}")
'''
for count in (2, 3, 6):
    got, _ = sound(f"{count} blades on a 14 mm hub", PROP.format(count=count, hand="right"), tol=0.01)
r = ask('''
s = model.shape_of("Prop"); rec = model.stamp_of(model.get_body("Prop"), "lifting")
c = np.array(af.with_te(af.section("naca4412", 1000).coords, 0.4 / 13))
row = rec["stated"][1]
one = lb.place_blade(row, c)[::9]
a = math.radians(60)
turn = np.array([[math.cos(a), math.sin(a), 0], [-math.sin(a), math.cos(a), 0], [0, 0, 1]])
edge = lambda p: p[len(p) // 2]
say({"off": far(s, one), "next": far(s, one @ turn), "pitch": row["pitch_deg"], "nose": edge(one), "tail": one[0]})''')
print(f"   deviation from the exact section at 20 mm: {r.get('off')} mm")
check("each blade holds the exact section within 0.005 mm", max(r["off"], r["next"]) < 0.005, r)
check("a pitch of 45 mm a turn is atan(45 / 2 pi r)", abs(r["pitch"] - 19.7024) < 1e-3, r["pitch"])
check("right-handed about +z: the nose leads towards +y, raised", r["nose"][1] > r["tail"][1] and r["nose"][2] > r["tail"][2], r)

section("STEP, written and read back")
build(PROP.format(count=3, hand="right"))
r = ask(f'''
s = model.shape_of("Prop"); path = {str(TMP / "prop.step")!r}
s.exportStep(path); b = Part.read(path)
say({{"ok": b.isValid() and len(b.Solids) == 1, "volume": [s.Volume, b.Volume], "faces": [len(s.Faces), len(b.Faces)],
     "spline": sum(type(f.Surface).__name__ == "BSplineSurface" for f in b.Faces),
     "read": ls.stations(b, kind="blade")}})''')
check("one valid solid, the same volume and faces, still splines", r.get("ok") and abs(r["volume"][1] / r["volume"][0] - 1) < 1e-5
      and r["faces"][0] == r["faces"][1] and r["spline"] >= 9, r)

check("  ...and the file's solid, with no record, is sliced: 3 blades to 50 mm, right-handed", r["read"].get("source") == "sliced"
      and r["read"]["blade"]["count"] == 3 and abs(r["read"]["blade"]["tip_mm"] - 50) < 0.02 and r["read"]["hand"] == "right", r["read"])

section("a solid with one face right round it, as another CAD writes a wing")
# the CAD kernel's own Volume reads such a solid 13 % light (`solid_props.py`); the figures are held
# against the section's own area and centroid, by arithmetic
_, st, _ = build('''
c = airfoil({"section": "naca0012", "te_thickness": 0.002}, 100, wire=True)
pts = []
for e in c.OrderedEdges[:-1] if len(c.OrderedEdges) % 2 else c.OrderedEdges:
    pts += e.discretize(40)[bool(pts):]
s = Part.BSplineCurve(); s.interpolate(pts)
face = Part.Face(Part.Wire([s.toShape(), Part.makeLine(pts[-1], pts[0])]))
add_body("One", face.extrude(V(0, 500, 0)))
ops.set_material("aluminum", ["One"])
''')
r = ask(f'''
from athena_kernel import solid_props as sp, imports, mechanics, dyn_export
s = model.shape_of("One"); path = {str(TMP / "one.step")!r}; s.exportStep(path)
c = np.array(af.section({{"section": "naca0012", "te_thickness": 0.002}}, 1000).coords) * 100
d, e = c, np.roll(c, -1, axis=0); w = d[:, 0] * e[:, 1] - e[:, 0] * d[:, 1]
true, mid = 500 * abs(float(w.sum())) / 2, float(((d[:, 0] + e[:, 0]) * w).sum() / w.sum() / 3)
got, box = sp.of(s), sp.of(Part.makeBox(1, 2, 3))
mass, com = mechanics._solid_com(s)
turn = dyn_export.body_inertia(s, 1000.0, com)
say({{"occ": s.Volume, "got": got, "true": true, "mid": mid, "mass": [mass, com], "turn": turn, "box": box, "read": imports.read(path, {str(TMP / "one")!r})["bodies"][0]}})''')
if "error" not in r:
    print(f"   the kernel's own volume {r['occ']:.0f}, by triangles {r['got']['volume']:.0f}, by arithmetic {r['true']:.0f} mm3")
true = r.get("true") or float("nan")
check("its volume is its section's area times its span, within the 0.2 % of its triangles", abs(r["got"]["volume"] / true - 1) < 2.5e-3 and r["got"]["off"] < -0.05, r)
check("...in the state, in `mass` and its centre, and in the inertia `motion` is given", abs(1000 * body(st, "One")["volume_cm3"] / true - 1) < 2.5e-3
      and abs(r["mass"][0] / true - 1) < 2.5e-3 and abs(r["mass"][1][0] - r["mid"]) < 0.05
      and abs(r["mass"][1][1] - 250) < 0.01 and abs(r["turn"][0][0] / (1000 * 500 ** 2 / 12) - 1) < 2e-3, (body(st, "One"), r["mass"], r["turn"]))
check("...and an import says so", abs(r["read"]["volume_mm3"] / true - 1) < 2.5e-3 and "wraps right round" in " ".join(r["read"].get("notes", [])), r["read"])
check("a box keeps the kernel's exact figures", r["box"]["off"] is None and abs(r["box"]["volume"] - 6) < 1e-12, r["box"])

r = ask('''
from athena_kernel import solid_props as sp
import time
half = [50 * (1 - math.cos(math.pi * i / 20)) for i in range(21)]
def thick(x):
    x = x / 100
    return 60 * (0.2969 * x ** 0.5 - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)
points = [V(x, 0, thick(x)) for x in reversed(half)] + [V(x, 0, -thick(x)) for x in half[1:-1]]
s = Part.BSplineCurve(); s.interpolate(points, PeriodicFlag=True)
wing = Part.Face(Part.Wire(s.toShape())).extrude(V(0, 200, 0))
area = Part.Face(Part.Wire(Part.makePolygon(s.toShape().discretize(4000) + [s.toShape().discretize(4000)[0]]))).Area
began = time.time()
say({"share": sp.of(wing)["volume"] / (200 * area), "took": time.time() - began})''')
check("one closed spline round a sharp tail, whose fine triangles take minutes, is read in seconds, to 1 %",
      abs(r.get("share", 0) - 1) < 0.01 and r["took"] < 30, r)

r = ask('''
from athena_kernel import solid_props as sp
ring = Part.Wire([Part.Edge(Part.Circle(V(10, 0, 0), V(0, 1, 0), 1))])
coil = Part.Wire(Part.makeHelix(5, 30, 10)).makePipeShell([ring], True, True).Solids[0]
ground = coil.common(Part.makeBox(60, 60, 20, V(-30, -30, 5))).Solids[0]
asked = []; real = sp._of_triangles
sp._of_triangles = lambda s: asked.append(1) or real(s)
try:
    got = [sp.of(s)["volume"] / s.Volume for s in (coil, ground)]
finally:
    sp._of_triangles = real
say({"wraps": [any(map(sp._wraps, s.Faces)) for s in (coil, ground)], "got": got, "triangles": len(asked)})''')
check("a coil spring, whole or ground flat, wraps too, and is read right without a million triangles",
      r.get("wraps") == [True, True] and r["got"] == [1, 1] and r["triangles"] == 0, r)

section("slicing a solid finds the stations it was built from")
# the record and the slices put the nose a little apart on a cambered section (the slices take the
# point farthest from the tail), so the outlines are compared where they lie, not number by number
SLICED = '''
A = ls.stations({name!r}); B = ls.stations({name!r}, kind={kind!r}, source="slice"{more})
k = "surface" if {kind!r} == "wing" else "blade"
p = "y_mm" if k == "surface" else "r_mm"
P = (lambda r: lb.place(r, r["coords"])) if k == "surface" else (
    lambda r: lb.place_blade(r, r["coords"], 0.25, {sign}))
a, b = A[k]["stations"], B[k]["stations"]
keys = ("chord_mm", "twist_deg", "x_le_mm") if k == "surface" else ("chord_mm", "pitch_deg", "sweep_mm")
at = [r[p] for r in a]
out = {{key: max(abs(r[key] - np.interp(r[p], at, [q[key] for q in a])) for r in b) for key in keys}}
worst = 0
for r in b:
    j = min(max(int(np.searchsorted(at, r[p])), 1), len(at) - 1)
    f = (r[p] - at[j - 1]) / (at[j] - at[j - 1])
    line = (1 - f) * P(a[j - 1]) + f * P(a[j])
    pts = P(r)
    if k == "blade":
        pts = pts + [0, 0, a[0]["rake_mm"] * 0]
    axes = [0, 2] if k == "surface" else [1, 2]
    worst = max(worst, float(af.distance(pts[:, axes], line[:, axes]).max()))
say({{**out, "outline_mm": worst, "n": len(b), "warnings": B["warnings"], "estimates": B["estimates"], "source": B["source"],
     "rest": {{q: v for q, v in B[k].items() if q != "stations"}}, "hand": B.get("hand"), "mode": B.get("mode"), "axis": B.get("axis")}})
'''
for what, code, kind, more, sign, bound in (
        ("a NACA 0012 wing", 'wing("X", span_mm=1000, root_mm=200, tip_mm=120, sweep_deg=10, section="naca0012", twist_deg=-2, te_mm=0.8)',
         "wing", "", 1, {"chord_mm": 0.02, "twist_deg": 0.05, "x_le_mm": 0.02, "outline_mm": 0.02}),
        ("a hollow NACA 23012 wing with a tube", 'wing("X", span_mm=1000, root_mm=200, tip_mm=120, section="naca23012", te_mm=0.8, '
         'shell_mm=1.2, spars={"at": 0.3, "d_mm": 8})', "wing", "", 1,
         {"chord_mm": 0.14, "twist_deg": 0.27, "x_le_mm": 0.14, "outline_mm": 0.02}),
        ("a 3-blade propeller", PROP.format(count=3, hand="right").replace('"Prop"', '"X"'), "blade", "", 1,
         {"chord_mm": 0.03, "pitch_deg": 0.2, "sweep_mm": 0.08, "outline_mm": 0.08}),
        ("a left-handed 2-blade propeller", PROP.format(count=2, hand="left").replace('"Prop"', '"X"'), "blade", "", 1,
         {"chord_mm": 0.03, "pitch_deg": 0.2, "sweep_mm": 0.08, "outline_mm": 0.08}),
        ("a 6-blade turbine", PROP.format(count=6, hand="right").replace('"Prop"', '"X"').replace("te_mm=0.4", 'te_mm=0.4, mode="turbine"'),
         "blade", "", -1, {"chord_mm": 0.03, "pitch_deg": 0.25, "sweep_mm": 0.09, "outline_mm": 0.09})):
    build(code)
    r = ask(SLICED.format(name="X", kind=kind, more=more, sign=sign))
    print("   " + what + ": " + (r.get("error") or ", ".join(f"{k} {r[k]:.4f}" for k in bound)))
    check(f"{what}: {', '.join(f'{k} within {v}' for k, v in bound.items())}", "error" not in r
          and all(r[k] < v for k, v in bound.items()) and r["source"] == "sliced" and not r["warnings"], r)
    if "error" in r:
        continue
    if kind == "wing":
        check("  ...and that it is the same both sides", r["rest"]["symmetric"] is True, r["rest"])
    else:
        check("  ...its hub, tip, count, hand and kind", r["rest"]["hub_mm"] == 7 and abs(r["rest"]["tip_mm"] - 50) < 0.02
              and str(r["rest"]["count"]) in what and r["hand"] == ("left" if "left" in what else "right")
              and r["mode"] in what, r)
build('add_body("Slab", Part.makeBox(100, 400, 10))')
r = ask('say([ls.stations("Slab"), ls.stations("Slab", kind="blade"), ls.stations("Gone"), ls.stations("Slab", source="record"),'
        ' ls.stations("Slab", kind="wing", flow="+X", up="+X")])')
check("what cannot be read says what to state", [x["measured"] for x in r] == [False] * 5 and "`kind`" in r[0]["summary"]
      and "centre" in r[1]["summary"] and "Slab" in r[2]["summary"] and "no record" in r[3]["summary"]
      and "square" in r[4]["summary"], [x.get("summary") for x in r])

section("the record: state, save, reload, replay, moved, changed")
WING = 'wing("Wing", span_mm=1000, root_mm=200, tip_mm=120, twist_deg=-2, te_mm=0.8)\n'
_, st, _ = build(WING)
low = body(st, "Wing").get("lifting") or {}
check("the state gives its figures, not its coordinates", low.get("kind") == "wing" and low.get("span_mm") == 1000
      and abs(low.get("area_mm2", 0) - 160000) < 200 and "coords" not in json.dumps(low), low)
first = ask('r = ls.stations("Wing"); say([r["source"], r["surface"], float(sum(abs(s["coords"]).sum() for s in r["surface"]["stations"]))])')
path = str(TMP / "saved.FCStd")
K.request("save_document", path=path)
fresh()
K.request("open_document", path=path)
again = ask('r = ls.stations("Wing"); say([r["source"], r["surface"], float(sum(abs(s["coords"]).sum() for s in r["surface"]["stations"]))])')
check("saved, closed and opened, it is the same record", first == again and first[0] == "record", (first[0], again))
build(WING)
check("the program run again makes it again", ask(
    'r = ls.stations("Wing"); say([r["source"], r["surface"], float(sum(abs(s["coords"]).sum() for s in r["surface"]["stations"]))])') == first)
_, st, _ = build(WING + 'set_body("Wing", body("Wing").cut(Part.makeCylinder(3, 40, V(60, 0, -20))))\n')
r = ask('say(ls.stations("Wing"))')
check("a hole cut in it leaves it", r["source"] == "record" and "lifting" in body(st, "Wing"), r.get("warnings"))
build(WING + 'set_body("Wing", body("Wing").cut(Part.makeBox(400, 1200, 100, V(-50, -600, 2))))\n')
r = ask('say(ls.stations("Wing"))')
check("cut in half it no longer fits, so it is sliced and that is said", r["source"] == "sliced"
      and "sliced instead" in r["warnings"][0], (r.get("source"), r.get("warnings")))

_, st, _ = build(WING + 'ops.transform("Wing", dz_mm=300, rotate_deg=5, axis="y", copy_as="Copy")\n'
                 'ops.mirror("Wing", plane="xy", offset_mm=-200, operation="copy", result_name="Under")\n')
r = ask('say([ls.stations("Wing"), ls.stations("Copy", kind="wing"), ls.stations("Under", kind="wing")])')
check("a copy moved and turned keeps the record, on its solid", "error" not in r and r[1]["source"] == "record" and r[1]["on_solid"] == 1
      and abs(r[1]["surface"]["stations"][0]["twist_deg"] - r[0]["surface"]["stations"][0]["twist_deg"] - 5) < 1e-6, r)
check("one mirrored upside down is not what the record says, so it is sliced", "error" not in r and r[2]["source"] == "sliced", r)
folder = TMP / "bodies"
build(WING)
sent = K.request("export_bodies", dir=str(folder))
uses = {"parts/wing.py": {"design": "parts/wing.py", "tree_sha": "x", "bodies": sent["bodies"], "mounts": []}}
_, st, _ = build('use("parts/wing.py", at=(50, 0, 80), name="Main")\n'
                 'use("parts/wing.py", at=(700, 0, 90), rotate=(0, 3, 0), name="Tail")\n'
                 'use("parts/wing.py", at=(0, 900, 0), name="Aside")\n'
                 'use("parts/wing.py", at=(0, 0, 500), rotate=(90, 0, 0), name="Up")\n', uses=uses)
r = ask('say({n: ls.stations(n + ".Wing") for n in ("Main", "Tail", "Aside", "Up")})')
check("placed in an assembly each keeps its record, on its solid", "error" not in r and all(
    v["source"] == "record" and v["on_solid"] == 1 for v in r.values()), r)
root = {n: v["surface"]["stations"][0] for n, v in r.items()} if "error" not in r else {}
base = first[1]["stations"][0]
check("moved, its stations move with it", abs(root["Main"]["x_le_mm"] - base["x_le_mm"] - 50) < 1e-6
      and abs(root["Main"]["z_mm"] - base["z_mm"] - 80) < 1e-6 and r["Main"]["surface"]["symmetric"], root["Main"])
check("turned 3 deg nose up about y, every station has 3 deg more", abs(root["Tail"]["twist_deg"] - 3) < 1e-6
      and r["Tail"]["surface"]["symmetric"], root["Tail"])
side = r["Aside"]["surface"]
check("set to one side it is no longer the same about y = 0: every station, tip to tip", side["symmetric"] is False
      and abs(side["stations"][0]["y_mm"] - 400) < 1e-6 and abs(side["stations"][-1]["y_mm"] - 1400) < 1e-6, side["stations"][0])
up = r["Up"]["surface"]["stations"]
check("stood on end, its sections roll 90 deg and its span is in z", abs(abs(up[0]["roll_deg"]) - 90) < 1e-6
      and abs(up[-1]["z_mm"] - up[0]["z_mm"] - 1000) < 1e-6, (up[0], up[-1]))

section("what cannot be built is said")
for code, words in (
        ('wing("W")', "span_mm"), ('wing("W", span_mm=0, root_mm=100)', "above 0"), ('wing("W", span_mm=100, root_mm="a")', "number"),
        ('wing("W", span_mm=100, root_mm=50, section="naca64-215")', "6-series"), ('wing("W", [{"y_mm": 0, "chord_mm": 9}])', "two stations"),
        ('wing("W", [{"y_mm": 0, "chord_mm": 9}, {"y_mm": 0, "chord_mm": 8}])', "same place"),
        ('wing("W", [{"y_mm": 0, "chord_mm": 9}, {"y_mm": 50, "chord_mm": 8}, {"y_mm": 20, "chord_mm": 8}])', "back on themselves"),
        ('wing("W", [{"y_mm": 5, "chord_mm": 9}, {"y_mm": 50, "chord_mm": 8}])', "symmetric"),
        ('wing("W", [{"y_mm": 0, "chord": 9}, {"y_mm": 50, "chord_mm": 8}])', "'chord'"),
        ('wing("W", span_mm=500, root_mm=100, controls=[{"name": "a", "y_from": 10, "y_to": 100}, {"name": "b", "y_from": 90, "y_to": 200}])', "overlap"),
        ('wing("W", span_mm=500, root_mm=100, ribs={"count": 2, "mm": 1})', "shell_mm"),
        ('wing("W", span_mm=500, root_mm=100, spars={"at": 0.3})', "round hole"),
        ('wing("W", span_mm=500, root_mm=100, process="knitted")', "printed"),
        ('blade("B", [{"r_mm": 5, "chord_mm": 5, "pitch_deg": 9}, {"r_mm": 4, "chord_mm": 5, "pitch_deg": 9}])', "root out"),
        ('blade("B", [{"r_mm": 5, "chord_mm": 5}, {"r_mm": 9, "chord_mm": 5, "pitch_deg": 9}])', "pitch"),
        ('blade("B", [{"r_mm": 5, "chord_mm": 5, "pitch_deg": 9}, {"r_mm": 9, "chord_mm": 5, "pitch_deg": 9}], hub_mm=20)', "radius"),
        ('airfoil("naca2412", 100, plane="xx")', "two axes"),
        ('wing("W", span_mm=500, root_mm=100, section={"file": "foils/mine.dat"})', 'airfoil needed: "foils/mine.dat"')):
    said = failed(code)
    check(f"{code[:70]}: {words}", words in said, said[-300:])

section("a section by itself, and one from a file the harness read")
r, st, _ = build('add_body("Bar", airfoil("naca2412", 100, at=(5, 0, 0), te_mm=1).extrude(V(0, 50, 0)))\n'
                 'add_body("Sharp", airfoil({"section": "naca0012", "te_thickness": 0}, 80, plane="xy").extrude(V(0, 0, 9)))\n')
g = ask(SOUND % 0.02)
check("a face that extrudes to a sound solid, blunt and sharp", r["status"] == "success" and all(v["ok"] for v in g.values()), g)
r = run("program_run('wing(\"W\", span_mm=500, root_mm=100, section={\"file\": \"foils/mine.dat\"}, te_mm=0.5)', airfoils={'foils/mine.dat': "
        "'MINE\\n' + '\\n'.join('%.6f %.6f' % tuple(p) for p in __import__('athena_kernel.airfoil_shape', fromlist=['x']).section('naca4415').coords)})")
check("a .dat file's text given by the harness builds, by its own name", r["status"] == "success"
      and body(r["state"], "W")["lifting"]["sections"] == ["MINE"], r.get("error") or body(r["state"], "W"))
K.stop()

section("inside the fence, as a person's program runs")
os.environ.pop("AI_CAD_KERNEL_UNFENCED")
F = kernel_client.Kernel(autosave=TMP / "f.FCStd", log_path=TMP / "f.log", home=TMP / "fhome", store=TMP / "fstore")
r = F.request("execute_script", script=pr.script(
    'P = {"span": 500}\nw = wing("Wing", span_mm=P["span"], root_mm=100, te_mm=0.6)\nassert body(w).isValid() and w.notes == []\n'
    + PROP.format(count=2, hand="right")), timeout=120)
check("a program builds a wing and a propeller", r["status"] == "success" and [b["name"] for b in r["state"]["bodies"]]
      == ["Wing", "Prop"], r.get("error"))
r = F.request("execute_script", script=pr.script('try:\n    wing("Wing", span_mm=500, root_mm=-1)\nexcept Exception:\n    pass\n'
                                                 'add_body("B", Part.makeBox(1, 1, 1))'), timeout=60)
check("one that failed inside a try is said", "Caught inside the program and not done: `wing`" in " ".join(r["notes"]), r["notes"])
F.stop()

raise SystemExit(report(min_checks=106))
