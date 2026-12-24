"""Steady flow of a fluid around and through solids, and the heat it carries off them, on a
grid of box cells (docs/sim/cooling.md, `flow`).

No FreeCAD in this file: numpy and scipy only (`tests/test_voxel_flow.py`). `flow.py` turns
bodies into the cells this takes. SI units throughout; the pressure here is divided by the
density.

THE METHOD. Incompressible Navier-Stokes on a staggered grid (pressure and temperature at
the cells' centres, each velocity on the faces it crosses), marched to its steady state by an
incremental pressure projection: each step solves the three momentum balances with the old
pressure (implicit, by sweeps), then one Poisson equation for the pressure change that makes
every cell's flow add up to nothing. Convection is second order with van Leer's limiter,
its first-order part implicit. The heat is one balance over solids and fluid together, so no
film coefficient is stated anywhere: it comes out.

TURBULENCE is LVEL (Agonafer, Gan-Li and Spalding 1996), what electronics-cooling codes use
in crowded boxes: the local viscosity from the wall distance and the speed by Spalding's law
of the wall, which is the wall function too. It is switched on where a passage's own Reynolds
number (its core speed, four times its half width) passes 2300, fully by 4000.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla
from scipy import ndimage
from scipy.sparse.csgraph import connected_components

from .krylov import bicgstab, pcg

FLUID, WALL, OPEN, DRIVEN, SLIP = 0, 1, 2, 3, 4
KAPPA, E = 0.417, 8.6
PRANDTL_T = 0.9
G = 9.80665
#: Steps between looks at whether it has settled, and how little may move by then.
WINDOW = 25
SETTLED = 2e-3
SWEEPS = 8
#: Cells the fastest fluid crosses in a step.
STRIDE = 2.5
#: Where wakes swing for good, the flow's mean over time is the answer. It has settled when
#: the last quarter of the steps and the quarter before it, each averaged, are this close
#: (rms of the velocity) and give every body's temperature rise and every fan's flow within
#: ALIKE of each other, once the fluid has passed through this many times.
MEAN_SETTLED = 0.12
ALIKE = 0.03
PASSES = 3.0
MAX_STEPS = 4000
#: Fluid cells up to which the pressure equation is factorised once and for all.
DIRECT = 9_000


class Broken(Exception):
    """The setup or the march cannot give an answer; the words say why."""


# ── Spalding's law of the wall, tabulated by the local Reynolds number ──────

def _spalding():
    u = np.concatenate([np.linspace(0, 1, 50), np.geomspace(1.01, 45, 500)])
    ku = KAPPA * u
    y = u + (np.exp(ku) - 1 - ku - ku ** 2 / 2 - ku ** 3 / 6 - ku ** 4 / 24) / E
    slope = 1 + KAPPA / E * (np.exp(ku) - 1 - ku - ku ** 2 / 2 - ku ** 3 / 6)
    return u * y, u, slope


_RE, _U, _SLOPE = _spalding()


def law(re):
    """(u+, d y+ / d u+) at a speed times wall distance over viscosity of *re*."""
    return np.interp(re, _RE, _U), np.interp(re, _RE, _SLOPE)


@dataclass
class Fan:
    """Faces a stated flow is driven through: `axis`, `sign`, and `faces` (three index
    arrays of the velocity array of that axis). `boundary`: at the domain's side, from the
    room; else inside it. `flow` m3/s, or `curve`: pressure (Pa) -> m3/s."""
    axis: int
    sign: int
    faces: tuple
    boundary: bool
    flow: float
    temp: float = 0.0
    curve: object = None
    name: str = ""
    rise: float = 0.0           # Pa, measured


@dataclass
class Case:
    """`solid`: per cell the body's number, -1 fluid. `sides`: {(axis, end 0|1): 2D array of
    WALL | OPEN | SLIP}. `heat`: W per cell. `k`: per body W/(m K)."""
    solid: np.ndarray
    size: tuple                     # dx, dy, dz in m
    sides: dict
    density: float
    viscosity: float
    k_fluid: float
    cp: float
    k: list
    heat: np.ndarray
    fans: list = field(default_factory=list)
    room: float = 20.0              # what flows in at an opening, deg C
    expansion: float = 0.0          # 1/K; 0: no buoyancy
    gravity: tuple = (0.0, 0.0, -G)
    turbulent: bool = True
    loss: np.ndarray | None = None  # per cell and axis, 1/m: pressure lost = loss u^2 rho / 2 a metre
    joints: dict = field(default_factory=dict)  # {(body, body): m2 K/W}
    fixed: dict = field(default_factory=dict)   # {(axis, end): deg C} walls held at a temperature
    exchanging: bool = False        # `exchange` will be asked: the mean has settled when it has


@dataclass
class Result:
    u: list
    p: np.ndarray                   # Pa
    temp: np.ndarray
    steps: int
    settled: bool
    swinging: bool                  # it never stands still: the figures are of its mean
    moving: float                   # how much the last window still changed, a fraction
    seconds: float
    turbulent_share: float
    mass_error: float
    heat: dict


def _shift(a, axis, by):
    """A view of padded *a* moved along *axis*, trimmed to the inside of the padding."""
    out = [slice(1, -1)] * a.ndim
    out[axis] = slice(1 + by, a.shape[axis] - 1 + by)
    return a[tuple(out)]


def _mean(blocks):
    return [sum(x) / len(blocks) for x in zip(*blocks)]


class _Aggregates:
    """A preconditioner for the pressure equation: cells gathered two by two by two, each
    level's matrix the sum of the finer one's, damped sweeps between, solved outright at the
    coarsest."""

    def __init__(self, a, shape, where):
        self.levels = []
        index = np.stack(np.unravel_index(where, shape), 1)
        while a.shape[0] > 1500:
            shape = tuple((n + 1) // 2 for n in shape)
            index = index // 2
            _, group = np.unique(np.ravel_multi_index(index.T, shape), return_inverse=True)
            m = int(group.max()) + 1
            r = sp.csr_matrix((np.ones(len(group)), (group, np.arange(len(group)))),
                              shape=(m, len(group)))
            self.levels.append((a, 0.75 / a.diagonal(), r, r.T.tocsr()))
            first = np.zeros(m, int)
            first[group] = np.arange(len(group))
            a, index = (r @ a @ r.T).tocsr(), index[first]
        self.last = sla.splu(a.tocsc())

    def __call__(self, b, level=0):
        if level == len(self.levels):
            return self.last.solve(b)
        a, d, r, back = self.levels[level]
        x = d * b
        x += d * (b - a @ x)
        # piecewise-constant corrections are too short by about this much
        x += 1.6 * (back @ self(r @ (b - a @ x), level + 1))
        x += d * (b - a @ x)
        x += d * (b - a @ x)
        return x


class Solver:
    def __init__(self, case: Case):
        self.case = case
        self.n = n = case.solid.shape
        self.d = np.array(case.size, float)
        self.fluid = case.solid < 0
        if not self.fluid.any():
            raise Broken("no cell of the domain holds fluid: the bodies fill it at this cell size")
        self.nu = case.viscosity / case.density
        kind = np.full([m + 2 for m in n], SLIP, int)
        kind[1:-1, 1:-1, 1:-1] = np.where(self.fluid, FLUID, WALL)
        for (axis, end), side in case.sides.items():
            at = [slice(1, -1)] * 3
            at[axis] = 0 if end == 0 else -1
            kind[tuple(at)] = side
        self.fixed_faces = []           # per axis: velocity set on faces no equation moves
        self.u = [np.zeros([m + (a == b) for b, m in enumerate(n)]) for a in range(3)]
        self.active, self.open = [], []
        for a in range(3):
            pad = np.moveaxis(kind, a, 0)[:, 1:-1, 1:-1]
            lo, hi = pad[:-1], pad[1:]
            self.active.append(np.moveaxis((lo == FLUID) & (hi == FLUID), 0, a).copy())
            self.open.append(np.moveaxis(((lo == OPEN) & (hi == FLUID))
                                         | ((lo == FLUID) & (hi == OPEN)), 0, a).copy())
        self.fans = []
        for fan in case.fans:
            a = fan.axis
            face = [np.asarray(x) for x in fan.faces]
            if fan.boundary:
                pad = [x + 1 for x in face]
                pad[a] = np.where(face[a] == 0, 0, n[a] + 1)
                inside = [x.copy() for x in face]
                inside[a] = np.where(face[a] == 0, 0, n[a] - 1)
                keep = self.fluid[tuple(inside)]
                kind[tuple(x[keep] for x in pad)] = DRIVEN
            else:
                keep = self.active[a][tuple(face)]
            face = tuple(x[keep] for x in face)
            if not len(face[0]):
                raise Broken(f"{fan.name or 'a fan'} stands on no open cell: the bodies cover it, or it "
                             f"is outside the domain")
            self.active[a][face] = self.open[a][face] = False
            self.fans.append((fan, face, len(face[0]) * np.prod(self.d) / self.d[a]))
        self.kind = kind
        self.wall = kind == WALL
        self.p = np.zeros(n)
        self.temp = np.full(n, float(case.room))
        self._distances()
        self._pressure_matrix()
        self._drive()
        self.nu_t = np.zeros(n)
        self.nu_wall = np.full(n, self.nu)

    # ── geometry ──

    def _distances(self):
        """Each fluid cell's distance to the nearest wall, its passage's half width, and
        where in it the core is."""
        solid = np.pad(~self.fluid, 1, constant_values=False) | self.wall
        if solid.any():
            near = ndimage.distance_transform_edt(~solid, sampling=self.d, return_distances=False,
                                                  return_indices=True)
            # to the nearest solid cell's face, not its centre
            gaps = [np.maximum(np.abs(near[a] - i) - 0.5, 0) * self.d[a]
                    for a, i in enumerate(np.indices(solid.shape))]
            far = np.sqrt(sum(g ** 2 for g in gaps))[1:-1, 1:-1, 1:-1]
            far = np.maximum(far, 0.5 * self.d.min())
        else:
            far = np.full(self.n, 1e3)
        self.far = np.where(self.fluid, far, 0.0)
        self.half = self.far.copy()
        self.core = np.arange(self.far.size).reshape(self.n)
        top = float(self.far.max())
        levels = np.unique(np.clip(np.geomspace(0.5 * self.d.min(), max(top, 1e-12), 14), 0, top))
        for r in levels:
            inside = self.far >= r * (1 - 1e-9)
            away, near = ndimage.distance_transform_edt(~inside, sampling=self.d, return_indices=True)
            mine = self.fluid & (away <= r + self.d.min()) & (self.half <= r)
            self.half[mine] = np.maximum(self.half[mine], r)
            self.core[mine] = np.ravel_multi_index([x[mine] for x in near], self.n)

    def _pressure_matrix(self):
        ids = np.full(self.n, -1)
        self.cells = np.flatnonzero(self.fluid.ravel())
        ids.ravel()[self.cells] = np.arange(len(self.cells))
        rows, cols, vals = [], [], []
        diag = np.zeros(self.n)
        for a in range(3):
            w = 1 / self.d[a] ** 2
            act = np.moveaxis(self.active[a], a, 0)[1:-1]
            m = np.moveaxis(ids, a, 0)
            i, j = m[:-1][act], m[1:][act]
            rows += [i, j]
            cols += [j, i]
            vals += [np.full(len(i), -w)] * 2
            dm = np.moveaxis(diag, a, 0)
            dm[:-1] += w * act
            dm[1:] += w * act
            opened = np.moveaxis(self.open[a], a, 0)
            dm[0] += 2 * w * opened[0]
            dm[-1] += 2 * w * opened[-1]
        nc = len(self.cells)
        off = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                            shape=(nc, nc))
        d = diag.ravel()[self.cells]
        count, self.region = connected_components(off, directed=False)
        opened = np.zeros(self.n, bool)
        for a in range(3):
            m, o = np.moveaxis(opened, a, 0), np.moveaxis(self.open[a], a, 0)
            m[0] |= o[0]
            m[-1] |= o[-1]
        self.closed = np.ones(count, bool)
        self.closed[np.unique(self.region[opened.ravel()[self.cells]])] = False
        # a pocket with no way out floats: one of its cells is pinned
        pins = [np.flatnonzero(self.region == r)[0] for r in np.flatnonzero(self.closed)]
        d[pins] = np.where(d[pins] > 0, 2 * d[pins], 1.0)
        a = (off + sp.diags(d)).tocsr()
        self.poisson = a
        if nc <= DIRECT:
            lu = sla.splu(a.tocsc())
            self.solve_p = lambda b, x0: lu.solve(b)
        else:
            m = _Aggregates(a, self.n, self.cells)

            def solve(b, x0):
                return pcg(a, b, x0, m, 2e-3, 60)[0]
            self.solve_p = solve

    def _drive(self):
        for fan, face, area in self.fans:
            self.u[fan.axis][face] = fan.sign * fan.flow / area
        net = self._divergence().ravel()[self.cells]
        if self.fans:
            scale = max(abs(f.flow) for f, _, _ in self.fans) / np.prod(self.d)
            for r in np.flatnonzero(self.closed):
                if abs(net[self.region == r].sum()) > 1e-6 * scale and not hasattr(self, "phi"):
                    raise Broken("a fan drives fluid into (or out of) a space with no other opening: "
                                 "it needs somewhere to leave (or come from), give an `openings` entry")

    def _divergence(self):
        out = np.zeros(self.n)
        for a in range(3):
            out += np.diff(self.u[a], axis=a) / self.d[a]
        return np.where(self.fluid, out, 0.0)

    # ── the momentum balances ──

    def _viscosity(self):
        if not self.case.turbulent:
            return
        speed = np.sqrt(sum((0.5 * (np.take(self.u[a], range(self.n[a]), a)
                                    + np.take(self.u[a], range(1, self.n[a] + 1), a))) ** 2
                            for a in range(3)))
        re = speed.ravel()[self.core] / 1.5 * 4 * self.half / self.nu
        share = np.clip((re - 2300) / 1700, 0, 1) * self.fluid
        plus, slope = law(speed * self.far / self.nu)
        # the law is a wall's alone, with the same shear all the way out. In a passage the shear
        # falls to nothing at the core, and the eddies with it: k y u* (1 - y / half width), down
        # to the 0.07 (half width) u* a channel's middle is measured to have
        damp = np.maximum(1 - self.far / np.maximum(self.half, 1e-12), 0.17)
        self.nu_t = 0.7 * self.nu_t + 0.3 * share * self.nu * (slope - 1) * damp
        near = speed * self.far / self.nu
        plus, _ = law(near)
        wall = np.where(plus > 1e-9, near / np.maximum(plus, 1e-9) ** 2, 1.0)
        self.nu_wall = self.nu * (1 + share * (np.maximum(wall, 1) - 1))
        self.u_plus, self.speed, self.share = plus, speed, share

    @staticmethod
    def _limited(up, here, down):
        """What van Leer adds to an upwind face value."""
        a, b = down - here, here - up
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(a * b > 0, a * b / (a + b), 0.0)

    def _correction(self, f, flux, axis, d):
        """The explicit rest of second-order convection of *f* along *axis*: *flux* on its
        n + 1 faces."""
        f = np.moveaxis(f, axis, 0)
        q = np.moveaxis(flux, axis, 0)
        pad = np.concatenate([f[:1], f[:1], f, f[-1:], f[-1:]])
        plus = self._limited(pad[:-3], pad[1:-2], pad[2:-1])
        minus = self._limited(pad[3:], pad[2:-1], pad[1:-2])
        extra = np.where(q > 0, q * plus, q * minus)
        return np.moveaxis(np.diff(extra, axis=0) / d, 0, axis)

    def _momentum(self, a, dt):
        """The new velocity along axis *a* before the pressure has its say."""
        b, c = (x for x in range(3) if x != a)
        order = (a, b, c)
        mv = lambda x: np.transpose(x, order)       # noqa: E731
        u = mv(self.u[a])
        n0 = u.shape[0] - 1
        nu = mv(self.nu + self.nu_t)
        old = u[1:-1]                               # the faces between two cells
        if n0 < 2:
            return self.u[a].copy()
        d0 = self.d[a]
        rest = np.zeros_like(old)
        # along its own axis: the faces of its balance are the cells' centres
        q = 0.5 * (u[:-1] + u[1:])
        dif = nu / d0 ** 2
        coef = {(0, 1): dif[1:] + np.maximum(-q[1:], 0) / d0,
                (0, -1): dif[:-1] + np.maximum(q[:-1], 0) / d0}
        rest -= self._along(u, q, d0)
        total = coef[0, 1] + coef[0, -1]
        wall = mv(self.wall)
        kind = mv(self.kind)
        nuw = mv(self.nu_wall)
        for axis, t in ((1, b), (2, c)):
            v = mv(self.u[t])
            q = 0.5 * (v[:-1] + v[1:])              # on the edges either side, (n0-1, m+1, .)
            dt_ = self.d[t]
            for sign in (1, -1):
                edge = np.take(q, range(1, q.shape[axis]) if sign > 0
                               else range(q.shape[axis] - 1), axis)
                give = np.zeros_like(old)
                for s in (0, 1):                    # its two halves, one in each cell
                    cell = slice(s, n0 - 1 + s)
                    beyond = (_shift(wall, axis, sign)[cell], _shift(kind, axis, sign)[cell])
                    here = nu[cell]
                    there = np.roll(nu, -sign, axis)[cell]
                    give += 0.5 * np.where(beyond[1] == FLUID, 0.5 * (here + there), 0) / dt_ ** 2
                    total = total + 0.5 * np.where(beyond[0], 2 * nuw[cell], 0) / dt_ ** 2
                give += np.maximum(-sign * edge, 0) / dt_
                coef[axis, sign] = give
                total = total + give
            rest -= self._correction(old, q, axis, dt_)
        p = mv(self.p)
        rest -= np.diff(p, axis=0) / d0
        if self.case.expansion and self.case.gravity[a]:
            warm = mv(self.temp) - self.case.room
            rest -= self.case.gravity[a] * self.case.expansion * 0.5 * (warm[1:] + warm[:-1])
        if self.case.loss is not None:
            loss = np.transpose(self.case.loss[..., a], order)
            total = total + 0.25 * (loss[1:] + loss[:-1]) * np.abs(old)
        live = mv(self.active[a])[1:-1]
        top = 1 / (total + 1 / dt)
        fixed = rest + old / dt
        new = u.copy()
        for _ in range(SWEEPS):
            inner = new[1:-1]
            got = fixed + coef[0, 1] * new[2:] + coef[0, -1] * new[:-2]
            for axis in (1, 2):
                pad = np.zeros([m + 2 * (x == axis) for x, m in enumerate(inner.shape)])
                put = [slice(None)] * 3
                put[axis] = slice(1, -1)
                pad[tuple(put)] = inner
                put[axis] = slice(2, None)
                got += coef[axis, 1] * pad[tuple(put)]
                put[axis] = slice(None, -2)
                got += coef[axis, -1] * pad[tuple(put)]
            new[1:-1] = np.where(live, got * top, inner)
        return np.transpose(new, np.argsort(order))

    def _along(self, u, q, d):
        """The second-order rest of its own convection along its own axis."""
        up = np.concatenate([u[:1], u[:-2]])        # before each centre's left face
        down = np.concatenate([u[2:], u[-1:]])
        extra = np.where(q > 0, q * self._limited(up, u[:-1], u[1:]),
                         q * self._limited(down, u[1:], u[:-1]))
        return np.diff(extra, axis=0) / d

    # ── a step ──

    def _openings(self):
        """The pressure at the openings: the room's outside, less what speeding up from rest
        costs where fluid comes in."""
        out = []
        for a in range(3):
            m, o = np.moveaxis(self.u[a], a, 0), np.moveaxis(self.open[a], a, 0)
            out.append((np.where(o[0], -0.5 * np.maximum(m[0], 0) ** 2, 0),
                        np.where(o[-1], -0.5 * np.minimum(m[-1], 0) ** 2, 0)))
        return out

    def _through_openings(self, a, new, outside, dt):
        """The momentum of an opening's own faces: what pushes the next face in, with the
        pressure between the last cell and the room. Without it the pressure's level inside
        would be whatever the first steps left."""
        o = np.moveaxis(self.open[a], a, 0)
        if self.n[a] < 2 or not (o[0].any() or o[-1].any()):
            return
        d = self.d[a]
        old, u, p = (np.moveaxis(x, a, 0) for x in (self.u[a], new, self.p))
        live = np.moveaxis(self.active[a], a, 0)
        for end, inner, cell, beyond, sign in ((0, 1, 0, 1, 1), (-1, -2, -1, -2, -1)):
            push = np.where(live[inner], (u[inner] - old[inner]) / dt
                            + sign * (p[beyond] - p[cell]) / d, 0)
            room = outside[0 if end == 0 else 1]
            slope = sign * (p[cell] - room) / (d / 2)
            u[end] = np.where(o[end], old[end] + dt * (push - slope), u[end])

    def step(self, dt):
        self._viscosity()
        now = self._openings()
        before = getattr(self, "at_open", None) or [(np.zeros_like(x), np.zeros_like(y)) for x, y in now]
        fresh = [self._momentum(a, dt) for a in range(3)]
        for a in range(3):
            self._through_openings(a, fresh[a], before[a], dt)
        self.u = fresh
        now = [(b0 + 0.3 * (x - b0), b1 + 0.3 * (y - b1)) for (x, y), (b0, b1) in zip(now, before)]
        b = -self._divergence() / dt
        for a in range(3):
            m, o = np.moveaxis(b, a, 0), np.moveaxis(self.open[a], a, 0)
            w = 2 / self.d[a] ** 2
            m[0] += w * o[0] * (now[a][0] - before[a][0])
            m[-1] += w * o[-1] * (now[a][1] - before[a][1])
        phi = np.zeros(self.n)
        got = self.solve_p(b.ravel()[self.cells], None)
        phi.ravel()[self.cells] = got
        self.phi = phi
        for a in range(3):
            u, f = np.moveaxis(self.u[a], a, 0), np.moveaxis(phi, a, 0)
            act, o = np.moveaxis(self.active[a], a, 0), np.moveaxis(self.open[a], a, 0)
            u[1:-1] -= dt * act[1:-1] * np.diff(f, axis=0) / self.d[a]
            u[0] -= dt * o[0] * (f[0] - (now[a][0] - before[a][0])) * 2 / self.d[a]
            u[-1] -= dt * o[-1] * ((now[a][1] - before[a][1]) - f[-1]) * 2 / self.d[a]
        self.p += phi
        self.at_open = now

    def _read_fans(self, relax):
        """Each fan's pressure rise, and its flow moved toward what its curve gives there."""
        for fan, face, area in self.fans:
            a = fan.axis
            after, before = [x.copy() for x in face], [x.copy() for x in face]
            if fan.sign > 0:
                before[a] = face[a] - 1
            else:
                after[a] = face[a] - 1
            n = self.n[a]
            pa = self.p[tuple(after)].mean() if (after[a] < n).all() and (after[a] >= 0).all() else 0.0
            pb = self.p[tuple(before)].mean() if (before[a] < n).all() and (before[a] >= 0).all() else 0.0
            fan.rise = float(pa - pb) * self.case.density
            if fan.curve is not None:
                fan.flow += relax * (fan.curve(fan.rise) - fan.flow)
        self._drive()

    def speed_scale(self):
        return max(max(float(np.abs(u).max()) for u in self.u), 1e-9)

    def run(self, deadline=None, progress=None, max_steps=None):
        began = time.monotonic()
        c = self.case
        d = self.d.min()
        warm = c.expansion > 0
        curved = any(f.curve is not None for f in c.fans)
        moving, steps, settled, marks = np.inf, 0, False, []
        swinging, blocks, total, passed = False, [], None, 0.0
        long = max(m * x for m, x in zip(self.n, self.d))
        if warm:
            # how fast heat alone could drive it, for the first steps
            if c.fixed:
                top = max(abs(t - c.room) for t in c.fixed.values())
            else:
                top = 30.0
                if not any(o.any() for o in self.open):
                    raise Broken("nothing takes the heat away: there is no opening and no side is held "
                                 "at a temperature, so there is no steady state")
            limit = max(1e-6, float(np.sqrt(G * c.expansion * min(top, 100) * max(
                m * s for m, s in zip(self.n, self.d)))))
        while steps < (max_steps or MAX_STEPS):
            fast = self.speed_scale()
            if warm:
                fast = max(fast, 0.3 * limit)
            dt = STRIDE * d / fast
            if warm:                    # and warm layers bob no faster than a step can follow
                tall = max(m * x for m, x, g in zip(self.n, self.d, c.gravity) if g)
                span = max(float(np.ptp(self.temp)), 1e-3)
                dt = min(dt, 0.4 / np.sqrt(G * c.expansion * span / tall))
            self.step(dt)
            steps += 1
            if warm:
                self._heat_march(dt, fresh=steps % 20 == 1)
            if curved and steps % 5 == 0:
                self._read_fans(0.25)
            if not np.isfinite(self.p).all() or self.speed_scale() > 1e4:
                raise Broken("the flow ran away: give a smaller `cell_mm`")
            passed += dt * float(np.mean([np.abs(u).mean() for u in self.u]) * 3) / long
            now = [*self.u, self.p]
            total = [x.copy() for x in now] if total is None else [x + y for x, y in zip(total, now)]
            if steps % WINDOW == 0:
                blocks.append([x / WINDOW for x in total])
                total = None
                now = [self.u[a].copy() for a in range(3)] + ([self.temp.copy()] if warm else [])
                if marks:
                    u_rms = np.sqrt(sum((x ** 2).sum() for x in now[:3])) + 1e-30
                    moving = float(np.sqrt(sum(((x - y) ** 2).sum()
                                               for x, y in zip(now[:3], marks[:3]))) / u_rms)
                    if warm:
                        span = float(np.ptp(now[3])) + 1e-9
                        moving = max(moving, float(np.abs(now[3] - marks[3]).max()) / span)
                    if progress:
                        progress(steps, moving)
                marks = now
                if moving < SETTLED:
                    settled = True
                    break
                # the last quarter against the one before it
                quarter = len(blocks) // 4
                if not warm and quarter >= 2 and passed > PASSES and len(blocks) % 4 == 0:
                    late, early = (_mean(blocks[-quarter:]), _mean(blocks[-2 * quarter:-quarter]))
                    apart = float(np.sqrt(sum(((x - y) ** 2).sum() for x, y in zip(late[:3], early)))
                                  / u_rms)
                    if apart < MEAN_SETTLED:
                        differ = self._differ(early[:3], late[:3])
                        if differ < ALIKE:
                            swinging = settled = True
                            moving = differ
                            break
                if len(blocks) > 60:                # half as many, twice as long
                    blocks = blocks[len(blocks) % 2:]
                    blocks = [_mean(blocks[i:i + 2]) for i in range(0, len(blocks), 2)]
            if deadline is not None and time.monotonic() > deadline:
                break
        if not warm and blocks and (swinging or not settled):
            # a mean of flows that each add up to nothing in every cell does too
            *self.u, self.p = _mean(blocks[-max(1, len(blocks) // 2):])
            for fan, face, area in self.fans:
                fan.flow = float(np.abs(self.u[fan.axis][face]).mean()) * area
        self._read_fans(0.0)
        self._viscosity()
        self.temp = self.heat_steady()
        through = self._throughput()
        wrong = float(np.abs(self._divergence()).sum() * np.prod(self.d)) / max(through, 1e-30)
        live = self.fluid.sum()
        share = float((self.share > 0.5).sum() / live) if c.turbulent and hasattr(self, "share") else 0.0
        return Result(self.u, self.p * c.density, self.temp, steps, settled, swinging, moving,
                      time.monotonic() - began, share, wrong, self.heat_flows())

    def _throughput(self):
        """m3/s moved: what enters by openings and fans, or what circulates."""
        total = 0.0
        for a in range(3):
            m = np.moveaxis(self.u[a], a, 0)
            area = np.prod(self.d) / self.d[a]
            total += area * (np.maximum(m[0], 0).sum() + np.maximum(-m[-1], 0).sum())
        if total > 0:
            return total
        return max(np.prod(self.d) / self.d[a] * np.abs(self.u[a]).sum() / self.n[a] for a in range(3))

    # ── heat ──

    def _conductances(self):
        """Per axis, W/K between neighbouring cells across each inside face."""
        c = self.case
        k = np.array([*c.k, c.k_fluid])[c.solid]        # -1 picks the fluid's
        rho_cp = c.density * c.cp
        eddy = rho_cp * self.nu_t / PRANDTL_T
        kf = k + np.where(self.fluid, eddy, 0)
        # at a wall: the laminar layer, or the law of the wall's where that is more
        film_extra = np.zeros(self.n)
        if c.turbulent and hasattr(self, "u_plus"):
            pr = c.viscosity * c.cp / c.k_fluid
            ratio = pr / PRANDTL_T
            jay = 9.24 * (ratio ** 0.75 - 1) * (1 + 0.28 * np.exp(-0.007 * ratio))
            plus = np.maximum(self.u_plus, 1e-9)
            film_extra = self.share * rho_cp * self.speed / plus / (PRANDTL_T * np.maximum(
                plus + jay, 1e-3))
        out = []
        for a in range(3):
            d = self.d[a]
            m = lambda x: np.moveaxis(x, a, 0)          # noqa: E731
            f, kk, ff, ex = m(self.fluid), m(k), m(kf), m(film_extra)
            lo, hi = f[:-1], f[1:]
            # half resistances, m2 K/W
            half = d / 2
            plain_lo, plain_hi = half / ff[:-1], half / ff[1:]
            wall_lo = 1 / np.maximum(kk[:-1] / half, ex[:-1])
            wall_hi = 1 / np.maximum(kk[1:] / half, ex[1:])
            r = np.where(lo, np.where(hi, plain_lo, wall_lo), plain_lo) + np.where(
                hi, np.where(lo, plain_hi, wall_hi), plain_hi)
            if c.joints:
                s = m(c.solid)
                for (x, y), extra in c.joints.items():
                    at = ((s[:-1] == x) & (s[1:] == y)) | ((s[:-1] == y) & (s[1:] == x))
                    r = r + np.where(at, extra, 0)
            out.append(np.prod(self.d) / d / r)
        return out, k

    def _heat_matrix(self):
        """(matrix W/K, right side W, rho cp Q on each axis' faces)."""
        c, n = self.case, self.n
        g, k = self._conductances()
        ids = np.arange(np.prod(n)).reshape(n)
        diag, right = np.zeros(n), c.heat.astype(float).copy()
        rows, cols, vals, flux = [], [], [], []
        area = np.prod(self.d) / self.d
        rho_cp = c.density * c.cp
        incoming = {}
        for fan, face, _ in self.fans:
            if fan.boundary:
                incoming.setdefault(fan.axis, []).append((face, fan.temp))
        for a in range(3):
            q = rho_cp * area[a] * self.u[a]
            flux.append(q)
            m = np.moveaxis(q, a, 0)
            i, dg, rt = np.moveaxis(ids, a, 0), np.moveaxis(diag, a, 0), np.moveaxis(right, a, 0)
            into, back = g[a] + np.maximum(m[1:-1], 0), g[a] + np.maximum(-m[1:-1], 0)
            # the upwind share, written so each row's neighbours and its own term balance
            rows += [i[1:].ravel(), i[:-1].ravel()]
            cols += [i[:-1].ravel(), i[1:].ravel()]
            vals += [-into.ravel(), -back.ravel()]
            dg[1:] += into
            dg[:-1] += back
            room = np.full(m.shape, float(c.room))
            for face, temp in incoming.get(a, ()):
                np.moveaxis(room, 0, a)[face] = temp
            low, high = np.maximum(m[0], 0), np.maximum(-m[-1], 0)
            dg[0] += low
            rt[0] += low * room[0]
            dg[-1] += high
            rt[-1] += high * room[-1]
            for end in (0, 1):
                if (a, end) in c.fixed:
                    w = np.moveaxis(k, a, 0)[-end] * area[a] / (self.d[a] / 2)
                    dg[-end] += w
                    rt[-end] += w * c.fixed[a, end]
        size = int(np.prod(n))
        mat = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                            shape=(size, size)) + sp.diags(diag.ravel())
        return mat.tocsr(), right, flux

    def _more(self, temp, flux):
        """The explicit rest of second-order convection of heat, W."""
        out = np.zeros(self.n)
        for a in range(3):
            out -= self._correction(temp, flux[a], a, 1.0)
        return np.where(self.fluid, out, 0.0)

    def heat_steady(self, tries=12):
        mat, right, flux = self._heat_matrix()
        if not self._heat_leaves():
            raise Broken("nothing takes the heat away: no fluid leaves the domain and no side is held "
                         "at a temperature, so there is no steady state")
        solve = self._heat_solver(mat)
        temp = solve(right.ravel(), self.temp.ravel()).reshape(self.n)
        span = float(np.ptp(temp)) + 1e-12
        for i in range(tries - 1):
            new = solve((right + self._more(temp, flux)).ravel(), temp.ravel()).reshape(self.n)
            change = float(np.abs(new - temp).max()) / span
            temp = temp + (1.0 if i < 4 else 0.6) * (new - temp)
            if change < 1e-4:
                break
        return temp

    @staticmethod
    def _heat_solver(mat):
        """x of *mat* x = b, as a function of b and a first guess."""
        size = mat.shape[0]
        d = 1 / np.sqrt(np.maximum(mat.diagonal(), 1e-30))
        scaled = (sp.diags(d) @ mat @ sp.diags(d)).tocsc()
        if size <= DIRECT * 2:
            lu = sla.splu(scaled + 1e-14 * sp.identity(size, format="csc"))
            solve = lambda b, x0: d * lu.solve(d * b)               # noqa: E731
        else:
            ilu = sla.spilu(scaled, drop_tol=1e-4, fill_factor=12)
            rows = scaled.tocsr()

            def solve(b, x0):
                x, there = bicgstab(rows, d * b, x0 / d, ilu.solve, 1e-9, 600)
                if not there:
                    raise Broken("the heat equation did not settle")
                return d * x
        return solve

    def exchange(self, tries=8):
        """What this flow does with ANY temperatures of the bodies, each taken as one
        temperature throughout: (W/K matrix, W each gives the fluid with every body at the
        room's temperature). Body i gives the fluid
        `fixed[i] + sum_j matrix[i, j] (T_j - room)`: off the diagonal is one body standing in
        another's warm air. The flow is held as it is, so not for one that heat drives."""
        c, was = self.case, self.temp
        bodies = range(len(c.k))
        mat, right, flux = self._heat_matrix()
        live = self.fluid.ravel()
        rows = mat[live]
        inner, outer = rows[:, live].tocsr(), rows[:, ~live].tocsr()
        solve = self._heat_solver(inner)

        def given(temps):
            """W each body gives with the bodies held at *temps*."""
            self.temp = np.where(self.fluid, c.room, np.array([*temps, c.room], float)[c.solid])
            held = right.ravel()[live] - outer @ self.temp.ravel()[~live]
            span = max(np.ptp([*temps, c.room]), 1e-9)
            for i in range(tries):
                more = self._more(self.temp, flux).ravel()[live] if i else 0.0
                now = self.temp.ravel()[live]
                new = solve(held + more, now)
                self.temp[self.fluid] = now + (1.0 if i < 5 else 0.6) * (new - now)
                if i and np.abs(new - now).max() < 1e-4 * span:
                    break
            return np.array([self.wall_heat(b)[0] for b in bodies])

        try:
            fixed = given([c.room] * len(c.k))
            matrix = np.array([given([c.room + (b == j) for b in bodies]) - fixed for j in bodies]).T
        finally:
            self.temp = was
        return matrix.reshape(len(c.k), len(c.k)), fixed

    def forces(self, body, about=(0.0, 0.0, 0.0)):
        """What the fluid does to one body: (N by pressure, N by friction, N m of both about
        the point *about*, m from the domain's lowest corner). Buoyancy at rest is not in it."""
        c, n = self.case, self.n
        push, rub, turn = np.zeros(3), np.zeros(3), np.zeros(3)
        mine = c.solid == body
        middle = [0.5 * (np.take(u, range(n[a]), a) + np.take(u, range(1, n[a] + 1), a))
                  for a, u in enumerate(self.u)]
        stick = c.density * self.nu_wall
        for a in range(3):
            area = np.prod(self.d) / self.d[a]
            for step in (1, -1):                    # the fluid lies *step* along the axis
                here = [slice(None)] * 3
                there = [slice(None)] * 3
                here[a], there[a] = (slice(None, -1), slice(1, None))[::step]
                hit = mine[tuple(here)] & self.fluid[tuple(there)]
                at = np.nonzero(hit)
                if not len(at[0]):
                    continue
                solid = [x + (0 if step > 0 or b != a else 1) for b, x in enumerate(at)]
                fluid = [x + (step if b == a else 0) for b, x in enumerate(solid)]
                f = np.zeros((len(at[0]), 3))
                # the last cell's fluid still moves toward the face, and stops there
                f[:, a] = -step * (self.p[tuple(fluid)] + middle[a][tuple(fluid)] ** 2) * c.density * area
                push += f.sum(0)
                for b in range(3):
                    if b != a:
                        f[:, b] = stick[tuple(fluid)] * middle[b][tuple(fluid)] / (self.d[a] / 2) * area
                        rub[b] += f[:, b].sum()
                place = np.array([(x + 0.5 + (0.5 * step if b == a else 0)) * self.d[b]
                                  for b, x in enumerate(solid)]).T - np.asarray(about, float)
                turn += np.cross(place, f).sum(0)
        return push, rub, turn

    def _differ(self, early, late):
        """How far two mean flows are apart in what is asked of them: the largest change of a
        body's hottest rise, or of a fan's flow, as a fraction."""
        c, now, was = self.case, self.u, self.temp
        made = c.heat
        if c.exchanging and not made.any() and (c.solid >= 0).any():
            c.heat = np.where(c.solid >= 0, 1.0 / (c.solid >= 0).sum(), 0.0)
        bodies = [c.solid == b for b in np.unique(c.solid[c.solid >= 0])] if c.heat.any() or c.fixed else []
        got = []
        for u in (early, late):
            self.u = u
            row = [float(np.abs(u[f.axis][face]).mean()) for f, face, _ in self.fans]
            if bodies:
                temp = self.heat_steady(tries=3)
                row += [float(np.abs(temp[mine] - c.room).max()) for mine in bodies]
            got.append(np.array(row))
        self.u, self.temp, c.heat = now, was, made
        if not len(got[0]):
            return 0.0
        return float((np.abs(got[1] - got[0]) / np.maximum(np.abs(got[1]), 1e-9)).max())

    def _heat_leaves(self):
        if self.case.fixed or not self.case.heat.any():
            return True
        return any(np.maximum(-np.moveaxis(self.u[a], a, 0)[0], 0).any()
                   or np.maximum(np.moveaxis(self.u[a], a, 0)[-1], 0).any() for a in range(3))

    def _heat_march(self, dt, fresh):
        """A step of the heat with every cell given the fluid's heat capacity: a false time,
        since only its end counts. The matrix is this step's flow; what preconditions it is
        made again only when *fresh*."""
        mat, right, flux = self._heat_matrix()
        m = self.case.density * self.case.cp * np.prod(self.d) / dt
        a = (mat + m * sp.identity(mat.shape[0], format="csr")).tocsr()
        if fresh:
            self.ilu = sla.spilu(a.tocsc(), drop_tol=1e-3, fill_factor=5)
        b = (right + self._more(self.temp, flux) + m * self.temp).ravel()
        self.temp = bicgstab(a, b, self.temp.ravel(), self.ilu.solve, 1e-6, 60)[0].reshape(self.n)

    def heat_flows(self):
        """W: what the bodies make, what leaves with the fluid, what the held sides take."""
        c = self.case
        rho_cp = c.density * c.cp
        area = np.prod(self.d) / self.d
        carried = held = 0.0
        temps = {}
        for fan, face, _ in self.fans:
            if fan.boundary:
                temps.setdefault(fan.axis, []).append((face, fan.temp))
        out_q = out_qt = in_q = in_qt = 0.0
        for a in range(3):
            q = np.moveaxis(self.u[a], a, 0) * area[a]
            t = np.moveaxis(self.temp, a, 0)
            room = np.full(q.shape, float(c.room))
            for face, temp in temps.get(a, ()):
                np.moveaxis(room, 0, a)[face] = temp
            for flow, here, outside in ((-q[0], t[0], room[0]), (q[-1], t[-1], room[-1])):
                out_q += np.maximum(flow, 0).sum()
                out_qt += (np.maximum(flow, 0) * here).sum()
                in_q += np.maximum(-flow, 0).sum()
                in_qt += (np.maximum(-flow, 0) * outside).sum()
            k = np.array([*c.k, c.k_fluid])[c.solid]
            for end in (0, 1):
                if (a, end) in c.fixed:
                    w = np.moveaxis(k, a, 0)[-end] * area[a] / (self.d[a] / 2)
                    held += (w * (t[-end] - c.fixed[a, end])).sum()
        carried = rho_cp * (out_qt - in_qt)
        return {"made_w": float(c.heat.sum()), "carried_w": float(carried), "held_w": float(held),
                "in_c": float(in_qt / in_q) if in_q > 0 else None,
                "out_c": float(out_qt / out_q) if out_q > 0 else None, "flow_m3_s": float(out_q)}

    def wall_heat(self, body):
        """(W given to the fluid, wetted m2, mean wall deg C over it) of one body."""
        g, _ = self._conductances()
        q = area = warm = 0.0
        for a in range(3):
            s, t = np.moveaxis(self.case.solid, a, 0), np.moveaxis(self.temp, a, 0)
            each = np.prod(self.d) / self.d[a]
            for x, y, tx, ty in ((s[:-1], s[1:], t[:-1], t[1:]), (s[1:], s[:-1], t[1:], t[:-1])):
                at = (x == body) & (y < 0)
                q += (g[a] * (tx - ty))[at].sum()
                area += each * at.sum()
                warm += each * tx[at].sum()
        return float(q), float(area), float(warm / area) if area else None
