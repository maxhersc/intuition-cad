"""The section polar (kernel/athena_kernel/airfoil_polar.py), with no FreeCAD: its interface, what it
says of an angle it did not solve, its cache, tables over a span, and the greatest lift against
measurements. SKIPS without the kernel's Python.

Greatest lift: Jacobs and Sherman, NACA Report 586 (1937), table I, at its effective Reynolds
numbers. It comes out too high every time; the limits are the errors as they came, rounded up."""
import atexit
import math
import os
import shutil
import tempfile
import time

from _harness import check, report, section

from _tet_box import kernel_module, need_scipy

need_scipy()
os.environ["AI_CAD_RESULT_CACHE"] = tempfile.mkdtemp(prefix="polar-cache-")
atexit.register(shutil.rmtree, os.environ["AI_CAD_RESULT_CACHE"], ignore_errors=True)
import numpy as np  # noqa: E402

from _sections import flapped, naca4  # noqa: E402

ap = kernel_module("airfoil_polar")
solver = ap.solver

section("a whole polar, both stalls found by itself")
base = naca4("2412")
p = ap.polar(base, 1e6)
good = [r for r in p.rows if r["converged"]]
check(f"{len(p.rows)} angles in {p.seconds:.0f} s, all converged", len(good) == len(p.rows) >= 25 and p.seconds < 30,
      p.seconds)
check("a row has every figure", set(p.rows[0]) >= {"alpha_deg", "cl", "cd", "cd_pressure", "cm", "xtr_upper", "xtr_lower",
                                                   "cp_min", "x_cp_min", "converged"})
check("greatest and least lift, with their angles", p.cl_max > 1.4 and p.cl_min < -0.9
      and p.alpha_stall > 12 and p.alpha_stall_negative < -10, (p.cl_max, p.cl_min))
check("lift rises by about 0.1 a degree", 0.095 < p.at(1.5)[0] - p.at(0.5)[0] < 0.125, p.at(1.5)[0] - p.at(0.5)[0])
low = {r["alpha_deg"]: r["cp_min"] for r in good}
check("the least pressure falls as lift rises", low[12.0] < low[8.0] < low[4.0] < 0, [low[a] for a in (4.0, 8.0, 12.0)])
check("the greatest lift is said to be too high", any("too high" in w for w in p.warnings), p.warnings)

section("reading it at an angle")
row = next(r for r in good if r["alpha_deg"] == 4.0)
check("at a solved angle, that row", p.at(4.0) == (row["cl"], row["cd"], row["cm"], True), p.at(4.0))
check("between two, between their figures", min(p.at(4)[0], p.at(5)[0]) < p.at(4.4)[0] < max(p.at(4)[0], p.at(5)[0])
      and p.at(4.4)[3] is True)
top = good[-1]["alpha_deg"]
check("past the last, inside is False", p.at(top + 0.1)[3] is False and p.at(-60)[3] is False)
check("  and it joins on", abs(p.at(top + 1e-6)[0] - p.at(top)[0]) < 1e-3 and abs(p.at(top + 1e-6)[1] - p.at(top)[1]) < 1e-3)
swept = [p.at(a) for a in np.linspace(-180, 180, 721)]
check("  and it is finite, with drag above nothing, all the way round",
      all(math.isfinite(v) for r in swept for v in r[:3]) and min(r[1] for r in swept) > 0)
check("  a plate square to the flow", 1.8 < p.at(90)[1] < 2.2 and abs(p.at(90)[0]) < 0.05, p.at(90))

section("an angle that is not solved has no figures")
few = ap.polar(base, 1e6, alphas=[0, 2], deadline=time.monotonic() - 1)
check("out of time: rows without figures, and it says so", not few.complete and [r["cl"] for r in few.rows] == [None] * 2
      and not any(r["converged"] for r in few.rows) and "time ran out" in few.warnings[0], few.rows)
check("  read anyway, inside is False", few.at(1)[3] is False)
check("  and it was not kept", ap.polar(base, 1e6, alphas=[0, 2]).complete)
holed = ap.Polar(1e6, 0, 9, (None, None), [
    {"alpha_deg": a, "cl": c, "cd": 0.01, "cm": 0.0, "converged": c is not None}
    for a, c in ((0.0, 0.0), (1.0, None), (2.0, 0.2), (3.0, 0.3))])
