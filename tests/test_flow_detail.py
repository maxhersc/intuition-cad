"""`flow`'s `detail` and `moving` without FreeCAD (docs/sim/cooling.md): cells of uneven width give
the answers even ones do, moving walls drag the fluid as closed forms and published tables say,
and what is said of each body's error is right about its own size."""
from _harness import check, report, section

from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402

fd = kernel_module("flow_detail")
vf = kernel_module("voxel_flow")


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


def sides(n, **kinds):
    """Every side of the domain, slipping unless named (x0, x1, y0 ...)."""
    return {(a, e): np.full([m for b, m in enumerate(n) if b != a], kinds.get(f"{'xyz'[a]}{e}", vf.SLIP))
            for a in range(3) for e in (0, 1)}


def solve(edges, solid, nu, open_=(), fans=(), moving=(), start=None, **kinds):
    n = solid.shape
    s = vf.Solver(vf.Case(solid, tuple(np.diff(e) for e in edges), sides(
        n, **{k: vf.OPEN for k in open_}, **kinds), 1.0, nu, 1.0, 1.0, [1.0] * (int(solid.max()) + 1),
        np.zeros(n), list(fans), turbulent=False, pushing=bool((solid >= 0).any()), moving=list(moving)))
    if start is not None:
        s.begin(start)
    return s, s.run()


def wind(n, flow):
    """A fan over the whole of the side min x."""
    j, k = (a.ravel() for a in np.meshgrid(range(n[1]), range(n[2]), indexing="ij"))
    return vf.Fan(0, 1, (np.zeros(j.size, int), j, k), True, flow, 20.0)


section("the lines between the cells")
e = fd.lines(0, 100, 10, [(40, 44, 0.5)], [40, 44])
w = np.diff(e)
inside = (e[:-1] >= 40 - 1e-9) & (e[1:] <= 44 + 1e-9)
check("small where asked, the asked size elsewhere", w[inside].max() <= 0.51 and w.max() > 7, (w[inside], w.max()))
check("each no more than about a quarter wider than the next", (np.maximum(w[1:] / w[:-1], w[:-1] / w[1:])).max() < 1.27,
      (np.maximum(w[1:] / w[:-1], w[:-1] / w[1:])).max())
check("they fill the domain, and the region's ends are lines", e[0] == 0 and e[-1] == 100
      and min(abs(e - 40)) < 1e-9 and min(abs(e - 44)) < 1e-9)
rough = fd.lines(0, 100, 10, [(40, 44, 0.5)], [40, 44], fd.COARSER)
check("the second grid is coarser everywhere, by about 1.4", near(len(e) / len(rough), 1.4, 0.12),
      (len(e), len(rough)))
check("a level is cells across the middle one of the three sizes, longer ones along the length",
      list(fd.level_cell([60, 400, 6], "normal")) == [3, 12, 3], list(fd.level_cell([60, 400, 6], "normal")))

section("a lid that slides: a cavity at Reynolds 100, Ghia, Ghia and Shin 1982 (table I)")
GHIA = ((0.9531, .68717), (0.8516, .23151), (0.7344, .00332), (0.6172, -.13641), (0.5, -.20581), (0.4531, -.21090),
        (0.2813, -.15662), (0.1719, -.10150), (0.1016, -.06434), (0.0547, -.03717))


def cavity(x):
    n = (len(x) - 1, 2, len(x) - 1)
    s, r = solve((x, np.linspace(0, 1, 3), x), np.full(n, -1), 0.01, moving=[vf.Moving((2, 1), (1.0, 0, 0))],
                 x0=vf.WALL, x1=vf.WALL, z0=vf.WALL, z1=vf.WALL)
    u = np.array([np.interp(0.5, s.edges[0], s.u[0][:, 0, k]) for k in range(n[2])])
    z = np.concatenate([[0], s.mid[2], [1]])
    return r, max(abs(np.interp(h, z, np.concatenate([[0], u, [1]])) - want) for h, want in GHIA)


r, off = cavity(np.linspace(0, 1, 33))
check("32 even cells: within 0.006 of the lid's speed everywhere", r.settled and off < 0.006, off)
r, off = cavity(fd.lines(0, 1, 0.08, [(0, 0.02, 0.012), (0.98, 1, 0.012)]))
check("uneven ones, small at the walls: within 0.01", r.settled and off < 0.01, off)

section("between a still wall and a sliding one, with a pressure along it: Couette and Poiseuille")


def channel(z):
    # the room's pressure both ends is the same, so what the fan drives past the wall's own drag sets it
    n = (24, 2, len(z) - 1)
    x = np.linspace(0, 6, 25)
    s, r = solve((x, np.linspace(0, 1, 3), z), np.full(n, -1), 0.5, open_=("x1",), fans=[wind(n, 0.5)],
                 moving=[vf.Moving((2, 1), (1.0, 0, 0))], z0=vf.WALL, z1=vf.WALL)
    return s, r


