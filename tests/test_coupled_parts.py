"""What `simulate("coupled")` is made of, with no FreeCAD (docs/sim/coupled.md): its formulas, the
heat marched with films that change, a field read onto another mesh, and what a flow gives and
pushes. SKIPS without the kernel's Python."""
import math

from _harness import check, report, section

from _tet_box import box, kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402

ce, hs, hm = (kernel_module(n) for n in ("coupled_expr", "heat_solver", "heat_march"))
v, fem = kernel_module("voxel_flow"), kernel_module("fem")

section("formulas")
NAMES = {("t",): 3.0, ("heat", "My board", "mean"): 40.0, ("air", "rows", 0): 2.0}


def worth(text, memory=None, **more):
    names = {**NAMES, **{(k,): x for k, x in more.items()}}
    return ce.Formula(text, "f").value(names.__getitem__, lambda p: None, {} if memory is None else memory)


for text, want in (("=2*t + 1", 7), ('=heat["My board"].mean / 4', 10), ("=air.rows[0]**3", 8),
                   ("=1 if t > 2 and not t > 5 else 0", 1), ("=clip(t, 0, 1) + min(4, t)", 4),
                   ("=table(t, [[0, 0], [2, 10], [4, 30]])", 20), ("=table(t, [[0, 5], [1, 6]])", 6),
                   ("=sin(30*t/3)", 0.5), ("=last(t, 9)", 9), ("=-abs(-t) % 2", 1), ("=1 < t < 2", 0)):
    check(text, abs(worth(text) - want) < 1e-9, worth(text))
memory = {}
got = [worth("=hyst(x, 60, 50)", memory, x=x) for x in (55, 61, 55, 49, 55)]
check("hyst turns on above one, off below the other, and holds between", got == [0, 1, 1, 0, 0], got)
memory = {}
got = [worth("=hyst(x, 5, 9)", memory, x=x) for x in (7, 4, 7, 10, 7)]
check("  ...and the other way up", got == [0, 1, 1, 0, 0], got)
section("lag: a first-order lag, exact for a held input over any step")


def lagged(step, seconds, signal, until=4.0, again=False):
    """[(t, y)] of lag(x, seconds) with x = signal(t), asked every *step*."""
    f, memory, out = ce.Formula(f"=lag(x, {seconds})", "f"), {}, []
    for k in range(round(until / step) + 1):
        t = k * step
        names = {("t",): t, ("x",): signal(t)}
        out.append((t, f.value(names.__getitem__, lambda p: None, memory)))
    if again:                       # as a limit judged after the run asks
        out = [(t, f.value({("t",): t, ("x",): signal(t)}.__getitem__, lambda p: None, memory))
               for t, _ in out]
    return out


T = 0.7
for step in (0.5, 0.01):
    got = lagged(step, T, lambda t: 2.0 if t > 0.999 else 0.0)
    worst = max(abs(y - (2 * (1 - math.exp(-(t - 1) / T)) if t > 1 else 0.0)) for t, y in got)
    print(f"   step {step}: worst {worst:.1e} from 2 (1 - exp(-t/T))")
    check(f"a step through it is 1 - exp(-t/T), at step {step}", worst < 1e-12, worst)
check("it starts at the signal's first value", lagged(0.5, T, lambda t: 7.0)[0][1] == 7
      and abs(lagged(0.5, T, lambda t: 7.0)[-1][1] - 7) < 1e-12)
check("asked again at a past instant it gives what it gave", lagged(0.5, T, lambda t: t, again=True)
      == lagged(0.5, T, lambda t: t))
check("no time is no lag", all(y == t for t, y in lagged(0.5, 0, lambda t: t)))
try:
    lagged(0.5, -1, lambda t: t)
    said = ""
except ce.Wrong as exc:
    said = str(exc)
check("a time below 0 is said", "0 or more" in said, said)

section("lift building up on a surface that moves: two lags for Wagner's function")
# docs/sim/coupled.md. Wagner's function itself, from Theodorsen's C(k) = F + iG by Garrick's integral
# (NACA Report 629, 1938): phi(s) = 2/pi int F(k)/k sin(ks) dk, s the half chords travelled
from scipy import integrate, special  # noqa: E402