check("between two angles with a failed one between them, inside is False",
      [holed.at(a)[3] for a in (0.5, 1.5, 2.5, 2.0)] == [False, False, True, True])
short = ap.polar(base, 1e6, alphas=[0, 2, 4])
check("no stall in the angles asked for: None, and why", short.cl_max is None and short.cl_min is None
      and any("no greatest lift was found" in w for w in short.warnings), short.warnings)
check("a chosen angle's row is the same as the whole polar's", abs(short.at(4)[0] - p.at(4)[0]) < 2e-3
      and abs(short.at(4)[1] / p.at(4)[1] - 1) < 0.01, (short.at(4), p.at(4)))

alone = ap.polar(naca4("0009"), 3e5, alphas=[12])
check("one high angle by itself is walked to", alone.rows[0]["converged"] and 0.8 < alone.at(12)[0] < 0.95
      and len(alone.rows) == 1, alone.rows)

section("the cache is by exact inputs")
began = time.monotonic()
again = ap.polar(base, 1e6)
check("the same again is read back", time.monotonic() - began < 0.2 and again.rows == p.rows)
ap._KEPT.clear()
began = time.monotonic()
again = ap.polar(base.copy(), 1e6)
check("  and from the disk by another process", time.monotonic() - began < 0.2 and again.rows == p.rows)
runs = []
real, ap._solve = ap._solve, lambda *a: runs.append(a) or {"rows": [], "complete": False}
moved = base.copy()
moved[40, 1] += 1e-9
for args, more in (((moved, 1e6), {}), ((base, 1e6 + 1), {}), ((base, 1e6), {"mach": 1e-9}), ((base, 1e6), {"ncrit": 8.9}),
                   ((base, 1e6), {"trip": (0.5, None)}), ((base, 1e6), {"trip": (None, 0.5)}), ((base, 1e6), {"panels": 199}),
                   ((base, 1e6), {"alphas": [0]})):
    ap.polar(*args, **more)
ap._solve = real
check("a thousand-millionth of a chord, or any other input, is another answer", len(runs) == 8, len(runs))
again.rows[0]["cl"] = 99
check("changing what was given out does not change what is kept", ap.polar(base, 1e6).rows[0]["cl"] != 99)

section("other shapes and streams")
symmetric = ap.polar(naca4("0012"), 3e4, alphas=[-3, 0, 3])
check("a symmetric section at Re 3e4: no lift at 0, and the same both ways", abs(symmetric.at(0)[0]) < 1e-3
      and abs(symmetric.at(3)[0] + symmetric.at(-3)[0]) < 2e-2, [symmetric.at(a) for a in (-3, 0, 3)])
check("  and what low Reynolds numbers do is said", any("below 100,000 nothing" in w for w in symmetric.warnings))
turned = ap.polar(flapped(base, 0.7, 15), 1e6, alphas=[0, 4])
check("a flap turned down 15 deg lifts and pitches the nose down", all(r["converged"] for r in turned.rows)
      and turned.at(0)[0] - p.at(0)[0] > 0.6 and turned.at(0)[2] < p.at(0)[2] - 0.05, (turned.at(0), p.at(0)))
blunt = ap.polar(solver.opened(naca4("0018"), 0.03), 2e6, alphas=[0, 4])
check("a trailing edge 3 % thick costs drag", all(r["converged"] for r in blunt.rows)
      and blunt.at(0)[1] > ap.polar(naca4("0018"), 2e6, alphas=[0]).at(0)[1], blunt.at(0))
fast = ap.polar(naca4("0012"), 3e6, mach=0.5, alphas=[0, 2])
check("at Mach 0.5 lift is greater, near 1/sqrt(1 - M^2)", 1.05 < fast.at(2)[0]
      / ap.polar(naca4("0012"), 3e6, alphas=[2]).at(2)[0] < 1.25, fast.at(2))
