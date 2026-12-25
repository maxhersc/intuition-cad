"""Heat conduction past what CalculiX is asked for here: contact resistance, radiation,
an air stream that warms as it goes, conductivity by direction or temperature, and time
(docs/sim/cooling.md).

No FreeCAD in this file: numpy and scipy only, on the same second-order tetrahedra
(`fem.Mesh`) as the CalculiX solve, so every rule here runs and is tested on any machine
(`tests/test_heat_solver.py`). `thermal.py` keeps CalculiX for the plain steady problem
and comes here when one of these is stated; the two are compared on the same problem in
`tests/test_kernel_thermal_more.py`.

UNITS are `fem.py`'s: mm, s, mW, deg C. A volume's heat capacity is mJ/(mm3 K):
1 kg/m3 x 1 J/(kg K) = 1 J/(m3 K) = 1e3 mJ / 1e9 mm3 = 1e-6 mJ/(mm3 K).

THE UNKNOWNS are the nodes' temperatures and, for each stream, the temperature its air
LEAVES each of its stations with. A station is a slice across the stream; the wall there
gives h A (T_wall - T_air) to the air, whose temperature is the mean of what enters and
leaves the slice, and the air carries it on: m cp (T_out - T_in) = that heat.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla

from . import fem
from .krylov import bicgstab, pcg

#: Stefan-Boltzmann, W/(m2 K4) (exact in the 2019 SI to these digits), and deg C to K.
SIGMA = 5.670374419e-8
KELVIN = 273.15
#: The iterations of a problem that is not linear (radiation, k by temperature) stop when
#: no temperature moves more than this, deg C.
SETTLED_C = 1e-5
MAX_PASSES = 60
#: Unknowns up to which the matrix is factorised; past it, an iterative solve.
DIRECT = 45_000
#: A time step's two stages (SDIRK2, L-stable: a jump in the load does not ring).
GAMMA = 1.0 - 1.0 / np.sqrt(2.0)


class TimeUp(Exception):
    """The time limit passed before the solve ended."""


class DidNotSettle(Exception):
    """The iterations did not settle."""


@dataclass
class Conductivity:
    """One region's: `axes` (kx, ky, kz) W/(m K) along the world's axes, and `table`
    [(deg C, factor)], how it changes with temperature (the factor held past the ends)."""
    axes: tuple
    table: list | None = None


@dataclass
class Film:
    """A surface in air. By place: *h* (n,) and *held* (n,), the heat a surface at nought takes in
    there, mW/mm2 (h times the air's temperature, where the h is not nought)."""
    tris: np.ndarray            # (n, 6) nodes
    h: float                    # mW/(mm2 K)
    ambient: float
    held: np.ndarray | None = None

    def each(self):
        """(h, held) of every triangle, (n, 1)."""
        h = np.broadcast_to(np.asarray(self.h, float), len(self.tris))[:, None]
        return h, h * self.ambient if self.held is None else np.asarray(self.held, float)[:, None]


@dataclass
class Radiation:
    tris: np.ndarray
    emissivity: float
    ambient: float


@dataclass
class Contact:
    """Matching triangles either side of a joint, conductance mW/(mm2 K)."""
    a: np.ndarray
    b: np.ndarray
    conductance: float


@dataclass
class Stream:
    tris: np.ndarray
    h: float
    inlet: float
    capacity: float             # m cp, mW/K
    direction: tuple
    stations: int = 40


@dataclass
class Problem:
    nodes: np.ndarray
    tets: np.ndarray
    regions: np.ndarray
    k: dict                                     # region -> Conductivity
    fixed: dict = field(default_factory=dict)   # node -> deg C
    flux: list = field(default_factory=list)    # [(tris, mW/mm2)]
    sources: dict = field(default_factory=dict) # region -> mW/mm3
    films: list = field(default_factory=list)
    radiation: list = field(default_factory=list)
    contacts: list = field(default_factory=list)
    streams: list = field(default_factory=list)
    capacity: dict = field(default_factory=dict)  # region -> mJ/(mm3 K)
    #: per element, a factor on its region's conductivity and capacity (infill), or None
    k_scale: np.ndarray | None = None
    c_scale: np.ndarray | None = None


@dataclass
class Steady:
    temps: np.ndarray
    air: list                   # per stream: the temperature leaving each station
    passes: int
    seconds: float


# ── a mesh cut along the joints that resist ─────────────────────────────────

def split(mesh: fem.Mesh, region_body: dict, resist):
    """(mesh, came, pairs): *mesh* with its nodes doubled wherever two bodies meet across a
    joint that resists (*resist*(body a, body b) -> an index, or None for a bonded one).
    `came[i]` is the node of the original mesh node i came from; `pairs` is {index: (tris on
    the lower body's side, tris on the other's)}, matching node for node.

    A node is split by which of its elements still hold together AT it: two regions around
    it stay one when they are one body or share a bonded face there."""
    tets = np.asarray(mesh.tets)
    regions = np.asarray(mesh.regions or [1] * len(tets))
    faces: dict = {}
    for e, tet in enumerate(mesh.tets):
        for f in range(4):
            key = frozenset(tet[c] for c in fem.TET_FACES[f])
            faces.setdefault(key, []).append(e)
    joints, bonded = [], []
    for t, tri in enumerate(mesh.tris):
        got = faces.get(frozenset(tri[:3]), ())
        if len(got) != 2:
            continue
        ra, rb = int(regions[got[0]]), int(regions[got[1]])
        ba, bb = region_body[ra], region_body[rb]
        n = None if ba == bb else resist(ba, bb)
        if n is None:
            bonded.append((tri, ra, rb))
        else:
            joints.append((t, n, *(got if ba < bb else got[::-1])))
    cut = {i for t, *_ in joints for i in mesh.tris[t]}
    around: dict = {i: {} for i in cut}         # node -> {region: its root}

    def find(at, r):
        while at[r] != r:
            r = at[r]
        return r

    for tet, r in zip(mesh.tets, regions.tolist()):
        for i in tet:
            if i in cut:
                around[i].setdefault(r, r)
    for at in around.values():                  # one body's own regions hold together
        first: dict = {}
        for r in at:
            other = first.setdefault(region_body[r], r)
            at[find(at, r)] = find(at, other)
    for tri, ra, rb in bonded:
        for i in tri:
            if i in cut:
                at = around[i]
                at[find(at, ra)] = find(at, rb)
    nodes, came, copy = list(mesh.nodes), list(range(len(mesh.nodes))), {}
    for i in sorted(cut):
        for n, root in enumerate(sorted({find(around[i], r) for r in around[i]})):
            if n == 0:
                copy[i, root] = i
            else:
                copy[i, root] = len(nodes)
                nodes.append(mesh.nodes[i])
                came.append(i)

    def there(i, r):
        return copy[i, find(around[i], r)] if i in cut else i

    new_tets = [tuple(there(i, r) if i in cut else i for i in tet)
                for tet, r in zip(mesh.tets, regions.tolist())]
    new_tris = []
    for tri in mesh.tris:
        got = faces.get(frozenset(tri[:3]), ())
        r = int(regions[got[0]]) if got else None
        new_tris.append(tuple(there(i, r) for i in tri) if got else tuple(tri))
    pairs: dict = {}
    for t, n, ea, eb in joints:
        a, b = pairs.setdefault(n, ([], []))
        a.append([there(i, int(regions[ea])) for i in mesh.tris[t]])
        b.append([there(i, int(regions[eb])) for i in mesh.tris[t]])
    out = replace(mesh, nodes=nodes, tets=new_tets, tris=new_tris)
    return out, came, {n: (np.array(a), np.array(b)) for n, (a, b) in pairs.items()}


# ── the element integrals ───────────────────────────────────────────────────

_TET_N = np.array([s[0] for s in fem._TET_SHAPES], float)               # (4, 10)
_TET_D = np.array([s[1:] for s in fem._TET_SHAPES], float)              # (4, 3, 10)
# a mass matrix of a second-order element is of degree 4: a rule exact to degree 5
_M5_A = ((1 / 4, 8 / 405), ((7 - np.sqrt(15)) / 34, (2665 + 14 * np.sqrt(15)) / 226800),
         ((7 + np.sqrt(15)) / 34, (2665 - 14 * np.sqrt(15)) / 226800))


def _mass_rule():
    points, weights = [(1 / 4,) * 3], [_M5_A[0][1]]
    for a, w in _M5_A[1:]:
        b = 1 - 3 * a
        for p in ((a, a, a), (b, a, a), (a, b, a), (a, a, b)):
            points.append(p)
            weights.append(w)
    a = (10 - 2 * np.sqrt(15)) / 40
    b = 0.5 - a
    for p in ((a, a, b), (a, b, a), (b, a, a), (a, b, b), (b, a, b), (b, b, a)):
        points.append(p)
        weights.append(5 / 567)
    shapes = [fem._tet10(*p) for p in points]
    return (np.array([s[0] for s in shapes], float), np.array([s[1:] for s in shapes], float),
            np.array(weights))


_MASS_N, _MASS_D, _MASS_W = _mass_rule()
# a face's: exact to degree 4, for h N N on a second-order triangle
_T1, _T2 = 0.445948490915965, 0.091576213509771
_TRI_P = [(_T1, _T1), (1 - 2 * _T1, _T1), (_T1, 1 - 2 * _T1),
          (_T2, _T2), (1 - 2 * _T2, _T2), (_T2, 1 - 2 * _T2)]
_TRI_W = np.array([0.223381589678011] * 3 + [0.109951743655322] * 3) / 2
_TRI_S = [fem._tri6(*p) for p in _TRI_P]
_TRI_N = np.array([s[0] for s in _TRI_S], float)                        # (6, 6)
_TRI_D = np.array([s[1:] for s in _TRI_S], float)                       # (6, 2, 6)


def face_areas(nodes, tris):
    """(area at each integration point (n, 6), its place (n, 6, 3))."""
    x = nodes[tris]                                                     # (n, 6, 3)
    d = np.einsum("pdk,nkc->npdc", _TRI_D, x)
    area = np.linalg.norm(np.cross(d[:, :, 0], d[:, :, 1]), axis=2) * _TRI_W
    return area, np.einsum("pk,nkc->npc", _TRI_N, x)


def _scatter(rows, cols, values, n):
    return sp.csr_matrix((values.ravel(), (rows.ravel(), cols.ravel())), shape=(n, n))


def _blocks(ids, values, n, other=None):
    """The element matrices *values* (m, a, b) summed into an n x n matrix."""
    other = ids if other is None else other
    rows = np.repeat(ids[:, :, None], other.shape[1], 2)
    cols = np.repeat(other[:, None, :], ids.shape[1], 1)
    return _scatter(rows, cols, values, n)


class Assembled:
    """A `Problem`'s matrices: what does not change with temperature is made once."""

    def __init__(self, pb: Problem):
        self.pb = pb
        nodes, tets = np.asarray(pb.nodes, float), np.asarray(pb.tets)
        self.nodes, self.tets = nodes, tets
        self.n = len(nodes)
        self.size = self.n + sum(s.stations for s in pb.streams)
        x = nodes[tets]
        jac = np.einsum("pdk,nkc->npdc", _TET_D, x)
        det = np.linalg.det(jac)
        self.volume = np.abs(det) * fem._TET_WEIGHT                     # (e, 4)
        self.grad = np.einsum("npcd,pdk->npck", np.linalg.inv(jac), _TET_D)
        regions = np.asarray(pb.regions)
        self.axes = np.empty((len(tets), 3))
        self.tables = []
        for r, c in pb.k.items():
            mine = regions == r
            self.axes[mine] = c.axes
            if c.table:
                self.tables.append((np.flatnonzero(mine), np.array(c.table, float)))
        if pb.k_scale is not None:
            self.axes *= pb.k_scale[:, None]
        self.linear = not self.tables and not pb.radiation
        self.load = np.zeros(self.size)
        for r, q in pb.sources.items():
            mine = np.flatnonzero(regions == r)
            np.add.at(self.load, tets[mine],
                      q * np.einsum("ep,pk->ek", self.volume[mine], _TET_N))
        self.loads = self.load.copy()           # what the caller states, that a schedule scales
        for tris, q in pb.flux:
            tris = np.asarray(tris)
            area, _ = face_areas(nodes, tris)
            np.add.at(self.loads, tris, q * area @ _TRI_N)
        self.load = np.zeros(self.size)         # what the surroundings add, that it does not
        parts = [sp.csr_matrix((self.size, self.size))]
        for film in pb.films:
            area, _ = face_areas(nodes, film.tris)
            h, held = film.each()
            parts.append(_blocks(film.tris, np.einsum("np,pi,pj->nij", h * area, _TRI_N, _TRI_N), self.size))
            np.add.at(self.load, film.tris, held * area @ _TRI_N)
        for c in pb.contacts:
            area, _ = face_areas(nodes, c.a)
            m = c.conductance * np.einsum("np,pi,pj->nij", area, _TRI_N, _TRI_N)
            parts += [_blocks(c.a, m, self.size), _blocks(c.b, m, self.size),
                      _blocks(c.a, -m, self.size, c.b), _blocks(c.b, -m, self.size, c.a)]
        at = self.n
        self.stations = []
        for s in pb.streams:
            parts.append(self._stream(s, at))
            at += s.stations
        self.still = sum(parts[1:], parts[0]).tocsr()
        self.base = None if self.tables else self._conduction(None)
        self.radiators = [(r, face_areas(nodes, r.tris)[0]) for r in pb.radiation]
        self.fixed = np.array(sorted(pb.fixed), int)
        self.held = np.array([pb.fixed[i] for i in self.fixed], float)
        self.free = np.ones(self.size, bool)
        self.free[self.fixed] = False
        # nodes no element uses (a mesh may list some) hold no equation
        used = np.zeros(self.size, bool)
        used[tets] = True
        used[self.n:] = True
        self.free &= used
        self.used = used

    def _stream(self, s, at):
        """The rows of one stream: the walls' film to each station's mean air, and each
        station's heat balance."""
        area, place = face_areas(self.nodes, s.tris)
        d = np.asarray(s.direction, float)
        d /= np.linalg.norm(d)
        along = place @ d
        corners = self.nodes[np.unique(s.tris)] @ d
        lo, hi = corners.min(), corners.max()
        width = max((hi - lo) / s.stations, 1e-12)
        cell = np.clip(((along - lo) / width).astype(int), 0, s.stations - 1)
        self.stations.append({"start": at, "from": lo, "width": width, "cell": cell, "area": area})
        n = self.size
        w = s.h * area                                                  # (n, 6)
        out = _blocks(s.tris, np.einsum("np,pi,pj->nij", w, _TRI_N, _TRI_N), n)
        # each integration point's share: wall node i and station c
        rows = np.repeat(s.tris[:, None, :], 6, 1)                      # (n, 6 points, 6 nodes)
        cols = np.repeat(cell[:, :, None], 6, 2)
        share = w[:, :, None] * _TRI_N[None]
        give = sp.csr_matrix((share.ravel(), (rows.ravel(), cols.ravel())), shape=(n, s.stations))
        take = np.bincount(cell.ravel(), weights=w.ravel(), minlength=s.stations)
        # the station's air is the mean of what enters (the station before) and leaves
        mean = sp.diags([0.5, 0.5], [0, -1], shape=(s.stations, s.stations)).tocsr()
        self.load[:self.n] += 0.5 * s.inlet * np.asarray(give[:self.n, 0].todense()).ravel()
        out = out - _place(give @ mean, n, 0, at)
        carry = s.capacity * sp.diags([1.0, -1.0], [0, -1], shape=(s.stations, s.stations))
        out = out + _place((carry + sp.diags(take) @ mean).tocsr(), n, at, at)
        out = out - _place(give.T.tocsr(), n, at, 0)
        self.load[at] += (s.capacity - 0.5 * take[0]) * s.inlet
        return out.tocsr()

    def _conduction(self, temps):
        """K from the elements, each point's conductivity at its own temperature."""
        scale = np.ones(self.volume.shape)
        for mine, table in self.tables:
            at = temps[self.tets[mine]] @ _TET_N.T
            scale[mine] = np.interp(at, table[:, 0], table[:, 1])
        m = np.einsum("ep,epci,ec,epcj->eij", self.volume * scale, self.grad, self.axes,
                      self.grad, optimize=True)
        return _blocks(self.tets, m, self.size)

    def system(self, temps, power=1.0):
        """(matrix, right side) linear about *temps*, the stated heat times *power*."""
        k = self.base if self.base is not None else self._conduction(temps)
        a, b = k + self.still, power * self.loads + self.load
        for r, area in self.radiators:
            # q = e s (T^4 - Ta^4), by Newton: q(T0) + 4 e s T0^3 (T - T0)
            t = np.maximum(temps[r.tris] @ _TRI_N.T + KELVIN, 1.0)
            c = r.emissivity * SIGMA * fem.W_M2_TO_DECK * area
            slope = 4 * c * t ** 3
            a = a + _blocks(r.tris, np.einsum("np,pi,pj->nij", slope, _TRI_N, _TRI_N), self.size)
            q0 = c * (t ** 4 - (r.ambient + KELVIN) ** 4)
            np.add.at(b, r.tris, (slope * (t - KELVIN) - q0) @ _TRI_N)
        return a.tocsr(), b

    def mass(self):
        """The heat capacity matrix, mJ/K."""
        x = self.nodes[self.tets]
        jac = np.einsum("pdk,nkc->npdc", _MASS_D, x)
        cap = np.array([self.pb.capacity[r] for r in np.asarray(self.pb.regions).tolist()])
        if self.pb.c_scale is not None:
            cap = cap * self.pb.c_scale
        w = np.abs(np.linalg.det(jac)) * _MASS_W * cap[:, None]
        return _blocks(self.tets, np.einsum("ep,pi,pj->eij", w, _MASS_N, _MASS_N, optimize=True),
                       self.size)

    # ── where the heat goes ──

    def held_flows(self, temps, power=1.0):
        """W put in at each held node to hold it (`self.fixed`'s order), steady."""
        a, b = self.system(temps, power)
        return (a[self.fixed] @ temps - b[self.fixed]) / fem.W_TO_DECK

    def flows(self, temps):
        """W into the solid through each film, radiating face and stream (negative: out),
        and what each radiating and film face's mean temperature is."""
        out = {"films": [], "radiation": [], "streams": [], "contacts": []}
        for f in self.pb.films:
            area, _ = face_areas(self.nodes, f.tris)
            t = temps[f.tris] @ _TRI_N.T
            h, held = f.each()
            out["films"].append((float((area * (held - h * t)).sum()) / fem.W_TO_DECK,
                                 float(area.sum()), float((area * t).sum() / area.sum())))
        for r, area in self.radiators:
            t = temps[r.tris] @ _TRI_N.T
            q = r.emissivity * SIGMA * fem.W_M2_TO_DECK * area * (
                (r.ambient + KELVIN) ** 4 - (t + KELVIN) ** 4)
            out["radiation"].append((float(q.sum()) / fem.W_TO_DECK, float(area.sum()),
                                     float((area * t).sum() / area.sum())))
        for s, st in zip(self.pb.streams, self.stations):
            air = temps[st["start"]:st["start"] + s.stations]
            wall = temps[s.tris] @ _TRI_N.T
            area = st["area"]
            out["streams"].append((s.capacity * (s.inlet - float(air[-1])) / fem.W_TO_DECK,
                                   float(area.sum()), float((area * wall).sum() / area.sum())))
        for c in self.pb.contacts:
            area, _ = face_areas(self.nodes, c.a)
            jump = (temps[c.a] - temps[c.b]) @ _TRI_N.T
            out["contacts"].append((float((c.conductance * area * jump).sum()) / fem.W_TO_DECK,
                                    float(area.sum()), float((area * jump).sum() / area.sum())))
        return out


def _place(block, n, row, col):
    """A small matrix set into an n x n one at (row, col)."""
    block = block.tocoo()
    return sp.csr_matrix((block.data, (block.row + row, block.col + col)), shape=(n, n))


class _Solver:
    """A x = b for the free unknowns, the held ones moved to the right."""

    def __init__(self, asm: Assembled, a, symmetric):
        self.asm = asm
        rows = a[asm.free]
        self.to_held = rows[:, asm.fixed] if len(asm.fixed) else None
        self.a = rows[:, asm.free]
        self.symmetric = symmetric
        self.lu = sla.splu(self.a.tocsc()) if self.a.shape[0] <= DIRECT else None

    def solve(self, b, guess):
        asm = self.asm
        right = b[asm.free]
        if self.to_held is not None:
            right = right - self.to_held @ asm.held
        out = guess.copy()
        out[asm.fixed] = asm.held
        if self.lu is not None:
            out[asm.free] = self.lu.solve(right)
            return out
        d = 1.0 / self.a.diagonal()
        x, there = (pcg if self.symmetric else bicgstab)(self.a, right, guess[asm.free],
                                                         lambda r: d * r, 1e-10, 20_000)
        if not there:
            raise DidNotSettle("the linear solve did not converge")
        out[asm.free] = x
        return out


def _late(deadline):
    if deadline is not None and time.monotonic() > deadline:
        raise TimeUp


def _start(asm):
    pb = asm.pb
    known = (list(asm.held) + [f.ambient for f in pb.films] + [r.ambient for r in pb.radiation]
             + [s.inlet for s in pb.streams])
    return np.full(asm.size, float(np.mean(known)) if known else 0.0)


def steady(asm: Assembled, power=1.0, guess=None, deadline=None) -> Steady:
    began = time.monotonic()
    temps = _start(asm) if guess is None else guess.copy()
    if len(asm.fixed):
        temps[asm.fixed] = asm.held
    change, passes, before = np.inf, 0, np.inf
    relax = 1.0
    while change > SETTLED_C:
        _late(deadline)
        passes += 1
        if passes > MAX_PASSES:
            raise DidNotSettle(f"the temperatures still moved {change:.3g} C after {MAX_PASSES} "
                               f"passes")
        a, b = asm.system(temps, power)
        new = _Solver(asm, a, not asm.pb.streams).solve(b, temps)
        if not np.isfinite(new[asm.used]).all():
            raise DidNotSettle("the temperatures ran away")
        change = float(np.abs(new - temps)[asm.used].max())
        if change > before and passes > 3:      # swinging about the answer: take less of each
            relax = max(0.3, relax * 0.7)
        before = change
        temps = temps + relax * (new - temps)
        if asm.linear:
            temps = new
            break
    return Steady(temps, _air(asm, temps), passes, time.monotonic() - began)


def _air(asm, temps):
    return [temps[st["start"]:st["start"] + s.stations].copy()
            for s, st in zip(asm.pb.streams, asm.stations)]


def transient(asm: Assembled, start, duration, step, schedule, see, deadline=None, count=None):
    """March from the temperatures *start* for *duration* s in steps of *step*, the stated
    heat times schedule(t). *see*(t, temps) is called at the start and after every step.

    The air in a stream holds no heat of its own (it is through in a moment), so its rows
    are met at every stage. *count*(seconds, factor, temps) is called for each stage with the
    time it stands for, so a heat summed there is the one the solver used. Returns the
    temperatures at the end."""
    m = asm.mass()
    temps = start.copy()
    if len(asm.fixed):
        temps[asm.fixed] = asm.held
    steps = max(1, int(np.ceil(duration / step - 1e-9)))
    dt = duration / steps
    kept = None
    if asm.linear:
        a, _ = asm.system(temps, 0.0)
        kept = _Solver(asm, a + m / (GAMMA * dt), not asm.pb.streams)
    see(0.0, temps)

    def stage(guess, base, t):
        """T with M (T - base) / (gamma dt) + A(T) T = b(t)."""
        for _ in range(MAX_PASSES):
            a, b = asm.system(guess, schedule(t))
            solver = kept or _Solver(asm, a + m / (GAMMA * dt), not asm.pb.streams)
            new = solver.solve(b + m @ base / (GAMMA * dt), guess)
            if kept is not None or np.abs(new - guess)[asm.used].max() < SETTLED_C * 10:
                return new
            guess = new
        raise DidNotSettle("a time step did not settle")

    for i in range(steps):
        _late(deadline)
        t = i * dt
        one = stage(temps, temps, t + GAMMA * dt)
        if count is not None:
            count((1 - GAMMA) * dt, schedule(t + GAMMA * dt), one)
        rate = (one - temps) / GAMMA                   # dt times the first stage's slope
        temps = stage(one, temps + (1 - GAMMA) * rate, t + dt)
        if not np.isfinite(temps[asm.used]).all():
            raise DidNotSettle("the temperatures ran away")
        if count is not None:
            count(GAMMA * dt, schedule(t + dt), temps)
        see(t + dt, temps)
    return temps
