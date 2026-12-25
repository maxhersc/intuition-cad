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

import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla
from scipy import ndimage
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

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
#: Where forces are asked for: how little a body's may still have to go, as a share of it.
FORCE_SETTLED = 1e-2
#: Fluid cells up to which the pressure equation is factorised once and for all.
DIRECT = 9_000
#: How many times longer a cell's step may be for its fluid being slow, and after how many looks
#: the steps are set anew by the speeds there are.
SLOWER = 8.0
PACES = (1, 2, 4, 8, 16, 32)
#: Cells swept at a time.
SLAB = 30_000
#: The three velocities are solved side by side from this many cells up.
SIDE_BY_SIDE = 20_000
WORKERS = min(3, max(1, (os.cpu_count() or 2) // 2))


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
    size: tuple                     # dx, dy, dz in m: each a number, or every cell's own width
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
    kept: dict = field(default_factory=dict)    # {body: deg C} bodies held at a temperature
    exchanging: bool = False        # `exchange` will be asked: the mean has settled when it has
    pushing: bool = False           # the bodies' forces are asked: likewise
    moving: list = field(default_factory=list)  # [Moving]
    pushes: list = field(default_factory=list)  # [(spots, m from the lowest corner; N on the fluid at each)]


@dataclass
class Moving:
    """A wall that runs along itself: a road, a belt, a wheel's rim. `where`: a body's number, a
    side (axis, end 0|1), or three arrays saying which faces across each axis. `normal`: per
    axis, (3, faces) unit normals of the true surface: only the speed along it is kept.

    A slanted or round wall is a staircase here, and its speed has a part ACROSS each step's
    faces too. That part is let through them (what goes in comes out elsewhere): with the speed
    along the faces alone the steps would dam the very fluid they drag, and the drag would grow
    without end as the cells shrink."""
    where: object
    velocity: tuple = (0.0, 0.0, 0.0)   # m/s
    spin: tuple = (0.0, 0.0, 0.0)       # rad/s, about
    about: tuple = (0.0, 0.0, 0.0)      # a point, m from the domain's lowest corner
    normal: list | None = None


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


def _mean(blocks):
    return [sum(x) / len(blocks) for x in zip(*blocks)]


def _col(x, axis):
    """A line of numbers standing along *axis* of a 3D array."""
    shape = [1, 1, 1]
    shape[axis] = -1
    return np.reshape(x, shape)


def _pairs(widths, most):
    """Neighbours gathered two by two where the pair is no wider than *most*: the group each
    is in, and the groups' widths."""
    group, out, i = np.empty(len(widths), int), [], 0
    while i < len(widths):
        both = i + 1 < len(widths) and widths[i] + widths[i + 1] <= most
        group[i:i + 1 + both] = len(out)
        out.append(widths[i] + (widths[i + 1] if both else 0.0))
        i += 1 + both
    return group, np.array(out)


class _Aggregates:
    """A preconditioner for the pressure equation: cells gathered two by two by two, each
    level's matrix the sum of the finer one's, damped sweeps between, solved outright at the
    coarsest. Uneven cells are gathered narrowest first, since the narrow ones hold on to each
    other hardest: every level's cells are nearer to cubes than the last's."""

    def __init__(self, a, widths, where):
        self.levels = []
        index = np.stack(np.unravel_index(where, [len(w) for w in widths]), 1)
        most = 1.5 * min(w.min() for w in widths)
        while a.shape[0] > 1500:
            most *= 2
            groups, widths = zip(*(_pairs(w, most) for w in widths))
            index = np.stack([g[i] for g, i in zip(groups, index.T)], 1)
            shape = [len(w) for w in widths]
            _, group = np.unique(np.ravel_multi_index(index.T, shape), return_inverse=True)
            if group.max() + 1 > 0.9 * len(group):
                continue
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
        self.pool = None
        #: Along each axis: the cells' widths, and how far apart are the two points either side
        #: of each face (cells' centres; at the domain's ends, a centre and the side).
        self.w = [np.full(m, float(s)) if np.ndim(s) == 0 else np.asarray(s, float)
                  for m, s in zip(n, case.size)]
        self.gap = [np.concatenate([w[:1] / 2, (w[:-1] + w[1:]) / 2, w[-1:] / 2]) for w in self.w]
        self.edges = [np.concatenate([[0.0], np.cumsum(w)]) for w in self.w]
        self.mid = [(e[:-1] + e[1:]) / 2 for e in self.edges]
        self.d = np.array([w.min() for w in self.w])        # the least; all of them where even
        self.even = all(np.ptp(w) < 1e-9 * w.min() for w in self.w)
        self.area = [_col(self.w[(a + 1) % 3], (a + 1) % 3) * _col(self.w[(a + 2) % 3], (a + 2) % 3)
                     for a in range(3)]                     # of the faces along each axis
        self.vol = self.area[0] * _col(self.w[0], 0)
        self.each = float(self.vol.mean())
        self.least = np.minimum(np.minimum(_col(self.w[0], 0), _col(self.w[1], 1)), _col(self.w[2], 2))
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
            self.fans.append((fan, face, float(self._areas(a, face).sum())))
        self.kind = kind
        self.wall = kind == WALL
        self._neighbours()
        self._moving_walls()
        self._pushers()
        self.p = np.zeros(n)
        self.temp = np.full(n, float(case.room))
        if case.turbulent:
            self._distances()
        else:
            self._passages()
        self._own_pace(not self.even and case.expansion <= 0)
        self._drive()
        self.nu_t = np.zeros(n)
        self.swung = False                      # found never to stand still
        self.unsteady = {}                      # {body: N along each axis its mean force still moved}
        self.nu_wall = np.full(n, self.nu)
        self.shear = None

    # ── geometry ──

    def _areas(self, a, face):
        """m2 of each of the *face*s (three index arrays) along axis *a*."""
        b, c = (x for x in range(3) if x != a)
        return self.w[b][face[b]] * self.w[c][face[c]]

    def _neighbours(self):
        """Along each axis: the faces with fluid either side, and how many walls each cell has."""
        self.join, self.touch = [], []
        for a in range(3):
            kind = np.moveaxis(self.kind, a, 0)[:, 1:-1, 1:-1]
            wall = kind == WALL
            self.join.append(np.moveaxis((kind[:-1] == FLUID) & (kind[1:] == FLUID), 0, a).copy())
            self.touch.append(np.moveaxis(wall[:-2].astype(np.int8) + wall[2:], 0, a).copy())

    def _moving_walls(self):
        """`slide[t][b]`: how fast the wall at each face across axis *t* runs along axis *b*;
        `pull[t][b]`: the two walls' of each cell, added. None where no wall moves."""
        self.slide = self.pull = self.carried = None
        self.fastest_wall = 0.0
        if not self.case.moving:
            return
        self.slide = [[None] * 3 for _ in range(3)]
        self.pull = [[None] * 3 for _ in range(3)]
        seen, total = np.zeros((3, *[m + 2 for m in self.n])), np.zeros((3, *[m + 2 for m in self.n]))
        for t in range(3):
            here = np.moveaxis(self.kind, t, 0)[:, 1:-1, 1:-1]
            meets = [np.moveaxis((here[:-1] == x) & (here[1:] == y), 0, t)
                     for x, y in ((WALL, FLUID), (FLUID, WALL))]
            at = [_col(self.edges[x] if x == t else self.mid[x], x) for x in range(3)]
            slide = [np.zeros([m + (x == t) for x, m in enumerate(self.n)]) for _ in range(3)]
            for wall in self.case.moving:
                mine = self._faces_of(wall.where, t, meets)
                if not mine.any():
                    continue
                arm = [at[x] - wall.about[x] for x in range(3)]
                speed = [np.broadcast_to(wall.velocity[b] + wall.spin[(b + 1) % 3] * arm[(b + 2) % 3]
                                         - wall.spin[(b + 2) % 3] * arm[(b + 1) % 3], mine.shape)
                         for b in range(3)]
                if wall.normal is not None:
                    across = sum(v * m for v, m in zip(speed, wall.normal[t]))
                    speed = [v - across * m for v, m in zip(speed, wall.normal[t])]
                for b in range(3):
                    if b != t or not isinstance(wall.where, tuple):
                        slide[b] = np.where(mine, speed[b], slide[b])
            for b in range(3):
                self.fastest_wall = max(self.fastest_wall, float(np.abs(slide[b]).max()))
                self.slide[t][b] = slide[b]
                if b != t:
                    s = np.moveaxis(slide[b], t, 0)
                    self.pull[t][b] = np.moveaxis(s[:-1] + s[1:], 0, t).copy()
                # what each wall cell runs at, for the fluid nearest it
                for side, solid in enumerate((slice(None, -1), slice(1, None))):
                    put = [slice(1, -1)] * 3
                    put[t] = solid
                    seen[b][tuple(put)] += meets[side]
                    total[b][tuple(put)] += np.where(meets[side], slide[b], 0)
        self.carried = total / np.maximum(seen, 1)
        self._through_walls()

    def _through_walls(self):
        """The part of moving walls' speed that is across the cells' faces, put on those faces,
        with nothing gained or lost over all of them; and the walls' speed inside the walls,
        for the fluid beside them to be mixed with."""
        net = whole = 0.0
        for t in range(3):
            v = np.moveaxis(self.slide[t][t] * self.area[t], t, 0)
            open_ = np.moveaxis(self.fluid, t, 0)
            into = v[1:-1] * (open_[1:].astype(float) - open_[:-1])
            net, whole = net + into.sum(), whole + np.abs(into).sum()
        for t in range(3):
            c = np.moveaxis(self.carried[t], t, 0)[1:-1, 1:-1, 1:-1]
            wall = np.moveaxis(~self.fluid, t, 0)
            u = np.moveaxis(self.u[t], t, 0)
            u[1:-1] = np.where(wall[:-1] & wall[1:], 0.5 * (c[:-1] + c[1:]), u[1:-1])
            if whole > 0:
                v = np.moveaxis(self.slide[t][t], t, 0)
                sign = np.where(wall[:-1], 1.0, -1.0) * np.sign(v[1:-1])    # + where it enters the fluid
                v[1:-1] *= 1 - sign * net / whole
                u[1:-1] = np.where(wall[:-1] != wall[1:], v[1:-1], u[1:-1])

    def _round(self, spots):
        """The eight cell centres round each spot: (their indices (8, 3, spots), how much of a
        straight line's value at the spot each has (8, spots)). Past the outermost centres, theirs."""
        at, near = [], []
        for a in range(3):
            i = np.clip(np.searchsorted(self.mid[a], spots[:, a]) - 1, 0, max(self.n[a] - 2, 0))
            j = np.minimum(i + 1, self.n[a] - 1)
            gap = np.where(j > i, self.mid[a][j] - self.mid[a][i], 1.0)
            t = np.clip((spots[:, a] - self.mid[a][i]) / gap, 0, 1)
            at.append((i, j))
            near.append((1 - t, t))
        corners = [(p, q, r) for p in (0, 1) for q in (0, 1) for r in (0, 1)]
        return (np.array([[at[a][c[a]] for a in range(3)] for c in corners]),
                np.array([near[0][p] * near[1][q] * near[2][r] for p, q, r in corners]))

    def _pushers(self):
        """`thrust[a]`: what `Case.pushes` speed the fluid up by at each face across axis *a*, m/s2.
        Each spot's force goes to the cells round it as `_round` shares them, which keeps its moment
        too, and each cell's to its two faces."""
        self.thrust, self.pushed, self.fastest_push = None, [], 0.0
        if not self.case.pushes:
            return
        self.thrust = [np.zeros(u.shape) for u in self.u]
        for spots, force in self.case.pushes:
            inside = ((spots >= 0) & (spots <= [e[-1] for e in self.edges])).all(1)
            where, share = self._round(spots)
            share = share * self.fluid[where[:, 0], where[:, 1], where[:, 2]] * inside
            whole = share.sum(0)
            share = share / np.where(whole > 1e-12, whole, 1)
            put, turn = np.zeros(3), np.zeros(3)
            for a in range(3):
                cells = np.zeros(self.n)
                np.add.at(cells, tuple(where[:, b].ravel() for b in range(3)), (share * force[:, a]).ravel())
                c, live = np.moveaxis(cells, a, 0), np.moveaxis(self.active[a], a, 0)
                low, high = live[:-1].astype(float), live[1:].astype(float)
                sides = np.maximum(low + high, 1)
                on = np.zeros(live.shape)
                on[:-1] += c * low / sides
                on[1:] += c * high / sides
                on = np.moveaxis(on, 0, a)
                self.thrust[a] += on / (self.case.density * self.area[a] * _col(self.gap[a], a))
                put[a] = on.sum()
                at = [_col(self.edges[x] if x == a else self.mid[x], x) for x in range(3)]
                b, d = (a + 1) % 3, (a + 2) % 3
                turn[b] += (at[d] * on).sum()
                turn[d] -= (at[b] * on).sum()
            size = float(np.linalg.norm(force, axis=1).sum())
            self.pushed.append((put, turn, float(np.linalg.norm(put - force.sum(0))) / max(size, 1e-300)))
            # what a push over that much of the plane would drive from rest, for the first steps
            across = np.ptp(spots, axis=0)
            wide = max(np.sort(across)[1] * np.sort(across)[2] * 0.7, self.d.min() ** 2)
            self.fastest_push = max(self.fastest_push, float(np.sqrt(2 * size / wide / self.case.density)))

    def pushed_by(self, i):
        """What the *i*-th of `Case.pushes` put on the fluid: (N, N m about the point its spots are
        evenly round, the share of it that found no fluid)."""
        put, turn, lost = self.pushed[i]
        return put, turn - np.cross(self.case.pushes[i][0].mean(0), put), lost

    def speed_at(self, spots):
        """The velocity (m/s) at each of *spots*, between the cells' centres."""
        where, share = self._round(spots)
        return np.stack([(m[where[:, 0], where[:, 1], where[:, 2]] * share).sum(0) for m in self._centred()], 1)

    def _faces_of(self, where, t, meets):
        """The wall's faces across axis *t* that `Moving.where` names."""
        out = np.zeros(meets[0].shape, bool)
        if isinstance(where, tuple):
            axis, end = where
            if axis == t:
                at = [slice(None)] * 3
                at[t] = -1 if end else 0
                out[tuple(at)] = meets[end][tuple(at)]
            return out
        if isinstance(where, list):
            return where[t] & (meets[0] | meets[1])
        mine = np.moveaxis(np.pad(self.case.solid == where, [(int(x == t),) * 2 for x in range(3)]), t, 0)
        return np.moveaxis(mine[:-1], 0, t) & meets[0] | np.moveaxis(mine[1:], 0, t) & meets[1]

    def _nearest(self, solid):
        """Of the padded cells *solid*, the nearest to each cell's centre: (m to its box, its
        index along each axis)."""
        if self.even:
            near = ndimage.distance_transform_edt(~solid, sampling=self.d, return_distances=False,
                                                  return_indices=True)
            # to the nearest solid cell's face, not its centre
            gaps = [np.maximum(np.abs(near[a] - i) - 0.5, 0) * self.d[a]
                    for a, i in enumerate(np.indices(solid.shape))]
            inner = (slice(1, -1),) * 3
            return np.sqrt(sum(g ** 2 for g in gaps))[inner], [x[inner] for x in near]
        # squared distances add along the axes, so each axis is searched by itself
        best, near = np.where(solid, 0.0, np.inf).astype(np.float32), []
        for a in range(3):
            pad = [1.0, 1.0]        # the sides are planes: a cell outside them has any depth
            low = np.concatenate([[-pad[0]], self.edges[a]])
            high = np.concatenate([self.edges[a], [self.edges[a][-1] + pad[1]]])
            line = np.moveaxis(best, a, 0)
            got = np.empty((self.n[a], *line.shape[1:]), np.float32)
            which = np.empty(got.shape, np.int32)
            for i, x in enumerate(self.mid[a]):
                off = np.maximum(np.maximum(low - x, x - high), 0).astype(np.float32) ** 2
                tried = line + off[:, None, None]
                which[i] = tried.argmin(0)
                got[i] = np.take_along_axis(tried, which[i][None], 0)[0]
            near = [np.take_along_axis(np.moveaxis(x, a, 0), which, 0) for x in near]
            near = [np.moveaxis(x, 0, a) for x in (*near, which)]
            best = np.moveaxis(got, 0, a)
        return np.sqrt(best.astype(float)), near

    def _distances(self):
        """Each fluid cell's distance to the nearest wall, its passage's half width, and
        where in it the core is."""
        solid = np.pad(~self.fluid, 1, constant_values=False) | self.wall
        if solid.any():
            far, near = self._nearest(solid)
            far = np.maximum(far, 0.5 * self.least)
            if self.carried is not None:
                self.carried = [c[tuple(near)] for c in self.carried]
        else:
            far = np.full(self.n, 1e3)
        self.far = np.where(self.fluid, far, 0.0)
        self.half = self.far.copy()
        self.core = np.arange(self.far.size).reshape(self.n)
        top = float(self.far.max())
        least = self.d.min()
        levels = np.unique(np.clip(np.geomspace(0.5 * least, max(top, 1e-12), 14), 0, top))
        if not self.even:
            spots = np.stack([np.broadcast_to(_col(m, a), self.n).ravel() for a, m in enumerate(self.mid)], 1)
        for r in levels:
            inside = self.far >= r * (1 - 1e-9)
            if self.even:
                away, near = ndimage.distance_transform_edt(~inside, sampling=self.d, return_indices=True)
                mine = self.fluid & (away <= r + least) & (self.half <= r)
                core = np.ravel_multi_index([x[mine] for x in near], self.n)
            else:
                have, ask = np.flatnonzero(inside), np.flatnonzero(self.fluid & (self.half <= r))
                away, at = cKDTree(spots[have]).query(spots[ask], workers=WORKERS,
                                                      distance_upper_bound=r + self.least.max())
                keep = away <= r + self.least.ravel()[ask]
                mine, core = np.unravel_index(ask[keep], self.n), have[at[keep]]
            self.half[mine] = np.maximum(self.half[mine], r)
            self.core[mine] = core

    def _passages(self):
        """With no turbulence asked for, only how narrow the passages are is wanted: per cell,
        half the least run of open cells through it (as far as a cell or two matters)."""
        run = np.full(self.n, np.inf)
        for a in range(3):
            if self.n[a] < 2:
                continue
            open_ = np.moveaxis(self.fluid, a, 0)
            wall = np.moveaxis(self.kind, a, 0)[:, 1:-1, 1:-1] == WALL
            w = self.w[a][:, None, None]
            up, down = np.zeros(open_.shape), np.zeros(open_.shape)
            for i in range(self.n[a]):
                before = up[i - 1] if i else np.where(wall[0], 0, np.inf)
                up[i] = np.where(open_[i], before + w[i], 0)
            for i in reversed(range(self.n[a])):
                after = down[i + 1] if i + 1 < self.n[a] else np.where(wall[-1], 0, np.inf)
                down[i] = np.where(open_[i], after + w[i], 0)
            run = np.minimum(run, np.moveaxis(up + down - w, 0, a))
        self.half = np.where(self.fluid, run / 2, 0.0)

    def _own_pace(self, own):
        """Whether each cell steps in time by its own size. The state a flow settles to does not
        know how it was reached, so wide cells need not wait for the narrowest one's step. A flow
        that never settles has a mean over TIME, and then all cells must keep the same one."""
        self.paced = own
        self.pace = [1.0] * 3
        if own:
            cell = np.broadcast_to(self.least / self.d.min(), self.n)
            fast = self.speed_scale()
            if fast > 1e-9:             # and by its own speed, once there is one, so that a slow eddy
                speed = np.sqrt(sum(m ** 2 for m in self._centred()))       # need not wait either
                cell = cell / np.maximum(ndimage.maximum_filter(speed, 3) / fast, 1 / SLOWER)
            for a in range(3):
                m = np.moveaxis(cell, a, 0)
                self.pace[a] = np.moveaxis(np.concatenate(
                    [m[:1], np.minimum(m[:-1], m[1:]), m[-1:]]), 0, a).copy()
        self._pressure_matrix()

    def _pressure_matrix(self):
        ids = np.full(self.n, -1)
        self.cells = np.flatnonzero(self.fluid.ravel())
        ids.ravel()[self.cells] = np.arange(len(self.cells))
        rows, cols, vals = [], [], []
        diag = np.zeros(self.n)
        # each cell's balance times its volume over the mean one, so that it stays symmetrical
        self.gain = []
        for a in range(3):
            w = np.moveaxis(self.area[a] / _col(self.gap[a], a) / self.each * self.pace[a], a, 0)
            act = np.moveaxis(self.active[a], a, 0)[1:-1]
            m = np.moveaxis(ids, a, 0)
            i, j = m[:-1][act], m[1:][act]
            rows += [i, j]
            cols += [j, i]
            vals += [-np.broadcast_to(w[1:-1], act.shape)[act]] * 2
            dm = np.moveaxis(diag, a, 0)
            dm[:-1] += w[1:-1] * act
            dm[1:] += w[1:-1] * act
            opened = np.moveaxis(self.open[a], a, 0)
            self.gain.append((w[0] * opened[0], w[-1] * opened[-1]))
            dm[0] += self.gain[a][0]
            dm[-1] += self.gain[a][1]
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
        if nc <= DIRECT:
            lu = sla.splu(a.tocsc())
            self.solve_p = lambda b, x0: lu.solve(b)
        else:
            m = _Aggregates(a, self.w, self.cells)

            def solve(b, x0):
                return pcg(a, b, x0, m, 2e-3, 60)[0]
            self.solve_p = solve

    def _drive(self):
        for fan, face, area in self.fans:
            self.u[fan.axis][face] = fan.sign * fan.flow / area
        if self.fans and not hasattr(self, "phi"):
            net = (self._divergence() * self.vol).ravel()[self.cells]
            scale = max(abs(f.flow) for f, _, _ in self.fans)
            for r in np.flatnonzero(self.closed):
                if abs(net[self.region == r].sum()) > 1e-6 * scale:
                    raise Broken("a fan drives fluid into (or out of) a space with no other opening: "
                                 "it needs somewhere to leave (or come from), give an `openings` entry")

    def _divergence(self):
        out = np.zeros(self.n)
        for a in range(3):
            out += np.diff(self.u[a], axis=a) / _col(self.w[a], a)
        return np.where(self.fluid, out, 0.0)

    # ── the momentum balances ──

    def _centred(self):
        """The velocity at the cells' centres, along each axis."""
        out = []
        for a, u in enumerate(self.u):
            m = np.moveaxis(u, a, 0)
            out.append(np.moveaxis(0.5 * (m[:-1] + m[1:]), 0, a))
        return out

    def _viscosity(self):
        if not self.case.turbulent:
            return
        middle = self._centred()
        if self.carried is not None:            # what a wall feels is the speed past IT
            middle = [m - c for m, c in zip(middle, self.carried)]
        speed = np.sqrt(sum(m ** 2 for m in middle))
        re = speed.ravel()[self.core] / 1.5 * 4 * self.half / self.nu
        share = np.clip((re - 2300) / 1700, 0, 1) * self.fluid
        near = speed * self.far / self.nu
        plus, slope = law(near)
        # the law is a wall's alone, with the same shear all the way out. In a passage the shear
        # falls to nothing at the core, and the eddies with it: k y u* (1 - y / half width), down
        # to the 0.07 (half width) u* a channel's middle is measured to have
        damp = np.maximum(1 - self.far / np.maximum(self.half, 1e-12), 0.17)
        self.nu_t = 0.7 * self.nu_t + 0.3 * share * self.nu * (slope - 1) * damp
        wall = np.where(plus > 1e-9, near / np.maximum(plus, 1e-9) ** 2, 1.0)
        self.nu_wall = self.nu * (1 + share * (np.maximum(wall, 1) - 1))
        self.u_plus, self.speed, self.share = plus, speed, share

    @staticmethod
    def _lean(f, gap, half):
        """How far *f* (points along the first axis, *gap* apart) climbs over *half* a cell from
        each point, by van Leer's limited slope: nothing at an end or where it turns."""
        slope = np.diff(f, axis=0) / gap
        a, b = slope[:-1], slope[1:]
        out, both = np.zeros_like(f), a * b
        np.divide(2 * both, a + b, out=out[1:-1], where=both > 0)
        out *= half
        return out

    def _correction(self, f, flux, axis, t=None):
        """The explicit rest of second-order convection of *f*, at the cells' centres along
        *axis*: what it adds to what leaves each cell. *flux* is on the n + 1 faces. *t*: the
        domain's axis, where the arrays are turned."""
        f, q, t = np.moveaxis(f, axis, 0), np.moveaxis(flux, axis, 0)[1:-1], axis if t is None else t
        out = np.zeros_like(f)
        if len(f) > 2:
            lean = self._lean(f, _col(self.gap[t][1:-1], 0), _col(self.w[t] / 2, 0))
            extra = np.where(q > 0, q * lean[:-1], -q * lean[1:])
            out[:-1] += extra
            out[1:] -= extra
        return np.moveaxis(out, 0, axis)

    def _stresses(self):
        """Along each axis: what one cell drags the next with (1/s, before the width of the cell
        that is dragged), and each cell's walls (1/s)."""
        if self.shear is not None and not self.case.turbulent:
            return
        nu, self.shear, self.grip = self.nu + self.nu_t, [], []
        for t in range(3):
            m, w = np.moveaxis(nu, t, 0), _col(self.w[t], 0)
            out = np.zeros([k + (x == t) for x, k in enumerate(self.n)])
            np.moveaxis(out, t, 0)[1:-1] = (
                (m[:-1] * w[1:] + m[1:] * w[:-1]) / (w[1:] + w[:-1]) / _col(self.gap[t][1:-1], 0))
            self.shear.append(out * self.join[t])
            self.grip.append(2 * self.nu_wall / _col(self.w[t], t) ** 2)

    def _momentum(self, a, dt):
        """The new velocity along axis *a* before the pressure has its say."""
        if self.n[a] < 2:
            return self.u[a].copy()
        order = (a, *(x for x in range(3) if x != a))
        mv = lambda x: np.transpose(x, order)       # noqa: E731
        u = mv(self.u[a])
        old = u[1:-1]                               # the faces between two cells
        w0, g0 = _col(self.w[a], 0), _col(self.gap[a][1:-1], 0)
        # its balance reaches from one cell's centre to the next's: half of each
        part = (w0[:-1] / (2 * g0), w0[1:] / (2 * g0))

        def both(x):
            return part[0] * x[:-1] + part[1] * x[1:]

        # along its own axis: the faces of its balance are the cells' centres
        q = 0.5 * (u[:-1] + u[1:])
        dif = mv(self.nu + self.nu_t) / w0
        coef = [(dif[1:] + np.maximum(-q[1:], 0)) / g0, (dif[:-1] + np.maximum(q[:-1], 0)) / g0]
        lean = np.zeros_like(u)
        if len(u) > 2:
            lean = self._lean(u, w0, 1.0)
        extra = np.where(q > 0, q * lean[:-1], -q * lean[1:]) * (w0 / 2)
        rest = -np.diff(extra, axis=0) / g0
        total = coef[0] + coef[1]
        for axis, t in enumerate(order[1:], 1):
            wide = _col(self.w[t], axis)
            q = both(mv(self.u[t]))                 # on the edges either side, (n0-1, m+1, .)
            drag = both(mv(self.shear[t]))
            low = tuple(slice(None, -1) if x == axis else slice(None) for x in range(3))
            high = tuple(slice(1, None) if x == axis else slice(None) for x in range(3))
            coef.append((drag[high] + np.maximum(-q[high], 0)) / wide)
            coef.append((drag[low] + np.maximum(q[low], 0)) / wide)
            grip = mv(self.grip[t])
            total += coef[-2]
            total += coef[-1]
            total += both(grip * mv(self.touch[t]))
            if self.pull is not None:
                rest += both(grip * mv(self.pull[t][a]))
            rest -= self._correction(old, q, axis, t) / wide
        rest -= np.diff(mv(self.p), axis=0) / g0
        if self.thrust is not None:
            rest += mv(self.thrust[a])[1:-1]
        if self.case.expansion and self.case.gravity[a]:
            warm = mv(self.temp) - self.case.room
            rest -= self.case.gravity[a] * self.case.expansion * (
                warm[1:] * w0[:-1] + warm[:-1] * w0[1:]) / (2 * g0)
        if self.case.loss is not None:
            total += 0.5 * both(np.transpose(self.case.loss[..., a], order)) * np.abs(old)
        live = mv(self.active[a])[1:-1]
        if self.paced:
            dt = dt * mv(self.pace[a])[1:-1]
        top = live / (total + 1 / dt)
        fixed = (rest + old / dt) * top + np.where(live, 0, old)
        for c in coef:
            c *= top
        return self._sweep(a, [np.transpose(c, np.argsort(order)) for c in coef],
                           np.transpose(fixed, np.argsort(order)), order)

    def _sweep(self, a, coef, fixed, order):
        """The momentum balances' sweeps, each cell from its six neighbours of the sweep before.
        In slabs small enough to stay in the processor's cache: the sums are the same, and most
        of the time was the memory's."""
        old = np.zeros([m + (1 if x == a else 2) for x, m in enumerate(self.n)])
        mid = slice(1, -1)
        whole = tuple(slice(None) if x == a else mid for x in range(3))
        old[whole] = self.u[a]
        new = old.copy()
        beside = []
        for x in order:
            for at in (slice(2, None), slice(None, -2)):
                beside.append(tuple(at if y == x else mid for y in range(3)))
        thick = max(1, int(SLAB * len(fixed) / fixed.size))
        slabs = [slice(i, i + thick) for i in range(0, len(fixed), thick)]
        got, some = (np.empty((min(thick, len(fixed)), *fixed.shape[1:])) for _ in range(2))
        for _ in range(SWEEPS):
            views, inner = [old[b] for b in beside], new[mid, mid, mid]
            for s in slabs:
                total = got[:len(fixed[s])]
                piece = some[:len(total)]
                total[...] = fixed[s]
                for c, x in zip(coef, views):
                    np.multiply(c[s], x[s], out=piece)
                    total += piece
                inner[s] = total
            old, new = new, old
        return old[whole].copy()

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
        gap = self.gap[a]
        old, u, p = (np.moveaxis(x, a, 0) for x in (self.u[a], new, self.p))
        live = np.moveaxis(self.active[a], a, 0)
        steps = np.moveaxis(np.broadcast_to(dt * self.pace[a], self.u[a].shape), a, 0)
        for end, inner, cell, beyond, sign in ((0, 1, 0, 1, 1), (-1, -2, -1, -2, -1)):
            push = np.where(live[inner], (u[inner] - old[inner]) / steps[inner]
                            + sign * (p[beyond] - p[cell]) / gap[inner], 0)
            room = outside[0 if end == 0 else 1]
            slope = sign * (p[cell] - room) / gap[end]
            u[end] = np.where(o[end], old[end] + steps[end] * (push - slope), u[end])

    def step(self, dt):
        self._viscosity()
        self._stresses()
        now = self._openings()
        before = getattr(self, "at_open", None) or [(np.zeros_like(x), np.zeros_like(y)) for x, y in now]
        if self.fluid.size < SIDE_BY_SIDE or WORKERS < 2:
            fresh = [self._momentum(a, dt) for a in range(3)]
        else:                                   # each reads the last step alone, so in any order
            if self.pool is None:
                self.pool = ThreadPoolExecutor(WORKERS)
            fresh = list(self.pool.map(self._momentum, range(3), [dt] * 3))
        for a in range(3):
            self._through_openings(a, fresh[a], before[a], dt)
        self.u = fresh
        now = [(b0 + 0.3 * (x - b0), b1 + 0.3 * (y - b1)) for (x, y), (b0, b1) in zip(now, before)]
        b = self._divergence() * (-self.vol / self.each / dt)
        for a in range(3):
            m = np.moveaxis(b, a, 0)
            m[0] += self.gain[a][0] * (now[a][0] - before[a][0])
            m[-1] += self.gain[a][1] * (now[a][1] - before[a][1])
        phi = np.zeros(self.n)
        got = self.solve_p(b.ravel()[self.cells], None)
        phi.ravel()[self.cells] = got
        self.phi = phi
        for a in range(3):
            u, f = np.moveaxis(self.u[a], a, 0), np.moveaxis(phi, a, 0)
            act, o = np.moveaxis(self.active[a], a, 0), np.moveaxis(self.open[a], a, 0)
            gap = self.gap[a]
            steps = np.moveaxis(np.broadcast_to(dt * self.pace[a], self.u[a].shape), a, 0)
            u[1:-1] -= steps[1:-1] * act[1:-1] * np.diff(f, axis=0) / _col(gap[1:-1], 0)
            u[0] -= steps[0] * o[0] * (f[0] - (now[a][0] - before[a][0])) / gap[0]
            u[-1] -= steps[-1] * o[-1] * ((now[a][1] - before[a][1]) - f[-1]) / gap[-1]
        self.p += phi
        self.at_open = now

    def begin(self, other):
        """Start from another solver's flow of the same domain, read between its cells. It is
        only a start: what the march settles to does not know where it began."""
        def between(x, was, now):
            for a in range(3):
                at = np.clip(np.searchsorted(was[a], now[a]) - 1, 0, max(len(was[a]) - 2, 0))
                if len(was[a]) < 2:
                    x = np.take(x, at, a)
                    continue
                t = np.clip((now[a] - was[a][at]) / (was[a][at + 1] - was[a][at]), 0, 1)
                t = _col(t, a)
                x = np.take(x, at, a) * (1 - t) + np.take(x, at + 1, a) * t
            return x

        for a in range(3):
            spots = [[s.edges[x] if x == a else s.mid[x] for x in range(3)] for s in (other, self)]
            got = between(other.u[a], *spots)
            self.u[a] = np.where(self.active[a] | self.open[a], got, self.u[a])
        self.p = np.where(self.fluid, between(other.p, other.mid, self.mid), 0.0)
        self.nu_t = np.where(self.fluid, between(other.nu_t, other.mid, self.mid), 0.0)
        self.temp = between(other.temp, other.mid, self.mid)
        self.at_open = self._openings()
        for (fan, _, _), (was, _, _) in zip(self.fans, other.fans):
            if fan.curve is not None:
                fan.flow = was.flow
        self._drive()
        if other.swung:                 # then this one will too: time as it is, from the start
            self._own_pace(False)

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
            each = self._areas(a, face) / area
            pa = (self.p[tuple(after)] * each).sum() if (after[a] < n).all() and (after[a] >= 0).all() else 0.0
            pb = (self.p[tuple(before)] * each).sum() if (before[a] < n).all() and (
                before[a] >= 0).all() else 0.0
            fan.rise = float(pa - pb) * self.case.density
            if fan.curve is not None:
                fan.flow += relax * (fan.curve(fan.rise) - fan.flow)
        self._drive()

    def _again(self):
        """Back to rest, with the same step for every cell from here on."""
        self.u = [np.zeros(u.shape) for u in self.u]
        self._moving_walls()
        self.p, self.nu_t, self.at_open = np.zeros(self.n), np.zeros(self.n), None
        self._own_pace(False)
        self._drive()

    def speed_scale(self):
        return max(max(float(np.abs(u).max()) for u in self.u), 1e-9)

    def _hurry(self):
        """Cells crossed a second, at the most: the speed there over the cell's least width."""
        if self.even or self.paced:             # where each has its own step, that sees to it
            return max(self.speed_scale(), self.fastest_wall, self.fastest_push) / self.d.min()
        out = max(1e-9, self.fastest_wall, self.fastest_push) / self.d.min()
        for a in range(3):
            u, least = np.abs(np.moveaxis(self.u[a], a, 0)), np.moveaxis(self.least, a, 0)
            out = max(out, float((u[1:] / least).max()), float((u[:-1] / least).max()))
        return out

    def run(self, deadline=None, progress=None, max_steps=None):
        try:
            return self._run(deadline, progress, max_steps)
        finally:
            if self.pool is not None:
                self.pool.shutdown()
                self.pool = None

    def _run(self, deadline, progress, max_steps):
        began = time.monotonic()
        c = self.case
        warm = c.expansion > 0
        curved = any(f.curve is not None for f in c.fans)
        moving, steps, settled, marks = np.inf, 0, False, []
        swinging, blocks, total, passed, pushed, crept = False, [], None, 0.0, None, np.inf
        long = max(w.sum() for w in self.w)
        # each velocity's share of the space, for the mean speed
        spread = [[(self.gap[x] if x == a else self.w[x]) / self.w[x].sum() for x in range(3)]
                  for a in range(3)]
        if warm:
            # how fast heat alone could drive it, for the first steps
            if c.fixed or c.kept:
                top = max(max(abs(t - c.room) for t in [*c.fixed.values(), *c.kept.values()]), 1e-3)
            else:
                top = 30.0
                if not any(o.any() for o in self.open):
                    raise Broken("nothing takes the heat away: there is no opening and no side is held "
                                 "at a temperature, so there is no steady state")
            limit = max(1e-6, float(np.sqrt(G * c.expansion * min(top, 100) * long)))
        while steps < (max_steps or MAX_STEPS):
            hurry = self._hurry()
            if warm:
                hurry = max(hurry, 0.3 * limit / self.d.min())
            dt = STRIDE / hurry
            if warm:                    # and warm layers bob no faster than a step can follow
                tall = max(w.sum() for w, g in zip(self.w, c.gravity) if g)
                span = max(float(np.ptp(self.temp)), 1e-3)
                dt = min(dt, 0.4 / np.sqrt(G * c.expansion * span / tall))
            self.step(dt)
            steps += 1
            if warm:
                self._heat_march(dt, fresh=steps % 20 == 1)
            if curved and steps % 5 == 0:
                self._read_fans(0.25)
            if not np.isfinite(self.p).all() or self.speed_scale() > 1e4:
                if self.paced:          # where two open sides meet, cells each at their own pace can
                    self._again()       # feed each other: from rest, then, with one step for all
                    blocks, marks, total, pushed, passed = [], [], None, None, 0.0
                    continue
                raise Broken("the flow ran away: give a smaller `cell_mm`")
            passed += dt * sum(float(np.einsum("i,j,k,ijk->", *s, np.abs(u) * f, optimize=True))
                               for s, u, f in zip(spread, self.u, self.pace)) / long
            now = [*self.u, self.p]
            if total is None:
                total = [x.copy() for x in now]
            else:
                for x, y in zip(total, now):
                    x += y
            if steps % WINDOW == 0:
                # kept for their mean alone, so in single precision: they were half the memory
                blocks.append([(x / WINDOW).astype(np.float32) for x in total])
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
                if c.pushing:           # a body's force may still creep where the flow at large rests
                    was, pushed = pushed, self._pushes()
                    before, crept = crept, np.inf if was is None else self._apart(was, pushed)
                    # each look's change being a share of the last one's, all that is still to come
                    share = crept / before if before and np.isfinite(before) else 1.0
                    ahead = crept * share / (1 - share) if share < 0.98 else 50 * crept
                    if not (np.isfinite(crept) and max(crept, ahead) < FORCE_SETTLED):
                        moving = max(moving, min(crept, 1.0), SETTLED)
                if moving < SETTLED:
                    settled = True
                    break
                if self.paced and len(blocks) in PACES:
                    self._own_pace(True)
                # the last quarter against the one before it
                quarter = len(blocks) // 4
                if not warm and quarter >= 2 and passed > PASSES and len(blocks) % 4 == 0:
                    late, early = (_mean(blocks[-quarter:]), _mean(blocks[-2 * quarter:-quarter]))
                    apart = float(np.sqrt(sum(((x - y) ** 2).sum() for x, y in zip(late[:3], early)))
                                  / u_rms)
                    if apart < MEAN_SETTLED and self.paced:
                        # it swings, so its mean is wanted, and that is over time
                        self._own_pace(False)
                        self.swung = True
                        blocks, marks, pushed, passed = [], [], None, 0.0
                        continue
                    if apart < MEAN_SETTLED:
                        differ = self._differ(early, late)
                        if differ < ALIKE:
                            swinging = settled = True
                            moving = differ
                            break
                if len(blocks) > 60:                # half as many, twice as long
                    blocks = blocks[len(blocks) % 2:]
                    blocks = [_mean(blocks[i:i + 2]) for i in range(0, len(blocks), 2)]
            if deadline is not None and time.monotonic() > deadline:
                break
        quarter = len(blocks) // 4
        if c.pushing and not warm and quarter and (swinging or not settled):
            # the halves of what the answer is the mean of: what each body's force still moved by
            late, early = (self._pushes_of(_mean(b)) for b in (
                blocks[-quarter:], blocks[-2 * quarter:-quarter]))
            bodies = np.unique(c.solid[c.solid >= 0])
            self.unsteady = dict(zip(map(int, bodies), np.abs(late - early)))
            if not settled and len(late):
                moving = self._apart(early, late)
        if not warm and blocks and (swinging or not settled):
            # a mean of flows that each add up to nothing in every cell does too
            *self.u, self.p = (x.astype(float) for x in _mean(blocks[-max(1, len(blocks) // 2):]))
            for fan, face, area in self.fans:
                fan.flow = self._fan_flow(fan, face, self.u)
        self._read_fans(0.0)
        self._viscosity()
        if self._all_one_temperature():
            self.temp = np.full(self.n, float(c.room))
        else:
            self.temp = self.heat_steady()
        through = self._throughput()
        wrong = float((np.abs(self._divergence()) * self.vol).sum()) / max(through, 1e-30)
        live = self.fluid.sum()
        share = float((self.share > 0.5).sum() / live) if c.turbulent and hasattr(self, "share") else 0.0
        return Result(self.u, self.p * c.density, self.temp, steps, settled, swinging, moving,
                      time.monotonic() - began, share, wrong, self.heat_flows())

    def _throughput(self):
        """m3/s moved: what enters by openings and fans, or what circulates."""
        total = 0.0
        for a in range(3):
            m = np.moveaxis(self.u[a] * self.area[a], a, 0)
            total += np.maximum(m[0], 0).sum() + np.maximum(-m[-1], 0).sum()
        if total > 0:
            return total
        return max((self.area[a] * np.abs(self.u[a])).sum() / self.n[a] for a in range(3))

    def _fan_flow(self, fan, face, u):
        """m3/s through a fan's faces."""
        return float((np.abs(u[fan.axis][face]) * self._areas(fan.axis, face)).sum())

    def _all_one_temperature(self):
        """Nothing makes heat and all that comes in is as warm as the room: nothing to solve."""
        c = self.case
        return not (c.heat.any() or c.fixed or c.kept or c.expansion > 0
                    or any(f.boundary and f.temp != c.room for f in c.fans))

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
            m = lambda x: np.moveaxis(x, a, 0)          # noqa: E731
            f, kk, ff, ex = m(self.fluid), m(k), m(kf), m(film_extra)
            lo, hi = f[:-1], f[1:]
            # half resistances, m2 K/W
            half = _col(self.w[a] / 2, 0)
            plain_lo, plain_hi = half[:-1] / ff[:-1], half[1:] / ff[1:]
            wall_lo = 1 / np.maximum(kk[:-1] / half[:-1], ex[:-1])
            wall_hi = 1 / np.maximum(kk[1:] / half[1:], ex[1:])
            r = np.where(lo, np.where(hi, plain_lo, wall_lo), plain_lo) + np.where(
                hi, np.where(lo, plain_hi, wall_hi), plain_hi)
            if c.joints:
                s = m(c.solid)
                for (x, y), extra in c.joints.items():
                    at = ((s[:-1] == x) & (s[1:] == y)) | ((s[:-1] == y) & (s[1:] == x))
                    r = r + np.where(at, extra, 0)
            out.append(m(self.area[a]) / r)
        return out, k

    def _held_side(self, a, end, k):
        """W/K between the last cells at a side of the domain and the side itself."""
        return (np.moveaxis(k, a, 0)[-end] * np.moveaxis(self.area[a], a, 0)[0]
                / (self.w[a][-end] / 2))

    def _heat_matrix(self):
        """(matrix W/K, right side W, rho cp Q on each axis' faces)."""
        c, n = self.case, self.n
        g, k = self._conductances()
        ids = np.arange(np.prod(n)).reshape(n)
        diag, right = np.zeros(n), c.heat.astype(float).copy()
        rows, cols, vals, flux = [], [], [], []
        rho_cp = c.density * c.cp
        incoming = {}
        for fan, face, _ in self.fans:
            if fan.boundary:
                incoming.setdefault(fan.axis, []).append((face, fan.temp))
        for a in range(3):
            q = rho_cp * self.area[a] * self.u[a]
            if self.slide is not None:          # a turning wall's steps let speed through, not heat
                wall = np.moveaxis(~self.fluid, a, 0)
                np.moveaxis(q, a, 0)[1:-1][wall[:-1] | wall[1:]] = 0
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
                    w = self._held_side(a, end, k)
                    dg[-end] += w
                    rt[-end] += w * c.fixed[a, end]
        size = int(np.prod(n))
        vals, rows = np.concatenate(vals), np.concatenate(rows)
        if c.kept:                      # a kept body's own balance says its temperature and nothing else
            mine, own = np.isin(c.solid, list(c.kept)), float(np.median(diag))
            vals = np.where(mine.ravel()[rows], 0.0, vals)
            diag[mine] = own
            for body, t in c.kept.items():
                right[c.solid == body] = own * t
        mat = sp.csr_matrix((vals, (rows, np.concatenate(cols))), shape=(size, size)) + sp.diags(diag.ravel())
        return mat.tocsr(), right, flux

    def _more(self, temp, flux):
        """The explicit rest of second-order convection of heat, W."""
        out = np.zeros(self.n)
        for a in range(3):
            out -= self._correction(temp, flux[a], a)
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
        another's warm air. The flow is held as it is, so of one that heat drives this is right near
        the temperatures it was solved at and no farther."""
        c, was = self.case, self.temp
        bodies = range(len(c.k))
        given = self._held(lambda: np.array([self.wall_heat(b)[0] for b in bodies]), tries)
        try:
            fixed = given([c.room] * len(c.k))
            matrix = np.array([given([c.room + (b == j) for b in bodies]) - fixed for j in bodies]).T
        finally:
            self.temp = was
        return matrix.reshape(len(c.k), len(c.k)), fixed

    def films(self, tries=8):
        """Per body, face by face in the order of `skin`: (W/K, W), so that a wall at any temperature
        T gives the fluid `W/K * T - W` there. The W/K is what a face gives more when its whole body is
        a degree warmer (so air that the body's own front has warmed counts), read with the solid's
        own resistance left out; the W makes the heat at the solved temperatures the solved heat."""
        c, was, k_was = self.case, self.temp, self.case.k
        bodies = [b for b in range(len(c.k)) if (c.solid == b).any()]
        g, k = self._conductances()
        now = {b: self._given(b, g, k) for b in bodies if any(True for _ in self._touched(b))}
        c.k = [1e6] * len(k_was)
        try:
            g, k = self._conductances()
            given = self._held(lambda: {b: self._given(b, g, k)[0] for b in now}, tries)
            cold = given([c.room] * len(c.k))
            more = {j: given([c.room + (b == j) for b in range(len(c.k))])[j] - cold[j] for j in now}
        finally:
            self.temp, c.k = was, k_was
        return {b: (more[b], more[b] * wall - watts) for b, (watts, wall) in now.items()}

    def _held(self, read, tries):
        """A function of the bodies' temperatures: *read*() of the fluid round them, the flow as it is."""
        c = self.case
        mat, right, flux = self._heat_matrix()
        live = self.fluid.ravel()
        rows = mat[live]
        inner, outer = rows[:, live].tocsr(), rows[:, ~live].tocsr()
        solve = self._heat_solver(inner)

        def given(temps):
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
            return read()
        return given

    def forces(self, body, about=(0.0, 0.0, 0.0)):
        """What the fluid does to one body: (N by pressure, N by friction, N m of both about
        the point *about*, m from the domain's lowest corner). Buoyancy at rest is not in it.

        Read off the solver's own balances, as what they lose to the body, so that the bodies,
        the sides and what flows in and out add up to nothing on any cells."""
        push, rub, turn = np.zeros(3), np.zeros(3), np.zeros(3)
        for _, _, place, pushed, rubbed in self._pushed(body):
            push += pushed.sum(0)
            rub += rubbed.sum(0)
            turn += np.cross(place - np.asarray(about, float), pushed + rubbed).sum(0)
        return push, rub, turn - self._left_out(body)

    def _left_out(self, body):
        """N m that the balances count too much of on a body that turns whole: they hold the drag of
        its wall as if that did not curve."""
        c = self.case
        out = np.zeros(3)
        for wall in c.moving:
            if wall.normal is None and isinstance(wall.where, (int, np.integer)) and wall.where == body:
                out += 2 * c.viscosity * float(((c.solid == body) * self.vol).sum()) * np.asarray(wall.spin, float)
        return out

    def _touched(self, body):
        """[(axis, step, solid cells, fluid cells, faces)]: where the fluid lies *step* along the
        axis from one body's cells, each as three index arrays."""
        mine = self.case.solid == body
        for a in range(3):
            for step in (1, -1):                    # the fluid lies *step* along the axis
                here = [slice(None)] * 3
                there = [slice(None)] * 3
                here[a], there[a] = (slice(None, -1), slice(1, None))[::step]
                hit = mine[tuple(here)] & self.fluid[tuple(there)]
                at = np.nonzero(hit)
                if not len(at[0]):
                    continue
                solid = self._moved(at, a, int(step < 0))
                yield a, step, solid, self._moved(solid, a, step), self._moved(solid, a, int(step > 0))

    def _places(self, a, face):
        """(faces, 3) m from the domain's lowest corner: the middles of *face*s across axis *a*."""
        return np.array([(self.edges if b == a else self.mid)[b][x] for b, x in enumerate(face)]).T

    def _pushed(self, body):
        """[(axis, step, places m, N by pressure (n, 3), N by friction (n, 3))] of one body's faces."""
        rho = self.case.density
        if self.shear is None or self.case.turbulent:
            self._stresses()
        for a, step, _, fluid, face in self._touched(body):
            pushed, rubbed = np.zeros((2, len(face[0]), 3))
            for b in range(3):
                p, r = (self._at_steps(a, face, fluid, step) if b == a else
                        self._along_walls(a, b, face, fluid, step))
                pushed[:, b], rubbed[:, b] = rho * p, rho * r
            yield a, step, self._places(a, face), pushed, rubbed

    def skin(self, body):
        """What the fluid does to one body, face by face: {centres (m from the domain's lowest corner),
        normals (into the fluid), areas m2, forces N, moment (N m about that corner)}; the sums of
        `forces` are `forces()`'s own."""
        out = {"centres": [], "normals": [], "areas": [], "forces": []}
        for (a, step, place, pushed, rubbed), (_, _, _, _, face) in zip(self._pushed(body), self._touched(body)):
            out["centres"].append(place)
            out["normals"].append(np.tile(np.eye(3)[a] * step, (len(place), 1)))
            out["areas"].append(np.broadcast_to(self._areas(a, face), len(place)))
            out["forces"].append(pushed + rubbed)
        if not out["centres"]:
            return None
        out = {k: np.concatenate(v) for k, v in out.items()}
        out["moment"] = np.cross(out["centres"], out["forces"]).sum(0) - self._left_out(body)
        return out

    def _given(self, body, g, k):
        """(W each of the body's faces gives the fluid, the wall's own temperature there), in the
        order of `skin`."""
        q, wall = [], []
        for a, step, solid, fluid, face in self._touched(body):
            low = self._moved(face, a, -1)              # g has its own axis first
            each = g[a][(low[a], *(low[x] for x in range(3) if x != a))]
            watts = each * (self.temp[solid] - self.temp[fluid])
            q.append(watts)
            wall.append(self.temp[solid] - watts / self._areas(a, face) * self.w[a][solid[a]] / 2 / k[solid])
        return np.concatenate(q), np.concatenate(wall)

    @staticmethod
    def _moved(at, axis, by):
        """Three index arrays, *by* further along *axis*."""
        return tuple(x + by if b == axis else x for b, x in enumerate(at))

    def _carries(self, a, low, axis, q, gap, half):
        """What the flow *q* carries of the velocity along *a* between its points *low* and the
        next along *axis*, by the scheme `_momentum` marches with. *gap*: between the points;
        *half*: from each to where the two balances meet."""
        u, last = self.u[a], self.u[a].shape[axis] - 1
        k = low[axis]

        def rise(by):
            i = k + by
            there = (i >= 0) & (i < last)
            i = np.clip(i, 0, last - 1)
            first = tuple(i if b == axis else x for b, x in enumerate(low))
            return np.where(there, (u[self._moved(first, axis, 1)] - u[first]) / gap[i], 0.0)

        def lean(x, y):
            both = x * y
            return np.where(both > 0, 2 * both / np.where(both > 0, x + y, 1.0), 0.0)

        before, here, after = rise(-1), rise(0), rise(1)
        up = u[low] + lean(before, here) * half[k]
        down = u[self._moved(low, axis, 1)] - lean(here, after) * half[k + 1 if len(half) > last else k]
        return q * np.where(q > 0, up, down)

    def _at_steps(self, a, face, fluid, step):
        """What the fluid hands to the half cell before each *face* across axis *a* (m4/s2 along
        that axis): (pressure and flow, drag). First through its own cell's middle, then from
        the fluid running past the edges of a step. A flat wall has none of the second; on a
        staircase every step has, so without it the force on a slanted or round body would stay
        wrong however small the cells."""
        u, n = self.u[a], self.n
        low, area = self._moved(fluid, a, 0), self._areas(a, face)
        high = self._moved(fluid, a, 1)
        wide = self.w[a][fluid[a]]
        q = 0.5 * (u[low] + u[high])
        push = -step * area * (self.p[tuple(fluid)] + self._carries(a, low, a, q, self.w[a], self.w[a] / 2))
        rub = step * area * (self.nu + self.nu_t[tuple(fluid)]) * (u[high] - u[low]) / wide
        i = face[a]
        gap = self.gap[a][i]
        cells = [(self._moved(face, a, -1), i > 0, self.w[a][np.maximum(i - 1, 0)]),
                 (face, i < n[a], self.w[a][np.minimum(i, n[a] - 1)])]
        for t in range(3):
            if t == a or n[t] < 2:
                continue
            area = gap * self.w[3 - a - t][face[3 - a - t]]
            for way in (1, -1):
                beside = self._moved(face, t, way)
                there = (beside[t] >= 0) & (beside[t] < n[t])
                beside = tuple(np.where(there, x, 0) for x in beside)
                there &= self.active[a][beside]
                if not there.any():
                    continue
                q = drag = 0.0
                for cell, real, w in cells:
                    edge = tuple(np.where(real, x, 0) for x in self._moved(cell, t, int(way > 0)))
                    q = q + real * self.u[t][edge] * w / (2 * gap)
                    drag = drag + real * self.shear[t][edge] * w / (2 * gap)
                first = tuple(np.where(there, x, 0) for x in (face if way > 0 else beside))
                through = self._carries(a, first, t, np.where(there, q, 0.0), self.gap[t][1:-1], self.w[t] / 2)
                push -= way * there * area * through
                rub += there * area * drag * (u[beside] - u[face])
        return push, rub

    def _along_walls(self, a, b, face, fluid, step):
        """What the fluid hands each wall *face* across axis *a* along axis *b*, m4/s2."""
        out = through = 0.0
        slide = 0.0 if self.slide is None else self.slide[a][b][tuple(face)]
        grip = 2 * self.nu_wall[tuple(fluid)] / self.w[a][fluid[a]]
        for by in (0, 1):
            at = self._moved(fluid, b, by)
            live, speed = self.active[b][at], self.u[b][at]
            out = out + 0.5 * live * grip * (speed - slide)
            if self.slide is not None:      # what a turning wall's steps let through takes along
                other = self._moved(fluid, b, 2 * by - 1)
                there = (other[b] >= 0) & (other[b] < self.n[b])
                other = self._moved(tuple(np.where(there, x, 0) for x in other), a, -step)
                inside = self._moved(at, a, -step)
                q = -step * self.u[a][tuple(face)]
                through = through + 0.5 * (live & ~self.fluid[other]) * q * np.where(
                    q > 0, speed, self.u[b][inside])
        area = self._areas(a, face)
        return through * area, out * area

    def _differ(self, early, late):
        """How far two mean flows (with their pressures) are apart in what is asked of them: the
        largest change of a body's hottest rise, of a fan's flow, or of a body's force where
        forces are asked for, as a fraction."""
        c, now, was = self.case, (self.u, self.p), self.temp
        made = c.heat
        if c.exchanging and not made.any() and (c.solid >= 0).any():
            c.heat = np.where(c.solid >= 0, 1.0 / (c.solid >= 0).sum(), 0.0)
        bodies = [c.solid == b for b in np.unique(c.solid[c.solid >= 0])] if c.heat.any() or c.fixed or c.kept else []
        got, pushes = [], []
        for *u, p in (early, late):
            self.u, self.p = u, p
            row = [self._fan_flow(f, face, u) for f, face, _ in self.fans]
            if bodies:
                temp = self.heat_steady(tries=3)
                row += [float(np.abs(temp[mine] - c.room).max()) for mine in bodies]
            got.append(np.array(row))
            if c.pushing:
                pushes.append(self._pushes())
        (self.u, self.p), self.temp, c.heat = now, was, made
        out = self._apart(*pushes) if pushes else 0.0
        if not (pushes or bodies or any(f.curve for f, _, _ in self.fans)):
            # only the flow itself is asked for, so it is what must stand still
            size = sum((x ** 2).sum() for x in late[:3])
            out = float(np.sqrt(sum(((x - y) ** 2).sum() for x, y in zip(late[:3], early)) / size))
        if not len(got[0]):
            return out
        return max(out, float((np.abs(got[1] - got[0]) / np.maximum(np.abs(got[1]), 1e-9)).max()))

    def _pushes_of(self, flow):
        """`_pushes` of another flow [u, v, w, p]."""
        was = self.u, self.p
        *self.u, self.p = (x.astype(float) for x in flow)
        try:
            return self._pushes()
        finally:
            self.u, self.p = was

    def _pushes(self):
        """N on each body that is in the cells, in rows; and for one that turns, what holds it
        back as a force at its rim (a round one in still fluid is pushed nowhere)."""
        solid = self.case.solid
        rows = [sum(self.forces(b)[:2]) for b in np.unique(solid[solid >= 0])]
        for wall in self.case.moving:
            if isinstance(wall.where, (int, np.integer)) and any(wall.spin) and (solid == wall.where).any():
                about = np.asarray(wall.about, float)
                at = np.argwhere(solid == wall.where)
                arm = np.stack([self.mid[a][at[:, a]] - about[a] for a in range(3)], 1)
                rim = np.linalg.norm(np.cross(arm, wall.spin), axis=1).max() / np.linalg.norm(wall.spin)
                rows.append(self.forces(wall.where, about)[2] / max(rim, 1e-12))
        return np.array(rows).reshape(-1, 3)

    @staticmethod
    def _apart(was, now):
        """The largest change of a body's force, over that force (or a twentieth of the largest
        body's, for one with next to none)."""
        if not len(now):
            return 0.0
        size = np.linalg.norm(now, axis=1)
        return float((np.linalg.norm(now - was, axis=1)
                      / np.maximum(size, max(0.05 * size.max(), 1e-30))).max())

    def came_past(self, body, others, reach=2, seeds=300):
        """{other body: share} of the fluid now round *body* that came past each of *others*
        within *reach* cells of it, by following the settled flow backward from the cells round
        *body*. That fluid carries what the other body did to it, and the errors in that."""
        solid = self.case.solid
        ball = ndimage.generate_binary_structure(3, 1)
        near = {o: ndimage.binary_dilation(solid == o, ball, reach) for o in others}
        starts = np.argwhere(ndimage.binary_dilation(solid == body, ball, reach + 1)
                             & ~ndimage.binary_dilation(solid == body, ball, 1) & self.fluid)
        if not len(starts) or not others:
            return {}
        starts = starts[np.linspace(0, len(starts) - 1, min(seeds, len(starts))).astype(int)]
        spot = np.stack([self.mid[a][starts[:, a]] for a in range(3)], 1)
        middle, last = self._centred(), np.array([w.sum() for w in self.w])
        passed = {o: np.zeros(len(spot), bool) for o in others}
        going = np.ones(len(spot), bool)

        def speed(at):
            index = [np.interp(at[:, a], self.mid[a], np.arange(self.n[a])) for a in range(3)]
            return np.stack([ndimage.map_coordinates(m, index, order=1) for m in middle], 1)

        for _ in range(4 * sum(self.n)):
            cell = tuple(np.clip(np.searchsorted(self.edges[a], spot[:, a], "right") - 1, 0, self.n[a] - 1)
                         for a in range(3))
            for o in others:
                passed[o] |= going & near[o][cell]
            v = speed(spot)
            fast = np.linalg.norm(v, axis=1)
            going &= fast > 1e-9
            step = 0.7 * self.least[cell] / np.maximum(fast, 1e-30)
            spot = np.where(going[:, None], spot - speed(spot - 0.5 * step[:, None] * v) * step[:, None], spot)
            going &= ((spot > 0) & (spot < last)).all(1)
            if not going.any():
                break
        return {o: float(p.mean()) for o, p in passed.items()}

    def _heat_leaves(self):
        if self.case.fixed or self.case.kept or not self.case.heat.any():
            return True
        return any(np.maximum(-np.moveaxis(self.u[a], a, 0)[0], 0).any()
                   or np.maximum(np.moveaxis(self.u[a], a, 0)[-1], 0).any() for a in range(3))

    def _heat_march(self, dt, fresh):
        """A step of the heat with every cell given the fluid's heat capacity: a false time,
        since only its end counts. The matrix is this step's flow; what preconditions it is
        made again only when *fresh*."""
        mat, right, flux = self._heat_matrix()
        m = self.case.density * self.case.cp * self.vol / dt
        a = (mat + sp.diags(m.ravel())).tocsr()
        if fresh:
            self.ilu = sla.spilu(a.tocsc(), drop_tol=1e-3, fill_factor=5)
        b = (right + self._more(self.temp, flux) + m * self.temp).ravel()
        self.temp = bicgstab(a, b, self.temp.ravel(), self.ilu.solve, 1e-6, 60)[0].reshape(self.n)

    def heat_flows(self):
        """W: what the bodies make, what leaves with the fluid, what the held sides take."""
        c = self.case
        rho_cp = c.density * c.cp
        carried = held = 0.0
        temps = {}
        for fan, face, _ in self.fans:
            if fan.boundary:
                temps.setdefault(fan.axis, []).append((face, fan.temp))
        out_q = out_qt = in_q = in_qt = 0.0
        for a in range(3):
            q = np.moveaxis(self.u[a] * self.area[a], a, 0)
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
                    held += (self._held_side(a, end, k) * (t[-end] - c.fixed[a, end])).sum()
        carried = rho_cp * (out_qt - in_qt)
        return {"made_w": float(c.heat.sum()) + sum(map(self.kept_w, c.kept)), "carried_w": float(carried), "held_w": float(held),
                "in_c": float(in_qt / in_q) if in_q > 0 else None,
                "out_c": float(out_qt / out_q) if out_q > 0 else None, "flow_m3_s": float(out_q)}

    def kept_w(self, body):
        """W it takes to hold a kept body where it is held: what leaves it, less what it makes."""
        c, (g, k) = self.case, self._conductances()
        mine = c.solid == body
        out = -float(c.heat[mine].sum())
        for a in range(3):
            m, t = np.moveaxis(mine, a, 0), np.moveaxis(self.temp, a, 0)
            out += (g[a] * (t[:-1] - t[1:]) * (m[:-1].astype(float) - m[1:])).sum()
            for end in (0, 1):
                if (a, end) in c.fixed:
                    out += (self._held_side(a, end, k) * (t[-end] - c.fixed[a, end]) * m[-end]).sum()
        return float(out)

    def wall_heat(self, body):
        """(W given to the fluid, wetted m2, mean wall deg C over it) of one body."""
        g, _ = self._conductances()
        q = area = warm = 0.0
        for a in range(3):
            s, t = np.moveaxis(self.case.solid, a, 0), np.moveaxis(self.temp, a, 0)
            each = np.broadcast_to(np.moveaxis(self.area[a], a, 0), s[1:].shape)
            for x, y, tx, ty in ((s[:-1], s[1:], t[:-1], t[1:]), (s[1:], s[:-1], t[1:], t[:-1])):
                at = (x == body) & (y < 0)
                q += (g[a] * (tx - ty))[at].sum()
                area += each[at].sum()
                warm += (each[at] * tx[at]).sum()
        return float(q), float(area), float(warm / area) if area else None
