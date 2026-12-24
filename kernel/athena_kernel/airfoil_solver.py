"""A two-dimensional airfoil section in a viscous, subcritical flow: lift, drag, moment, where
each side turns turbulent, and the pressure, at one angle of attack.
`airfoil_polar.py` runs it over angles and keeps the answers.

THE METHOD is Drela's (1989, "XFOIL: An Analysis and Design System for Low Reynolds Number Airfoils",
and Drela and Giles 1987, AIAA J. 25(10)), taken from its exposition in Fidkowski 2022, "A Coupled
Inviscid-Viscous Airfoil Analysis Solver, Revisited", AIAA J. 60(5): the equation numbers and every
closure constant below are that paper's. No program's source was read.
  outer flow     a streamfunction panel method: linear vorticity and constant sources on the
                 surface, sources on the wake, a source and a vortex panel over a blunt trailing
                 edge (eqs. 1-4, 37-44)
  boundary layer the integral momentum and kinetic-energy equations with a lag equation for the
                 turbulent shear stress and the e^N amplification of the laminar layer (eqs. 5-19),
                 the closure (eqs. 45-79, table 2) and the equations at the stagnation point (IV.C)
  coupling       every equation solved at once by Newton's method, the edge velocity being the
                 inviscid one plus what the displacement thickness blows (eqs. 23-28), so it goes
                 through separation bubbles and up to about maximum lift
  Mach number    the Karman-Tsien correction (eqs. 29-32)
  drag           Squire and Young 1937, from the momentum thickness at the end of the wake
Where it differs from Fidkowski's print: the turbulent friction is divided by Fc as a whole, as Bilocq
2020 (Liege, master's thesis, eq. 2.2.34) prints it after Nishida and Drela; a turbulent wake has twice
the dissipation, being two layers with no wall between (the same, eq. 4.3.14, after Drela); and the
place of transition is found by the mean growth of its interval's two nodes (`_change`). The papers by
Drela named here were not read themselves.
The derivatives are complex-step ones of the residuals themselves, so they are exact.

Lengths are in chords and speeds in the free stream's. Inside, nodes run from the trailing edge
along the LOWER side to the leading edge and back over the upper one (the contract's order,
reversed), then down the wake.

No FreeCAD here (`tests/test_airfoil_solver.py`)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.linalg import lu_factor, lu_solve

PANELS = 200                 # nodes round the section
WAKE_CHORDS = 1.0
MAX_ITERATIONS = 100
TOLERANCE = 1e-7             # largest residual (the equations are in logarithms, of order one)
SHARP = 1e-5                 # a trailing edge thinner than this is taken as sharp
THIN_EDGE = 5e-4             # a trailing edge is opened to this for the viscous solution
CORNER_DEG = 8.0             # a turn between two input segments that is a corner (a flap's hinge)
HOLD_PANELS = 4.0            # how far held transition is moved at a time
HOLD_NEAR = (0.3, 0.02, 1e-3)            # let go when the next move is under this, in panels: tighter each time
HOMES = (0.0, 3.0, -3.0)     # angles a walk may start from, in degrees
WALK, SMALLEST_STEP = 1.0, 0.25          # a walk's steps, in degrees: the first and the least
LEAST_TRIP = 200.0           # Reynolds number on theta of the thinnest turbulent layer the closure knows (its eq. 53)
GAMMA = 1.4
GA, GB, GC = 6.7, 0.75, 18.0             # the G-beta locus
KLAG, WAKE_LENGTH = 5.6, 0.9             # the lag constant; the wake's dissipation length ratio
CT_FACTOR, CT_POWER = 1.8, 3.3           # shear stress just after transition
SUTHERLAND = 0.35                        # S / T of air
GAP_FADE = 2.5                           # a blunt edge's dead air closes over this many gaps
STEP = 1e-30
LAMINAR, TURBULENT, WAKE = "laminar", "turbulent", "wake"


class BadSection(ValueError):
    """Coordinates that are not a section, in words."""


# ── the outline ─────────────────────────────────────────────────────────────

def checked(coords):
    """The contract's coordinates as an array, or BadSection saying what is wrong."""
    p = np.asarray(coords, float)
    if p.ndim != 2 or p.shape[1] != 2 or len(p) < 10 or not np.isfinite(p).all():
        raise BadSection("a section is a list of at least 10 [x, y] points, chord 1, from the trailing "
                         "edge over the upper side to the leading edge and back below")
    keep = np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-9]
    p = p[keep]
    if not 0.5 < np.ptp(p[:, 0]) < 1.5:
        raise BadSection(f"the section is {np.ptp(p[:, 0]):.4g} long in x: scale it to chord 1")
    q = np.vstack([p, p[:1]])
    area = 0.5 * np.sum(q[:-1, 0] * q[1:, 1] - q[1:, 0] * q[:-1, 1])
    if area <= 1e-5:
        raise BadSection("the section encloses no area going from the trailing edge over the upper side "
                         "first: it is empty, crosses itself, or runs the other way round")
    if np.hypot(*(p[0] - p[-1])) > 0.1:
        raise BadSection("the trailing edge is open by more than a tenth of the chord")
    return p


def _pieces(p):
    """The outline cut at its corners: [(first, last)] of the points of each smooth piece."""
    d = np.diff(p, axis=0)
    ds = np.hypot(*d.T)
    turn = np.abs(np.angle(np.exp(1j * np.diff(np.arctan2(d[:, 1], d[:, 0])))))
    corners = []
    for i in range(1, len(turn) - 1):
        # a corner turns far more than its neighbours do, for the length either side
        near = max(turn[i - 1], turn[i + 1])
        if turn[i] > math.radians(CORNER_DEG) and turn[i] > 4 * near and min(ds[i], ds[i + 1]) > 1e-6:
            corners.append(i + 1)
    ends = [0, *corners, len(p) - 1]
    return [(a, b) for a, b in zip(ends[:-1], ends[1:]) if b > a]


def panelled(coords, n=PANELS):
    """*n* nodes on the outline, closer where it curves and at the trailing edge, in the solver's
    order (the lower side first). Corners stay nodes."""
    p = checked(coords)[::-1]
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    pieces, fine_s, fine_k = [], [], []
    for a, b in _pieces(p):
        if b - a >= 3:
            c = CubicSpline(s[a:b + 1], p[a:b + 1])
        else:
            c = CubicSpline(s[a:b + 1], p[a:b + 1], bc_type="natural") if b - a == 2 else None
            if c is None:
                sa, sb, pa, pb = s[a], s[b], p[a], p[b]

                def c(t, nu=0, sa=sa, sb=sb, pa=pa, pb=pb):
                    t = np.asarray(t, float)
                    return (pa + (pb - pa) * ((t - sa) / (sb - sa))[..., None] if nu == 0 else
                            np.broadcast_to((pb - pa) / (sb - sa) * (nu == 1), (*t.shape, 2)))
        pieces.append((s[a], s[b], c))
        t = np.linspace(s[a], s[b], max(9, int(1500 * (s[b] - s[a]) / s[-1])))
        d1, d2 = c(t, 1), c(t, 2)
        k = np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / np.maximum(np.hypot(*d1.T), 1e-9) ** 3
        fine_s.append(t)
        fine_k.append(np.minimum(k, 2000.0))
    t, k = np.concatenate(fine_s), np.concatenate(fine_k)
    total = s[-1]
    # density of nodes: even, plus the square root of the curvature, plus the trailing edge
    even = np.linspace(0, total, 1501)
    k = np.interp(even, t, k)
    # (a nose turns by about 12 degrees a panel at 200 nodes: with twice that, the stagnation point
    # passing a node changed the lift by 3 % at a low Reynolds number)
    dense = 1.0 + 1.3 * np.sqrt(k)
    edge = np.minimum(even, total - even) / (0.5 * total)
    dense += 2.5 * np.exp(-edge / 0.03)
    for a, b, _ in pieces[1:]:
        dense += 2.5 * np.exp(-np.abs(even - a) / (0.03 * 0.5 * total))
    width = np.exp(-0.5 * (np.arange(-60, 61) / 5.0) ** 2)
    dense = np.convolve(np.pad(dense, 60, mode="edge"), width / width.sum(), "valid")
    count = np.r_[0, np.cumsum(0.5 * (dense[1:] + dense[:-1]) * np.diff(even))]
    count *= (n - 1) / count[-1]
    # a whole number of panels on each smooth piece, so its ends are nodes
    marks = [int(round(np.interp(a, even, count))) for a, _, _ in pieces] + [n - 1]
    out = []
    for (a, b, c), i, j in zip(pieces, marks[:-1], marks[1:]):
        j = max(j, i + 2)
        ca, cb = np.interp([a, b], even, count)
        at = np.interp(np.linspace(ca, cb, j - i + 1), count, even)
        at[0], at[-1] = a, b
        out.append(c(at)[0 if not out else 1:])
    return np.vstack(out)