even, r = channel(np.linspace(0, 1, 17))
u = even.u[0][18, 0]
check("the sliding wall's own flow is a straight line, with no pressure needed", r.settled and np.abs(
    u - even.mid[2]).max() < 0.01 and abs(even.p[18, 0, 5] - even.p[12, 0, 5]) < 0.02,
      (np.abs(u - even.mid[2]).max(), even.p[18, 0, 5] - even.p[12, 0, 5]))
uneven, r = channel(fd.lines(0, 1, 0.12, [(0, 0.02, 0.03)]))
check("so it is on uneven cells", r.settled and np.abs(uneven.u[0][18, 0] - uneven.mid[2]).max() < 0.01,
      np.abs(uneven.u[0][18, 0] - uneven.mid[2]).max())

section("a cylinder turning in a still ring: 4 pi mu w / (1/a2 - 1/b2)")


def ring(x):
    mid = (x[1:] + x[:-1]) / 2
    a, b = np.meshgrid(mid, mid, indexing="ij")
    far = np.hypot(a - 1.1, b - 1.1)
    solid = np.repeat(np.where(far < 0.5, 0, np.where(far > 1.0, 1, -1))[:, None], 2, 1)
    s, r = solve((x, np.linspace(0, 1, 3), x), solid, 1.0, moving=[vf.Moving(0, spin=(0, 1.0, 0), about=(1.1, 0, 1.1))])
    return -s.forces(0, (1.1, 0, 1.1))[2][1], s.forces(1, (1.1, 0, 1.1))[2][1]


want = 4 * np.pi / (1 / 0.25 - 1)
on, held = ring(np.linspace(0, 2.2, 45))
check("its torque, to 2 %", near(on, want, 0.02), (on, want))
check("and as much on the ring", near(held, want, 0.02), (held, want))
on, held = ring(fd.lines(0, 2.2, 0.07, [(0.6, 1.6, 0.04)]))
check("on uneven cells to 2 % where they are small, and to 5 % on the ring, where they are not",
      near(on, want, 0.02) and near(held, want, 0.05), (on, held, want))

section("two square blocks by a moving wall at Reynolds 100 (Front. Mech. Eng. 2025, 1727981)")


def blocks(h, grow=None, start=None):
    x = fd.lines(0, 53.5, 1.0, [(10, 11, h), (11.5, 12.5, h)], [10, 11, 11.5, 12.5])
    z = fd.lines(0, 9.5, 1.0, [(0, 1.5, h)], [0.5, 1.5])
    n = (len(x) - 1, 2, len(z) - 1)
    a, b = np.meshgrid((x[1:] + x[:-1]) / 2, (z[1:] + z[:-1]) / 2, indexing="ij")
    high = (b > 0.5) & (b < 1.5)
    flat = np.where(high & (a > 10) & (a < 11), 0, np.where(high & (a > 11.5) & (a < 12.5), 1, -1))
    s, r = solve((x, np.linspace(0, 1, 3), z), np.repeat(flat[:, None], 2, 1), 0.01, open_=("x1",),
                 fans=[wind(n, 9.5)], moving=[vf.Moving((2, 0), (1.0, 0, 0))], z0=vf.WALL, start=start)
    return s, r, [[float(2 * x) for x in sum(s.forces(k)[:2])] for k in (0, 1)]


s1, r, c = blocks(0.1)
check("the first block's drag 1.92 to 6 %, its lift 0.586 to 15 %", r.settled and near(c[0][0], 1.92, 0.06)
      and near(c[0][2], 0.586, 0.15), c[0])
check("the second's 0.229 and 0.326, to 0.04 (it stands in the first's wake)", abs(c[1][0] - 0.229) < 0.04
      and abs(c[1][2] - 0.326) < 0.04, c[1])
shares = s1.came_past(1, [0])[0], s1.came_past(0, [1])[1]
check("the fluid round the second block came past the first, and little the other way (what turns in "
      "the gap)", shares[0] > 0.4 and shares[0] > 3 * shares[1], shares)