rough = ap.polar(naca4("0012"), 3e6, alphas=[0], trip=(0.05, 0.05))
check("tripped at 5 %, it turns there and drags more", abs(rough.rows[0]["xtr_upper"] - 0.05) < 0.01
      and rough.rows[0]["cd"] > 1.3 * ap.polar(naca4("0012"), 3e6, alphas=[0]).rows[0]["cd"], rough.rows)
for what, args, more in (("no Reynolds number", (base, 0), {}), ("Mach 1", (base, 1e6), {"mach": 1}),
                         ("ncrit 0", (base, 1e6), {"ncrit": 0}), ("a trip off the chord", (base, 1e6), {"trip": (2, None)}),
                         ("no angles", (base, 1e6), {"alphas": []}), ("the outline backwards", (base[::-1], 1e6), {})):
    try:
        ap.polar(*args, **more)
        said = ""
    except ValueError as exc:
        said = str(exc)
    check(f"{what} is said in words", len(said) > 20, said)

section("over a span")
table = ap.table([(0.0, naca4("0018")), (1.0, naca4("0012"))], [5e5, 2e6], alphas=[0, 2, 4])
corners = [[table.at(s, r, 4)[1] for r in (5e5, 2e6)] for s in (0, 1)]
check("at a corner, that polar's", table.at(1, 2e6, 4)[:3] == ap.polar(naca4("0012"), 2e6, alphas=[0, 2, 4]).at(4)[:3])
check("half way in span and in log Re, the mean of the four", abs(table.at(0.5, 1e6, 4)[1] - np.mean(corners)) < 1e-12
      and table.at(0.5, 1e6, 4)[3] is True)
check("outside the angles or the Reynolds numbers, inside is False", not table.at(0.5, 1e6, 9)[3]
      and not table.at(0.5, 1e5, 4)[3])
check("it says the Mach number it was made at", table.mach == 0.0
      and ap.table([[25.0, base]], [1e6], mach=0.3, alphas=[0]).mach == 0.3)
check("no greatest lift where a polar has none", table.cl_max(0.5, 1e6) is None and table.warnings, table.warnings)

section("read by a wing's strips and a rotor's rings (`wing_solver.SectionReader`)")
reader = kernel_module("wing_solver").SectionReader
one, two = ap.table([(0.0, base)], [1e6]), ap.table([(0.0, base)], [1e6, 1.6e6])
for name, t, res in (("one Reynolds number", one, {9.3e5: 1, 1e6: 1, 1.07e6: 1, 8e5: 0, 1.3e6: 0}),
                     ("two", two, {1e6: 1, 1.01e6: 1, 1.3e6: 1, 1.6e6: 1, 9.9e5: 0, 1.62e6: 0})):
    r = reader(t)
    said = {re: r.read(r.curve(0.0, re)[None], np.array([4.3]))[3][0] for re in res}
    check(f"a table of {name}: inside where the table is, and nowhere else", said == {k: bool(v) for k, v in res.items()}, said)
r, at = reader(two), (0.0, 1.27e6)
for a in (-3.0, 4.25, 11.0):
    read = [float(v[0]) for v in r.read(r.curve(*at)[None], np.array([a]))]
    check(f"  at {a} deg it is the table's own answer", np.allclose(read, two.at(*at, a), atol=1e-9), (read, two.at(*at, a)))
steep = {-4.0: -0.4, 0.0: 0.0, 9.0: 1.0, 10.0: 1.1, 11.0: 1.05, 12.0: 0.9}
late = {-4.0: -0.4, 0.0: 0.0, 9.0: 1.0, 14.0: 1.4, 15.0: 1.5, 16.0: 1.45, 17.0: 1.3}
made = []
for row in (steep, late):
    q = ap.Polar(1e6, 0, 9, (None, None), [{"alpha_deg": a, "cl": c, "cd": 0.01, "cm": 0.0, "converged": True} for a, c in row.items()])
    q.cl_max, q.alpha_stall = ap._stall(q.rows, 1)
    made.append(q)
