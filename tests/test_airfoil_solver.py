"""The airfoil section solver (kernel/athena_kernel/airfoil_solver.py), with no FreeCAD: its panel
method against exact sections, its laminar and turbulent layers against similarity flows and a
friction law, the whole against its paper's own printed answer, and measurements. The limits below
are the errors as they came out, rounded up: they hold the method where it is and do not say that it
is right to that much. SKIPS without the kernel's Python.

Published figures, each read in its source:
  Fidkowski 2022, AIAA J. 60(5), table 1 (NACA 2412, Re 1e6, Mach 0.4, 2 deg)
  Karman-Schoenherr friction as printed at NASA's Turbulence Modeling Resource, flat plate page
  Ladson, NASA TM 4074, 80 and 120 grit, Re 6e6, Mach 0.15 (file CLCD_Ladson_expdata.dat there)
  Ladson, Hill and Johnson, NASA TM 100526, Re 6e6, Mach 0.3 (file CP_Ladson.dat there)
  McGhee, Walker and Millard, NASA TM-4062, tables I (design coordinates), III and B1 (Eppler 387)"""
import math

from _harness import check, report, section

from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402
from scipy.integrate import solve_bvp  # noqa: E402

from _sections import EPPLER_387, naca4  # noqa: E402

s = kernel_module("airfoil_solver")


def near(what, got, want, off):
    """*off* is a share of the figure."""
    check(f"{what}: {got:.5g} against {want:.5g} ({100 * (got / want - 1):+.1f} %)",
          abs(got / want - 1) <= off, off)


def walk(one, stream, alphas, trip=(None, None)):
    """The Results at rising *alphas*, a degree or less at a time from the first."""
    state, at, out = None, None, []
    for alpha in alphas:
        for a in [alpha] if at is None else np.linspace(at, alpha, math.ceil(abs(alpha - at)) + 1)[1:]:
            got, after = one.solve(float(a), stream, state, trip)
            state = after if got.converged else state
        check(f"{alpha:g} deg converges", got.converged, got.residual)
        at = alpha
        out.append(got)
    return out


section("the panel method against exact Karman-Trefftz sections")


def exact(edge_deg, alpha, n=20001, centre=-0.1 + 0.05j):
    """(outline, speed at its points, lift coefficient) by the conformal map of a circle."""
    k = 2 - edge_deg / 180
    radius, a = abs(1 - centre), math.radians(alpha)
    beta = math.asin(centre.imag / radius)
    z = centre + radius * np.exp(1j * (np.linspace(0, 2 * np.pi, n) - beta))
    with np.errstate(all="ignore"):
        q = ((z - 1) / (z + 1)) ** k
        w, slope = k * (1 + q) / (1 - q), 4 * k * k / (z * z - 1) * q / (1 - q) ** 2
        flow = (np.exp(-1j * a) - np.exp(1j * a) * (radius / (z - centre)) ** 2
                + 2j * radius * math.sin(a + beta) / (z - centre))
        speed = np.abs(flow / slope)
    w[0] = w[-1] = k
    nose = int(np.argmin(w.real))
    chord = k - w.real[nose]
    return (np.c_[w.real - w.real[nose], w.imag - w.imag[nose]] / chord, speed,
            8 * math.pi * radius * math.sin(a + beta) / chord)


worst = {}
for edge in (0.001, 10):
    for alpha in (0, 5):
        outline, speed, cl = exact(edge, alpha)
        for n in (100, 200):
            one = s.Section(outline, n, edge=0)
            got, _, cp = one.inviscid(alpha)
            at = [int(np.argmin(np.hypot(*(outline - p).T))) for p in one.nodes]
            keep = one.nodes[:, 0] < 0.98
            off = np.sqrt(np.mean((cp - 1 + speed[at] ** 2)[keep] ** 2))
            worst.setdefault(n, []).append((abs(got / cl - 1), off))
lift, cp = np.max(worst[200], 0)
check(f"200 nodes: lift within {100 * lift:.2f} %, pressure within {cp:.4f} rms", lift < 2e-3 and cp < 2e-3)
check("half the panels leave more than twice the error", np.all(np.max(worst[100], 0) > 2 * np.array([lift, cp])),
      str(np.max(worst[100], 0)))

section("the layer on its own")


def march(kind, x, u, reynolds, theta, h, third=0.0):
    stream, out = s.Stream(reynolds, 0.0, 1e9), [(theta, h * theta, third, u[0])]
    for i in range(1, len(x)):
        one = [np.full(1, v, complex) for v in (*out[-1], x[i - 1])]
        out.append(s.Section._one_step(None, None, one, [*out[-1][:3], u[i]], x[i], kind, False, None, stream,
                                       (x[i] - x[i - 1]) / out[-1][0], 0.0, 0.0))
    theta, delta, _, u = np.array(out).T
    return theta, delta, s.At(kind, theta, delta, u, 0 * theta, stream)


