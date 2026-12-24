"""What several lifting surfaces do together in an airstream: lift, induced and profile drag,
moments, the load on each strip, where the stall starts, the neutral point, the stability and
control derivatives, and the angle and control that trim. Wings and tails, foils, fins, rudders,
sails, spoilers or vanes, in air, water or any other fluid well under its speed of sound.

    solve([Surface(...), ...], speed_m_s, alpha_deg= | cl= | lift_n=, density=, viscosity=, ...)

THE METHOD is a vortex lattice (Katz and Plotkin, Low-Speed Aerodynamics, chapter 12): every
surface is a sheet without thickness, cut in strips along the span and panels along the chord,
each panel a horseshoe vortex on its quarter chord whose legs run straight back, and no flow
through its three-quarter point. The sheet is kept flat along x: twist, camber and a control's
deflection turn the panel's normal and not its place, and the wake leaves along x whatever the
angle. So one factorised matrix serves every angle, sideslip, rate and deflection.
  camber, flaps   the slope each panel is given is the mean of the real one weighed as thin
                  aerofoil theory weighs it (Glauert), so a strip's two-dimensional lift is
                  exact for any mean line and any hinge, on any number of panels
  forces          Kutta and Joukowski on the bound vortices and on the legs over the surface
  induced drag    from the wake far behind (the Trefftz plane); the near-field figure is given
                  beside it, and the two disagreeing is a sign of a poor lattice
  compressible    Prandtl and Glauert's rule, as Goethert stretches it (x over beta)
  ground          the image below a ground parallel to x, along which the stream goes: alpha
                  tilts the sections and not where they stand
  sections        with polars, each strip's section is turned by the angle that makes its lift
                  the polar's at its own Reynolds number, on the section square to the sweep;
                  profile drag and the margin to the section's highest lift are read there
  cavitation      each section's least pressure by an inviscid panel method on its own outline
                  (Hess and Smith) at the strip's lift, against the vapour pressure
Nothing here knows the body the surfaces are fixed to, a rotor's stream over them, a free water
surface, or what the flow does after it separates.

AXES of the answer and of every point: x downstream, y to the right wing, z up, mm. Moments
about `cg_mm`: pitch nose up +, roll right wing down +, yaw nose right +. A surface's positive
lift is up for a wing, and to the LEFT (-y) for an upright fin drawn from root to tip; a control
turned + puts its trailing edge the other way (down; right on a fin). No FreeCAD here
(`tests/test_wing_solver.py`)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.linalg import lu_factor, lu_solve, solve_banded

from . import airfoil_shape
from .stress_inputs import NotMeasured

ASSUMPTIONS = (
    "thin surfaces in attached flow, small angles: the wake runs straight back and does not roll up",
    "the surfaces alone in one even stream: a body they are fixed to, gaps, a rotor's stream and a "
    "free water surface near them change the lift, the drag and the neutral point, and are not in "
    "the figures",
)
MACH_WARN, MACH_MOST = 0.6, 0.9
STALL_NONE = "a section's highest lift was not in its polar"
_THETA = np.linspace(0, math.pi, 2001)
_WEIGHT = 2 * (_THETA - np.sin(_THETA))            # thin aerofoil: lift = integral of slope d(this)
_XI = (1 - np.cos(_THETA)) / 2


@dataclass
class Surface:
    """One lifting surface, drawn from its root to its tip (`symmetric`: and mirrored in y = 0).

    stations  [{y_mm, x_le_mm, z_mm, chord_mm, twist_deg, coords}], two or more. twist + is
              nose up; coords (N, 2) as `airfoil_shape` gives them, or None for a flat plate
    controls  [{name, y_from, y_to, hinge (share of the chord), deg, mirror}]: y in mm, read
              along z on a surface that is more upright than flat. `mirror`: "same" (elevator,
              flap; the default) or "opposite" (ailerons: `deg` is the drawn, right, side's)
    strips    along the drawn half"""
    name: str
    stations: list
    symmetric: bool = True
    controls: list = field(default_factory=list)
    strips: int = None


# ── reading a section's polar ───────────────────────────────────────────────

class SectionReader:
    """A `PolarTable` read quickly and many times: each station's curve is sampled once at each
    Reynolds number the table's polars were made at (`nodes`), between which the table is straight
    in log Re, and interpolated in alpha and log Re after that. A table that does not say them is
    sampled once per `BAND`."""

    BAND = math.log(1.3)

    def __init__(self, table, low=-30.0, high=30.0):
        self.table, self.kept = table, {}
        fine = np.arange(max(low, -24), min(high, 28) + 1e-9, 0.5)
        self.alpha = np.unique(np.concatenate([np.arange(low, high + 1e-9, 5.0), [high], fine]))
        #: a table made at a Mach number is not corrected for compressibility again
        self.mach = getattr(table, "mach", None) or 0.0

    def prepare(self, stations, res):
        """Tell a table that solves its polars when they are read which are about to be."""
        if hasattr(self.table, "prepare"):
            self.table.prepare(list(zip(map(float, stations), map(float, res))))

    def _sampled(self, station, re):
        key = (round(float(station), 6), re)
        if key not in self.kept:
            rows = [self.table.at(float(station), re, float(a)) for a in self.alpha]
            self.kept[key] = np.array([[float(v) for v in row[:4]] for row in rows]).T
        return self.kept[key]

    def curve(self, station, re):
        """(4, len(alpha)): cl, cd, cm and 1 where the polar was measured, at *re*."""
        if hasattr(self.table, "nodes"):
            nodes, held = self.table.nodes(re)
        else:
            x = math.log(max(re, 1.0)) / self.BAND
            k, held = math.floor(x + 1e-9), True
            nodes = [(math.exp(n * self.BAND), w) for n, w in ((k, 1 - (x - k)), (k + 1, x - k)) if w > 1e-9]
        got = [(self._sampled(station, r), w) for r, w in nodes]
        out = sum(w * g for g, w in got) / sum(w for _, w in got)
        # a node's own answer may be marked for its angle; whether *re* is in the table is `nodes`' to say
        out[3] = np.minimum.reduce([g[3] for g, _ in got]) if held else 0.0
        return out

    def read(self, curves, alphas):
        """(cl, cd, cm, inside) of curve i at alphas[i] (deg), arrays."""
        a = np.clip(alphas, self.alpha[0], self.alpha[-1])
        i = np.clip(np.searchsorted(self.alpha, a) - 1, 0, len(self.alpha) - 2)
        t = (a - self.alpha[i]) / (self.alpha[i + 1] - self.alpha[i])
        rows = np.arange(len(a))
        lo, hi = curves[rows, :, i], curves[rows, :, i + 1]
        out = lo + t[:, None] * (hi - lo)
        # a point ON a measured sample is inside whatever its other neighbour is
        inside = np.where(t < 1e-9, lo[:, 3], np.where(t > 1 - 1e-9, hi[:, 3],
                                                       np.minimum(lo[:, 3], hi[:, 3])))
        return out[:, 0], out[:, 1], out[:, 2], (inside > 0.5) & (a == alphas)

    def peak_at(self, station, re, curve, sign=1):
        """(highest lift, its alpha) of the section at *station*, whose `curve` that is; (None, None)
        where a polar it is read from did not reach one. Polars that stall at different angles leave
        no angle past the later stall that both have, so a table that knows its own stalls is asked."""
        if not hasattr(self.table, "stalls"):
            return self.peak(curve, sign)
        stalls = self.table.stalls(float(station), re, sign)
        if stalls is None:
            return None, None
        near = np.where((self.alpha >= min(stalls) - 0.5) & (self.alpha <= max(stalls) + 0.5))[0]
        i = near[np.argmax(sign * curve[0][near])]
        return float(curve[0][i]), float(self.alpha[i])

    def peak(self, curve, sign=1):
        """(highest lift, its alpha) met first going up (sign -1: down) from no lift, inside
        the polar; (None, None) when the lift is still rising where the polar ends."""
        cl, ok, a = curve[0] * sign, curve[3] > 0.5, self.alpha
        near = np.where(ok & (np.abs(a) < 12))[0]
        if not len(near):
            return None, None
        i = near[np.argmin(np.abs(cl[near]))]
        best = i
        while True:
            i += sign
            if not 0 <= i < len(a) or not ok[i]:
                return None, None
            if cl[i] > cl[best]:
                best = i
            elif abs(a[i] - a[best]) >= 2.0 or cl[i] < 0.93 * cl[best]:
                return sign * float(cl[best]), float(a[best])


class LeastPressure:
    """The least pressure coefficient on a section without friction, at any lift: sources and one
    vortex strength on flat panels, smooth at the trailing edge (Hess and Smith 1967; Katz and
    Plotkin, chapter 11)."""

    def __init__(self, coords, panels=120):
        p = np.asarray(coords, float)
        s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
        nose = s[int(np.argmin(p[:, 0]))]
        ease = (1 - np.cos(np.linspace(0, math.pi, panels // 2 + 1))) / 2
        at = np.concatenate([ease * nose, nose + ease[1:] * (s[-1] - nose)])
        a = np.column_stack([np.interp(at, s, p[:, k]) for k in (0, 1)])[::-1]   # clockwise
        d = np.diff(a, axis=0)
        long = np.hypot(*d.T)
        t = d / long[:, None]
        n = np.column_stack([-t[:, 1], t[:, 0]])                    # out of the section
        mid = (a[1:] + a[:-1]) / 2
        r = mid[:, None] - a[None, :-1]
        x, y = (r * t[None]).sum(-1), (r * n[None]).sum(-1)
        np.fill_diagonal(y, 0.0)
        u = np.log((x ** 2 + y ** 2) / ((x - long) ** 2 + y ** 2)) / (4 * math.pi)
        v = (np.arctan2(y, x - long) - np.arctan2(y, x)) / (2 * math.pi)
        np.fill_diagonal(v, 0.5)
        tt, tn, nn = t @ t.T, t @ n.T, n @ n.T
        push, slip = u * tn.T + v * nn, u * tt + v * tn            # a source: out of and along i
        turn, spin = v * tn.T - u * nn, v * tt - u * tn            # a (clockwise) vortex
        m = len(mid)
        whole = np.zeros((m + 1, m + 1))
        whole[:m, :m], whole[:m, m] = push, turn.sum(1)
        whole[m, :m], whole[m, m] = slip[0] + slip[-1], (spin[0] + spin[-1]).sum()
        streams = np.eye(2)                                         # along x, along y
        right = np.vstack([-(n @ streams), -(t[0] + t[-1]) @ streams])
        got = np.linalg.solve(whole, right)
        self.speed = t @ streams + slip @ got[:m] + spin.sum(1)[:, None] * got[m]
        self.lift = 2 * got[m] * long.sum() / np.ptp(p[:, 0])
        self.mid, self.face = mid, n * long[:, None]

    def _pressures(self, cl):
        """The pressure coefficient on every panel when the section lifts *cl*."""
        size = math.hypot(*self.lift)
        alpha = math.asin(max(-1.0, min(1.0, cl / size))) - math.atan2(self.lift[0], self.lift[1])
        return 1 - (self.speed @ [math.cos(alpha), math.sin(alpha)]) ** 2

    def at(self, cl):
        """The least pressure coefficient when the section lifts *cl*."""
        return float(self._pressures(cl)[1:-1].min())               # the edge itself is not flow

    def turning(self, cl, pin):
        """What the pressures on everything behind *pin* (x, y) turn it with about that point,
        trailing edge down +, over dynamic pressure and chord squared, when the section lifts *cl*."""
        push = -self._pressures(cl)[:, None] * self.face
        arm = self.mid - pin
        return float((arm[:, 1] * push[:, 0] - arm[:, 0] * push[:, 1])[self.mid[:, 0] > pin[0]].sum())


# ── the lattice ─────────────────────────────────────────────────────────────

def _mean_line(coords):
    """The slope of a section's mean line at `_XI`. Thickness (t each side) is laid off square to the
    line y, so the middle of the two sides at one x is not on it but at y + (t^2 / 2)' y', to second
    order in the slope: that is solved for y. What it leaves open is where the line starts on the
    round nose; the start that bends the first fifth of the line least is taken.

    Against the 4-digit sections' own lines the no-lift angle is within 0.5 % to 15 % thick and 1.5 %
    at 24 %, from 80 points a side (2.5 % at 24 % from 40 or 20). It is doubtful for a thicker section,
    which was not tried, and from rough coordinates: a scatter of 1e-4 chords in y moves the angle by
    about 0.2 deg."""
    if coords is None:
        return np.zeros(len(_XI))
    pts = np.asarray(coords, float)
    nose = int(np.argmin(pts[:, 0]))
    upper, lower = pts[nose::-1], pts[nose:]
    span = pts[:, 0].max() - pts[nose, 0]
    y = [np.interp(_XI, (s[:, 0] - pts[nose, 0]) / span, s[:, 1] / span) for s in (upper, lower)]
    across, step = np.maximum(np.sin(_THETA) / 2, 1e-3), np.diff(_XI)
    off = (np.gradient((y[0] - y[1]) ** 2 / 8, _THETA) / across)[1:-1]
    back, on = np.maximum(off, 0) / step[:-1], np.maximum(-off, 0) / step[1:]    # differences taken upstream
    bands = np.zeros((3, len(_XI)))
    bands[1] = 1
    bands[0, 2:], bands[1, 1:-1], bands[2, :-2] = -on, 1 + back + on, -back
    start = np.zeros(len(_XI))
    start[0] = 1
    line, start = solve_banded((1, 1), bands, np.column_stack([(y[0] + y[1]) / 2, start])).T
    bend, more = (np.diff(np.interp(np.linspace(0, 0.2, 41), _XI, q), 2) for q in (line, start))
    return np.gradient(line - (bend @ more) / (more @ more) * start, _THETA) / across


class _Chord:
    """A strip's chord cut in n panels, and how a slope along it is shared among them."""

    def __init__(self, n):
        edges = np.linspace(0, 1, n + 1)
        self.n, self.bound, self.point = n, edges[:-1] + 0.25 / n, edges[:-1] + 0.75 / n
        inverse = np.linalg.inv(1 / (2 * math.pi * (self.point[:, None] - self.bound)))
        self.lift = 2 * inverse.sum(0)                         # d(2-D lift)/d(each panel's angle)
        self.cuts = np.concatenate([[0], np.cumsum(self.lift)])

    def share(self, slope):
        whole = np.concatenate([[0], np.cumsum((slope[1:] + slope[:-1]) / 2 * np.diff(_WEIGHT))])
        return np.diff(np.interp(self.cuts, _WEIGHT, whole)) / np.diff(self.cuts)

    def per_strip(self, values):
        """Sums over each strip's panels."""
        return np.add.reduceat(values, np.arange(0, len(values), self.n), 0)


def _span_edges(length, breaks, count, free_root):
    """(edges, middles) of strips along a span: close together at a free end, none across a break."""
    start = -math.pi / 2 if free_root else 0.0

    def to_angle(s):
        x = np.clip(s / length, 0, 1)
        return np.arcsin(2 * x - 1) if free_root else np.arcsin(x)

    def back(t):
        return length * ((np.sin(t) + 1) / 2 if free_root else np.sin(t))

    marks = np.unique(np.round(to_angle(np.array(sorted({0.0, length, *breaks}))), 9))
    edges, middles = [], []
    for a, b in zip(marks, marks[1:]):
        n = max(1, round(count * (b - a) / (math.pi / 2 - start)))
        t = np.linspace(a, b, 2 * n + 1)
        edges += list(back(t[:-1:2]))
        middles += list(back(t[1::2]))
    return np.array(edges + [length]), np.array(middles)


_NUMBERS = ("y_mm", "x_le_mm", "z_mm", "chord_mm", "twist_deg")


def _read_stations(s):
    if not s.stations or len(s.stations) < 2:
        raise NotMeasured(f"surface {s.name!r} needs two stations or more")
    try:
        rows = np.array([[float(st.get(k) or 0.0) for k in _NUMBERS] for st in s.stations])
    except (TypeError, ValueError, AttributeError):
        raise NotMeasured(f"surface {s.name!r}: a station is {{{', '.join(_NUMBERS)}, coords}}, "
                          f"numbers") from None
    if not np.isfinite(rows).all() or (rows[:, 3] < 0).any() or rows[:, 3].max() <= 0:
        raise NotMeasured(f"surface {s.name!r}: every chord_mm must be 0 or more, and every "
                          f"figure finite")
    steps = np.hypot(np.diff(rows[:, 0]), np.diff(rows[:, 2]))
    if (steps <= 1e-9).any():
        raise NotMeasured(f"surface {s.name!r}: two stations are at one place along the span")
    if s.symmetric and rows[:, 0].min() < -1e-9:
        raise NotMeasured(f"surface {s.name!r} is symmetric, so it is drawn on the right "
                          f"(y 0 or more)")
    return rows, np.concatenate([[0], np.cumsum(steps)])


class Lattice:
    """The strips and panels of every surface, in metres."""

    def __init__(self, surfaces, chordwise, spanwise):
        self.chord, self.names, self.controls, self.upright = _Chord(chordwise), [], {}, []
        if len({s.name for s in surfaces}) != len(surfaces):
            raise NotMeasured("each surface needs a name of its own")
        strips = []
        for number, s in enumerate(surfaces):
            self.names.append(s.name)
            strips += self._surface(number, s, spanwise)

        def get(key):
            return np.array([r[key] for r in strips])

        self.a, self.b, self.mid = get("a"), get("b"), get("mid")      # x_le, y, z, chord
        self.surface, self.station, self.mirrored = get("surface"), get("station"), get("mirrored")
        self.twist, self.slopes = get("twist"), get("slopes")          # rad; (strips, n)
        self.flap = {name: np.array([r["flap"].get(name, np.zeros(chordwise)) for r in strips])
                     for name in self.controls}
        self.count, n = len(strips), chordwise
        span = self.b[:, 1:3] - self.a[:, 1:3]
        self.ds = np.hypot(*span.T)                                    # width along the span
        self.t = np.column_stack([np.zeros(self.count), span / self.ds[:, None]])
        self.up = np.cross([1.0, 0, 0], self.t)
        self.area = self.ds * self.mid[:, 3]
        qa, qb = (e[:, 0] + e[:, 3] / 4 for e in (self.a, self.b))
        self.cos_sweep = self.ds / np.hypot(self.ds, qb - qa)
        self.quarter = self.mid[:, :3] + np.outer(self.mid[:, 3] / 4, [1, 0, 0])

        def points(end, share):
            x = end[:, 0:1] + end[:, 3:4] * share[None]
            return np.stack([x, *(np.repeat(end[:, k:k + 1], n, 1) for k in (1, 2))],
                            -1).reshape(-1, 3)

        self.A, self.B = points(self.a, self.chord.bound), points(self.b, self.chord.bound)
        #: where the flow is held to the sheet, and where the bound vortices are pushed on: at
        #: the middle of the spacing's own angle, which makes near-field drag the wake's
        self.P, self.Q = points(self.mid, self.chord.point), points(self.mid, self.chord.bound)
        self.of = np.repeat(np.arange(self.count), n)                  # panel -> strip
        self.tail = [np.repeat(e[:, 0] + e[:, 3], n) for e in (self.a, self.b)]

    def _surface(self, number, s, spanwise):
        rows, along = _read_stations(s)
        upright = abs(rows[-1, 2] - rows[0, 2]) > abs(rows[-1, 0] - rows[0, 0])
        self.upright.append(upright)
        ruler = rows[:, 2 if upright else 0]
        length, breaks, spans = along[-1], list(along), []
        for c in s.controls or []:
            try:
                name, y0, y1 = str(c["name"]), float(c["y_from"]), float(c["y_to"])
                hinge, mirror = float(c["hinge"]), c.get("mirror") or "same"
                deg = float(c.get("deg") or 0.0)
            except (KeyError, TypeError, ValueError):
                raise NotMeasured(f"surface {s.name!r}: a control is {{name, y_from, y_to, hinge "
                                  f"(share of the chord), deg, mirror?}}") from None
            if not 0 < hinge < 1 or mirror not in ("same", "opposite"):
                raise NotMeasured(f"control {name!r}: `hinge` is a share of the chord from the "
                                  f"leading edge between 0 and 1, and `mirror` \"same\" or "
                                  f"\"opposite\"")
            if (np.diff(ruler) <= 0).any():
                raise NotMeasured(f"surface {s.name!r}: a control needs stations that go "
                                  f"steadily outward")
            ends = np.interp(sorted((y0, y1)), ruler, along)
            if ends[1] - ends[0] <= 1e-9:
                raise NotMeasured(f"control {name!r} covers none of surface {s.name!r}")
            breaks += list(ends)
            spans.append((name, *ends, hinge, mirror))
            self.controls[name] = deg
        edges, middles = _span_edges(length, breaks, s.strips or spanwise, not s.symmetric)
        table = rows[:, [1, 0, 2, 3]] * 1e-3

        def at(q):
            return np.array([np.interp(q, along, table[:, k]) for k in range(4)]).T

        ends, mids = at(edges), at(middles)
        twist = np.radians(np.interp(middles, along, rows[:, 4]))
        lines = [self.chord.share(_mean_line(st.get("coords"))) for st in s.stations]
        flip, out = np.array([1, -1, 1, 1.0]), []
        for k, q in enumerate(middles):
            i = min(max(int(np.searchsorted(along, q)) - 1, 0), len(along) - 2)
            t = (q - along[i]) / (along[i + 1] - along[i])
            flap, other = {}, {}
            for name, q0, q1, hinge, mirror in spans:
                if q0 - 1e-9 <= q <= q1 + 1e-9:
                    flap[name] = self.chord.share((_XI > hinge) * 1.0)
                    other[name] = flap[name] * (-1.0 if mirror == "opposite" else 1.0)
            strip = {"a": ends[k], "b": ends[k + 1], "mid": mids[k], "surface": number,
                     "mirrored": False, "station": float(np.interp(q, along, ruler)),
                     "twist": twist[k], "flap": flap,
                     "slopes": lines[i] + t * (lines[i + 1] - lines[i])}
            out.append(strip)
            if s.symmetric:
                out.append({**strip, "a": ends[k + 1] * flip, "b": ends[k] * flip,
                            "mid": mids[k] * flip, "mirrored": True, "flap": other})
        return out

    def angles(self, controls):
        """The angle (rad, nose up +) each panel's normal is turned by."""
        turn = np.repeat(self.twist[:, None], self.chord.n, 1) - self.slopes
        for name, deg in controls.items():
            turn = turn + math.radians(deg) * self.flap[name]
        return turn.ravel()


def _horseshoes(P, A, B, core, stretch):
    """(points, vortices, 3): the velocity at P by horseshoes of unit strength whose bound part
    runs from A to B and whose legs trail to x = +infinity. Katz and Plotkin's segment formula;
    *core* (metres, per pair) keeps a leg from tearing at what it passes close to; *stretch*
    is beta, x being divided by it (Goethert) and u with it."""
    scale = np.array([1 / stretch, 1, 1])
    P, A, B = P * scale, A * scale, B * scale
    r1, r2 = P[:, None] - A[None], P[:, None] - B[None]
    d1, d2 = np.sqrt((r1 ** 2).sum(-1)), np.sqrt((r2 ** 2).sum(-1))
    core2 = core ** 2
    cross = np.cross(r1, r2)
    r0 = ((B - A) ** 2).sum(-1)[None]
    near = (cross ** 2).sum(-1)
    on_line = near <= 1e-12 * r0 * r0 + 1e-300       # within a millionth of its length
    # 1 / (|r1| |r2| + r1.r2) is (|r1| |r2| - r1.r2) / |r1 x r2|^2, exact beside the segment too
    k = ((1 / np.maximum(d1, 1e-300) + 1 / np.maximum(d2, 1e-300))
         * (d1 * d2 - (r1 * r2).sum(-1)))
    k = np.where(on_line, 0.0, k / np.where(on_line, 1.0, near + core2 * r0))
    out = cross * k[..., None]
    for r, d, sign in ((r2, d2, 1.0), (r1, d1, -1.0)):       # out along +x from B, in to A
        far = r[..., 1] ** 2 + r[..., 2] ** 2
        line = far <= 1e-12 * r0
        g = sign * (1 + r[..., 0] / np.maximum(d, 1e-300)) / np.where(line, 1.0, far + core2)
        g = np.where(line, 0.0, g)
        out[..., 1] -= g * r[..., 2]
        out[..., 2] += g * r[..., 1]
    out[..., 0] /= stretch
    return out / (4 * math.pi)


class Flow:
    """The lattice's equations, factorised once for a Mach number and a ground."""

    def __init__(self, lattice, mach, ground, cg):
        g = self.g = lattice
        self.cg, self.beta, self.ground = cg, math.sqrt(1 - mach ** 2), ground
        other = g.surface[g.of][:, None] != g.surface[g.of][None]
        core = np.where(other, 0.5 * g.ds[g.of][None], 0.0)
        self.normal = np.repeat(g.up, g.chord.n, 0)
        at_points = self._induce(g.P, core)
        self.at_bound = self._induce(g.Q, core)
        self.along = at_points[..., 0]
        self.lu = lu_factor(np.einsum("ijk,ik->ij", at_points, self.normal), check_finite=False)
        self._trefftz()

    def _induce(self, P, core):
        g = self.g
        v = _horseshoes(P, g.A, g.B, core, self.beta)
        if self.ground is not None:
            # the image: mirrored in z = ground, turning the other way
            flip, shift = np.array([1, 1, -1.0]), np.array([0, 0, 2 * self.ground])
            v -= _horseshoes(P, g.A * flip + shift, g.B * flip + shift, 0.0 * core, self.beta)
        return v

    def _trefftz(self):
        """The mean velocity along `up` over each strip's own trace far behind, by strip
        strength: at its middle from its own surface's wake, and from another's (whose
        filaments may lie anywhere on it) the average along it."""
        g = self.g
        a, b, mid = g.a[:, 1:3], g.b[:, 1:3], g.mid[:, 1:3]
        same = g.surface[:, None] == g.surface[None]
        core2 = (0.1 * g.ds[None]) ** 2

        def wash(a2, b2, own):
            def far(x, y):
                return ((x[:, None] - y[None]) ** 2).sum(-1)

            total = 0.0
            for end, s in ((b2, 1.0), (a2, -1.0)):
                r2 = far(mid, end)
                along = ((mid[:, None] - end[None]) * g.t[:, None, 1:]).sum(-1)
                at_middle = along / np.where(r2 < 1e-18, np.inf, r2)
                mean = (0.5 * np.log((far(b, end) + core2) / (far(a, end) + core2))
                        / g.ds[:, None])
                total = total + s * np.where(own, at_middle, mean)
            return total / (2 * math.pi)

        self.far = wash(a, b, same)
        if self.ground is not None:
            flip, shift = np.array([1, -1.0]), np.array([0, 2 * self.ground])
            self.far -= wash(a * flip + shift, b * flip + shift, False)

    def wind(self, state):
        """The direction the stream goes: x aft, y right, z up. Over a ground it goes along
        it, and the surfaces' sections are tilted by alpha in it instead (`circulation`)."""
        a = 0.0 if self.ground is not None else math.radians(state["alpha"])
        b = math.radians(state["beta"])
        return np.array([math.cos(a) * math.cos(b), -math.sin(b), math.sin(a) * math.cos(b)])

    def onset(self, state, where):
        """The stream over the surfaces' points: the wind and what turning adds."""
        p, q, r = state["rates"]
        return state["speed"] * self.wind(state) - np.cross(np.array([-p, q, -r]), where - self.cg)

    def circulation(self, state, extra=None):
        """Each horseshoe's strength (m2/s) with the strips' sections turned by *extra* rad."""
        g = self.g
        turn = g.angles(state["controls"])
        if self.ground is not None:
            turn = turn + np.repeat(math.radians(state["alpha"]) * g.up[:, 2], g.chord.n)
        if extra is not None:
            turn = turn + np.repeat(extra, g.chord.n)
        v, t = self.onset(state, g.P), np.tan(turn)
        rhs = -((v * self.normal).sum(1) + v[:, 0] * t)
        # the normal is (up cos + x sin): the turning, which is small, is carried over by
        # iteration on the one factorisation
        gamma = lu_solve(self.lu, rhs, check_finite=False)
        for _ in range(12):
            new = lu_solve(self.lu, rhs - t * (self.along @ gamma), check_finite=False)
            change, gamma = np.abs(new - gamma).max(), new
            if change <= 1e-10 * (np.abs(gamma).max() + 1e-30):
                break
        return gamma

    def loads(self, state, gamma, density):
        """The strips' forces (N) and moments about the cg (N m), and their circulation."""
        g = self.g
        v = self.onset(state, g.Q) + np.einsum("ijk,j->ik", self.at_bound, gamma)
        rho = density * gamma[:, None]
        force = rho * np.cross(v, g.B - g.A)
        moment = np.cross(g.Q - self.cg, force)
        for end, tail, sign in ((g.B, g.tail[1], 1.0), (g.A, g.tail[0], -1.0)):
            length = tail - end[:, 0]
            where = end + np.column_stack([length / 2, 0 * length, 0 * length])
            leg = (sign * rho * length[:, None]
                   * np.cross(self.onset(state, where), np.array([1.0, 0, 0])))
            force, moment = force + leg, moment + np.cross(where - self.cg, leg)
        return tuple(g.chord.per_strip(x) for x in (force, moment, gamma))

    def far_drag(self, strengths, density):
        return -0.5 * density * float(strengths @ ((self.far @ strengths) * self.g.ds))

    def strip_speed(self, state):
        """The stream square to the span at each strip's quarter chord."""
        v = self.onset(state, self.g.quarter)
        across = (v * self.g.t).sum(1)
        return np.sqrt(np.maximum((v ** 2).sum(1) - across ** 2, 1e-12))


# ── the sections ────────────────────────────────────────────────────────────

class _Sections:
    """The strips' sections: what their polars say against what the lattice says."""

    def __init__(self, flow, tables, viscosity, density, mach):
        g = self.g = flow.g
        self.flow, self.nu = flow, viscosity / density
        self.readers, self.missing, kept = [], [], {}
        for name in g.names:
            table = tables.get(name) if isinstance(tables, dict) else tables
            if table is None:
                self.missing.append(name)
            elif id(table) not in kept:
                kept[id(table)] = SectionReader(table)
            self.readers.append(None if table is None else kept[id(table)])
        self.has = np.array([self.readers[s] is not None for s in g.surface])
        self.cos = g.cos_sweep
        beta = np.sqrt(1 - (mach * self.cos) ** 2)
        made = np.array([getattr(self.readers[s], "mach", 0.0) for s in g.surface])
        self.squeeze = np.where(made > 0, 1.0, 1 / beta)       # a polar made at rest, at Mach
        self.slope = 2 * math.pi / beta
        #: each section's own no-lift angle by thin aerofoil theory, without its controls
        self.zero = (g.slopes @ g.chord.lift) / (2 * math.pi)
        # how a strip's circulation answers its own and every other strip's section being turned
        turned = np.zeros((g.count * g.chord.n, g.count))
        turned[np.arange(len(turned)), g.of] = -1.0
        self.answer = g.chord.per_strip(lu_solve(flow.lu, turned, check_finite=False))
        self.kept = None

    def to_cl(self, speed):
        """Circulation to the lift coefficient of the section square to the sweep."""
        return 2 / (speed * self.g.mid[:, 3]) / self.cos ** 2

    def curves(self, speed):
        """(Reynolds numbers, polars, their highest and lowest lift) of the strips."""
        re = speed * self.g.mid[:, 3] * self.cos ** 2 / self.nu
        key = np.round(np.log(np.maximum(re, 1)), 3).tobytes()
        if self.kept is None or self.kept[0] != key:
            rows, peaks = [None] * self.g.count, [(None, None)] * self.g.count
            for s, reader in enumerate(self.readers):
                if reader is not None:
                    reader.prepare(self.g.station[self.g.surface == s], re[self.g.surface == s])
            for i in np.where(self.has)[0]:
                reader = self.readers[self.g.surface[i]]
                rows[i] = reader.curve(self.g.station[i], re[i])
                peaks[i] = tuple(reader.peak_at(self.g.station[i], re[i], rows[i], s)[0]
                                 for s in (1, -1))
            self.kept = (key, re, rows, peaks)
        return self.kept[1:]

    def _read(self, rows, alphas):
        out = np.zeros((4, self.g.count))
        for reader in {id(r): r for r in self.readers if r is not None}.values():
            who = np.array([i for i in np.where(self.has)[0]
                            if self.readers[self.g.surface[i]] is reader], int)
            if len(who):
                out[:, who] = reader.read(np.array([rows[i] for i in who]), alphas[who])
        return out

    def balance(self, state):
        """The turn of each strip's section (rad) at which its lift is its polar's, by Newton's
        method on the strips; {turn, cl, alpha, cd, inside, re, peaks, converged}."""
        g = self.g
        speed = self.flow.strip_speed(state)
        re, rows, peaks = self.curves(speed)
        to_cl = self.to_cl(speed)
        base = to_cl * g.chord.per_strip(self.flow.circulation(state))
        effect = to_cl[:, None] * self.answer * speed[None, :]
        turn, step, converged = np.zeros(g.count), 0.01, False

        def miss(turn):
            cl = base + effect @ turn
            alpha = np.degrees(cl / self.slope + self.zero - turn / self.cos)
            read = self._read(rows, alpha)
            return np.where(self.has, read[0] * self.squeeze - cl, -turn), cl, alpha, read

        off, cl, alpha, read = miss(turn)
        for _ in range(30):
            worst = np.abs(off).max()
            if worst < 1e-5:
                converged = True
                break
            bend = ((self._read(rows, alpha + step)[0] - read[0]) / math.radians(step)
                    * self.squeeze)
            jac = np.where(self.has[:, None], (bend / self.slope - 1)[:, None] * effect, 0.0)
            jac -= np.diag(np.where(self.has, bend / self.cos, 1.0))
            try:
                move = np.linalg.solve(jac, -off)
            except np.linalg.LinAlgError:
                break
            move *= min(1.0, 0.1 / max(np.abs(move).max(), 1e-12))
            part, tried = 1.0, None
            while part > 0.05:
                tried = miss(turn + part * move)
                if np.abs(tried[0]).max() < worst:
                    break
                part /= 2
            else:
                break
            turn = turn + part * move
            off, cl, alpha, read = tried
        return {"turn": turn, "cl": cl, "alpha": alpha, "cd": self._drag(rows, read),
                "speed": speed, "inside": read[3] > 0.5, "re": re, "peaks": peaks,
                "converged": converged}

    def _drag(self, rows, read):
        """Profile drag on the stream's own pressure and the streamwise chord: a yawed section's
        friction acts along the stream whatever the sweep, so the least drag of the polar is
        kept whole and only what lift adds to it takes the sweep's cos cubed."""
        least = np.zeros(self.g.count)
        for i in np.where(self.has)[0]:
            ok = rows[i][3] > 0.5
            least[i] = min(rows[i][1][ok].min() if ok.any() else read[1][i], read[1][i])
        return least + (read[1] - least) * self.cos ** 3


# ── one flow over one lattice ───────────────────────────────────────────────

def _r(x, digits=5):
    if x is None:
        return None
    x = float(x)
    return float(f"{x:.{digits}g}") if math.isfinite(x) else None


def _reference(g, surfaces, given):
    """{area_m2, chord_m, span_m, of}: those of the surface with the largest plan area (of the
    largest at all, when every one stands upright)."""
    flat = np.abs(g.t[:, 1]) * g.area
    use = flat if flat.sum() > 1e-9 * g.area.sum() else g.area
    pick = int(np.argmax([use[g.surface == i].sum() for i in range(len(surfaces))]))
    mine = g.surface == pick
    c, w = g.mid[mine, 3], use[mine]
    ends = np.concatenate([g.a[mine], g.b[mine]])
    out = {"area_m2": float(w.sum()), "chord_m": float((c * w).sum() / w.sum()),
           "span_m": float(np.ptp(ends[:, 1 if use is flat else 2])), "of": surfaces[pick].name}
    for key, name, scale in (("area_mm2", "area_m2", 1e-6), ("chord_mm", "chord_m", 1e-3),
                             ("span_mm", "span_m", 1e-3)):
        if given and given.get(key):
            out[name], out["of"] = float(given[key]) * scale, "stated"
    return out


class _Case:
    """One flow over one lattice, and the figures it gives."""

    def __init__(self, surfaces, chordwise, spanwise, mach, ground, cg, tables, viscosity,
                 density, reference):
        g = self.lattice = Lattice(surfaces, chordwise, spanwise)
        self.density, self.cg = density, np.array(cg, float) * 1e-3
        below = None if ground is None else self.cg[2] - ground * 1e-3
        if below is not None and min(g.a[:, 2].min(), g.b[:, 2].min()) <= below:
            raise NotMeasured("the ground is at or above a surface: `ground_mm` is the height of "
                              "`cg_mm` over the ground")
        self.flow = Flow(g, mach, below, self.cg)
        self.reference = _reference(g, surfaces, reference)
        self.sections = (None if tables is None else
                         _Sections(self.flow, tables, viscosity, density, mach))

    def figures(self, state, turn=None, cd=None):
        """Coefficients about the cg, and the strips' forces, moments and circulation."""
        g, ref, rho = self.lattice, self.reference, self.density
        gamma = self.flow.circulation(state, turn)
        force, moment, strengths = self.flow.loads(state, gamma, rho)
        along = self.flow.wind(state)
        lift = np.array([-along[2], 0, along[0]]) / math.hypot(along[0], along[2])
        qs = 0.5 * rho * state["speed"] ** 2 * ref["area_m2"]
        c, span = ref["chord_m"], ref["span_m"]
        near, profile = float(force.sum(0) @ along), 0.0
        if cd is not None:
            v = self.flow.onset(state, g.quarter)
            drag = 0.5 * rho * (cd * g.area * np.linalg.norm(v, axis=1))[:, None] * v
            force, moment = force + drag, moment + np.cross(g.quarter - self.cg, drag)
            profile = float(drag.sum(0) @ along)
        induced = self.flow.far_drag(strengths, rho)
        whole, turning = force.sum(0), moment.sum(0)
        return {"CL": float(whole @ lift) / qs, "CDi": induced / qs, "CDi_near": near / qs,
                "CDp": profile / qs, "CD": (induced + profile) / qs, "CY": whole[1] / qs,
                "Cl": -turning[0] / (qs * span), "Cm": turning[1] / (qs * c),
                "Cn": -turning[2] / (qs * span), "force": force, "moment": moment,
                "strengths": strengths, "whole": whole}

    def run(self, state):
        """The figures with the strips' sections settled on their polars, if there are any."""
        if self.sections is None:
            return self.figures(state), None
        got = self.sections.balance(state)
        return self.figures(state, got["turn"], got["cd"]), got


def _solve_for(case, state, lift, trim):
    """Change alpha until CL is *lift* (unless None) and the control *trim* (unless None) until
    Cm is nought: Newton's method on figures that are all but straight lines."""
    names = ([] if lift is None else ["alpha"]) + ([] if trim is None else [trim])

    def put(x):
        new = {**state, "controls": dict(state["controls"])}
        for n, v in zip(names, x):
            (new if n == "alpha" and lift is not None else new["controls"])[n] = float(v)
        return new

    def miss(x):
        got, sections = case.run(put(x))
        return (np.array(([] if lift is None else [got["CL"] - lift])
                         + ([] if trim is None else [got["Cm"]])), got, sections)

    x = np.array(([] if lift is None else [state["alpha"]])
                 + ([] if trim is None else [state["controls"][trim]]), float)
    off, got, sections = miss(x)
    jac = np.array([(miss(x + 0.5 * e)[0] - off) / 0.5 for e in np.eye(len(x))]).T
    for _ in range(14):
        if np.abs(off).max() < 1e-6:
            break
        try:
            step = np.linalg.solve(jac, -off)
        except np.linalg.LinAlgError:
            break
        if not np.isfinite(step).all() or np.abs(x + step).max() > 60:
            break
        fresh, got, sections = miss(x + step)
        # Broyden's update keeps the slope right where the polars bend
        jac = jac + np.outer(fresh - off - jac @ step, step) / float(step @ step)
        x, off = x + step, fresh
    return put(x), got, sections, bool(np.abs(off).max() < 1e-4)


def _derivatives(case, state, turn, cd):
    """Per radian, and per unit of pb/2V, qc/2V, rb/2V; controls per degree; sections held."""
    ref, out = case.reference, {}
    keys = ("CL", "CD", "CY", "Cl", "Cm", "Cn")

    def pair(make, step, scale):
        up, down = (case.figures(make(s * step), turn, cd) for s in (1, -1))
        return {k: (up[k] - down[k]) / (2 * step) * scale for k in keys}

    def turned(i, unit):
        return lambda d: {**state, "rates": tuple(v + (d * unit if j == i else 0)
                                                  for j, v in enumerate(state["rates"]))}

    def moved(name):
        return lambda d: {**state, "controls": {**state["controls"],
                                                name: state["controls"][name] + d}}

    for name in ("alpha", "beta"):
        out[name] = pair(lambda d: {**state, name: state[name] + d}, 0.25, 180 / math.pi)
    for i, (name, length) in enumerate((("p", ref["span_m"]), ("q", ref["chord_m"]),
                                        ("r", ref["span_m"]))):
        out[name] = pair(turned(i, 2 * state["speed"] / length), 0.01, 1.0)
    for name in state["controls"]:
        out[f"control {name}"] = pair(moved(name), 0.5, 1.0)
    return out


def _stall(case, state, sections):
    """The angle, nose going up, at which the first strip reaches its section's highest lift."""
    s, g = case.sections, case.lattice
    tops = [p[0] for p in sections["peaks"]]
    known = np.array([t is not None for t in tops])
    if not known.any():
        return None
    top = np.array([np.inf if t is None else t for t in tops]) * s.squeeze

    def reach(alpha):
        got = s.balance({**state, "alpha": alpha})
        share = got["cl"] / top
        return float(share.max()), int(np.argmax(share)), got

    # the lift without friction is a straight line in alpha and the higher one: a start below
    line = [s.to_cl(sections["speed"]) * g.chord.per_strip(
        case.flow.circulation({**state, "alpha": a})) for a in (0.0, 5.0)]
    slope = (line[1] - line[0]) / 5
    with np.errstate(divide="ignore", invalid="ignore"):
        first = np.where(known & (slope > 1e-6), (top - line[0]) / slope, np.inf)
    alpha = float(first.min()) - 1.0
    if not math.isfinite(alpha) or alpha > 40:
        return None
    end, last = alpha + 9, None
    level, which, got = reach(alpha)
    while level < 0.995 and got["converged"] and alpha < end:
        last = (alpha, level, which, got)
        alpha += 0.5
        level, which, got = reach(alpha)
    if last is not None:
        if got["converged"] and level >= 0.995:
            alpha = last[0] + 0.5 * (0.995 - last[1]) / (level - last[1])
            level, which, got = reach(alpha)
        else:
            alpha, level, which, got = last
    if not got["converged"] or level < 0.97:
        return None
    figures = case.figures({**state, "alpha": alpha}, got["turn"], got["cd"])
    mine = g.surface == g.surface[which]
    return {"alpha_deg": _r(alpha), "CL": _r(figures["CL"]), "surface": g.names[g.surface[which]],
            "station_mm": _r(g.station[which]),
            "share_of_span": _r(g.station[which] / max(np.abs(g.station[mine]).max(), 1e-9), 3),
            "section_cl": _r(got["cl"][which]), "section_cl_max": _r(top[which]),
            "strips_without_a_highest_lift": int((~known).sum())}


# ── the answer ──────────────────────────────────────────────────────────────

def solve(surfaces, speed_m_s, alpha_deg=None, cl=None, lift_n=None, *, density, viscosity,
          beta_deg=0.0, rates=None, cg_mm=(0.0, 0.0, 0.0), polar_table=None, mach=0.0,
          ground_mm=None, controls=None, trim=None, reference=None, pressure_pa=None,
          vapour_pa=None, chordwise=8, spanwise=20, derivatives=True, stall=True, check=True):
    """The flow over *surfaces* (`Surface`s) at one of an angle, a lift coefficient or a lift.

    density, viscosity   the fluid's, kg/m3 and Pa s (`fluids.fluid` has them for air and water)
    rates        {p, q, r} in deg/s: roll right wing down +, pitch nose up +, yaw nose right +
    polar_table  a `PolarTable`, or {surface name: PolarTable}; its `station` is asked for as
                 the surface's own y_mm (z_mm on an upright one). None: no profile drag, no stall
    ground_mm    the height of `cg_mm` over a ground parallel to x
    controls     {name: deg}, over what the surfaces say; `trim`: the control changed until the
                 pitching moment is nought
    reference    {area_mm2, chord_mm, span_mm}; else those of the surface largest in plan, its
                 chord the mean aerodynamic one
    pressure_pa  the absolute pressure of the still fluid at `cg_mm` and `vapour_pa` its vapour
                 pressure: with both, a liquid is checked for cavitation
    check        also solves on a lattice half as fine and says how far the answer moved"""
    surfaces = list(surfaces)
    if not surfaces:
        raise NotMeasured("no lifting surface was given")
    if sum(v is not None for v in (alpha_deg, cl, lift_n)) != 1:
        raise NotMeasured("state exactly one of `alpha_deg`, `cl` and `lift_n`")
    for name, value in (("speed_m_s", speed_m_s), ("density", density), ("viscosity", viscosity)):
        if not (isinstance(value, (int, float)) and math.isfinite(value) and value > 0):
            raise NotMeasured(f"`{name}` must be a number above 0")
    if not 0 <= mach <= MACH_MOST:
        raise NotMeasured(f"Mach {mach:g} is outside 0 to {MACH_MOST}: past it shocks set the "
                          f"forces, and no lattice with Prandtl and Glauert's rule has them")
    spin = rates or {}
    if set(spin) - {"p", "q", "r"}:
        raise NotMeasured("`rates` is {p, q, r} in deg/s")

    def build(along, across, tables):
        return _Case(surfaces, along, across, mach, ground_mm, cg_mm, tables, viscosity, density,
                     reference)

    case = build(chordwise, spanwise, polar_table)
    turned = dict(case.lattice.controls)
    for name, deg in (controls or {}).items():
        if name not in turned:
            raise NotMeasured(f"no surface has a control {name!r}: there is "
                              f"{', '.join(turned) or 'none'}")
        turned[name] = float(deg)
    if trim is not None and trim not in turned:
        raise NotMeasured(f"`trim` names a control: there is {', '.join(turned) or 'none'}")
    state = {"alpha": float(alpha_deg or 0.0), "beta": float(beta_deg), "speed": float(speed_m_s),
             "rates": tuple(math.radians(float(spin.get(k) or 0.0)) for k in "pqr"),
             "controls": turned}
    if lift_n is not None:
        cl = lift_n / (0.5 * density * speed_m_s ** 2 * case.reference["area_m2"])
    warnings, found = [], True
    if cl is None and trim is None:
        got, sections = case.run(state)
    else:
        state, got, sections, found = _solve_for(case, state, cl, trim)
        if not found:
            what = " and ".join((["the lift"] if cl is not None else [])
                                + (["no pitching moment"] if trim else []))
            warnings.append(f"NOT CONVERGED: nothing was found that gives {what}; the figures are "
                            f"of the last one tried"
                            + (" (the sections may not reach that lift)" if sections else ""))
    turn, cd = (None, None) if sections is None else (sections["turn"], sections["cd"])
    out = _answer(case, state, got, sections, warnings)
    out["found"] = found
    if derivatives:
        d = _derivatives(case, state, turn, cd)
        out["derivatives"] = {k: {n: _r(v) for n, v in row.items()} for k, row in d.items()}
        if abs(d["alpha"]["CL"]) > 1e-9:
            margin = -d["alpha"]["Cm"] / d["alpha"]["CL"]
            out["static_margin"] = _r(margin)
            out["neutral_point_x_mm"] = _r((case.cg[0] + margin * case.reference["chord_m"]) * 1e3)
    if sections is not None and stall and sections["converged"]:
        out["stall_onset"] = _stall(case, state, sections)
    if pressure_pa is not None or vapour_pa is not None:
        out["cavitation"] = _cavitation(case, surfaces, state, got, sections, pressure_pa,
                                        vapour_pa, warnings)
    if case.lattice.controls:
        out["hinges"] = _hinges(case, surfaces, state, got, sections, warnings)
    if check:
        other = build(max(3, chordwise // 2), max(4, spanwise // 2), None).figures(state)
        fine = case.figures(state)
        out["lattice_check"] = {k: _r(other[k] - fine[k], 3) for k in ("CL", "CDi", "Cm")}
        out["lattice_check"]["words"] = ("how far each moved on a lattice half as fine "
                                         "(without polars)")
        if abs(other["CL"] - fine["CL"]) > 0.03 * max(abs(fine["CL"]), 0.1):
            warnings.append(f"the lift moved from {fine['CL']:.4g} to {other['CL']:.4g} on a "
                            f"lattice half as fine: raise `chordwise` and `spanwise`")
    _validity(case, state, got, sections, mach, out, warnings)
    return out


def _answer(case, state, got, sections, warnings):
    g, ref = case.lattice, case.reference
    q = 0.5 * case.density * state["speed"] ** 2
    s, c, span = ref["area_m2"], ref["chord_m"], ref["span_m"]
    lift, drag, polars = got["CL"] * q * s, got["CD"] * q * s, sections is not None
    e = got["CL"] ** 2 * s / (math.pi * span ** 2 * got["CDi"]) if got["CDi"] > 1e-9 else None
    return {
        "alpha_deg": _r(state["alpha"], 6), "beta_deg": state["beta"],
        "controls": {k: _r(v) for k, v in state["controls"].items()},
        "CL": _r(got["CL"]), "CD": _r(got["CD"]) if polars else None,
        "CD_induced": _r(got["CDi"]), "CD_induced_near_field": _r(got["CDi_near"]),
        "CD_profile": _r(got["CDp"]) if polars else None, "CY": _r(got["CY"]),
        "Cl_roll": _r(got["Cl"]), "Cm": _r(got["Cm"]), "Cn": _r(got["Cn"]),
        "span_efficiency": _r(e), "lift_n": _r(lift), "side_force_n": _r(got["whole"][1]),
        "drag_n": _r(drag) if polars else None, "drag_induced_n": _r(got["CDi"] * q * s),
        "lift_to_drag": _r(lift / drag) if polars and drag > 0 else None,
        "moments_nm": {"roll": _r(got["Cl"] * q * s * span), "pitch": _r(got["Cm"] * q * s * c),
                       "yaw": _r(got["Cn"] * q * s * span)},
        "dynamic_pressure_pa": _r(q),
        "reference": {"area_mm2": _r(s * 1e6), "chord_mm": _r(c * 1e3), "span_mm": _r(span * 1e3),
                      "of": ref["of"]},
        "lattice": {"strips": g.count, "panels": g.count * g.chord.n, "chordwise": g.chord.n},
        "surfaces": {name: {"force_n": [_r(v) for v in got["force"][g.surface == i].sum(0)]}
                     for i, name in enumerate(g.names)},
        "strips": _strip_rows(case, state, got, sections),
        "assumptions": list(ASSUMPTIONS), "warnings": warnings}


def _strip_rows(case, state, got, sections):
    """A row a strip, left tip to right within its surface. `force_n` is the whole aerodynamic
    force on the strip, acting at `at_mm` (its quarter chord) with `twist_nmm`, nose up +,
    about the span there."""
    g = case.lattice
    cl = 2 * got["strengths"] / (case.flow.strip_speed(state) * g.mid[:, 3])
    about = got["moment"] - np.cross(g.quarter - case.cg, got["force"])
    twist = (about * g.t).sum(1)
    rows = []
    for i in np.lexsort((np.where(g.mirrored, -1, 1) * np.arange(1, g.count + 1), g.surface)):
        row = {"surface": g.names[g.surface[i]], "station_mm": _r(g.station[i]),
               "y_mm": _r(g.mid[i, 1] * 1e3), "z_mm": _r(g.mid[i, 2] * 1e3),
               "chord_mm": _r(g.mid[i, 3] * 1e3), "width_mm": _r(g.ds[i] * 1e3), "cl": _r(cl[i]),
               "load_n_per_mm": _r(got["force"][i] @ g.up[i] / g.ds[i] * 1e-3),
               "force_n": [_r(v) for v in got["force"][i]],
               "at_mm": [_r(v * 1e3) for v in g.quarter[i]], "twist_nmm": _r(twist[i] * 1e3),
               "moment_nmm": [_r(v * 1e3) for v in about[i]]}
        if sections is not None and case.sections.has[i]:
            top = _top(case, sections, i)
            row.update(cl_section=_r(sections["cl"][i]), cl_max=_r(top),
                       margin=None if top is None else _r(abs(top) - abs(sections["cl"][i])),
                       alpha_section_deg=_r(sections["alpha"][i]), re=_r(sections["re"][i], 4),
                       cd=_r(sections["cd"][i]), inside=bool(sections["inside"][i]))
        rows.append(row)
    return rows


def _top(case, sections, i):
    """The highest lift (the lowest, for a strip pushing down) of strip i's section, or None."""
    top = sections["peaks"][i][0 if sections["cl"][i] >= 0 else 1]
    return None if top is None else top * case.sections.squeeze[i]


def _cavitation(case, surfaces, state, got, sections, pressure, vapour, warnings):
    """Where a liquid would first boil on the surfaces: the least of (still pressure - vapour
    pressure) / dynamic pressure + the section's least pressure coefficient."""
    if pressure is None or vapour is None:
        warnings.append("cavitation NOT MEASURED: state both `pressure_pa` (absolute, at `cg_mm`) "
                        "and `vapour_pa`")
        return None
    g, speed = case.lattice, case.flow.strip_speed(state)
    cl = (sections["cl"] if sections is not None else
          2 * got["strengths"] / (speed * g.mid[:, 3]) / g.cos_sweep ** 2)
    q = 0.5 * case.density * (speed * g.cos_sweep) ** 2
    still = pressure - case.density * 9.80665 * (g.mid[:, 2] - case.cg[2])
    least = np.full(g.count, np.nan)
    for number, s in enumerate(surfaces):
        rows, along = _read_stations(s)
        at = np.array([st.get("coords") is not None for st in s.stations])
        if not at.any():
            continue
        shapes = [LeastPressure(st["coords"]) for st, ok in zip(s.stations, at) if ok]
        ruler = np.abs(rows[at][:, 2 if g.upright[number] else 0])
        for i in np.where(g.surface == number)[0]:
            low = [shape.at(cl[i]) for shape in shapes]
            least[i] = np.interp(abs(g.station[i]), ruler, low) if len(low) > 1 else low[0]
    if np.isnan(least).all():
        warnings.append("cavitation NOT MEASURED: no station has the `coords` of its section")
        return None
    margin = (still - vapour) / q + least
    i = int(np.nanargmin(margin))
    if margin[i] < 0:
        warnings.append(f"CAVITATION: the pressure on {g.names[g.surface[i]]} at "
                        f"{g.station[i]:.4g} mm falls {-margin[i] * q[i]:.4g} Pa below the "
                        f"fluid's vapour pressure: the flow would boil there and the lift, drag "
                        f"and margins do not hold")
    return {"least_pressure_pa": _r(still[i] + least[i] * q[i]), "vapour_pa": _r(vapour),
            "margin": _r(margin[i]), "cavitation_number": _r((still[i] - vapour) / q[i]),
            "pressure_coefficient": _r(least[i]), "surface": g.names[g.surface[i]],
            "station_mm": _r(g.station[i]),
            "words": "margin is in dynamic pressures of the section square to its sweep; the "
                     "pressures are without friction, so a peak at the nose is the deeper one"}


def _hinges(case, surfaces, state, got, sections, warnings):
    """A row a control and side: what the fluid turns it with about its hinge line, trailing edge
    down +. Each strip's pressures without friction, on its own section with the control turned, at
    the strip's lift. A gap is taken as sealed.

    COMPARED with NACA Report 721 figure 2 (NACA 0009, plain sealed flaps of 0.2 to 0.5 of the chord,
    small angles, the measured curves read off the chart): the moment for a degree of deflection is
    within 8 %; the moment for a unit of lift 8 % high at 0.3, 7 % low at 0.5 and 35 % high at 0.2
    (`tests/test_wing_solver.py`)."""
    g, speed, rows = case.lattice, case.flow.strip_speed(state), []
    cl = (sections["cl"] if sections is not None else
          2 * got["strengths"] / (speed * g.mid[:, 3]) / g.cos_sweep ** 2)
    size = 0.5 * case.density * (speed * g.cos_sweep) ** 2 * (g.mid[:, 3] * g.cos_sweep) ** 2 * g.ds / g.cos_sweep
    for number, s in enumerate(surfaces):
        stations, _ = _read_stations(s)
        shaped = [(row, st["coords"]) for row, st in zip(stations, s.stations) if st.get("coords") is not None]
        for c in s.controls or []:
            name, hinge = str(c["name"]), float(c["hinge"])
            if not shaped:
                warnings.append(f"the moment about the hinge of {name!r} is NOT MEASURED: no station of "
                                f"{s.name!r} has the `coords` of its section")
                continue
            ruler = np.array([abs(row[2 if g.upright[number] else 0]) if s.symmetric else
                              row[2 if g.upright[number] else 0] for row, _ in shaped])
            order = np.argsort(ruler)
            for left in (False, True) if s.symmetric else (False,):
                deg = state["controls"][name] * (-1 if left and c.get("mirror") == "opposite" else 1)
                try:
                    panels = [_bent(shaped[k][1], hinge, deg) for k in order]
                except NotMeasured as exc:
                    warnings.append(f"the moment about the hinge of {name!r} is NOT MEASURED: {exc}")
                    break
                mine = np.where((g.surface == number) & (g.mirrored == left)
                                & (np.abs(g.flap[name]).max(1) > 0))[0]
                total = 0.0
                for i in mine:
                    each = [p.turning(cl[i] / wide, pin) for p, pin, wide in panels]
                    total += size[i] * (np.interp(g.station[i], ruler[order], each) if len(each) > 1 else each[0])
                rows.append({"control": name, "surface": s.name, "deg": _r(deg),
                             "side": ("left" if left else "right") if s.symmetric else None,
                             "moment_nm": _r(total)})
    return rows


def _bent(coords, hinge, deg):
    """(its pressures, the hinge's place, its length along x) of a section with a flap turned."""
    coords = np.asarray(coords, float)
    turned = airfoil_shape.with_flap(coords, hinge, deg) if deg else coords
    up, low = (float(v[0]) for v in airfoil_shape.heights(coords, np.array([hinge])))
    return LeastPressure(turned, 160), np.array([hinge, (up + low) / 2]), float(np.ptp(turned[:, 0]))


def _validity(case, state, got, sections, mach, out, warnings):
    """Everything that puts the case outside the method, in words."""
    g, ref = case.lattice, case.reference
    if mach > MACH_WARN:
        warnings.append(f"Mach {mach:g} is past {MACH_WARN}: Prandtl and Glauert's rule says too "
                        f"little once the flow over the section nears the speed of sound; shocks "
                        f"and their drag are not in it")
    if abs(state["alpha"]) > 12:
        warnings.append(f"at {state['alpha']:.3g} deg the small-angle lattice is past its use: "
                        f"the figures say what attached flow would give")
    if abs(state["beta"]) > 10:
        warnings.append(f"a sideslip of {state['beta']:g} deg is large for a wake that runs "
                        f"straight back")
    aspect = ref["span_m"] ** 2 / ref["area_m2"]
    if aspect < 2 and abs(state["alpha"]) > 5:
        warnings.append(f"the aspect ratio is {aspect:.2g}: a slender wing at this angle also "
                        f"lifts by vortices off its edges, which are not in these figures")
    if case.flow.ground is not None:
        low = (min(g.a[:, 2].min(), g.b[:, 2].min()) - case.flow.ground) / ref["chord_m"]
        out["ground_clearance_chords"] = _r(low)
        if low < 0.25:
            warnings.append(f"the lowest point is {low:.2g} chords over the ground: under a "
                            f"quarter of a chord the thickness and the tilt of the section "
                            f"matter, and neither is in the image")
        elif low < 1 and abs(state["alpha"]) > 5:
            warnings.append("the ground is taken parallel to x and not to the flight path: this "
                            "low, at this angle, that matters")
    near, far = got["CDi_near"], got["CDi"]
    if abs(near - far) > max(0.15 * abs(far), 5e-4):
        warnings.append(f"the induced drag is {far:.4g} from the wake and {near:.4g} from the "
                        f"surfaces: they should agree, so it is good only to that difference")
    if sections is None:
        warnings.append("no section polars: no profile drag, no margin to the stall, and the lift "
                        "is a thin section's without friction")
        return
    s = case.sections
    if s.missing:
        warnings.append(f"no section polars for {', '.join(s.missing)}: its profile drag is not "
                        f"in the total")
    if not sections["converged"]:
        warnings.append("NOT CONVERGED: the strips and their polars found no common lift, as "
                        "happens at and past the stall: lift, drag and margins are of the last "
                        "round")
    outside = s.has & ~sections["inside"]
    if outside.any():
        out["strips_outside_polar"] = int(outside.sum())
        warnings.append(f"{int(outside.sum())} of {g.count} strips ("
                        f"{', '.join(sorted({g.names[k] for k in g.surface[outside]}))}) were read "
                        f"outside their polar's measured range: lift and drag there are an "
                        f"extension, not a measurement")
    unknown, past, least = 0, [], None
    for i in np.where(s.has)[0]:
        top = _top(case, sections, i)
        if top is None:
            unknown += 1
            continue
        margin = abs(top) - abs(sections["cl"][i])
        if least is None or margin < least[0]:
            least = (margin, i)
        if margin <= 0.005:
            past.append(i)
    if least is not None:
        out["least_stall_margin"] = {"cl": _r(least[0]), "station_mm": _r(g.station[least[1]]),
                                     "surface": g.names[g.surface[least[1]]]}
    if unknown:
        warnings.append(f"{STALL_NONE} for {unknown} strips: their margin to the stall is not "
                        f"measured")
    if past:
        i = least[1]
        warnings.append(f"STALLED: {len(past)} strips are at their section's highest lift, first "
                        f"{g.names[g.surface[i]]} at {g.station[i]:.4g} mm: lift past this point "
                        f"is not predicted")
    moved = [n for n, d in state["controls"].items() if abs(d) > 1e-9]
    if moved:
        warnings.append(f"the strips under {', '.join(moved)} are read from the polar of the "
                        f"section with the control straight: a deflected one has its own drag and "
                        f"highest lift")