section("two hot blocks in a stream, on uneven cells: heat, `exchange` and the push")
x = fd.lines(0, 0.12, 0.005, [(0.03, 0.04, 0.0015), (0.064, 0.074, 0.0015)], [0.03, 0.04, 0.064, 0.074])
y = fd.lines(0, 0.04, 0.004, [(0.014, 0.026, 0.0015)], [0.014, 0.026])
z = np.linspace(0, 0.016, 5)
a, b = np.meshgrid((x[1:] + x[:-1]) / 2, (y[1:] + y[:-1]) / 2, indexing="ij")
wide = (b > 0.014) & (b < 0.026)
flat = np.where(wide & (a > 0.03) & (a < 0.04), 0, np.where(wide & (a > 0.064) & (a < 0.074), 1, -1))
solid = np.repeat(flat[:, :, None], 4, 2)
vol = np.einsum("i,j,k->ijk", np.diff(x), np.diff(y), np.diff(z))
heat = sum(np.where(solid == k, vol * w / vol[solid == k].sum(), 0) for k, w in ((0, 2.0), (1, 1.0)))
RHO = 1.2
s = vf.Solver(vf.Case(solid, tuple(np.diff(e) for e in (x, y, z)), sides(solid.shape, x1=vf.OPEN), RHO, 1.8e-5,
                      0.026, 1006, [200.0, 200.0], heat, [wind(solid.shape, 0.04 * 0.016)]))
r = s.run()
made = r.heat
check("the heat made leaves with the air", near(made["carried_w"], 3.0, 1e-3), made)
matrix, fixed = s.exchange()
rise = np.array([np.average(r.temp[solid == k], weights=vol[solid == k]) - 20 for k in (0, 1)])
check("each body's heat from the matrix is the solved flow's, to 1 %",
      np.abs(matrix @ rise + fixed - [2, 1]).max() < 0.01, (matrix @ rise + fixed).tolist())
drag = sum(sum(s.forces(k)[:2]) for k in (0, 1))
area = np.outer(np.diff(y), np.diff(z))


def edge(p, w):
    """The pressure at a side, from the two cells next to it."""
    return p[0] + (p[0] - p[1]) * w[0] / (w[0] + w[1])


into = ((RHO * r.u[0][0] ** 2 + edge(r.p, np.diff(x))) * area).sum()
out = ((RHO * r.u[0][-1] ** 2 + edge(r.p[::-1], np.diff(x)[::-1])) * area).sum()
check("the push on both is the momentum the air lost, to 3 %", near(drag[0], into - out, 0.03),
      (float(drag[0]), float(into - out)))

section("what each body's figures can be trusted to")
a = {"force": [10.0, 0, 0], "rise": 20.0, "across": 20}
same = fd.trust("wing", a, {**a, "force": [10.1, 0, 0]}, 10.0)
check("a change of 1 % is an error of about 3 %, and good", same["verdict"] == "good"
      and near(same["force_good_to"], 0.03125, 0.01), same)
off = fd.trust("wing", a, {**a, "force": [12.0, 0, 0]}, 10.0)
check("a change of 20 % is not to be used", off["verdict"] == "not to be used" and "NOT TO BE USED" in off["words"], off)
swings = fd.trust("wing", {**a, "unsteady": [2.0, 0, 0]}, a, 10.0)
check("what a swinging force's mean still moved by is in its error", near(swings["force_good_to"], 0.2, 1e-6), swings)
round_ = fd.trust("wing", {**a, "slanted": 0.9}, {**a, "force": [10.1, 0, 0]}, 10.0)
check("the same agreement on a slanted skin is not called good: both grids have its staircase",
      round_["verdict"] == "rough" and "staircase on both grids" in round_["words"], round_)
warm = fd.trust("chip", a, {**a, "rise": 21.0}, 10.0)
check("a body's heat has its own", near(warm["rise_good_to"], 0.15625, 1e-3) and warm["verdict"] == "rough", warm)
tiny = fd.trust("tab", {"force": [0.01, 0, 0]}, {"force": [0.02, 0, 0]}, 100.0)
check("next to no force is not judged by a share of nothing", tiny["verdict"] == "good", tiny)

# the block's error as the two grids tell it, against what a far finer grid says
_, _, fine = blocks(0.05, start=s1)
_, _, rough = blocks(0.14)
said = fd.trust("first", {"force": np.array(c[0]) / 2}, {"force": np.array(rough[0]) / 2}, 1.0)
check("the error it is said to have covers the one it has", abs(c[0][0] - fine[0][0]) / 2 <= said["force_good_to_n"][0],
      (c[0], fine[0], said["force_good_to_n"]))

section("which bodies stand up the flow")
got = fd.reach_upstream((np.array([100, 0, 50]), np.array([120, 50, 55])),
                        {"hull": (np.array([0, 0, 0]), np.array([90, 50, 60])),
                         "aside": (np.array([0, 200, 0]), np.array([90, 250, 60])),
                         "behind": (np.array([150, 0, 0]), np.array([190, 50, 60]))}, np.array([1, 0, 0]))
check("the one before it in line, as a box from its back", list(got) == ["hull"] and got["hull"][0][0] == 90
      and got["hull"][1][0] == 120, got)

raise SystemExit(report(min_checks=26))