def opened(coords, gap=THIN_EDGE):
    """The section with its trailing edge at least *gap* thick, thickened evenly from the nose.
    With an edge of no thickness the two layers meet in a corner and the solution there can settle
    on more than one shape; no made edge is that sharp either."""
    p = checked(coords)
    have = float(np.hypot(*(p[0] - p[-1])))
    if have >= gap:
        return p
    nose = int(np.argmin(p[:, 0]))
    side = np.where(np.arange(len(p)) <= nose, 1.0, -1.0)
    out = p.copy()
    out[:, 1] += side * 0.5 * (gap - have) * np.clip((p[:, 0] - p[nose, 0]) / np.ptp(p[:, 0]), 0, 1)
    return out


# ── the outer flow ──────────────────────────────────────────────────────────

def _local(points, a, b):
    """Each point in each panel's own axes: along it from its first end, and out of it."""
    d = b - a
    size = np.hypot(*d.T)
    t = d / size[:, None]
    r = points[:, None, :] - a[None]
    return (r[..., 0] * t[:, 0] + r[..., 1] * t[:, 1],
            -r[..., 0] * t[:, 1] + r[..., 1] * t[:, 0], size, t)


def _log(x, y):
    return 0.5 * np.log(np.maximum(x * x + y * y, 1e-20))


def _psi_vortex(points, a, b):
    """The streamfunction at points of panels whose vorticity is (1, 0) and (0, 1) at the ends."""
    x, y, d, _ = _local(points, a, b)
    x2 = x - d
    l1, l2 = _log(x, y), _log(x2, y)
    angle = np.arctan2(y * d, x * x2 + y * y)
    even = x * l1 - x2 * l2 - d + y * angle
    r1, r2 = x * x + y * y, x2 * x2 + y * y
    moment = 0.5 * (r1 * l1 - r2 * l2) - 0.25 * (r1 - r2)
    second = (x * even - moment) / d
    return (even - second) / (2 * np.pi), second / (2 * np.pi)


def _psi_source(points, a, b):
    """The streamfunction at points of surface panels of unit source. Its jump is thrown straight
    out of the panel, so it crosses no node of the surface."""
    x, y, d, _ = _local(points, a, b)
    x2 = x - d
    inside = np.where(np.abs(y) < 1e-12, 0.0, -y)
    one, two = np.arctan2(x, inside), np.arctan2(x2, inside)
    return (x * one - x2 * two + y * (_log(x, y) - _log(x2, y))) / (2 * np.pi)


def _psi_wake(points, a, b):
    """The same of wake panels whose source is (1, 0) and (0, 1) at the ends, the jump thrown
    down the wake."""
    x, y, d, _ = _local(points, a, b)
    x2 = x - d
    one, two = np.arctan2(-y, -x), np.arctan2(-y, -x2)
    even = x * one - x2 * two + y * (_log(x, y) - _log(x2, y))
    moment = 0.5 * ((x * x + y * y) * one - (x2 * x2 + y * y) * two + y * d)
    second = (x * even - moment) / d
    return (even - second) / (2 * np.pi), second / (2 * np.pi)


def _speeds(points, a, b):
    """(vortex first end, second end, source first end, second end): each the velocity (..., 2)
    at points from panels whose strength runs from 1 to 0 or from 0 to 1."""
    x, y, d, t = _local(points, a, b)
    x2 = x - d
    log = _log(x, y) - _log(x2, y)
    angle = np.arctan2(y * d, x * x2 + y * y)
    # on the panel itself the two sides differ by the sheet; the mean is what a wake node feels
    angle = np.where(np.abs(y) < 1e-9, 0.0, angle)
    p, q = (x * angle - y * log) / d, (x * log - d + y * angle) / d
    n = np.stack([-t[:, 1], t[:, 0]], 1)

    def world(along, out):
        return (along[..., None] * t + out[..., None] * n) / (2 * np.pi)
    return (world(angle - p, -(log - q)), world(p, -q), world(log - q, angle - p), world(q, p))


