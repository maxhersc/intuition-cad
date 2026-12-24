"""Airfoil sections as coordinates: what a wing, a blade and the section solver are given.

    section(spec, n=160) -> Section(coords, name, thickness, camber, te_thickness, source)

`coords` is a numpy array (n + 1, 2) for an even n, chord 1, from the trailing edge over the
UPPER side to the leading edge at (0, 0) and back along the lower side to the trailing edge; x
downstream, y up. The points crowd towards both edges (equal steps of the cosine). A blunt
trailing edge is open: its first and last points differ.

A spec is a name, or a dict:
  "naca2412"            4-digit; "naca0012-64" the modified 4-digit (nose index, place of the
                        greatest thickness in tenths); "naca23012" and the reflexed "naca23112"
                        5-digit; "naca16-012" the 16-series
  "circle"              a round root or shank (100% thick)
  {"file": path}        a .dat file, Selig's order (once round) or Lednicer's (each side from
                        the nose); {"dat": text} the text of one
  {"points": [...]}     [x, y] once round, from the trailing edge, either way
  {"cst": {"upper": [...], "lower": [...], "te_mm_per_chord": x}}
                        Kulfan's shape functions; the lower weights carry their own sign (a
                        lower side below the chord is negative)
  {"section": spec}     any of these by name, with the changes below
and in any dict, applied in this order: `thickness` (greatest, share of chord), `te_thickness`
(share of chord), `flap` {"hinge": 0.75, "deg": 10} (degrees, trailing edge down +; `y`, the
hinge's height, 0 the lower side and 1 the upper, 0.5 when absent). A section with a flap keeps
the chord line of the section without it, so an angle of attack means the same for both.

`blend(a, b, t)` is the section a share t of the way from a to b. `fit_cst(coords, order)` gives
the weights that {"cst": ...} takes back, for an optimiser to move.

SOURCES: the 4-digit, modified 4-digit, 5-digit and 16-series equations and their constants as
printed in Ladson, Brooks, Hill and Sproles, NASA TM-4741 (1996), pages 3 to 8, which gives
NACA Reports 460, 492, 537 and 763 as theirs; the thickness is laid off square to the mean line,
as there. CST: Kulfan, "Universal Parametric Geometry Representation Method", J. Aircraft 45(1),
2008, with N1 = 0.5 and N2 = 1. Checked against the ordinate tables of NACA Report 824 (1945) in
`tests/test_airfoil_shape.py`. The 6-series has no closed form (its thickness comes from a
conformal map solved for each section), so it is NOT MEASURED with the ask for a file.

No FreeCAD here; numpy and scipy come with the kernel's Python."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace

import numpy as np
from scipy.interpolate import make_interp_spline

from .stress_inputs import NotMeasured

MIN_POINTS, MAX_POINTS = 20, 2000
#: The trailing-edge changes fade towards the nose as x to this power: the greatest thickness
#: (near x = 0.3) moves by under 3% of the change.
TE_POWER = 3
_D1 = ((0.2, 0.200), (0.3, 0.234), (0.4, 0.315), (0.5, 0.465), (0.6, 0.700))
_FIVE = {1: (0.0580, 361.400), 2: (0.1260, 51.640), 3: (0.2025, 15.957), 4: (0.2900, 6.643),
         5: (0.3910, 3.230)}
_FIVE_REFLEX = {2: (0.1300, 51.990, 0.000764), 3: (0.2170, 15.793, 0.00677),
                4: (0.3180, 6.520, 0.0303), 5: (0.4410, 3.191, 0.1355)}
_KEYS = ("file", "dat", "points", "cst", "section", "name")
_CHANGES = ("thickness", "te_thickness", "flap")


@dataclass(frozen=True)
class Section:
    """One section. `thickness` and `camber` are the greatest, measured straight up at one x
    (camber negative when the mean line lies below the chord); all are shares of the chord."""
    coords: np.ndarray = field(repr=False)
    name: str
    thickness: float
    camber: float
    te_thickness: float
    source: str


# ── reading a section's sides ───────────────────────────────────────────────

def cosine(count):
    """*count* values from 0 to 1, crowded at both ends."""
    return 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, count)))


def nose(coords):
    """Index of the leading edge: the point nearest (0, 0)."""
    return int(np.argmin(np.hypot(coords[:, 0], coords[:, 1])))


def sides(coords):
    """(upper, lower), each from the leading edge to the trailing edge."""
    i = nose(coords)
    return coords[i::-1], coords[i:]


def heights(coords, x):
    """(upper y, lower y) at each x (straight lines between the points)."""
    out = []
    for side in sides(coords):
        order = np.maximum.accumulate(side[:, 0])
        out.append(np.interp(x, order, side[:, 1]))
    return out[0], out[1]


def distance(points, outline):
    """How far each of *points* lies from the polyline *outline*."""
    a, d = outline[:-1], np.diff(outline, axis=0)
    size = np.maximum((d ** 2).sum(1), 1e-30)
    out = np.empty(len(points))
    for i, p in enumerate(np.asarray(points, float)):
        t = np.clip(((p - a) * d).sum(1) / size, 0, 1)
        out[i] = np.sqrt(((a + t[:, None] * d - p) ** 2).sum(1).min())
    return out


def measure(coords):
    """(thickness, camber, trailing-edge thickness) as shares of the chord."""
    x = np.linspace(0.0, 1.0, 2001)
    up, low = heights(coords, x)
    mean = 0.5 * (up + low)
    return (float((up - low).max()), float(mean[np.argmax(np.abs(mean))]),
            float(np.hypot(*(coords[0] - coords[-1]))))


def _made(coords, name, source):
    coords = np.asarray(coords, float)
    t, c, te = measure(coords)
    if not t > 1e-4:
        raise NotMeasured(f"the section {name!r} has no thickness ({t:.2g} of its chord)")
    up, low = heights(coords, np.linspace(0.02, 0.98, 97))
    if (up - low).min() < -1e-6:
        raise NotMeasured(f"the two sides of the section {name!r} cross each other")
    coords.setflags(write=False)
    return Section(coords, name, t, c, te, source)


def _count(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        raise NotMeasured(f"`n` is a number of points, not {n!r}") from None
    if not MIN_POINTS <= n <= MAX_POINTS:
        raise NotMeasured(f"`n` is from {MIN_POINTS} to {MAX_POINTS} points, not {n}")
    return n + n % 2


def _number(value, what, lo=-math.inf, hi=math.inf):
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise NotMeasured(f"{what} is a number, not {value!r}") from None
    if not lo <= value <= hi:                     # NaN fails too
        raise NotMeasured(f"{what} is from {lo:g} to {hi:g}, not {value:g}")
    return value


# ── the NACA families ───────────────────────────────────────────────────────

def _thickness4(x, t):
    return t / 0.20 * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3
                       - 0.1015 * x ** 4)


def _thickness4_modified(x, t, index, m):
    """The nose and tail curves of TM-4741 page 4, met at m in height, slope and curvature."""
    d0, d1 = 0.002, dict(_D1)[m]
    r = 1.0 - m
    # y(m) = 0.1 and y'(m) = 0 for the tail
    d2, d3 = np.linalg.solve([[r ** 2, r ** 3], [2 * r, 3 * r ** 2]], [0.1 - d0 - d1 * r, -d1])
    bend = 2 * d2 + 6 * d3 * r
    a0 = 0.2969 * (math.sqrt(3.0) if index == 9 else index / 6.0)
    root = math.sqrt(m)
    a1, a2, a3 = np.linalg.solve(
        [[m, m ** 2, m ** 3], [1, 2 * m, 3 * m ** 2], [0, 2, 6 * m]],
        [0.1 - a0 * root, -0.5 * a0 / root, bend + 0.25 * a0 / (m * root)])
    front = a0 * np.sqrt(x) + a1 * x + a2 * x ** 2 + a3 * x ** 3
    tail = d0 + d1 * (1 - x) + d2 * (1 - x) ** 2 + d3 * (1 - x) ** 3
    return t / 0.20 * np.where(x < m, front, tail)


def _mean4(x, m, p):
    if m == 0:
        return np.zeros_like(x), np.zeros_like(x)
    y = np.where(x < p, m / p ** 2 * (2 * p * x - x ** 2),
                 m / (1 - p) ** 2 * (1 - 2 * p + 2 * p * x - x ** 2))
    return y, np.where(x < p, 2 * m / p ** 2 * (p - x), 2 * m / (1 - p) ** 2 * (p - x))


def _mean5(x, lift, place, reflex):
    if lift == 0:
        return np.zeros_like(x), np.zeros_like(x)
    if reflex:
        r, k1, ratio = _FIVE_REFLEX[place]
    else:
        (r, k1), ratio = _FIVE[place], 0.0
    k1 = k1 * lift / 0.3 / 6.0
    line = r ** 3 + ratio * (1 - r) ** 3 if reflex else r ** 3
    front = np.where(x < r, 1.0, ratio)
    # both pieces are one cubic about r, with the tail's bent the other way or straight
    y = k1 * (front * (x - r) ** 3 - line * x + r ** 3)
    return y, k1 * (3 * front * (x - r) ** 2 - line)


def _mean16(x, lift):
    inside = np.clip(x, 1e-9, 1 - 1e-9)
    y = -lift / (4 * math.pi) * ((1 - inside) * np.log(1 - inside) + inside * np.log(inside))
    slope = lift / (4 * math.pi) * (np.log(1 - inside) - np.log(inside))
    ends = (x <= 0) | (x >= 1)
    return np.where(ends, 0.0, y), slope


def _naca(text, n):
    x = cosine(n // 2 + 1)
    four = re.fullmatch(r"(\d)(\d)(\d\d)(?:-(\d)(\d))?", text)
    five = re.fullmatch(r"(\d)(\d)([01])(\d\d)", text)
    sixteen = re.fullmatch(r"16-(\d)(\d\d)", text)
    if four:
        m, p, t, index, place = (int(g) if g is not None else None for g in four.groups())
        if m and not p:
            raise NotMeasured(f"NACA {text}: it is cambered ({m}%) with the camber's place given "
                              f"as 0; the second digit is that place in tenths of the chord")
        yt = _thickness4(x, t / 100)
        if index is not None:
            if place / 10 not in dict(_D1):
                raise NotMeasured(f"NACA {text}: the greatest thickness is at 2 to 6 tenths of "
                                  f"the chord in this family, not {place}")
            yt = _thickness4_modified(x, t / 100, index, place / 10)
        yc, slope = _mean4(x, m / 100, p / 10)
    elif five:
        lift, place, reflex, t = (int(g) for g in five.groups())
        table = _FIVE_REFLEX if reflex else _FIVE
        if place not in table:
            raise NotMeasured(f"NACA {text}: the published mean lines have a second digit of "
                              f"{', '.join(map(str, table))}{' when reflexed' if reflex else ''}, "
                              f"not {place}")
        yt = _thickness4(x, t / 100)
        yc, slope = _mean5(x, 0.15 * lift, place, bool(reflex))
    elif sixteen:
        lift, t = (int(g) for g in sixteen.groups())
        yt = _thickness4_modified(x, t / 100, 4, 0.5)
        yc, slope = _mean16(x, lift / 10)
    elif re.match(r"6\d", text):
        raise NotMeasured(f"NACA {text}: a 6-series section has no closed form (its thickness is "
                          f"solved by a conformal map), so it is not built from its name; give its "
                          f"coordinates as {{\"file\": \"....dat\"}} or {{\"points\": [...]}}")
    else:
        raise NotMeasured(f"NACA {text!r} is not a 4-digit (2412), modified 4-digit (0012-64), "
                          f"5-digit (23012) or 16-series (16-012) name; give its coordinates as "
                          f"{{\"file\": \"....dat\"}} or {{\"points\": [...]}}")
    if t == 0:
        raise NotMeasured(f"NACA {text} has no thickness")
    angle = np.arctan(slope)
    upper = np.column_stack([x - yt * np.sin(angle), yc + yt * np.cos(angle)])
    lower = np.column_stack([x + yt * np.sin(angle), yc - yt * np.cos(angle)])
    upper[0] = lower[0] = 0.0
    return np.vstack([upper[::-1], lower[1:]])


# ── points, files, shape functions ──────────────────────────────────────────

def _spline(points):
    """The contour as a curve by its own length: straight-through every point given."""
    step = np.hypot(*np.diff(points, axis=0).T)
    s = np.concatenate([[0.0], np.cumsum(step)])
    return make_interp_spline(s, points, k=min(3, len(points) - 1)), s


def resample(coords, n=160):
    """The same contour at n + 1 points crowded towards both edges, by a cubic through every
    point given (its nose and its two trailing-edge points are kept)."""
    coords = np.asarray(coords, float)
    n = _count(n)
    curve, s = _spline(coords)
    i = nose(coords)
    dense = np.linspace(0.0, s[-1], 8001)
    xs = curve(dense)[:, 0]
    out = []
    # by x, as the named sections are: past a nose that curls ahead of x = 0 the length serves
    want = cosine(n // 2 + 1)
    for lo, hi, flip in ((0.0, s[i], True), (s[i], s[-1], False)):
        part = (dense >= lo) & (dense <= hi)
        at, x = dense[part], xs[part]
        if flip:
            at, x = at[::-1], x[::-1]
        x = np.maximum.accumulate(x)
        x = x + np.linspace(0, 1e-9, len(x))
        x = (x - x[0]) / (x[-1] - x[0])
        pick = np.interp(want, x, at)
        pick[0], pick[-1] = (hi, lo) if flip else (lo, hi)
        out.append(curve(pick))
    got = np.vstack([out[0][::-1], out[1][1:]])
    got[0], got[-1], got[n // 2] = coords[0], coords[-1], coords[i]
    return got


def _fine(coords):
    """The outline at 4001 points, for measuring against."""
    curve, s = _spline(np.asarray(coords, float))
    i = nose(coords)
    got = curve(np.concatenate([s[i] * cosine(2001)[:-1], s[i] + (s[-1] - s[i]) * cosine(2001)]))
    got[2000] = coords[i]
    return got


def with_nose(pts, tail):
    """(the points with the nose among them, the nose): the point of the curve through them that
    is farthest from the middle of the trailing edge."""
    curve, s = _spline(pts)
    k = int(np.argmax(np.hypot(*(pts - tail).T)))
    k = min(max(k, 1), len(pts) - 2)
    fine = np.linspace(s[k - 1], s[k + 1], 2001)
    got = curve(fine)
    j = int(np.argmax(np.hypot(*(got - tail).T)))
    head, pts = got[j], pts.copy()
    near = int(np.argmin(np.hypot(*(pts - head).T)))
    if np.hypot(*(pts[near] - head)) < 1e-4 * np.hypot(*(head - tail)):
        pts[near] = head
    else:
        pts = np.insert(pts, int(np.searchsorted(s, fine[j])), head, axis=0)
    return pts, head


def _contour(points, what):
    """Points as given, made the contract's: once round from the trailing edge over the upper
    side, chord 1 with the nose at the origin. (points, what was done to them)."""
    try:
        pts = np.array([[float(a), float(b)] for a, b in points], float)
    except (TypeError, ValueError):
        raise NotMeasured(f"{what}: the points are pairs [x, y]") from None
    if not np.isfinite(pts).all():
        raise NotMeasured(f"{what}: a point is not a number")
    keep = np.concatenate([[True], np.hypot(*np.diff(pts, axis=0).T) > 1e-9])
    pts = pts[keep]
    if len(pts) < 7:
        raise NotMeasured(f"{what}: {len(pts)} different points are too few for a section "
                          f"(7 at least; 40 or more give a smooth one)")
    span = np.ptp(pts[:, 0])
    if not span > 0:
        raise NotMeasured(f"{what}: every point has the same x, so there is no chord")
    ends = pts[[0, -1], 0]
    if (pts[:, 0].max() - ends).max() > 0.1 * span:
        raise NotMeasured(f"{what}: the points go once round the section, starting and ending at "
                          f"the trailing edge; these start at x = {ends[0]:g} and end at "
                          f"{ends[1]:g}, and the trailing edge is at {pts[:, 0].max():g}")
    done = []
    area = 0.5 * np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1])
    if abs(area) < 1e-5 * span ** 2:
        raise NotMeasured(f"{what}: the outline encloses nothing")
    if area < 0:
        pts = pts[::-1]
        done.append("turned round to run over the upper side first")
    tail = 0.5 * (pts[0] + pts[-1])
    i = nose(pts)
    if np.hypot(*pts[i]) > 1e-4 or abs(tail[0] - 1.0) > 2e-3 or abs(tail[1]) > 2e-3:
        pts, head = with_nose(pts, tail)
        chord = tail - head
        length = np.hypot(*chord)
        c, sn = chord / length
        pts = (pts - head) @ np.array([[c, -sn], [sn, c]]) / length
        done.append(f"moved to the chord line from its nose to its trailing edge (scaled by "
                    f"{1 / length:.5g}, turned {math.degrees(math.atan2(sn, c)):.3g} deg)")
    else:
        pts[i] = 0.0
    return pts, "; ".join(done)


def read_dat(text, what="the file"):
    """(name, points once round from the trailing edge) of a .dat file, Selig's or Lednicer's."""
    name, rows = "", []
    for line in str(text).replace(",", " ").splitlines():
        words = line.split()
        try:
            row = [float(w) for w in words[:2]]
        except ValueError:
            row = []
        if len(row) == 2:
            rows.append(row)
        elif words and not rows and not name:
            name = " ".join(words)
    if not rows:
        raise NotMeasured(f"{what}: no line of it holds an x and a y")
    head = rows[0]
    if head[0] > 1.5 and head[1] > 1.5 and all(abs(v - round(v)) < 1e-9 for v in head) \
            and int(head[0] + head[1]) == len(rows) - 1:
        up, body = int(head[0]), rows[1:]
        rows = body[:up][::-1] + body[up:][body[:1] == body[up:up + 1]:]
    elif len(rows) > 6:
        # Lednicer's order without its counts: x starts at the nose, and falls back to it once
        xs = np.array([r[0] for r in rows])
        back = np.flatnonzero(np.diff(xs) < -0.5 * np.ptp(xs))
        if len(back) == 1 and xs[0] < 0.1 * xs.max():
            up = int(back[0]) + 1
            rows = rows[:up][::-1] + rows[up:][rows[0] == rows[up]:]
    return name, rows


def cst_heights(x, weights, tail):
    """One side's y: sqrt(x) (1 - x) times the Bernstein sum, and the tail's height by x."""
    weights = np.asarray(weights, float)
    k = len(weights) - 1
    base = np.array([math.comb(k, i) * x ** i * (1 - x) ** (k - i) for i in range(k + 1)])
    return np.sqrt(x) * (1 - x) * (weights @ base) + x * tail


def _cst(spec, n):
    if not isinstance(spec, dict):
        raise NotMeasured("`cst` is {\"upper\": [...], \"lower\": [...], \"te_mm_per_chord\": x}")
    got = {}
    for side in ("upper", "lower"):
        row = spec.get(side)
        if not isinstance(row, (list, tuple, np.ndarray)) or not 1 <= len(row) <= 20:
            raise NotMeasured(f"`cst` needs `{side}`: a list of 1 to 20 weights")
        got[side] = [_number(w, f"a weight of `cst.{side}`", -1000, 1000) for w in row]
    te = _number(spec.get("te_mm_per_chord", 0.0), "`cst.te_mm_per_chord`", 0, 0.5)
    lift = _number(spec.get("te_y", 0.0), "`cst.te_y`", -0.5, 0.5)
    x = cosine(n // 2 + 1)
    upper = np.column_stack([x, cst_heights(x, got["upper"], lift + te / 2)])
    lower = np.column_stack([x, cst_heights(x, got["lower"], lift - te / 2)])
    return np.vstack([upper[::-1], lower[1:]])


def fit_cst(coords, order=5):
    """The weights {"upper", "lower", "te_mm_per_chord", "te_y", "error"} (order + 1 a side) whose
    section lies closest to *coords*: `section({"cst": weights})` builds it. `error` is the
    greatest distance of a point from the fitted outline, as a share of the chord (the fit weighs
    each point by how level the surface is there: near the nose a height says little). `te_y` is the height of the
    trailing edge's middle, 0 for a section on its own chord line."""
    coords = np.asarray(coords, float)
    order = int(_number(order, "`order`", 1, 19))
    te = coords[0, 1] - coords[-1, 1]
    if te < -1e-9:
        raise NotMeasured("the coordinates run over the lower side first, or their trailing edge "
                          "is crossed")
    te, lift = max(te, 0.0), 0.5 * (coords[0, 1] + coords[-1, 1])
    out, worst = {}, 0.0
    for name, side, tail in zip(("upper", "lower"), sides(coords), (lift + te / 2, lift - te / 2)):
        x, y = np.clip(side[:, 0], 0, 1), side[:, 1]
        shape = np.sqrt(x) * (1 - x)
        base = np.array([shape * math.comb(order, i) * x ** i * (1 - x) ** (order - i)
                         for i in range(order + 1)]).T
        run = np.gradient(side, axis=0)
        level = np.maximum(np.abs(run[:, 0]) / np.hypot(*run.T), 0.02)
        weights = np.linalg.lstsq(base * level[:, None], (y - x * tail) * level, rcond=None)[0]
        fine = cosine(2001)
        worst = max(worst, float(distance(side, np.column_stack(
            [fine, cst_heights(fine, weights, tail)])).max()))
        out[name] = [float(w) for w in weights]
    return {**out, "te_mm_per_chord": float(te), "te_y": float(lift), "error": worst}