# u = x^m, solved exactly: m 0 is Blasius' plate, 1 the flow at a stagnation point
for m, off in ((0.0, (0.01, 0.005, 0.005)), (1.0, (0.01, 0.005, 0.002)), (-0.05, (0.025, 0.006, 0.02)),
               (-0.08, (0.05, 0.006, 0.11))):
    beta, eta = 2 * m / (m + 1), np.linspace(0, 9, 400)
    g = np.tanh(eta)
    flow = solve_bvp(lambda e, y: np.vstack([y[1], y[2], -y[0] * y[2] - beta * (1 - y[1] ** 2)]),
                     lambda a, b: np.array([a[0], a[1], b[1] - 1]), eta, np.vstack([eta - g, g, 1 - g * g]),
                     tol=1e-8, max_nodes=20000)
    d = np.diff(flow.x)
    thick = [float(np.sum(0.5 * (v[1:] + v[:-1]) * d)) for v in (1 - flow.y[1], flow.y[1] * (1 - flow.y[1]))]
    h, wide = thick[0] / thick[1], math.sqrt(2 / (m + 1))
    x = np.geomspace(1e-3, 1, 60)
    theta, delta, here = march(s.LAMINAR, x, x ** m, 1e6, wide * thick[1] * math.sqrt(x[0] / (1e6 * x[0] ** m)), h)
    if m == 0:
        check("the exact plate is Blasius': 0.664", abs(wide * thick[1] - 0.6641) < 1e-3, wide * thick[1])
    near(f"laminar, u = x^{m:g}: shape factor", delta[-1] / theta[-1], h, off[0])
    near("  momentum thickness", theta[-1] * 1e3, wide * thick[1], off[1])
    near("  friction", here.cf[-1] * 1e3, 2 * flow.y[2, 0] / wide, off[2])

x = np.geomspace(0.01, 4, 160)
first = 0.036 * x[0] * (5e6 * x[0]) ** -0.2
root = s.At(s.TURBULENT, *(np.array([v]) for v in (first, 1.5 * first, 1.0, 0.0)), s.Stream(5e6)).equal[0]
theta, delta, here = march(s.TURBULENT, x, np.ones(160), 5e6, first, 1.5, root)
for rt in (5000, 12000):
    log = math.log10(rt)
    near(f"turbulent plate at Re theta {rt}: friction against Karman-Schoenherr",
         np.interp(rt, 5e6 * theta, here.cf), 1 / (17.08 * log ** 2 + 25.11 * log + 6.012), 0.055)

section("the whole, against the paper it is taken from")
got, state = s.Section(naca4("2412")).solve(2.0, s.Stream(1e6, 0.4))
check("converged", got.converged and got.residual < s.TOLERANCE, got.residual)
for name, want, off in (("cl", 0.4889, 0.005), ("cm", -0.0501, 0.03), ("cd", 0.00617, 0.005),
                        ("cd_friction", 0.00421, 0.01), ("xtr_upper", 0.4908, 0.005), ("xtr_lower", 0.9487, 0.005)):
    near(f"  {name}", getattr(got, name), want, off)
check("  the least pressure is on the nodes", got.cp_min == got.details["cp"].min() < 0 <= got.x_cp_min <= 1)

section("the step Newton takes is the derivative's")
one, stream = s.Section(naca4("4412"), 120), s.Stream(5e5)
got, state = one.solve(3.0, stream)
co = one.coupled(3.0)
turn = one._flags(co, state, stream, (None, None))
rng = np.random.default_rng(1)
way = {v: rng.normal(size=co.total) * scale for v, scale in
       (("theta", state.theta), ("delta", state.delta), ("third", 0.01), ("u", 0.01))}
res, jac, *_ = one._system(co, state, stream, (None, None), turn)
moved = []
for sign in (1, -1):
    other = state.copy()
    for v, d in way.items():
        setattr(other, v, getattr(state, v) + sign * 1e-6 * d)
    moved.append(one._system(co, other, stream, (None, None), turn)[0].reshape(-1))
by_hand, exactly = (moved[0] - moved[1]) / 2e-6, sum(j @ way[v] for j, v in zip(jac, ("theta", "delta", "third", "u")))
check("every residual's derivative agrees with a difference", np.abs(by_hand - exactly).max()
      < 1e-4 * np.abs(exactly).max(), np.abs(by_hand - exactly).max() / np.abs(exactly).max())