class Outer:
    """The panel method of one section: everything that does not depend on the angle."""

    def __init__(self, nodes):
        self.p = p = np.asarray(nodes, float)
        self.n = n = len(p)
        self.a, self.b = p[:-1], p[1:]
        self.ds = np.hypot(*(self.b - self.a).T)
        self.s = np.r_[0, np.cumsum(self.ds)]
        first, last = p[0] - p[1], p[-1] - p[-2]
        first, last = first / np.hypot(*first), last / np.hypot(*last)
        out = first + last
        self.out = out = out / np.hypot(*out)
        gap = p[0] - p[-1]
        size = float(np.hypot(*gap))
        self.gap = abs(out[0] * gap[1] - out[1] * gap[0])      # across the flow
        self.sharp = size < SHARP
        self.slope = float(first[0] * last[1] - first[1] * last[0])   # how fast the edge thins
        a = np.zeros((n + 1, n + 1))
        one, two = _psi_vortex(p, self.a, self.b)
        a[:n, :n - 1] += one
        a[:n, 1:n] += two
        self.te_source = self.te_vortex = 0.0
        if not self.sharp:
            along = gap / size
            self.te_source = 0.5 * abs(out[0] * along[1] - out[1] * along[0])
            self.te_vortex = 0.5 * float(out @ along)
            v = sum(_psi_vortex(p, p[-1:], p[:1]))[:, 0]
            w = _psi_source(p, p[-1:], p[:1])[:, 0]
            both = self.te_source * w + self.te_vortex * v
            a[:n, n - 1] += both
            a[:n, 0] -= both
        a[:n, n] = -1.0
        a[n, 0] = a[n, n - 1] = 1.0                            # Kutta
        free = np.zeros((n + 1, 2))
        free[:n, 0], free[:n, 1] = -p[:, 1], p[:, 0]
        if self.sharp:
            # the two trailing-edge nodes are one point: the speed (upper less lower vorticity)
            # runs straight into it
            a[n - 1] = 0
            a[n - 1, [n - 1, n - 2, n - 3, 0, 1, 2]] = 1, -2, 1, -1, 2, -1
            free[n - 1] = 0
        self.lu = lu_factor(a)
        self.gamma = lu_solve(self.lu, free)[:n]               # for speeds along x and along y
        self.surface_sources = self._answer(_psi_source(p, self.a, self.b))

    def _answer(self, psi):
        right = np.zeros((self.n + 1, psi.shape[1]))
        right[:self.n] = -psi
        if self.sharp:
            right[self.n - 1] = 0
        return lu_solve(self.lu, right)[:self.n]

    def inviscid(self, alpha):
        return self.gamma @ [math.cos(alpha), math.sin(alpha)]

    def velocity(self, points):
        """Velocity at points for a unit vorticity of each node (points, 2, nodes)."""
        points = np.atleast_2d(points)
        one, two, _, _ = _speeds(points, self.a, self.b)
        out = np.zeros((len(points), 2, self.n))
        out[:, :, :-1] += np.moveaxis(one, 1, 2)
        out[:, :, 1:] += np.moveaxis(two, 1, 2)
        if not self.sharp:
            v1, v2, s1, s2 = _speeds(points, self.p[-1:], self.p[:1])
            both = (self.te_source * (s1 + s2) + self.te_vortex * (v1 + v2))[:, 0]
            out[:, :, -1] += both
            out[:, :, 0] -= both
        return out

    def wake(self, alpha, count=None):
        """Nodes along the streamline that leaves the trailing edge, spaced wider and wider."""
        count = count or max(16, self.n // 10 + 8)
        first = 0.5 * (self.ds[0] + self.ds[-1])
        lo, hi = 1.0001, 3.0
        for _ in range(60):
            r = 0.5 * (lo + hi)
            lo, hi = (r, hi) if first * (r ** (count - 1) - 1) / (r - 1) < WAKE_CHORDS else (lo, r)
        gamma, free = self.inviscid(alpha), np.array([math.cos(alpha), math.sin(alpha)])

        def way(at):
            v = free + self.velocity(at)[0] @ gamma
            return v / np.hypot(*v)
        at = 0.5 * (self.p[0] + self.p[-1])
        points, heading = [at], self.out
        for k in range(count - 1):
            step = first * r ** k
            guess = way(at + step * heading)
            mean = heading + guess
            at = at + step * mean / np.hypot(*mean)
            heading = way(at)
            points.append(at)
        return np.array(points)


class Coupled:
    """The outer flow at one angle with its wake: u = inviscid + D m, m the mass defect u delta*."""

    def __init__(self, outer, alpha):
        self.outer, self.alpha = outer, alpha
        n = outer.n
        w = self.w = outer.wake(alpha)
        nw = self.nw = len(w)
        self.total = n + nw
        steps = np.hypot(*np.diff(w, axis=0).T)
        self.s = np.r_[outer.s, outer.s[-1] + np.r_[0, np.cumsum(steps)]]
        self.x = np.r_[outer.p[:, 0], w[:, 0]]
        # sources on the wake: straight between the panels' middles and the nodes, or the speed at
        # a node would be infinite; at the trailing edge, the sum of the two sides' last panels
        middle = 0.5 * (w[1:] + w[:-1])
        last = w[-1] + (w[-1] - middle[-1])
        knots = np.vstack([w[:1], np.stack([middle, w[1:]], 1).reshape(-1, 2), last])
        spread = np.zeros((len(knots), n - 1 + nw - 1))        # panels' strengths -> knots
        spread[0, [0, n - 2]] = 1
        for j in range(nw - 1):
            spread[2 * j + 1, n - 1 + j] = 1
            spread[2 * j + 2, n - 1 + j] += 0.5 if j < nw - 2 else 1.0
            if j < nw - 2:
                spread[2 * j + 2, n + j] += 0.5
        spread[-1, -1] = 1

        def on_knots(first, second):
            at = np.zeros((len(first), len(knots)))
            at[:, :-1] += first
            at[:, 1:] += second
            return at @ spread
        blown = outer._answer(on_knots(*_psi_wake(outer.p, knots[:-1], knots[1:])))
        blown[:, :n - 1] += outer.surface_sources
        tangent = np.gradient(w, self.s[n:], axis=0)
        tangent /= np.hypot(*tangent.T)[:, None]
        free = np.array([math.cos(alpha), math.sin(alpha)])
        from_gamma = np.einsum("pcn,pc->pn", outer.velocity(w[1:]), tangent[1:])
        _, _, s1, s2 = _speeds(w[1:], outer.a, outer.b)
        near = np.einsum("pjc,pc->pj", s1 + s2, tangent[1:])
        _, _, s1, s2 = _speeds(w[1:], knots[:-1], knots[1:])
        own = on_knots(*(np.einsum("pjc,pc->pj", q, tangent[1:]) for q in (s1, s2)))
        own[:, :n - 1] += near
        gamma = outer.inviscid(alpha)
        self.inviscid = np.r_[gamma, gamma[-1], tangent[1:] @ free + from_gamma @ gamma]
        by_source = np.vstack([blown, blown[-1:], from_gamma @ blown + own])
        # panel strengths from the signed mass defect at the nodes
        to_source = np.zeros((n - 1 + nw - 1, self.total))
        i = np.arange(n - 1)
        to_source[i, i], to_source[i, i + 1] = -1 / outer.ds, 1 / outer.ds
        i = np.arange(nw - 1)
        to_source[n - 1 + i, n + i], to_source[n - 1 + i, n + i + 1] = -1 / steps, 1 / steps
        self.by_mass = by_source @ to_source                   # signed speed per signed mass
        # the dead air behind a blunt edge, closing down the wake
        self.dead = np.zeros(self.total)
        if outer.gap > SHARP:
            far = (self.s[n:] - self.s[n]) / (GAP_FADE * outer.gap)
            slope = min(3 / GAP_FADE, max(-3 / GAP_FADE, outer.slope))
            self.dead[n:] = np.where(far < 1, outer.gap * (1 + (2 + GAP_FADE * slope) * far)
                                     * (1 - far) ** 2, 0.0)


# ── the boundary layer's closure ────────────────────────────────────────────

def _least(a, b):
    return np.where(np.real(a) < np.real(b), a, b)


def _most(a, b):
    return np.where(np.real(a) > np.real(b), a, b)


@dataclass
class Stream:
    """The free stream the layer is in."""
    reynolds: float
    mach: float = 0.0
    ncrit: float = 9.0

    def __post_init__(self):
        m2 = self.mach ** 2
        self.beta = math.sqrt(1 - m2)
        self.kt = m2 / (1 + self.beta) ** 2
        self.stagnation = 1 + 0.5 * (GAMMA - 1) * m2

    def true(self, u):
        """The Karman-Tsien speed for an incompressible one."""
        return u if self.mach == 0 else u * (1 - self.kt) / (1 - self.kt * u * u)

    def edge(self, u):
        """(speed, its Mach number squared, density over viscosity) at the layer's edge."""
        if self.mach == 0:
            return u, np.zeros_like(u), 1.0
        v = self.true(u)
        sound2 = self.stagnation / self.mach ** 2 - 0.5 * (GAMMA - 1) * v * v
        m2 = v * v / sound2
        warm = self.stagnation / (1 + 0.5 * (GAMMA - 1) * m2)
        thick = warm ** 1.5 * (1 + SUTHERLAND) / (warm + SUTHERLAND)
        return v, m2, warm ** (1 / (GAMMA - 1)) / thick

    def pressure(self, u):
        cp = 1 - u * u
        return cp if self.mach == 0 else cp / (self.beta + self.kt * (1 + self.beta) * cp / 2)


class At:
    """The closure at stations: theta, delta* (dead air taken off), the edge speed."""

    def __init__(self, kind, theta, delta, u, dead, stream):
        self.theta, self.delta = theta, delta
        self.v, self.m2, per = stream.edge(u)
        self.h = h = delta / theta
        self.dead_h = dead / theta
        hk = (h - 0.29 * self.m2) / (1 + 0.113 * self.m2)
        self.hk = hk = _most(hk, 1.00005 if kind == WAKE else 1.05)
        self.rt = rt = stream.reynolds * per * self.v * theta
        self.h2 = (0.064 / (hk - 0.8) + 0.251) * self.m2
        if kind == LAMINAR:
            t = hk - 4.35
            self.hs = np.where(hk.real < 4.35,
                               (0.0111 * t ** 2 - 0.0278 * t ** 3) / (hk + 1) + 1.528
                               - 0.0002 * (t * hk) ** 2, 0.015 * t ** 2 / hk + 1.528)
            self.cf = _laminar_cf(hk) / rt
            self.di = _laminar_di(hk) / rt
            return
        r = _most(rt, 200.0)
        logr = np.log(r)
        h0 = _least(3 + 400 / rt, 4.0)
        a = hk - h0 + 4 / logr
        a = np.where(hk.real < h0.real, 1.0, a)
        hs = np.where(hk.real < h0.real,
                      1.5 + 4 / r + 1.5 * (0.5 - 4 / r) * ((h0 - hk) / (h0 - 1)) ** 2 / (hk + 0.5),
                      1.5 + 4 / r + (hk - h0) ** 2 * (0.007 * logr / a ** 2 + 0.015 / hk))
        self.hs = hs = (hs + 0.028 * self.m2) / (1 + 0.014 * self.m2)
        self.us = us = _least(0.5 * hs * (1 - (hk - 1) / (h * GB)), 0.99995 if kind == WAKE else 0.98)
        self.thick = _least(3.15 * theta + 1.72 * theta / (hk - 1) + delta, 12 * theta)
        if kind == WAKE:
            self.cf = np.zeros_like(hk)
            log_part = hk - 1
        else:
            fc = np.sqrt(1 + 0.5 * (GAMMA - 1) * self.m2)
            e = -1.33 * hk
            e = np.where(e.real < -17, -20 + 3 * np.exp((_least(e, -17.0) + 17) / 3), e)
            b = _most(np.log(rt / fc) / math.log(10), 1.303)
            self.cf = (0.3 * np.exp(e) * b ** (-1.74 - 0.31 * hk)
                       + 0.00011 * (np.tanh(4 - hk / 0.875) - 1)) / fc
            log_part = _most(hk - 1 - GC / rt, 0.01)
        self.equal = np.sqrt(hs * (hk - 1) * log_part ** 2
                             / (2 * GA ** 2 * GB * (1 - us) * h * hk ** 2))
        self.kind = kind

    def dissipation(self, root):
        """2 cD / H* of a turbulent layer whose shear stress coefficient's root is *root*."""
        away = 0.995 - self.us
        outer = root ** 2 * away * 2 / self.hs
        stress = 0.3 * away ** 2 / (self.hs * self.rt)
        if self.kind == WAKE:
            slow = 2.2 * (1 - 1 / self.hk) ** 2 / self.hk / (self.hs * self.rt)
            return 2 * _most(outer + stress, slow)             # a wake has two such layers
        wall = (self.cf * self.us / self.hs * 0.5
                * (1 + np.tanh((self.hk - 1) * np.log(self.rt) / 2.1)))
        return _most(wall + outer + stress, _laminar_di(self.hk) / self.rt)

    def growth(self, n, ncrit):
        """d n / d xi of the most amplified wave."""
        inv = 1 / (self.hk - 1)
        f = -0.05 + 2.7 * inv - 5.5 * inv ** 2 + 3 * inv ** 3 + 0.1 * np.exp(-20 * inv)
        g = 0.028 / inv - 0.0345 * np.exp(-(3.87 * inv - 2.52) ** 2)
        start = 2.492 * inv ** 0.43 + 0.7 * (1 + np.tanh(14 * inv - 9.24))
        s = (np.log(self.rt) / math.log(10) - (start - 0.1)) / 0.2
        ramp = np.where(s.real <= 0, 0, np.where(s.real >= 1, 1, 3 * s ** 2 - 2 * s ** 3))
        return (ramp * f * g + 0.001 * (1 + np.tanh(5 * (n - ncrit)))) / self.theta

    def first_stress(self):
        """The root of the shear stress coefficient just after transition."""
        return CT_FACTOR * np.exp(-CT_POWER / (self.hk - 1)) * self.equal


def _laminar_cf(hk):
    t = np.where(np.abs(hk - 4.5) < 0.2, 1.0, hk - 4.5)
    return np.where(hk.real < 5.5, 0.0727 * (5.5 - hk) ** 3 / (hk + 1) - 0.07,
                    0.015 * (1 - 1 / t) ** 2 - 0.07)


def _laminar_di(hk):
    t = hk - 4
    return np.where(hk.real < 4, 0.00205 * _most(-t, 0.0) ** 5.5,
                    -0.0016 * t ** 2 / (1 + 0.02 * t ** 2)) + 0.207


# ── the discrete equations ──────────────────────────────────────────────────
# A station is (theta, delta*, third, u, xi): the third is n where laminar, else the root of the
# shear stress coefficient. Each interval gives three residuals.

def _interval(kind, one, two, dead1, dead2, stream):
    t1, d1, z1, u1, x1 = one
    t2, d2, z2, u2, x2 = two
    a, b = At(kind, t1, d1 - dead1, u1, dead1, stream), At(kind, t2, d2 - dead2, u2, dead2, stream)
    ratio = np.log((b.hk - 1) / (a.hk - 1))
    up = 1 - 0.5 * np.exp(-ratio ** 2 * (1.0 if kind == WAKE else 5.0) / b.hk ** 2)

    def lean(p, q):
        return (1 - up) * p + up * q
    log_u, log_x = np.log(b.v / a.v), np.log(x2 / x1)
    h = 0.5 * (a.h + a.dead_h + b.h + b.dead_h)
    if kind == WAKE:
        friction = drag = 0.0
    else:
        fa, fb = a.cf * x1 / t1, b.cf * x2 / t2
        mid = At(kind, 0.5 * (t1 + t2), 0.5 * (d1 + d2), 0.5 * (u1 + u2), 0.0 * t1, stream)
        friction = 0.25 * (fa + fb) + 0.5 * mid.cf * 0.5 * (x1 + x2) / mid.theta
        drag = lean(fa, fb)
    momentum = np.log(t2 / t1) + (2 + h - 0.5 * (a.m2 + b.m2)) * log_u - 0.5 * log_x * friction
    if kind == LAMINAR:
        da, db = a.di, b.di
    else:
        da, db = a.dissipation(z1), b.dissipation(z2)
    lost = lean(da * x1 / t1, db * x2 / t2)
    shape = (np.log(b.hs / a.hs) + (a.h2 / a.hs + b.h2 / b.hs + 1 - h) * log_u
             + log_x * (0.5 * drag - lost))
    dx = x2 - x1
    if kind == LAMINAR:
        third = z2 - z1 - 0.5 * (a.growth(z1, stream.ncrit) + b.growth(z2, stream.ncrit)) * dx
        return momentum, shape, third
    ratio = WAKE_LENGTH if kind == WAKE else 1.0
    thick, delta = 0.5 * (a.thick + b.thick), 0.5 * (a.delta + b.delta)
    rt, hk, cf = 0.5 * (a.rt + b.rt), lean(a.hk, b.hk), lean(a.cf, b.cf)
    # (the 0.01 here and in `At` only keeps a passing state's root real)
    off = hk - 1 if kind == WAKE else _most(hk - 1 - GC / rt, 0.01)
    pull = (0.5 * cf - (off / (GA * ratio * hk)) ** 2) / (GB * delta)
    third = (2 * thick * (np.log(z2 / z1) - pull * dx + log_u)
             - KLAG / (GB * (1 + 0.5 * (a.us + b.us)))
             * (lean(a.equal, b.equal) - ratio * lean(z1, z2)) * dx)
    return momentum, shape, third / (0.5 * (t1 + t2)) * 0.1


def _stagnation(one, two, stream):
    """The first node's equations: similar flow at the stagnation point, from the state the first
    two nodes point back to (Fidkowski 2022, section IV.C)."""
    t1, d1, z1, u1, x1 = one
    t2, d2, _, u2, x2 = two
    w = x2 / (x2 - x1)
    t, d = w * t1 + (1 - w) * t2, w * d1 + (1 - w) * d2
    rate = (u1 * x2 ** 2 - u2 * x1 ** 2) / (x1 * x2 * (x2 - x1))
    slow = 1e-6 * np.ones_like(rate)
    at = At(LAMINAR, t, d, slow, 0.0 * t, stream)
    scale = at.v / (rate * (1 - stream.kt)) / t                # xi / theta at that speed
    momentum = 2 + at.h - 0.5 * at.cf * scale
    shape = 1 - at.h + 0.5 * at.cf * scale - at.di * scale
    return momentum, shape, z1


def _change(one, two, dead2, stream, forced, held=False):
    """An interval in which the layer turns turbulent, at n = ncrit or at *forced* from its first
    node: laminar up to there and turbulent after. *held*: at *forced* whatever n is. Returns the
    residuals and how far along."""
    t1, d1, z1, u1, x1 = one
    t2, d2, z2, u2, x2 = two
    whole = x2 - x1

    def state(f):
        return (t1 + f * (t2 - t1), d1 + f * (d2 - d1), stream.ncrit + 0.0 * f,
                u1 + f * (u2 - u1), x1 + f * whole)
    # n grows over the interval at the mean of its two nodes' rates, as over any other, so the place
    # passes a node without a jump. Fidkowski's eq. 18 takes the second rate at the transition point
    # itself: the shape there leans towards the turbulent node's as the point moves along, n then
    # reaches ncrit at several places or none, and Newton jumps between them.
    rate = 0.5 * (At(LAMINAR, t1, d1, u1, 0.0 * t1, stream).growth(z1, stream.ncrit)
                  + At(LAMINAR, t2, d2, u2, 0.0 * t2, stream).growth(stream.ncrit, stream.ncrit))
    f = 1.0 + 0.0 * t1 if held or np.any(rate.real <= 0) else (stream.ncrit - z1) / (rate * whole)
    if forced is not None:
        f = _least(f, forced / whole)
    f = _least(_most(f, 1e-6 + 0.0 * t1), 1 - 1e-6 + 0.0 * t1)
    t, d, n, u, x = state(f)
    zero = 0.0 * t1
    m1, s1, _ = _interval(LAMINAR, one, (t, d, n, u, x), zero, zero, stream)
    root = At(TURBULENT, t, d, u, zero, stream).first_stress()
    m2, s2, lag = _interval(TURBULENT, (t, d, root, u, x), two, zero, dead2, stream)
    return (m1 + m2, s1 + s2, lag), float(np.ravel(np.real(f))[0])


@dataclass
class State:
    """The layer at every node, and which nodes are turbulent."""
    theta: np.ndarray
    delta: np.ndarray
    third: np.ndarray
    u: np.ndarray                # along the flow; positive but for a moment next to stagnation
    turbulent: np.ndarray
    stag: int                    # the last node of the lower side
    alpha_deg: float = None      # the angle it was solved at

    def copy(self):
        return State(*(v.copy() for v in (self.theta, self.delta, self.third, self.u, self.turbulent)),
                     self.stag, self.alpha_deg)


@dataclass
class Result:
    alpha_deg: float
    converged: bool
    iterations: int
    residual: float
    cl: float = None
    cd: float = None
    cd_friction: float = None
    cd_pressure: float = None
    cm: float = None
    xtr_upper: float = None
    xtr_lower: float = None
    cp_min: float = None              # the least pressure coefficient on the section, and where
    x_cp_min: float = None
    mach_max: float = 0.0
    separated_upper: float = None     # x where the turbulent upper layer leaves for good, or None
    separated_lower: float = None
    details: dict = field(default_factory=dict)


class Section:
    """One section, panelled once and solved at many angles.

        s = Section(coords); r, state = s.solve(4.0, Stream(1e6)); r2, _ = s.solve(5.0, stream, state)
    """

    def __init__(self, coords, panels=PANELS, edge=THIN_EDGE):
        self.nodes = panelled(opened(coords, edge), panels)
        self.outer = Outer(self.nodes)
        self.chord_x = (float(self.nodes[:, 0].min()), float(self.nodes[:, 0].max()))
        self._at = {}

    def coupled(self, alpha_deg):
        got = self._at.get(alpha_deg)
        if got is None:
            if len(self._at) > 3:
                self._at.clear()
            got = self._at[alpha_deg] = Coupled(self.outer, math.radians(alpha_deg))
        return got

    # ── inviscid ────────────────────────────────────────────────────────────
    def inviscid(self, alpha_deg, mach=0.0):
        """(cl, cm, pressure coefficient at `nodes`) with no viscosity at all."""
        stream = Stream(1e6, mach)
        cp = stream.pressure(self.outer.inviscid(math.radians(alpha_deg)))
        cl, _, cm = self.forces(cp, alpha_deg)
        return cl, cm, cp

    def forces(self, cp, alpha_deg):
        p = np.vstack([self.nodes, self.nodes[:1]])
        c = np.r_[cp, cp[0]]
        d = np.diff(p, axis=0)
        mean = 0.5 * (c[1:] + c[:-1])
        # outward normal times length of a clockwise outline is (-dy, dx); pressure pushes in
        fx, fy = mean * d[:, 1], -mean * d[:, 0]
        ca, sa = math.cos(math.radians(alpha_deg)), math.sin(math.radians(alpha_deg))
        r = p - [0.25, 0.0]
        along = np.einsum("ij,ij->i", d, r[:-1]), np.einsum("ij,ij->i", d, r[1:])
        # nose up is positive: the moment of the pressure's push, varying straight along a panel
        cm = np.sum((c[:-1] * (2 * along[0] + along[1]) + c[1:] * (along[0] + 2 * along[1])) / 6)
        return (float(np.sum(fy * ca - fx * sa)), float(np.sum(fx * ca + fy * sa)), float(cm))

    # ── the sides ───────────────────────────────────────────────────────────
    def _sides(self, co, state):
        n = self.outer.n
        lower = np.arange(state.stag, -1, -1)
        upper = np.arange(state.stag + 1, n)
        wake = np.arange(n, co.total)
        return lower, upper, wake

    @staticmethod
    def _xi(co, state, n):
        i, j = state.stag, state.stag + 1
        ul, uu = state.u[i], state.u[j]
        whole = ul + uu
        at = (uu * co.s[i] + ul * co.s[j]) / whole
        xi = np.abs(co.s - at)
        return at, np.maximum(xi, 1e-9), ((co.s[j] - at) / whole, (co.s[i] - at) / whole)

    def _trips(self, co, trip, stream):
        """Arc length of each side's forced transition, or None: (upper, lower). A trip nearer the
        stagnation point than the layer can be turbulent (LEAST_TRIP) acts where it first can, by
        Thwaites' laminar layer in the inviscid flow, so the place depends on the angle only."""
        out = []
        x, s, q = self.nodes[:, 0], self.outer.s, co.inviscid[:self.outer.n]
        nose = int(np.argmin(x))
        for at, span, sign in ((trip[0], slice(nose, None), 1), (trip[1], slice(nose, None, -1), -1)):
            if at is None or at >= 1:
                out.append(None)
                continue
            place = self.chord_x[0] + at * (self.chord_x[1] - self.chord_x[0])
            xs = np.maximum.accumulate(x[span])
            arc = float(np.interp(place, xs, s[span]))
            still = self._still(q, s)
            fine = still + sign * np.linspace(0, 0.5, 1001)
            u = sign * np.interp(fine, s, q)
            u = np.maximum(u, 1e-9)
            growth = np.r_[0, np.cumsum(0.5 * (u[1:] ** 5 + u[:-1] ** 5))] * 0.0005
            rt = np.sqrt(0.45 * growth / u ** 4 * stream.reynolds)
            able = np.flatnonzero(rt >= LEAST_TRIP)
            if len(able) and sign * (fine[able[0]] - arc) > 0:
                arc = float(fine[able[0]])
            elif not len(able):
                arc = None
            out.append(arc)
        return out

    def _still(self, q, s):
        """Arc length of the inviscid stagnation point."""
        change = np.flatnonzero((q[:-1] <= 0) & (q[1:] > 0))
        i = int(change[np.argmin(np.abs(change - np.argmin(self.nodes[:, 0])))])
        return float(s[i] - q[i] * (s[i + 1] - s[i]) / (q[i + 1] - q[i]))

    @staticmethod
    def _amplify(state, stream, side, xi):
        """n at the nodes of a side with the layer as it is, all of them taken as laminar, and its
        rate of growth there."""
        here = At(LAMINAR, state.theta[side], state.delta[side], np.maximum(state.u[side], 1e-6),
                  np.zeros(len(side)), stream)
        plain = here.growth(np.full(len(side), -1e9), stream.ncrit).tolist()
        extra, x = (0.001 / state.theta[side]).tolist(), xi[side].tolist()
        n, rate, c = [0.0], [plain[0]], stream.ncrit
        for i in range(1, len(x)):
            half = 0.5 * (x[i] - x[i - 1])
            base, slope = n[-1] + half * (plain[i] + rate[-1]), half * extra[i]
            # n = base + slope (1 + tanh 5 (n - ncrit)), of which the right side can be steep: Newton
            # held between its bounds (Picard's iteration creeps or cycles there)
            lo, hi, v = base, base + 2 * slope, base
            for _ in range(60):
                th = math.tanh(5 * (v - c))
                miss = v - base - slope * (1 + th)
                if abs(miss) < 1e-13 * max(1.0, abs(v)):
                    break
                lo, hi = (lo, v) if miss > 0 else (v, hi)
                v -= miss / (1 - 5 * slope * (1 - th * th) or 1e-9)
                if not lo < v < hi:
                    v = 0.5 * (lo + hi)
            n.append(v)
            rate.append(plain[i] + extra[i] * (1 + math.tanh(5 * (v - c))))
        return np.array(n), np.array(rate)

    # ── Newton ──────────────────────────────────────────────────────────────
    def _system(self, co, state, stream, trips, side_turn, held=False):
        """Residuals (3 a node) and their derivatives with theta, delta*, third and u."""
        n, total = self.outer.n, co.total
        at, xi, (dl, du) = self._xi(co, state, n)
        lower, upper, wake = self._sides(co, state)
        res = np.zeros((total, 3))
        jac = [np.zeros((3 * total, total)) for _ in range(4)]
        jx = np.zeros(3 * total)                               # with the stagnation point's place
        turns = {}

        def put(call, a, b):
            m = len(a)
            base = np.empty((10, m))
            for q, idx in enumerate((a, b)):
                for v, values in enumerate((state.theta, state.delta, state.third, state.u, xi)):
                    base[5 * q + v] = values[idx]
            z = np.repeat(base[:, None, :], 10, 1).astype(complex)
            z[np.arange(10), np.arange(10)] += 1j * STEP
            got = call(z[:5], z[5:])
            return got, base

        def store(got, a, b, rows):
            for e, r in enumerate(got):
                r = np.broadcast_to(r, (10, len(a)))
                row = 3 * rows + e
                res[rows, e] = r[0].real
                d = r.imag / STEP
                for v in range(4):
                    jac[v][row, a] += d[v]
                    jac[v][row, b] += d[5 + v]
                # xi of a lower node grows with the stagnation point's place, of the others falls
                way = np.where(a <= state.stag, 1.0, -1.0)
                jx[row] += way * (d[4] + d[9])

        lam_a, lam_b, tur_a, tur_b = [], [], [], []
        for name, side, trip, sign in (("lower", lower, trips[1], -1), ("upper", upper, trips[0], 1)):
            turn = side_turn[name]
            got, _ = put(lambda p, q: _stagnation(p, q, stream), side[:1], side[1:2])
            store(got, side[:1], side[1:2], side[:1])
            lam_a += list(side[:turn - 1])
            lam_b += list(side[1:turn])
            if turn < len(side):
                a, b = side[turn - 1:turn], side[turn:turn + 1]
                forced = None
                if trip is not None:
                    gone = (trip - co.s[a[0]]) * sign
                    if gone <= abs(co.s[b[0]] - co.s[a[0]]):
                        forced = max(gone, 1e-6 * abs(co.s[b[0]] - co.s[a[0]]))
                got, _ = put(lambda p, q: self._hold(turns, name, _change(
                    p, q, 0.0 * p[0], stream, forced, held)), a, b)
                store(got, a, b, b)
                tur_a += list(side[turn:-1])
                tur_b += list(side[turn + 1:])
        for kind, a, b in ((LAMINAR, lam_a, lam_b), (TURBULENT, tur_a, tur_b), (WAKE, wake[:-1], wake[1:])):
            a, b = np.asarray(a, int), np.asarray(b, int)
            if len(a):
                got, _ = put(lambda p, q: _interval(kind, p, q, co.dead[a], co.dead[b], stream), a, b)
                store(got, a, b, b)
        # the wake starts with both sides' layers and the dead air
        w, ends = n, (0, n - 1)
        th, de = state.theta, state.delta
        res[w, 0] = (th[w] - th[0] - th[n - 1]) / th[w]
        res[w, 1] = (de[w] - de[0] - de[n - 1] - self._gap(co)) / th[w]
        jac[0][3 * w, [w, *ends]] = np.array([1, -1, -1]) / th[w]
        jac[1][3 * w + 1, [w, *ends]] = np.array([1, -1, -1]) / th[w]
        roots, by = [], []
        for e in ends:
            if state.turbulent[e]:
                roots.append(state.third[e])
                by.append((0, 0, 1, 0))
            else:
                z = np.repeat(np.array([[th[e]], [de[e]], [state.u[e]]]), 3, 1).astype(complex)
                z[np.arange(3), np.arange(3)] += 1j * STEP
                r = At(TURBULENT, z[0], z[1], z[2], 0 * z[0], stream).first_stress()
                roots.append(r[0].real)
                d = r.imag / STEP
                by.append((d[0], d[1], 0, d[2]))
        whole = th[0] + th[n - 1]
        mean = (roots[0] * th[0] + roots[1] * th[n - 1]) / whole
        res[w, 2] = state.third[w] - mean
        jac[2][3 * w + 2, w] = 1
        for e, r, d in zip(ends, roots, by):
            share = th[e] / whole
            jac[0][3 * w + 2, e] -= (r - mean) / whole + share * d[0]
            for v in (1, 2, 3):
                jac[v][3 * w + 2, e] -= share * d[v]
        jac[3][:, state.stag] += jx * dl
        jac[3][:, state.stag + 1] += jx * du
        return res, jac, xi, at, turns

    @staticmethod
    def _hold(turns, name, got):
        turns[name] = got[1]
        return got[0]

    @staticmethod
    def _gap(co):
        return co.dead[co.outer.n]

    def _flags(self, co, state, stream, trips):
        """Find where each side turns now, and give nodes that changed kind a value of the new."""
        n = self.outer.n
        at, xi, _ = self._xi(co, state, n)
        lower, upper, wake = self._sides(co, state)
        turn = {}
        for name, side, trip, sign in (("lower", lower, trips[1], -1), ("upper", upper, trips[0], 1)):
            x = xi[side]
            amps, _ = self._amplify(state, stream, side, xi)
            i = int(np.argmax(amps >= stream.ncrit)) if amps.max() >= stream.ncrit else len(side)
            # past the first turbulent node there is no laminar layer to say how n grows
            known = np.flatnonzero(state.turbulent[side])
            i = min(i, int(known[0]) + 2 if len(known) else i)
            if trip is not None:
                i = min(i, int(np.searchsorted(x, (trip - at) * sign)))
            i = max(i, 2)
            turn[name] = i
            was = state.turbulent[side].copy()
            state.third[side[:i]] = amps[:i]
            self._become(state, side, stream, xi, i, was)
        return turn

    def _place(self, co, state, side, turn, f=0.5):
        """Arc length of transition the share *f* into the interval before `side[turn]`."""
        if turn >= len(side):
            return float(co.s[side[-1]])
        a, b = side[turn - 1], side[turn]
        return float(co.s[a] + f * (co.s[b] - co.s[a]))

    def _held_flags(self, co, state, stream, trips, places):
        """With transition held at *places* (arc lengths, by side): the first turbulent node of each
        side, and how far from its place the amplification of the layer as it is now would put it,
        in panels (positive downstream). Past the place there is no laminar layer to march, so the
        growth at the place is carried on."""
        at, xi, _ = self._xi(co, state, self.outer.n)
        lower, upper, _ = self._sides(co, state)
        turn, off = {}, {}
        for name, side, trip, sign in (("lower", lower, trips[1], -1), ("upper", upper, trips[0], 1)):
            x = xi[side]
            here = float(np.clip((places[name] - at) * sign, x[1] + 1e-3 * (x[2] - x[1]), x[-1]))
            i = len(side) if here >= x[-1] * (1 - 1e-9) else int(np.searchsorted(x, here, "right"))
            i = max(i, 2)
            was = state.turbulent[side].copy()
            self._become(state, side, stream, xi, i, was)
            old = np.flatnonzero(was[:i])
            if len(old) and old[0] > 1:
                # nodes laminar again get the shape of the last node that was
                a, k = side[old[0] - 1], side[old]
                state.theta[k] = state.theta[a] * np.sqrt(xi[k] / xi[a])
                state.delta[k] = state.theta[k] * state.delta[a] / state.theta[a]
            turn[name] = i
            n, rate = self._amplify(state, stream, side[:min(i + 1, len(side))], xi)
            state.third[side[:i]] = n[:i]
            if n.max() >= stream.ncrit:
                j = max(1, int(np.argmax(n >= stream.ncrit)))
                want = x[j - 1] + (x[j] - x[j - 1]) * (stream.ncrit - n[j - 1]) / (n[j] - n[j - 1])
            else:
                # further on than the layer is laminar: the last laminar growth carried on
                want = min(x[-1], max(x[len(n) - 1], x[i - 1] + (stream.ncrit - n[i - 1]) / max(rate[i - 1], 1e-9)))
            if trip is not None:
                want = min(want, max((trip - at) * sign, x[1]))
            j = min(i, len(side) - 1)
            off[name] = float((want - here) / (x[j] - x[j - 1])), (want - here) * sign, x[j] - x[j - 1]
        return turn, off

    def _become(self, state, side, stream, xi, i, was):
        """Nodes of a side laminar before *i* and turbulent from it on, with a shear stress."""
        state.turbulent[side[:i]] = False
        state.turbulent[side[i:]] = True
        new = np.flatnonzero(~was[i:]) + i
        if len(new):
            k = side[new]
            here = At(TURBULENT, state.theta[k], state.delta[k], np.maximum(state.u[k], 1e-6),
                      np.zeros(len(k)), stream)
            first = here.first_stress()
            after = np.flatnonzero(was[i:]) + i
            if len(after):
                first = np.interp(xi[k], [xi[side[i]], xi[side[after[0]]]],
                                  [first[0], state.third[side[after[0]]]])
            state.third[k] = np.clip(first, 1e-4, 0.4)

    def _restag(self, co, state):
        """Move the stagnation point to where the speed along the outline changes sign."""
        n = self.outer.n
        q = state.u[:n].copy()
        q[:state.stag + 1] *= -1
        change = np.flatnonzero((q[:-1] <= 0) & (q[1:] > 0))
        if not len(change):
            return False
        new = int(change[np.argmin(np.abs(change - state.stag))])
        new = min(max(new, 3), n - 5)
        old, state.stag = state.stag, new
        state.u[:new + 1], state.u[new + 1:n] = -q[:new + 1], q[new + 1:]
        state.u[:n] = np.where(state.u[:n] < 1e-5, 1e-5, state.u[:n])
        if new != old:
            lo, hi = min(new, old) + 1, max(new, old) + 1
            # nodes that changed side take the state of the side they joined, next to them
            near = min(hi, n - 2) if new < old else max(lo - 1, 1)
            for v in (state.theta, state.delta, state.third):
                v[lo:hi] = v[near]
            state.turbulent[lo:hi] = state.turbulent[near]
        return True

    def solve(self, alpha_deg, stream, start=None, trip=(None, None), iterations=MAX_ITERATIONS,
              stop=None):
        """(Result, State) at one angle, from *start* (a neighbour's State) or from nothing. Where
        that jump is too long it is walked to, from *start*'s angle or from the easiest one, so an
        angle is not lost for how it was asked. A Result that is not `converged` holds no figures.
        *stop*() ends it early."""
        first = got, state = self.jump(alpha_deg, stream, start, trip, iterations, stop)
        homes = [] if start is None or start.alpha_deg is None else [start]
        for home in (*homes, *(HOMES if not got.converged else ())):
            if got.converged or (stop is not None and stop()):
                break
            if not isinstance(home, State):
                if abs(home - alpha_deg) < 1e-9:
                    continue
                at, home = self.jump(home, stream, None, trip, iterations, stop)
                if not at.converged:
                    continue
            way = self.walk(home, alpha_deg, stream, trip, iterations, stop)
            if way and way[-1][0].alpha_deg == alpha_deg:
                return way[-1]
        return first

    def walk(self, home, alpha_deg, stream, trip=(None, None), iterations=MAX_ITERATIONS, stop=None):
        """[(Result, State)] converged on the way from *home* (a State) to *alpha_deg*, in steps of
        WALK degrees or less, halved where one fails; the last is at *alpha_deg* if it was reached."""
        way, far = [], alpha_deg - home.alpha_deg
        step = min(WALK, abs(far) / 2)
        while step >= SMALLEST_STEP - 1e-9 and home.alpha_deg != alpha_deg:
            left = alpha_deg - home.alpha_deg
            to = alpha_deg if abs(left) <= step + 1e-9 else round(home.alpha_deg + math.copysign(step, far), 6)
            got, state = self.jump(to, stream, home, trip, iterations, stop)
            if got.converged:
                way.append((got, state))
                home = state
            else:
                step /= 2
            if stop is not None and stop():
                break
        return way

    @np.errstate(all="ignore")        # a passing state may be none a flow has; it is caught as not finite
    def jump(self, alpha_deg, stream, start=None, trip=(None, None), iterations=MAX_ITERATIONS,
             stop=None):
        """`solve` in one go: Newton's method straight at the angle, and no walk if it fails."""
        co = self.coupled(alpha_deg)
        trips = self._trips(co, trip, stream)
        total = co.total
        if start is None:
            state = self._begin(co, stream, trips)
        else:
            state = start.copy()
            sign = np.ones(total)
            sign[:state.stag + 1] = -1
            state.u = sign * (co.inviscid + co.by_mass @ (sign * state.u * state.delta))
            self._restag(co, state)
            state.u = np.maximum(state.u, 1e-4)
        worst, k, best, since = math.inf, 0, math.inf, 0
        lower, upper, _ = self._sides(co, state)
        places = {}
        for name, side in (("lower", lower), ("upper", upper)):
            laminar = np.flatnonzero(state.turbulent[side])
            places[name] = self._place(co, state, side, int(laminar[0]) if len(laminar) else len(side))
        kept = state.copy(), dict(places)
        held, near, holds, short_steps = False, False, 0, 0
        seen = {}
        turn = self._flags(co, state, stream, trips)
        for k in range(1, iterations + 1):
            if stop is not None and stop():
                break
            if held and near:
                held, near, best, since = False, False, math.inf, 0
                kept = state.copy(), dict(places)
                turn = self._flags(co, state, stream, trips)
            with np.errstate(all="ignore"):
                res, jac, xi, at, turns = self._system(
                    co, state, stream, (places["upper"], places["lower"]) if held else trips, turn, held)
            if held:
                res[~state.turbulent, 2] = 0                   # n is marched, and drives nothing
            sign = np.ones(total)
            sign[:state.stag + 1] = -1
            m = state.u * state.delta
            d = sign[:, None] * co.by_mass * sign
            short = sign * co.inviscid + d @ m - state.u
            worst = float(max(np.abs(res).max(), np.abs(short).max()))
            if not math.isfinite(worst):
                break
            if worst < TOLERANCE and not held:
                state.alpha_deg = alpha_deg
                return self._figures(co, state, stream, alpha_deg, k, worst, turn, turns, xi, at), state
            if worst < 0.5 * best:
                best, since = worst, 0
            else:
                since += 1
                if since > 22:
                    break
            by_theta, by_delta, by_third, by_u = jac
            by_u = by_u - by_delta * (state.delta / state.u)
            rows = np.empty((3 * total, 3 * total))
            rows[:, :total] = by_theta * state.theta
            rows[:, total:2 * total] = (by_delta / state.u + by_u @ d) * m
            rows[:, 2 * total:] = by_third
            right = -res.reshape(-1) - by_u @ short
            try:
                got = np.linalg.solve(rows, right)
            except np.linalg.LinAlgError:
                break
            if not np.isfinite(got).all():
                break
            dt, dm, dz = got[:total] * state.theta, got[total:2 * total] * m, got[2 * total:]
            if held:
                dz[~state.turbulent] = 0
            du = d @ dm + short
            dd = (dm - state.delta * du) / state.u
            keep = self._relax(state, dt, dd, dz, du)
            short_steps = short_steps + 1 if keep < 0.1 else 0
            if not held and holds < len(HOLD_NEAR) and (short_steps >= 2 or since >= 8):
                # transition wants out of its interval further than a tangent can say
                held, holds, best, since, short_steps = True, holds + 1, math.inf, 0, 0
                seen = {}
                state, places = kept[0].copy(), dict(kept[1])
                turn, off = self._held_flags(co, state, stream, trips, places)
                continue
            if since >= 4 and not held:
                # the place of transition jumping back and forth in its interval: go part of the way
                keep *= 0.5 if since < 12 else 0.25
            state.theta += keep * dt
            state.delta += keep * dd
            state.third += keep * dz
            state.u += keep * du
            tur = state.turbulent
            state.third[tur] = np.clip(state.third[tur], 1e-6, 0.5)
            if not self._restag(co, state):
                break
            self._bound(co, state, stream)
            if not held:
                turn = self._flags(co, state, stream, trips)
                continue
            turn, off = self._held_flags(co, state, stream, trips, places)
            if worst < (0.1 if holds == 1 else 0.01):
                near = True
                for name, (_, by, panel) in off.items():
                    step = self._next_place(seen.setdefault(name, {}), places[name], by, panel)
                    near = near and abs(step) < HOLD_NEAR[holds - 1] * panel
                    places[name] += step
                since = 0
                turn, off = self._held_flags(co, state, stream, trips, places)
        return Result(alpha_deg, False, k, worst), state

    @staticmethod
    def _next_place(seen, place, by, panel):
        """How far to move held transition that wants to move *by* (both along the outline). A bubble
        grows as transition moves back, and calls it forward by several times the move, so what is
        wanted is followed to where it is nothing: by its slope, and between two places once it has
        wanted to go both ways."""
        if by == 0:
            return 0.0
        last, seen["last"] = seen.get("last"), (place, by)
        seen[by > 0] = (place, by)
        if True in seen and False in seen:
            (a, u), (b, v) = seen[True], seen[False]
            if abs(b - a) > 1e-9 and (b - a) * u > 0:
                to = a + (b - a) * min(0.9, max(0.1, u / (u - v)))
                return to - place
            seen.pop(by < 0)                                   # the other side has moved on: start again
        steep = 2.0
        if last and abs(place - last[0]) > 1e-7 * panel:
            steep = min(50.0, max(1.0, (last[1] - by) / (place - last[0])))
        return float(np.clip(by / steep, -HOLD_PANELS * panel, HOLD_PANELS * panel))

    @staticmethod
    def _relax(state, dt, dd, dz, du):
        """The share of a Newton step that keeps every quantity physical."""
        w = 1.0
        for v, dv in ((state.theta, dt), (state.delta, dd)):
            r = dv / v
            w = min(w, 0.5 / max(-r.min(), 1e-30), 2.0 / max(r.max(), 1e-30))
        tur = state.turbulent
        top = state.third[tur].max()
        r = -dz[tur] / np.maximum(state.third[tur], 0.1 * top)
        w = min(w, 0.8 / max(r.max(), 1e-30), 0.05 / max(dz[tur].max(), 1e-30))
        if (~tur).any():
            w = min(w, 2.0 / max(np.abs(dz[~tur]).max(), 1e-30))
        return min(w, 0.2 / max(np.abs(du).max(), 1e-30))

    def _bound(self, co, state, stream):
        """No thinner a shape than the closure knows (its limit is on the kinematic one)."""
        _, m2, _ = stream.edge(state.u)
        least = np.full(co.total, 1.06)
        least[self.outer.n:] = 1.0005
        least = least * (1 + 0.113 * m2) + 0.29 * m2
        state.delta = np.maximum(state.delta, least * state.theta + co.dead)

    # ── a first guess ───────────────────────────────────────────────────────
    def _begin(self, co, stream, trips):
        """March the layer along each side and the wake in the inviscid flow; where it would
        separate, prescribe how its shape grows instead of the speed."""
        n, total = self.outer.n, co.total
        q = co.inviscid[:n]
        change = np.flatnonzero((q[:-1] <= 0) & (q[1:] > 0))
        stag = int(change[np.argmin(np.abs(change - np.argmin(self.nodes[:, 0])))]) if len(change) else n // 2
        sign = np.ones(total)
        sign[:stag + 1] = -1
        u = np.maximum(sign * co.inviscid, 1e-4)
        state = State(np.ones(total), np.ones(total), np.zeros(total), u, np.zeros(total, bool), stag)
        at, xi, _ = self._xi(co, state, n)
        lower, upper, wake = self._sides(co, state)
        with np.errstate(all="ignore"):
            for side, trip, way in ((lower, trips[1], -1), (upper, trips[0], 1)):
                i = side[0]
                rate = max(u[i] / xi[i], 1e-3)
                state.theta[i] = 0.29 / math.sqrt(stream.reynolds * rate)
                state.delta[i] = 2.24 * state.theta[i]
                self._march(co, state, stream, side, xi, None if trip is None else (trip - at) * way)
            w = wake[0]
            ends = [0, n - 1]
            state.theta[w] = state.theta[ends].sum()
            state.delta[w] = state.delta[ends].sum() + self._gap(co)
            roots = [state.third[e] if state.turbulent[e] else 0.05 for e in ends]
            state.third[w] = float(np.average(roots, weights=state.theta[ends]))
            state.turbulent[wake] = True
            self._march(co, state, stream, wake, xi, None)
        return state

    def _march(self, co, state, stream, side, xi, trip):
        wake = side[0] >= self.outer.n
        turbulent = wake
        for a, b in zip(side[:-1], side[1:]):
            one = [np.full(1, v[a], complex) for v in (state.theta, state.delta, state.third, state.u, xi)]
            grow = (xi[b] - xi[a]) / state.theta[a]
            turning = False
            here = [state.theta[a], state.delta[a], state.third[a], state.u[b]]
            if not turbulent:
                g = At(LAMINAR, *(np.array([v]) for v in (*here[:2], max(state.u[a], 1e-6))), np.zeros(1),
                       stream).growth(np.array([state.third[a]]), stream.ncrit)[0]
                turning = (state.third[a] + g * (xi[b] - xi[a]) >= stream.ncrit
                           or (trip is not None and xi[b] >= trip))
            kind = WAKE if wake else TURBULENT if turbulent else LAMINAR
            forced = None
            if turning:
                here[2] = 0.05
                if trip is not None and xi[b] >= trip:
                    forced = max(trip - xi[a], 1e-6 * (xi[b] - xi[a]))
            got = self._one_step(co, one, here, xi[b], kind, turning, forced, stream, grow,
                                 co.dead[a], co.dead[b])
            state.theta[b], state.delta[b], state.third[b], state.u[b] = got
            if turning:
                turbulent = True
            state.turbulent[b] = turbulent

    def _one_step(self, co, one, here, xb, kind, turning, forced, stream, grow, dead_a, dead_b):
        """The state at the next node of a march (theta, delta*, third, u)."""
        after = TURBULENT if turning else kind
        top = {LAMINAR: 3.8, TURBULENT: 2.5, WAKE: 9.0}[after]
        hk1 = float(np.real((one[1][0] - dead_a) / one[0][0]))
        given = here[3]

        def residual(y, target):
            z = np.repeat(np.array(y)[:, None], 4, 1).astype(complex)
            z[np.arange(4), np.arange(4)] += 1j * STEP
            two = (z[0], z[1], z[2], z[3], np.full(4, xb, complex))
            first = [np.repeat(v, 4) for v in one]
            if turning:
                got, _ = _change(first, two, 0.0 * z[0], stream, forced)
            else:
                got = _interval(kind, first, two, dead_a, dead_b, stream)
            last = (z[3] - given if target is None else (z[1] - dead_b) / z[0] - target)
            full = np.array([*(np.broadcast_to(g, 4) for g in got), last])
            return full[:, 0].real, full.imag / STEP

        for target in (None, "shape"):
            if target:
                if after == LAMINAR:
                    target = min(hk1 + 0.03 * grow, max(hk1, 6.0))
                    target = max(target, top)
                elif after == TURBULENT:
                    target = max(hk1 - 0.15 * grow, top) if not turning else max(hk1 - 0.15 * grow, 2.0)
                else:
                    target = hk1
                    for _ in range(6):
                        target -= ((target + 0.03 * grow * (target - 1) ** 3 - hk1)
                                   / (1 + 0.09 * grow * (target - 1) ** 2))
                    target = max(target, 1.01)
            y = list(here)
            if y[2] <= 0 and after != LAMINAR:
                y[2] = 0.05
            for _ in range(25):
                try:
                    r, j = residual(y, target)
                    step = np.linalg.solve(j, -r)
                except (np.linalg.LinAlgError, ValueError):
                    break
                if not np.isfinite(step).all():
                    break
                rel = [abs(step[0] / y[0]), abs(step[1] / y[1]), abs(step[3] / y[3]),
                       abs(step[2]) / (10 if after == LAMINAR else y[2])]
                w = min(1.0, 0.3 / max(max(rel), 1e-30))
                y = [v + w * s for v, s in zip(y, step)]
                y[1] = max(y[1], 1.02 * y[0] + dead_b)
                if max(rel) < 1e-7:
                    if target is None and (y[1] - dead_b) / y[0] > top:
                        break
                    if y[0] > 0 and y[3] > 0:
                        return y
        # neither way worked: a layer that thickens as the root of the distance
        k = 1.0 if kind == WAKE else math.sqrt(xb / float(np.real(one[4][0])))
        return [float(one[0][0].real) * k, float(one[1][0].real) * k,
                float(one[2][0].real) if not turning else 0.05, given]

    # ── the figures ─────────────────────────────────────────────────────────
    def _figures(self, co, state, stream, alpha_deg, count, worst, turn, turns, xi, at):
        n = self.outer.n
        q = state.u[:n].copy()
        q[:state.stag + 1] *= -1
        cp = stream.pressure(q)
        cl, _, cm = self.forces(cp, alpha_deg)
        last = At(WAKE, state.theta[-1:], state.delta[-1:], state.u[-1:], np.zeros(1), stream)
        cd = float(2 * state.theta[-1] * last.v[0] ** ((5 + last.h[0]) / 2))
        lower, upper, _ = self._sides(co, state)
        free = np.array([math.cos(math.radians(alpha_deg)), math.sin(math.radians(alpha_deg))])
        friction, places, gone = 0.0, {}, {}
        cf_all, hk_all = np.zeros(n), np.zeros(n)
        for name, side in (("lower", lower), ("upper", upper)):
            i = turn[name]
            for kind, part in ((LAMINAR, side[:i]), (TURBULENT, side[i:])):
                if len(part):
                    here = At(kind, state.theta[part], state.delta[part], state.u[part],
                              np.zeros(len(part)), stream)
                    cf_all[part], hk_all[part] = here.cf, here.hk
            v, m2, per = stream.edge(state.u[side])
            density = ((stream.stagnation / (1 + 0.2 * m2)) ** 2.5) if stream.mach else 1.0
            tau = cf_all[side] * density * v ** 2               # over half rho V^2
            pts = self.nodes[side]
            step = np.diff(pts, axis=0) @ free
            friction += float(np.sum(0.5 * (tau[1:] + tau[:-1]) * step))
            if i < len(side):
                a, b = side[i - 1], side[i]
                x = self.nodes[a, 0] + turns[name] * (self.nodes[b, 0] - self.nodes[a, 0])
            else:
                x = self.nodes[side[-1], 0]
            places[name] = float((x - self.chord_x[0]) / (self.chord_x[1] - self.chord_x[0]))
            # where the turbulent layer has no friction all the way to the trailing edge
            bad = cf_all[side] <= 0
            k = len(side)
            while k > i and bad[k - 1]:
                k -= 1
            gone[name] = float(self.nodes[side[k], 0]) if k < len(side) else None
        _, m2, _ = stream.edge(state.u[:n])
        return Result(alpha_deg, True, count, worst, cl, cd, friction, cd - friction, cm,
                      places["upper"], places["lower"], float(cp.min()),
                      float((self.nodes[int(cp.argmin()), 0] - self.chord_x[0])
                            / (self.chord_x[1] - self.chord_x[0])), float(np.sqrt(np.max(m2))),
                      gone["upper"], gone["lower"],
                      {"cp": cp, "cf": cf_all, "hk": hk_all, "theta": state.theta.copy(),
                       "delta": state.delta.copy(), "u": state.u.copy(), "xi": xi, "stag": state.stag})
