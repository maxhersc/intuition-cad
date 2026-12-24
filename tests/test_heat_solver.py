"""`heat_solver.py` against closed forms, with no FreeCAD (docs/sim/cooling.md).

Contact resistance, radiation, a stream that warms, conductivity by direction and by
temperature, and time. Each expected number is worked out beside its check. SKIPS
without numpy or scipy, which the CAD kernel's Python has and a harness need not."""
import math

from _harness import check, report, section

from _tet_box import box, kernel_module, need_scipy, on

need_scipy()
import numpy as np  # noqa: E402

hs, fem = kernel_module("heat_solver"), kernel_module("fem")
SIZE, CELLS = (100.0, 10.0, 10.0), (20, 2, 2)
MESH = box(SIZE, CELLS)
W, WM2 = fem.W_TO_DECK, fem.W_M2_TO_DECK


def problem(mesh=MESH, k=50.0, **more):
    k = k if isinstance(k, dict) else {r: k for r in set(mesh.regions)}
    k = {r: v if isinstance(v, hs.Conductivity) else hs.Conductivity((v,) * 3) for r, v in k.items()}
    return hs.Assembled(hs.Problem(np.array(mesh.nodes), np.array(mesh.tets),
                                   np.array(mesh.regions), k, **more))


def held(mesh, axis, at, t):
    return {n: t for tri in on(mesh, axis, at) for n in tri}


def at_x(mesh, temps, x):
    return np.array([temps[i] for i, p in enumerate(mesh.nodes) if abs(p[0] - x) < 1e-6])


def near(got, want, tol):
    return bool(np.all(np.abs(np.asarray(got) - want) <= tol))


END = np.array(on(MESH, 0, 100.0))
SIDES = np.array([t for a, v in ((1, 0.0), (1, 10.0), (2, 0.0), (2, 10.0)) for t in on(MESH, a, v)])

section("plain conduction and conductivity by direction")
a = problem(fixed=held(MESH, 0, 0.0, 20.0), flux=[(END, 2 * W / 100)])
s = hs.steady(a)
check("2 W along a 100 x 10 x 10 bar of k 50 is 40 C", near(at_x(MESH, s.temps, 100), 60, 1e-6))
aniso = {1: hs.Conductivity((50.0, 1.0, 7.0))}
s = hs.steady(problem(k=aniso, fixed=held(MESH, 0, 0.0, 20.0), flux=[(END, 2 * W / 100)]))
check("only the conductivity along the heat counts", near(at_x(MESH, s.temps, 100), 60, 1e-6))
s = hs.steady(problem(k={1: hs.Conductivity((1.0, 50.0, 50.0))}, fixed=held(MESH, 0, 0.0, 20.0),
                      flux=[(END, 0.2 * W / 100)]))
check("and it is the one along X", near(at_x(MESH, s.temps, 100), 220, 1e-5))

section("conductivity that changes with temperature")
# k = 50 (1 + 0.01 (T - 0)): Kirchhoff, q L = 50 [(T + 0.005 T^2)] between the ends
table = [(0.0, 1.0), (200.0, 3.0)]
s = hs.steady(problem(k={1: hs.Conductivity((50.0,) * 3, table)},
                      fixed={**held(MESH, 0, 0.0, 0.0), **held(MESH, 0, 100.0, 100.0)}))
theta = (100 + 0.005 * 100 ** 2) / 2                # half way of T + 0.005 T^2
want = (-1 + math.sqrt(1 + 0.02 * theta)) / 0.01
check(f"{want:.3f} C half way, not 50", near(at_x(MESH, s.temps, 50), want, 0.01),
      str(at_x(MESH, s.temps, 50)[:2]))

section("a joint that resists")
PAIR = box(SIZE, CELLS, region=lambda c: 1 if c[0] < 50 else 2)
bodies = {1: 0, 2: 1}
R = 2e-4                                            # m2 K/W
cut, came, pairs = hs.split(PAIR, bodies, lambda a, b: 0)
joint = len({n for t in on(PAIR, 0, 50.0) for n in t})
check("the joint's nodes are doubled, once each", len(cut.nodes) == len(PAIR.nodes) + joint
      and len(came) == len(cut.nodes))
A, B = pairs[0]
check("the two sides match node for node", np.allclose(np.array(cut.nodes)[A], np.array(cut.nodes)[B])
      and not set(A.ravel()) & set(B.ravel()))
s = hs.steady(problem(cut, contacts=[hs.Contact(A, B, WM2 / R)], fixed=held(cut, 0, 0.0, 20.0),
                      flux=[(np.array(on(cut, 0, 100.0)), 2 * W / 100)]))
# 2 W over 1e-4 m2 is 20,000 W/m2, across R a jump of 4 C
check("20,000 W/m2 across 2e-4 m2 K/W is a jump of 4 C",
      near(s.temps[A] - s.temps[B], -4, 1e-6) and near(at_x(cut, s.temps, 100), 64, 1e-6))