def wagner(s):
    def f(k):
        h1, h0 = special.hankel2(1, k), special.hankel2(0, k)
        return (h1 / (h1 + 1j * h0)).real
    # F falls from 1 to 1/2: the half is 1/2 of the step, the rest dies away as 1/k^2
    rest = integrate.quad(lambda k: (f(k) - 0.5) / k * math.sin(k * s), 1e-9, 60, limit=2000)[0]
    return 0.5 + 2 / math.pi * rest


CHORD_S = 0.02                                             # chord / speed, s: s = 2 t / that
two = ce.Formula(f"=0.5*x + 0.165*lag(x, {CHORD_S}/0.091) + 0.335*lag(x, {CHORD_S}/0.6)", "f")
for step in (0.02, 0.005):
    memory, worst = {}, 0.0
    for k in range(round(0.4 / step) + 2):
        t = (k - 1) * step
        got = two.value({("t",): t, ("x",): 1.0 if k else 0.0}.__getitem__, lambda p: None, memory)
        if t > 0:
            worst = max(worst, abs(got - wagner(2 * (t + 0.0) / CHORD_S)))
    print(f"   step {step}: worst {worst:.4f} of the steady lift")
    check(f"0.5 x + 0.165 lag + 0.335 lag of a sudden turn is Wagner's within 1.2 % of the steady lift, step {step}",
          worst < 0.012, worst)