# ── changes ─────────────────────────────────────────────────────────────────

def _split(coords):
    """(x grid, upper y, lower y) on one grid of x, for the changes made about the mean line."""
    upper, lower = sides(coords)
    if len(upper) != len(lower):
        coords = resample(coords, 2 * max(len(upper), len(lower)))
        upper, lower = sides(coords)
    return upper, lower


def with_thickness(coords, thickness):
    """The section with its greatest thickness made *thickness*, its mean line kept."""
    thickness = _number(thickness, "`thickness` (a share of the chord)", 0.001, 1.0)
    upper, lower = _split(coords)
    mean, half = 0.5 * (upper + lower), 0.5 * (upper - lower)
    grow = 1.0
    for _ in range(4):                       # a cambered section's is not quite proportional
        got = np.vstack([(mean + grow * half)[::-1], (mean - grow * half)[1:]])
        grow *= thickness / measure(got)[0]
    return np.vstack([(mean + grow * half)[::-1], (mean - grow * half)[1:]])


def with_te(coords, te_thickness):
    """The section with its trailing edge opened or closed to *te_thickness* (share of chord),
    half on each side, fading towards the nose as x cubed (`TE_POWER`)."""
    te_thickness = _number(te_thickness, "`te_thickness` (a share of the chord)", 0.0, 0.5)
    coords = np.array(coords, float)
    gap = coords[0] - coords[-1]
    have = np.hypot(*gap)
    out = gap / have if have > 1e-9 else np.array([0.0, 1.0])
    i = nose(coords)
    x = np.clip(coords[:, 0], 0.0, 1.0) ** TE_POWER
    sign = np.where(np.arange(len(coords)) < i, 0.5, -0.5)
    sign[i] = 0.0
    return coords + (sign * x * (te_thickness - have))[:, None] * out