mixed = reader(ap.PolarTable([0.0], [1e6, 2e6], [made]))
top, angle = mixed.peak_at(0.0, 1.4e6, mixed.curve(0.0, 1.4e6))
check("between polars that stall 5 deg apart there is still a highest lift", top and 1.0 < top < 1.5 and 9 < angle < 16, (top, angle))
check("  but none where one of them did not reach it", reader(short_table := ap.table([(0.0, base)], [1e6], alphas=[0, 2, 4])).peak_at(
    0.0, 1e6, reader(short_table).curve(0.0, 1e6)) == (None, None))

section("solved when first read")
lazy = ap.Sections([(0.0, base)])
check("nothing is solved to begin with", lazy.made() == [])
nodes, held = lazy.nodes(1e6)
check(f"it reads between {[f'{n:.4g}' for n, _ in nodes]}", held and nodes[0][0] < 1e6 < nodes[1][0]
      and abs(sum(w for _, w in nodes) - 1) < 1e-9 and nodes[1][0] / nodes[0][0] < 1.601)
got = lazy.at(0.0, 1e6, 4.0)
check(f"  lift {got[0]:.4f} for the exact {p.at(4)[0]:.4f}, drag {got[1]:.5f} for {p.at(4)[1]:.5f}", got[3] and len(lazy.made()) == 2
      and abs(got[0] - p.at(4)[0]) < 0.01 and abs(got[1] / p.at(4)[1] - 1) < 0.02)
check("outside 30,000 to 10 million it reads the end and says so", [lazy.nodes(x)[1] for x in (2e4, 3e4, 1e7, 2e7)]
      == [False, True, True, False] and lazy.nodes(1e3)[0][0][0] == 3e4 and lazy.nodes(1e9)[0][-1][0] == 1e7)

section("several solved side by side")
cases = [(naca4("0010"), re, 0.0, 9.0, (None, None)) for re in (2.2e5, 4.4e5)]
kept, seen = ap._keep, []
ap._keep = lambda key, got: (seen.append(key), kept(key, got))
before = time.monotonic()
ap.solve_many(cases, time.monotonic() + 300)
ap._keep = kept
check("two polars asked for together are solved in processes of their own and kept", len(seen) == 2 or ap._python() is None
      or ap.WORKERS < 2, seen)
again = time.monotonic()
beside = [ap.polar(c[0], c[1]) for c in cases]
check("...`polar` then finds them", len(seen) < 2 or time.monotonic() - again < 1.0, time.monotonic() - again)
os.environ["AI_CAD_RESULT_CACHE"], folder = "off", os.environ["AI_CAD_RESULT_CACHE"]
getattr(ap, "_MEMORY", {}).clear()
alone = ap.polar(cases[0][0], cases[0][1])
os.environ["AI_CAD_RESULT_CACHE"] = folder
check("...and they are what this process finds alone, to the last figure", [(r["alpha_deg"], r["cl"], r["cd"]) for r in beside[0].rows]
      == [(r["alpha_deg"], r["cl"], r["cd"]) for r in alone.rows], (beside[0].cl_max, alone.cl_max))

section("the greatest lift against NACA Report 586")
for code, reynolds, want, off in (("4412", 0.219e6, 1.32, 0.09), ("4415", 3.34e6, 1.56, 0.18), ("2412", 6.10e6, 1.68, 0.13),
                                  ("0012", 0.871e6, 0.91, 0.50)):
    got = ap.polar(naca4(code), reynolds, alphas=np.arange(6.0, 22.0)).cl_max
    check(f"NACA {code} at Re {reynolds:.3g}: {got or 0:.2f} against {want} ({100 * ((got or 0) / want - 1):+.0f} %)",
          got and 0 < got / want - 1 < off, off)
# Report 586's 0.91 for the 0012 is itself low: the low-turbulence tunnel has 1.16 at Re 1e6 (Loftin and
# Smith, NACA TN 1945, 1949, figure 22, read off the chart)
got = ap.polar(naca4("0012"), 1e6, alphas=np.arange(6.0, 22.0)).cl_max or 0
check(f"NACA 0012 at Re 1e6 against NACA TN 1945: {got:.2f} against 1.16 ({100 * (got / 1.16 - 1):+.0f} %)", 0 < got / 1.16 - 1 < 0.2, got)

raise SystemExit(report(min_checks=59))