whole, _, none = hs.split(PAIR, bodies, lambda a, b: None)
check("a bonded joint is left alone", len(whole.nodes) == len(PAIR.nodes) and not none)
# three bodies about one edge, one joint of the three resisting: no node may tear the bonds
TRIO = box((20.0, 20.0, 10.0), (4, 4, 2), region=lambda c: 1 if c[1] > 10 else 2 if c[0] < 10 else 3)
cut3, _, p3 = hs.split(TRIO, {1: 0, 2: 1, 3: 2}, lambda a, b: 0 if (a, b) == (1, 2) else None)
on_edge = [i for i, p in enumerate(cut3.nodes) if abs(p[0] - 10) < 1e-9 and abs(p[1] - 10) < 1e-9]
check("where the other two joints are bonded, the edge they share stays whole",
      len(on_edge) == 5 and len(cut3.nodes) > len(TRIO.nodes), len(on_edge))

section("radiation")
s = hs.steady(problem(k=5000.0, sources={1: 5 * W / 1e4},
                      radiation=[hs.Radiation(np.array(MESH.tris), 0.8, 25.0)]))
hot = (5 / (0.8 * hs.SIGMA * 4200e-6) + 298.15 ** 4) ** 0.25 - 273.15
check(f"5 W radiated from 42 cm2 at 0.8 settles at {hot:.2f} C", near(s.temps, hot, 0.05),
      (s.temps.min(), s.temps.max()))

section("a stream that warms")
flow = 0.05 * W                                     # 0.05 W/K
stream = hs.Stream(SIDES, 100 * WM2, 20.0, flow, (1, 0, 0))
a = problem(sources={1: 2 * W / 1e4}, streams=[stream])
s = hs.steady(a)
check("2 W into 0.05 W/K warms the air by 40 C", near(s.air[0][-1], 60, 1e-5), s.air[0][-1])
check("and all of it leaves by the stream", near(a.flows(s.temps)["streams"][0][0], -2, 1e-6))
s = hs.steady(problem(fixed={n: 80.0 for n in range(len(MESH.nodes))}, streams=[stream]))
want = 80 - 60 * math.exp(-100 * 4000e-6 / 0.05)
check(f"past a wall held at 80 C it leaves at {want:.3f} C (NTU 8)", near(s.air[0][-1], want, 0.02),
      s.air[0][-1])
there = hs.steady(a)
back = hs.steady(problem(sources={1: 2 * W / 1e4}, streams=[hs.Stream(SIDES, 100 * WM2, 20.0, flow,
                                                                     (-1, 0, 0))]))
check("turned round, the bar's temperatures are the mirror image",
      near(np.sort(at_x(MESH, back.temps, 0)), np.sort(at_x(MESH, there.temps, 100)), 1e-6)
      and at_x(MESH, back.temps, 0).mean() > at_x(MESH, back.temps, 100).mean() + 1)

section("time")
CAP = 2.0                                           # mJ/(mm3 K), 2e6 J/(m3 K)


def march(asm, start, duration, step, schedule=lambda t: 1.0):
    seen = []
    end = hs.transient(asm, start, duration, step, schedule, lambda t, x: seen.append((t, x.copy())))
    return end, seen


lump = problem(k=1e6, capacity={1: CAP}, films=[hs.Film(np.array(MESH.tris), 50 * WM2, 20.0)])
tau = CAP * 1e4 / (50 * WM2 * 4200)
end, seen = march(lump, np.full(lump.size, 100.0), tau, tau / 50)
check(f"a lump cools by 1/e in m c / h A = {tau:.1f} s", near(end, 20 + 80 / math.e, 0.01), end[0])
errors = []
for n in (5, 10):
    end, _ = march(lump, np.full(lump.size, 100.0), tau, tau / n)
    errors.append(abs(end[0] - 20 - 80 / math.e))
check("half the step, about a quarter of the error (second order)",
      3.4 < errors[0] / errors[1] < 4.6, errors)
slab = problem(capacity={1: CAP}, fixed=held(MESH, 0, 0.0, 0.0))
x = np.array(MESH.nodes)[:, 0]
rate = 50 / CAP * (math.pi / 200) ** 2
end, _ = march(slab, 80 * np.sin(math.pi * x / 200), 1 / rate, 1 / rate / 60)
check("the slowest wave in a bar dies as exp(-a (pi/2L)^2 t)",
      near(end, 80 / math.e * np.sin(math.pi * x / 200), 0.01))
ins = problem(k=1e6, capacity={1: CAP}, sources={1: 2 * W / 1e4})
end, seen = march(ins, np.full(ins.size, 20.0), 10, 0.5, lambda t: 1.0 if t <= 5 else 0.0)
check("2 W for 5 s into 20 J/K, insulated, is 0.5 C and it stays", near(end, 20.5, 0.03), end[0])
long, _ = march(problem(capacity={1: CAP}, fixed=held(MESH, 0, 0.0, 20.0),
                        flux=[(END, 2 * W / 100)]), np.full(slab.size, 20.0), 20 / rate, 0.5 / rate)
check("left long enough it is the steady answer", near(at_x(MESH, long, 100), 60, 1e-3))

section("the large problem's solver gives the same answer")
direct = hs.steady(problem(sources={1: 2 * W / 1e4}, streams=[stream])).temps
hs.DIRECT, was = 0, hs.DIRECT
again = hs.steady(problem(sources={1: 2 * W / 1e4}, streams=[stream])).temps
plain = hs.steady(problem(fixed=held(MESH, 0, 0.0, 20.0), flux=[(END, 2 * W / 100)])).temps
hs.DIRECT = was
check("iterative and direct agree", near(direct, again, 1e-4) and near(at_x(MESH, plain, 100), 60, 1e-5),
      np.abs(direct - again).max())

raise SystemExit(report(min_checks=20))