section("measurements: NACA 0012 tripped at Re 6e6 (NASA TM 4074)")
rows = ((0, None, 0.00811), (4.11, 0.4397, 0.00879), (8.08, 0.8701, 0.00995), (12.13, 1.2720, 0.01282))
for got, (alpha, cl, cd) in zip(walk(s.Section(naca4("0012")), s.Stream(6e6, 0.15), [r[0] for r in rows], (0.05, 0.05)),
                                rows):
    if cl:
        near(f"{alpha} deg: lift", got.cl, cl, 0.08)
    near(f"{alpha} deg: drag", got.cd, cd, 0.075)

section("measurements: Eppler 387 at Re 2e5, a long laminar bubble (NASA TM-4062)")
one = s.Section(EPPLER_387)
rows = ((0, 0.351, 0.0106, -0.0781, 0.48, 0.74), (2, 0.574, 0.0118, -0.0794, 0.43, 0.67),
        (4, 0.785, 0.0133, -0.0803, 0.40, 0.62), (6, 1.004, 0.0141, -0.0809, 0.37, 0.55))
for got, (alpha, cl, cd, cm, leaves, returns) in zip(walk(one, s.Stream(2e5), [r[0] for r in rows]), rows):
    near(f"{alpha} deg: drag", got.cd, cd, 0.09)
    check(f"  lift {got.cl:.3f} against {cl}: {got.cl - cl:+.3f}", abs(got.cl - cl) < 0.065)
    check(f"  moment {got.cm:.4f} against {cm}", abs(got.cm - cm) < 0.004)
    side = slice(got.details["stag"] + 1, None)
    back = one.nodes[side, 0][got.details["cf"][side] < 0]
    check(f"  the bubble {back[0]:.2f} to {back[-1]:.2f} against {leaves} to {returns} by oil flow",
          abs(back[0] - leaves) < 0.045 and abs(back[-1] - returns) < 0.03)

section("measurements: pressures on NACA 0012 at Re 6e6, Mach 0.3 (NASA TM 100526)")
# the tunnel's angle was 10.03, its model short (1.33 chords): compared at the angle here (7.81) that has
# the measured normal force, 0.904 from the taps
one = s.Section(naca4("0012"))
got, _ = one.solve(7.81, s.Stream(6e6, 0.3))
nose, x, cp = int(np.argmin(one.nodes[:, 0])), one.nodes[:, 0], got.details["cp"]
off = [float(np.interp(at, x[nose:], cp[nose:]) - want) for at, want in
       ((0.0135, -3.6981), (0.0515, -2.2957), (0.1012, -1.7081), (0.2999, -0.8691), (0.5994, -0.3646), (0.8993, 0.0152))]
off += [float(np.interp(at, x[nose::-1], cp[nose::-1]) - want) for at, want in
        ((0.0122, 1.0067), (0.1, 0.5194), (0.4, 0.1366), (0.9, 0.0783))]
check("ten taps are met within 0.09", max(map(abs, off)) < 0.09, [round(v, 3) for v in off])

section("one high angle asked for by itself")
for code, reynolds, alpha in (("0009", 3e5, 12.0), ("6409", 6e4, -6.0)):
    one, stream = s.Section(naca4(code)), s.Stream(reynolds)
    leap, _ = one.jump(alpha, stream)
    got, state = one.solve(alpha, stream)
    check(f"NACA {code} at {alpha:g} deg: Newton's method straight at it fails, and solve walks there",
          not leap.converged and leap.cl is None and got.converged and got.alpha_deg == state.alpha_deg == alpha,
          (leap.converged, got.cl))

section("transition crossing a node, where Newton used to jump back and forth")
for code, reynolds, alphas in (("0012", 1e7, (0, 1, 2, 3)), ("4415", 3e6, (0, 1)), ("6409", 6e4, (4, 4.25, 4.5, 5, 6))):
    one, state, lost = s.Section(naca4(code)), None, []
    for alpha in alphas:
        got, after = one.solve(alpha, s.Stream(reynolds), state)
        state = after if got.converged else state
        lost += [] if got.converged else [alpha]
    check(f"NACA {code} at Re {reynolds:.0e} converges at every angle", not lost, lost)
got = [s.Section(naca4("2412"), n).solve(4.0, s.Stream(1e6))[0] for n in (140, 200, 280)]
check("140 to 280 panels change lift by under 1.5 %, drag by under 1 %",
      np.ptp([r.cl for r in got]) < 0.015 * got[1].cl and np.ptp([r.cd for r in got]) < 0.01 * got[1].cd,
      [(r.cl, r.cd) for r in got])

section("coordinates that are not a section are said so")
good = naca4("0012")
for what, bad in (("the other way round", good[::-1]), ("not chord 1", good * 100), ("too few points", good[:5]),
                  ("not numbers", good * np.nan), ("nothing inside", good * [1, 0])):
    try:
        s.checked(bad)
        said = ""
    except s.BadSection as exc:
        said = str(exc)
    check(f"{what}", len(said) > 20, said)

raise SystemExit(report(min_checks=69))
