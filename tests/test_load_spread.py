"""`load_spread.py` with no FreeCAD: forces and moments at points laid on a surface keep their total
force and moment, stay near their points, and what cannot be laid says why."""
from _harness import check, report, section
from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402

ls = kernel_module("load_spread")
inputs = kernel_module("stress_inputs")
NotMeasured = inputs.NotMeasured


def skin(length=600.0, chord=100.0, tall=10.0, n=60, m=8):
    """Centres and areas of a flat box's upper and lower skin, its span along y."""
    y, x = np.meshgrid((np.arange(n) + 0.5) * length / n, (np.arange(m) + 0.5) * chord / m, indexing="ij")
    top = np.column_stack([x.ravel(), y.ravel(), np.full(x.size, tall)])
    return np.vstack([top, top * [1, 1, 0]]), np.full(2 * x.size, length * chord / n / m)


def totals(t, centres, areas):
    f = t * areas[:, None]
    return f.sum(0), np.cross(centres, f).sum(0)


def wanted(rows):
    return sum(r[1] for r in rows), sum(r[2] + np.cross(r[0], r[1]) for r in rows)


section("the totals")
centres, areas = skin()
rng = np.random.default_rng(3)
strips = [(np.array([25.0, y, 4.0]), rng.normal(0, 5, 3) + [0, 0, 20], rng.normal(0, 200, 3)) for y in (30, 120, 240, 390, 570)]
for name, rows in (("five strips of a wing", strips), ("one point", strips[2:3]),
                   ("three blades round a hub", [(np.array([np.cos(a) * r + 50, np.sin(a) * r + 300, 5.0]), np.array([1.0, 2.0, 9.0]),
                                                  np.array([50.0, 0, 10])) for a in (0, 2.1, 4.2) for r in (20, 40)])):
    f, m = totals(ls.tractions(rows, centres, areas), centres, areas)
    wf, wm = wanted(rows)
    check(f"{name}: force and moment are the rows' own", np.allclose(f, wf, atol=1e-8) and np.allclose(m, wm, atol=1e-5), (f, wf, m, wm))

section("where it lands")
t = ls.tractions([(np.array([25.0, 150.0, 4.0]), np.array([0, 0, 1.0]), np.zeros(3)),
                  (np.array([25.0, 450.0, 4.0]), np.array([0, 0, 3.0]), np.zeros(3))], centres, areas)
half = centres[:, 1] < 300
check("each point's push stays on its side of the span", abs((t[half, 2] * areas[half]).sum() - 1) < 0.15
      and abs((t[~half, 2] * areas[~half]).sum() - 3) < 0.15, (t[half, 2] * areas[half]).sum())
coarse, big = skin(n=3, m=2)
f, m = totals(ls.tractions(strips, coarse, big), coarse, big)
check("more points than triangles across them still adds up", np.allclose(f, wanted(strips)[0]) and np.allclose(m, wanted(strips)[1], atol=1e-5))

section("asked wrongly")
for words, value in (("list", 3), ("at_mm", [{"force_n": [0, 0, 1]}]), ("at_mm", [{"at_mm": [0, 0, 0], "push": 3}]),
                     ("number", [{"at_mm": [0, "x", 0]}])):
    try:
        said = str(ls.parse(value, "loads[0].point_loads"))
    except NotMeasured as exc:
        said = str(exc)
    check(f"told: {said[:80]}", words in said, said)
try:
    ls.tractions([(np.zeros(3), np.zeros(3), np.array([0, 0, 5.0]))], np.array([[0, 0, z] for z in range(4)], float), np.ones(4))
    said = ""
except NotMeasured as exc:
    said = str(exc)
check("a moment about the line all the triangles lie on is not invented", "cannot be carried" in said, said)
got = inputs.parse_loads([{"faces": "faces()", "point_loads": [{"at_mm": [1, 2, 3], "force_n": [0, 0, 4]}]}])
check("`stress` reads it as a load", got[0][1] == "points" and got[0][2][0][1][2] == 4, got)
raise SystemExit(report(min_checks=10))