def _meet(a, b):
    """Where the polyline *a* first meets *b*: (index into a, index into b, point) or None."""
    for i in range(len(a) - 1):
        p, r = a[i], a[i + 1] - a[i]
        q, s = b[:-1], np.diff(b, axis=0)
        cross = r[0] * s[:, 1] - r[1] * s[:, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = ((q[:, 0] - p[0]) * s[:, 1] - (q[:, 1] - p[1]) * s[:, 0]) / cross
            u = ((q[:, 0] - p[0]) * r[1] - (q[:, 1] - p[1]) * r[0]) / cross
        hit = np.flatnonzero((t >= 0) & (t <= 1) & (u >= 0) & (u <= 1))
        if len(hit):
            return i, int(hit[0]), p + t[hit[0]] * r
    return None


def _unit(v):
    return v / np.hypot(*v)


def with_flap(coords, hinge=0.75, deg=0.0, y=0.5):
    """The section with everything behind *hinge* (share of the chord) turned *deg* about a point
    there, trailing edge down for a positive angle. The side that opens is closed by an arc about
    the hinge; the side that folds is cut where its two pieces meet."""
    hinge = _number(hinge, "`flap.hinge` (share of the chord)", 0.05, 0.98)
    deg = _number(deg, "`flap.deg`", -60, 60)
    y = _number(y, "`flap.y` (0 the lower side, 1 the upper)", 0, 1)
    coords = np.asarray(coords, float)
    if abs(deg) < 1e-9:
        return coords
    up, low = (float(v[0]) for v in heights(coords, np.array([hinge])))
    pin = np.array([hinge, low + y * (up - low)])
    a = math.radians(deg)
    turn = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])   # rows turn by -a
    done = []
    for side, at, opens in zip(sides(coords), (up, low), (deg > 0, deg < 0)):
        edge = np.array([[hinge, at]])
        front = np.vstack([side[side[:, 0] < hinge - 1e-9], edge])
        tail = (np.vstack([edge, side[side[:, 0] > hinge + 1e-9]]) - pin) @ turn + pin
        if opens:
            reach = np.linalg.norm(edge[0] - pin)
            if reach > 1e-9:
                begin = math.atan2(*(edge[0] - pin)[::-1])
                arc = begin - a * np.linspace(0, 1, max(3, int(abs(deg) / 2) + 2))[1:-1]
                tail = np.vstack([pin + reach * np.column_stack([np.cos(arc), np.sin(arc)]), tail])
            done.append(np.vstack([front, tail]))
            continue
        # each piece carried on straight past the hinge: on a tapering side the two only meet there
        ahead = front[-1] + _unit(front[-1] - front[-2]) * (up - low)
        back = tail[0] - _unit(tail[1] - tail[0]) * (up - low)
        hit = _meet(np.vstack([front, ahead]), np.vstack([back, tail]))
        if hit is None:
            raise NotMeasured(f"a flap turned {deg:g} deg about x = {hinge:g} folds the section "
                              f"over itself; a smaller angle, or a hinge nearer that side "
                              f"(`flap.y`), fits")
        i, j, point = hit
        done.append(np.vstack([front[:i + 1], [point], tail[j:]]))
    return np.vstack([done[0][::-1], done[1][1:]])