section("the step check")
# `coupled` imports FreeCAD, so its one function of plain arrays is read out of the source
import ast  # noqa: E402
from _harness import ROOT  # noqa: E402
tree = ast.parse((ROOT / "kernel" / "athena_kernel" / "coupled.py").read_text())
scope = {"np": np}
exec(compile(ast.Module([n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_compare"], []), "c", "exec"), scope)
t, fine = np.linspace(0, 1, 101), np.linspace(0, 1, 201)
wave = lambda t, late=0.0: np.sin(2 * np.pi * 3 * (t - late))  # noqa: E731
apart = scope["_compare"]({"a": wave(t), "b": wave(t), "c": (t > 0.5) * 1.0},
                          {"a": wave(fine), "b": wave(fine, 0.02), "c": (fine > 0.505) * 1.0}, t, fine)
check("a signal 0.02 s late with the same peaks is seen, one that agrees and a switch one step late are not",
      apart["a"] < 1e-3 and apart["b"] > 0.05 and apart["c"] < 0.02, apart)

section("what a formula cannot be")
for text in ("=__import__('os')", "=t.__class__()", "=[t for t in x]", "=(lambda: 1)()", "=open('x')", "=1 +",
             "='a'", "=table(t, [[1, 2]])", "=min()", "=f'{t}'", "=t := 2", "=1/0", "=9**9**9", "=" + "1+" * 2000 + "1"):
    try:
        said = f"gave {worth(text)}"
    except ce.Wrong as exc:
        said = str(exc)
    check(f"refused in words: {text[:24]}", said.startswith("f:"), said[:160])
tree = {"pose": {"A": "=t"}, "rows": [{"w": "=2*t"}, {"w": 3}]}
found = ce.find(tree)
check("every formula in nested arguments is found and replaced, the caller's own left alone",
      [w for w, _ in found] == [("pose", "A"), ("rows", 0, "w")]
      and ce.put(tree, {found[1][0]: 6.0})["rows"] == [{"w": 6.0}, {"w": 3}] and tree["rows"][0]["w"] == "=2*t")

section("the heat, marched step by step")
mesh = box((20, 10, 10), (4, 2, 2))
nodes, tets = np.array(mesh.nodes), np.array(mesh.tets)
right = np.array([t for t in mesh.tris if all(abs(nodes[i][0] - 20) < 1e-6 for i in t)])
left = np.array([t for t in mesh.tris if all(abs(nodes[i][0]) < 1e-6 for i in t)])
PB = dict(nodes=nodes, tets=tets, regions=np.ones(len(tets), int), k={1: hs.Conductivity((50.0,) * 3)},
          capacity={1: 3.5})
h = 200 * fem.W_M2_TO_DECK
whole = hs.Assembled(hs.Problem(**PB, films=[hs.Film(right, h, 20.0)], flux=[(left, 5e3 / 100)]))
start = np.full(whole.size, 20.0)
want = hs.transient(whole, start, 40, 2.0, lambda t: 1.0, lambda t, x: None)
area, _ = hs.face_areas(nodes, left)
one = np.zeros(whole.size)
np.add.at(one, left, area @ hs._TRI_N)
march = hm.March(hs.Problem(**PB, films=[hs.Film(right, 1.0, 0.0)]), [one / area.sum()])
temps = start
for _ in range(20):
    temps = march.advance(temps, 2.0, [5.0], [(200.0, 20.0)])
check("with nothing changing, it is the transient solver's own answer", np.abs(temps - want).max() < 1e-6,
      np.abs(temps - want).max())
for k in range(40):
    temps = march.advance(temps, 2.0, [5.0 * (k % 7)], [(50.0 + 40 * (k % 5), 20.0 + k)])
j, stored = march.joules, march.stored(start, temps)
check("with watts, h and the air changing every step, in = out + stored", abs(j["in"] - j["out"] - stored)
      < 1e-6 * j["in"], (j, stored))
check("one factorised matrix serves many steps", march.made <= 3, march.made)

section("a field read onto another mesh")
field = nodes[:, 0] ** 2 + nodes[:, 1] * nodes[:, 2]           # second order: held exactly
points = np.random.default_rng(1).uniform((0, 0, 0), (20, 10, 10), (500, 3))
read, outside = hm.onto(nodes, tets, field, points)
check("exact inside for a second-order field", outside == 0 and np.abs(
    read - points[:, 0] ** 2 - points[:, 1] * points[:, 2]).max() < 1e-8)
read, outside = hm.onto(nodes, tets, field, [[20.5, 0, 0]])
check("outside, the nearest node's, and counted", outside == 1 and abs(read[0] - 400) < 1e-9, read)

section("a flow: what each body gives for any temperatures, and what pushes it")
RHO, NU, K, CP = 1.2, 1.5e-5, 0.026, 1006
n, d = (60, 20, 8), (0.002,) * 3
solid = np.full(n, -1)
solid[15:20, 7:13], solid[32:37, 7:13] = 0, 1
heat = np.where(solid == 0, 2 / (solid == 0).sum(), np.where(solid == 1, 1 / (solid == 1).sum(), 0.0))
sides = {(a, e): np.full([m for b, m in enumerate(n) if b != a], v.SLIP) for a in range(3) for e in (0, 1)}
sides[0, 1][:] = v.OPEN
rows, cols = (x.ravel() for x in np.meshgrid(range(n[1]), range(n[2]), indexing="ij"))
fan = v.Fan(0, 1, (np.zeros(rows.size, int), rows, cols), True, 0.04 * 0.016, 20.0)
s = v.Solver(v.Case(solid, d, sides, RHO, NU * RHO, K, CP, [200.0, 200.0], heat, [fan]))
r = s.run()
matrix, fixed = s.exchange()
rise = np.array([r.temp[solid == b].mean() - 20 for b in (0, 1)])
check("each body's heat from the matrix is the solved flow's, to 1 %", np.abs(
    matrix @ rise + fixed - [2, 1]).max() < 0.01, (matrix @ rise + fixed).tolist())
check("the second stands in the first one's warm air, far more than the first in its", -matrix[1, 0]
      > 2 * -matrix[0, 1] > 0, matrix.tolist())
drag = sum(sum(s.forces(b)[:2]) for b in (0, 1))
u, a = r.u[0], d[1] * d[2]
into = (RHO * u[0] ** 2 * a + (1.5 * r.p[0] - 0.5 * r.p[1]) * a).sum()
out = (RHO * u[-1] ** 2 * a + (1.5 * r.p[-1] - 0.5 * r.p[-2]) * a).sum()
check("the push on both is the momentum the air lost, to 3 %", abs(drag[0] / (into - out) - 1) < 0.03,
      (drag[0], into - out))
check("nothing pushes sideways on what is symmetrical", abs(drag[1]) < 1e-3 * drag[0], drag.tolist())

raise SystemExit(report(min_checks=46))