def _resample_bent(coords, n):
    """A section with a flap at n + 1 points: each side by its own length, on straight lines (a
    cubic through the fold would ring)."""
    out = []
    for side in sides(coords):
        s = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(side, axis=0).T))])
        want = cosine(n // 2 + 1) * s[-1]
        out.append(np.column_stack([np.interp(want, s, side[:, k]) for k in (0, 1)]))
    return np.vstack([out[0][::-1], out[1][1:]])


# ── the section ─────────────────────────────────────────────────────────────

def _named(text, n):
    plain = re.sub(r"\s+", "", str(text)).lower()
    if plain == "circle":
        a = np.linspace(0.0, 2 * math.pi, n + 1)
        got = np.column_stack([0.5 + 0.5 * np.cos(a), 0.5 * np.sin(a)])
        got[0] = got[-1] = (1.0, 0.0)
        got[n // 2] = 0.0
        return got, "circle", "a circle"
    bare = plain[4:] if plain.startswith("naca") else plain
    bare = bare.lstrip("-_")
    if not re.fullmatch(r"[\d(),.a=-]+", bare):
        raise NotMeasured(f"no section is called {text!r}: it is a NACA name (naca2412, "
                          f"naca0012-64, naca23012, naca16-012), \"circle\", or a dict with "
                          f"`file`, `points` or `cst`")
    return _naca(bare, n), "NACA " + bare, "NASA TM-4741 (1996) equations"


def section(spec, n=160):
    """The section *spec* names (this module's docstring) at n + 1 points."""
    n = _count(n)
    if isinstance(spec, Section):
        same = len(spec.coords) == n + 1
        return spec if same else replace(spec, coords=resample(spec.coords, n))
    if isinstance(spec, str):
        coords, name, source = _named(spec, n)
        return _made(coords, name, source)
    if not isinstance(spec, dict):
        raise NotMeasured(f"a section is a NACA name or a dict with `file`, `points` or `cst`, "
                          f"not {type(spec).__name__}")
    unknown = [k for k in spec if k not in _KEYS + _CHANGES]
    if unknown:
        raise NotMeasured(f"a section has no {', '.join(map(repr, unknown))}; it takes "
                          f"{', '.join(_KEYS + _CHANGES)}")
    given = [k for k in _KEYS[:5] if spec.get(k) is not None]
    if len(given) != 1:
        raise NotMeasured("a section dict holds one of `section`, `file`, `dat`, `points` or "
                          f"`cst`; this one holds {', '.join(given) or 'none'}")
    kind = given[0]
    if kind == "section":
        inner = section(spec["section"], n)
        coords, name, source = np.array(inner.coords), inner.name, inner.source
    elif kind == "cst":
        coords, name, source = _cst(spec["cst"], n), "CST", "Kulfan (2008) shape functions"
    else:
        what, title = "the points", ""
        if kind == "points":
            points = spec["points"]
        else:
            what, text = "the .dat text", spec.get("dat")
            if kind == "file":
                what = f"the file {spec['file']!r}"
                try:
                    with open(spec["file"], encoding="latin-1") as fh:
                        text = fh.read(2_000_000)
                except (OSError, TypeError) as exc:
                    raise NotMeasured(f"{what} could not be read: {exc}") from None
            title, points = read_dat(text, what)
        raw, done = _contour(points, what)
        coords = resample(raw, n)
        name = title or "points"
        source = what + (f" ({len(raw)} points)") + (f"; {done}" if done else "")
    name = str(spec.get("name") or name)
    said = []
    if spec.get("thickness") is not None:
        coords = with_thickness(coords, spec["thickness"])
        said.append(f"thickness {float(spec['thickness']):g}")
    if spec.get("te_thickness") is not None:
        coords = with_te(coords, spec["te_thickness"])
        said.append(f"trailing edge {float(spec['te_thickness']):g}")
    if spec.get("flap") is not None:
        flap = spec["flap"]
        if not isinstance(flap, dict) or set(flap) - {"hinge", "deg", "y"} or "deg" not in flap:
            raise NotMeasured("`flap` is {\"hinge\": 0.75, \"deg\": 10} (and `y`, the hinge's "
                              "height from 0 to 1)")
        coords = _resample_bent(with_flap(coords, **flap), n) if flap["deg"] else coords
        said.append(f"flap {float(flap['deg']):g} deg at {float(flap.get('hinge', 0.75)):g}")
    return _made(coords, name, source + (f"; {', '.join(said)}" if said else ""))


def blend(a, b, t):
    """The section a share *t* of the way from *a* to *b* (each a Section or a spec), point by
    point at the same share along the chord."""
    t = _number(t, "`t`, the share of the way,", 0.0, 1.0)
    a = section(a) if not isinstance(a, Section) else a
    b = section(b) if not isinstance(b, Section) else b
    if t == 0 or a is b:
        return a
    if t == 1:
        return b
    n = max(len(a.coords), len(b.coords)) - 1
    a, b = section(a, n), section(b, n)
    return _made((1 - t) * a.coords + t * b.coords,
                 a.name if a.name == b.name else f"{a.name} to {b.name} at {t:.3g}",
                 a.source if a.source == b.source else f"{a.source}; {b.source}")
