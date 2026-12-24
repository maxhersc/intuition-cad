"""Lifting surfaces and rotor blades in a design program, as exact B-spline solids that keep the
stations they were built from (`docs/sim/lifting-shapes.md`):

    airfoil(section, chord_mm, at=(0, 0, 0), plane="xz", twist_deg=0, te_mm=None, wire=False)
    wing(name, stations | span_mm, root_mm, tip_mm, sweep_deg, dihedral_deg, twist_deg, ...)
    blade(name, stations, count, hub_mm, ...)

`airfoil` gives a face (or its wire) for a shape of the program's own. `wing` and `blade` put
their bodies in the design and give back the body's name (`Lifting`). Axes: x downstream, z up,
y along the right-hand side, as `wing_solver`'s stations; a rotor turns about z, its thrust along
+z, its first blade along +x.

Both take plain stations and know nothing of what they are for: a wing, a fin, a sail, a rudder, a
hydrofoil or a vane is `wing`; a propeller for air or water, a fan or a turbine rotor is `blade`.
`span_mm`, `root_mm`, `tip_mm`, `sweep_deg` and the rest only write two stations for `wing`.

THE SOLID. Each station's outline is a cubic through 81 points of its section, all stations on
one knot vector, cut at the nose, and the surfaces are skinned through those curves: straight between stations
(`wing`), or a cubic along the span (`smooth=True`, and always a `blade`, whose chord, pitch and
offsets are first read off a monotone curve through the stated ones). Neighbouring faces share
their boundary curve, so nothing is approximated by a loft. The trailing edge is a face `te_mm`
high, or a sharp edge where the section closes and no `te_mm` is stated.

THE RECORD. The stations go on the body as the stamp `lifting` (`model.stamp`), as a look or a
kind does: it is in the saved file, `use(...)` carries it, a rebuilt program makes it again.
`lifting_shape.stations` reads it, and first checks that it still lies on the solid.

A thickness under what the process makes is SAID (a note after the program), never refused."""
from __future__ import annotations

import functools
import math

import numpy as np
from scipy.interpolate import PchipInterpolator, make_interp_spline

import FreeCAD as App
import Part

from . import airfoil_shape as af
from . import looks, manufacture, model, plus, sandbox
from .stress_inputs import NotMeasured

V = App.Vector
STAMP = "lifting"
#: Steps round a section that are kept in the record, and that the skin goes through.
POINTS, SKIN = 160, 80
#: Neighbouring stations of a straight-sided wing may differ by this many degrees of twist
#: before more are put between them (straight lines between turned sections pinch the chord).
TWIST_STEP = 5.0
#: The thinnest wall each process makes, where one figure is common enough to be used as an
#: estimate: one line of a 0.4 mm nozzle.
PROCESS_MIN = {"printed": 0.4}
#: What a program's section of a `file` it was not given raises, followed by the path as JSON:
#: the harness reads the file and runs the program again with it, as for `import_step`.
AIRFOIL_NEEDED = "airfoil needed: "
#: The .dat texts the harness gave this run, by the path as the program spells it (`program.run`).
FILES: dict = {}


class LiftingError(model.KernelError):
    pass


class Lifting(str):
    """What `wing` and `blade` give back: the body's name (a string, so `body(w)` takes it), with
    `.controls` (the control surfaces' body names), `.stations` and `.notes`."""
    controls: list
    stations: list
    notes: list

    def __new__(cls, name, controls=(), stations=(), notes=()):
        self = super().__new__(cls, name)
        self.controls, self.stations, self.notes = list(controls), list(stations), list(notes)
        return self


def _worded(fn):
    @functools.wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except NotMeasured as exc:
            raise LiftingError(f"{fn.__name__}(): {exc}") from None
    return call


# ── inputs ──────────────────────────────────────────────────────────────────

def _num(value, what, lo=-1e6, hi=1e6, above=None):
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise LiftingError(f"{what} is a number, not {value!r}") from None
    if not math.isfinite(v) or (above is not None and not v > above):
        raise LiftingError(f"{what} is above {above:g}, not {v:g}" if math.isfinite(v)
                           else f"{what} is a number, not {value!r}")
    if not lo <= v <= hi:
        raise LiftingError(f"{what} is from {lo:g} to {hi:g}, not {v:g}")
    return v


def _spec(spec):
    """A spec with every `file` in it replaced by its text, or the ask for it."""
    if not isinstance(spec, dict):
        return spec
    spec = dict(spec)
    if spec.get("section") is not None:
        spec["section"] = _spec(spec["section"])
    if spec.get("file") is not None:
        path = spec.pop("file")
        if path not in FILES:
            import json
            raise LiftingError(AIRFOIL_NEEDED + json.dumps(str(path)))
        spec["dat"] = FILES[path]
    return spec


def _keys(given, known, what):
    if not isinstance(given, dict):
        raise LiftingError(f"{what} is a dict with {', '.join(known)}, not {given!r}")
    extra = [k for k in given if k not in known]
    if extra:
        raise LiftingError(f"{what} has no {', '.join(map(repr, extra))}; it takes "
                           f"{', '.join(known)}")


def _with_te(coords, chord, te_mm):
    """A section's points with the trailing edge *te_mm* high at this chord."""
    if te_mm is None:
        return np.array(coords), None
    most = 0.6 * af.measure(coords)[0] * chord
    return af.with_te(coords, min(te_mm, most) / chord), (most if te_mm > most else None)


def _ends(rows):
    """Sharp and blunt trailing edges cannot share one skin: (te heights in mm)."""
    return [float(np.hypot(*(c[0] - c[-1]))) * ch for c, ch in rows]


# ── the skin ────────────────────────────────────────────────────────────────

#: The three points whose places say how a section lies: its origin, one chord back, one up.
CORNERS = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]])


class Skin:
    """Points (stations, round, 3) at span positions *v*, straight or cubic between stations, and
    with them each station's `CORNERS`: a section's own chord line is not always the line from
    its nose to its trailing edge (a flap turns the second and not the first)."""

    def __init__(self, v, grid, corners, smooth):
        self.v, self.grid = np.asarray(v, float), np.asarray(grid, float)
        self.degree = min(3, len(v) - 1) if smooth else 1
        self.curve = make_interp_spline(
            self.v, np.concatenate([self.grid, np.asarray(corners, float)], axis=1), k=self.degree)

    def at(self, v):
        """(origin, chord mm, unit chord, unit up, coords) of the section at *v*. Past an end it
        is carried on straight."""
        inside = min(max(v, self.v[0]), self.v[-1])
        pts = self.curve(inside)
        if v != inside:
            pts = pts + (v - inside) * self.curve(inside, 1)
        head, along, up = pts[-3], pts[-2] - pts[-3], pts[-1] - pts[-3]
        chord = float(np.linalg.norm(along))
        along = along / chord
        up = up - along * (up @ along)
        up /= np.linalg.norm(up)
        local = (pts[:-3] - head) / chord
        return head, chord, along, up, np.column_stack([local @ along, local @ up])

    def bow(self, a, b, end):
        """How far the skin leaves the straight between *a* and *b*, and the last such piece
        before *end*."""
        out = 0.0
        for lo, hi in ((a, b), (end - (b - a), end)):
            lo, hi = max(lo, self.v[0]), min(hi, self.v[-1])
            if hi > lo:
                ends, middle = self.curve([lo, hi]), self.curve(0.5 * (lo + hi))
                out = max(out, float(np.linalg.norm(middle - ends.mean(0), axis=1)[:-3].max()))
        return out


def _params(grid):
    """One parameter for every station: the mean of each outline's own length."""
    step = np.linalg.norm(np.diff(grid, axis=1), axis=2)
    s = np.cumsum(step, axis=1) / step.sum(1, keepdims=True)
    return np.concatenate([[0.0], s.mean(0)])


def _knots(t):
    knots, mults = np.unique(t, return_counts=True)
    return [float(k) for k in knots], [int(m) for m in mults]


def _surface(poles, tu, ku, tv, kv):
    surface = Part.BSplineSurface()
    uk, um = _knots(tu)
    vk, vm = _knots(tv)
    surface.buildFromPolesMultsKnots([[V(*p) for p in row] for row in poles.tolist()],
                                     um, vm, uk, vk, False, False, ku, kv)
    return surface


def _strips(v, grid, smooth, nose=False):
    """The surfaces of one strip of points (stations, round, 3): one a bay, or one in all; cut in
    two along the middle point (the nose) when *nose*. Their first direction runs along the span:
    OpenCascade integrates a face's volume with one Gauss rule across that direction and one a
    piece along the other, and a whole outline in the wrong one read 25% short (measured on a
    1 m NACA 2412; cut at the nose and turned this way it is within 0.03%)."""
    u = _params(grid)
    ku = min(3, grid.shape[1] - 1)
    round_ = make_interp_spline(u, np.swapaxes(grid, 0, 1), k=ku)   # poles (P, stations, 3)
    if smooth and len(v) > 2:
        kv = min(3, len(v) - 1)
        along = make_interp_spline(v, np.swapaxes(round_.c, 0, 1), k=kv)
        whole = [_surface(np.swapaxes(along.c, 0, 1), round_.t, ku, along.t, kv)]
    else:
        whole = [_surface(round_.c[:, i:i + 2], round_.t, ku, np.array([0, 0, 1, 1.0]), 1)
                 for i in range(len(v) - 1)]
    out = []
    for surface in whole:
        parts = [surface]
        if nose:
            parts = [surface, surface.copy()]
            lo, hi, v0, v1 = surface.bounds()
            at = float(u[len(u) // 2])
            parts[0].segment(lo, at, v0, v1)
            parts[1].segment(at, hi, v0, v1)
        for part in parts:
            part.exchangeUV()
        out.append(parts)
    return out


def _ring(v, strips, smooth, who):
    """A closed solid from strips of points that follow each other round the section; a strip of a
    whole outline (SKIN + 1 points) is cut at its nose."""
    faces, first, last = [], [], []
    for grid in strips:
        bays = _strips(v, grid, smooth, grid.shape[1] == SKIN + 1)
        faces += [s.toShape() for bay in bays for s in bay]
        for bay, store, end in ((bays[0], first, 0), (bays[-1], last, 1)):
            store += [s.uIso(s.bounds()[end]).toShape() for s in bay]
    for edges in (first, last):
        faces.append(Part.Face(Part.Wire(Part.__sortEdges__(edges))))
    shell = Part.makeCompound(faces)
    shell.sewShape(1e-5)
    shells = shell.Shells
    if len(shells) != 1 or not shells[0].isClosed():
        raise LiftingError(f"{who}: the surfaces through these stations do not close into one "
                           f"solid; look for two stations at one place or a section turned over")
    solid = Part.Solid(shells[0])
    return solid.reversed() if solid.Volume < 0 else solid


def _outer(v, grid, smooth, who):
    """The solid inside the sections: the outline as one curve cut at the nose into its upper and
    lower side, and the trailing edge between them unless it is sharp."""
    blunt = np.linalg.norm(grid[:, 0] - grid[:, -1], axis=1).max() > 1e-6
    return _ring(v, [grid] + ([grid[:, [-1, 0]]] if blunt else []), smooth, who)


def _sound(shape, who, notes):
    if not shape.isValid() or len(shape.Solids) != 1 or not shape.Volume > 0:
        notes.append(f"{who}: the solid came out {'invalid' if not shape.isValid() else ''}"
                     f"{'' if len(shape.Solids) == 1 else f' in {len(shape.Solids)} pieces'}; it "
                     f"is kept, and what is measured on it may be wrong")
    return shape.Solids[0] if len(shape.Solids) == 1 else shape


# ── a wing's stations ───────────────────────────────────────────────────────

WING_KEYS = ("y_mm", "x_le_mm", "z_mm", "chord_mm", "twist_deg", "roll_deg", "section")


def place(station, coords):
    """A wing station's section as points in space: x downstream, y span, z up; twist nose up,
    about the leading edge; `roll_deg` leans the section over (a winglet's or a fin's)."""
    t, r = math.radians(station["twist_deg"]), math.radians(station.get("roll_deg", 0.0))
    along = np.array([math.cos(t), math.sin(t) * math.sin(r), -math.sin(t) * math.cos(r)])
    up = np.array([math.sin(t), -math.cos(t) * math.sin(r), math.cos(t) * math.cos(r)])
    head = np.array([station["x_le_mm"], station["y_mm"], station["z_mm"]], float)
    return head + station["chord_mm"] * (coords[:, :1] * along + coords[:, 1:] * up)


def figures(head, tail, over):
    """A section's station from its nose, tail and up direction in the air's frame. The second
    answer is how far (deg) it is yawed out of the plane a station can say."""
    c = tail - head
    chord = np.linalg.norm(c)
    c, n = c / chord, over / np.linalg.norm(over)
    # n = (sin t, -cos t sin r, cos t cos r)
    roll = math.atan2(-n[1], n[2]) if math.hypot(n[1], n[2]) > 1e-9 else 0.0
    twist = math.atan2(n[0], c[0])
    side = np.array([0.0, math.cos(roll), math.sin(roll)])
    return {"y_mm": float(head[1]), "x_le_mm": float(head[0]), "z_mm": float(head[2]),
            "chord_mm": float(chord), "twist_deg": math.degrees(twist),
            "roll_deg": math.degrees(roll)}, math.degrees(math.asin(min(1.0, abs(c @ side))))


def _simple(span, root, tip, sweep, sweep_at, dihedral, twist, incidence, twist_at, symmetric):
    """The two stations of a straight wing from its overall figures."""
    span = _num(span, "wing(span_mm=)", above=0)
    root = _num(root, "wing(root_mm=)", above=0)
    tip = root if tip is None else _num(tip, "wing(tip_mm=)", above=0)
    sweep = _num(sweep, "wing(sweep_deg=)", -80, 80)
    dihedral = _num(dihedral, "wing(dihedral_deg=)", -90, 90)
    half = span / 2 if symmetric else span
    # the span is measured flat (tip to tip), and up the slope for a fin or a steep tail
    d, steep = math.radians(dihedral), abs(dihedral) > 45
    out, up = (half * math.cos(d), half * math.sin(d)) if steep else (half, half * math.tan(d))
    rows = []
    for f, chord in ((0.0, root), (1.0, tip)):
        a = math.radians(incidence + f * twist)
        roll = dihedral if steep else 0.0
        r = math.radians(roll)
        # the point of the chord that the twist turns about stays where the untwisted wing has it
        x = sweep_at * (root - chord) + f * half * math.tan(math.radians(sweep)) + twist_at * chord
        drop = twist_at * chord * math.sin(a)
        rows.append({"y_mm": f * out - drop * math.sin(r),
                     "x_le_mm": x - twist_at * chord * math.cos(a),
                     "z_mm": f * up + drop * math.cos(r), "chord_mm": chord,
                     "twist_deg": incidence + f * twist, "roll_deg": roll})
    return rows


def _wing_rows(stations, section):
    if not isinstance(stations, (list, tuple)) or len(stations) < 2:
        raise LiftingError("wing(stations=) is a list of two stations or more, root first, each "
                           "{y_mm, chord_mm} and, where not 0, x_le_mm, z_mm, twist_deg, roll_deg; "
                           "`section` where it differs")
    rows = []
    for k, st in enumerate(stations):
        what = f"station {k + 1}"
        _keys(st, WING_KEYS, what)
        if st.get("y_mm") is None or st.get("chord_mm") is None:
            raise LiftingError(f"{what} needs y_mm and chord_mm")
        row = {key: _num(st.get(key) or 0.0, f"{what} {key}") for key in WING_KEYS[:-1]}
        _num(row["chord_mm"], f"{what} chord_mm", above=0)
        row["section"] = st.get("section", section)
        rows.append(row)
    return rows


def _span_places(rows):
    """Where each station is along the span: its y, or for a fin the way along the path."""
    y = np.array([r["y_mm"] for r in rows])
    path = np.array([[r["y_mm"], r["z_mm"]] for r in rows])
    step = np.hypot(*np.diff(path, axis=0).T)
    if (step < 1e-6).any():
        k = int(np.argmin(step))
        raise LiftingError(f"stations {k + 1} and {k + 2} are at the same place on the span "
                           f"(y {y[k]:g} mm)")
    if (np.diff(y) > 0.2 * step).all():
        return y, "y"
    if (np.diff(y) < 0).any() and (np.diff(path[:, 1]) <= 0).any():
        raise LiftingError(f"the stations go back on themselves: y {', '.join(f'{v:g}' for v in y)}"
                           f"; give them from the root to the tip")
    return y[0] + np.concatenate([[0.0], np.cumsum(step)]), "the way along the span"


def _tip_round(rows, places, length, coords):
    """Stations over the last *length* mm so the chord dies away as a quarter of an ellipse."""
    end = places[-1]
    if not 0 < length < end - places[0]:
        raise LiftingError(f"tip_round_mm is under the span ({end - places[0]:g} mm), "
                           f"not {length:g}")
    start = end - length
    keep = [i for i, p in enumerate(places) if p < start - 1e-6]
    # equal angles round the ellipse; it stops at a fifth of the chord, so the tip keeps a face
    angles = np.linspace(0, math.asin(math.sqrt(1 - 0.2 ** 2)), 9)
    out_rows, out_places, out_coords = ([x[i] for i in keep] for x in (rows, places, coords))
    for a in angles:
        p = start + length * math.sin(a) / math.sin(angles[-1])
        row, c = _between(rows, places, coords, p)
        shrink = math.cos(a)
        lost = row["chord_mm"] * (1 - shrink)
        t = math.radians(row["twist_deg"])
        r = math.radians(row["roll_deg"])
        row = {**row, "chord_mm": row["chord_mm"] * shrink,
               "x_le_mm": row["x_le_mm"] + 0.4 * lost * math.cos(t),
               "y_mm": row["y_mm"] + 0.4 * lost * math.sin(t) * math.sin(r),
               "z_mm": row["z_mm"] - 0.4 * lost * math.sin(t) * math.cos(r)}
        out_rows.append(row)
        out_places.append(p)
        out_coords.append(c)
    return out_rows, np.array(out_places), out_coords


def _between(rows, places, coords, p):
    """The station at span place *p*, its figures and section in proportion."""
    k = int(np.clip(np.searchsorted(places, p, "right") - 1, 0, len(rows) - 2))
    f = (p - places[k]) / (places[k + 1] - places[k])
    a, b = rows[k], rows[k + 1]
    row = {key: (1 - f) * a[key] + f * b[key] for key in a if isinstance(a[key], float)}
    return row, (1 - f) * coords[k] + f * coords[k + 1]


def _dense(rows, places, coords, count):
    """*count* stations read off monotone curves through the stated ones (which are kept)."""
    if len(rows) == 2:
        at = np.linspace(places[0], places[-1], count)
    else:
        step = (places[-1] - places[0]) / (count - 1)
        at = np.concatenate([np.linspace(a, b, max(1, math.ceil((b - a) / step - 1e-6)) + 1)[:-1]
                             for a, b in zip(places, places[1:])] + [[places[-1]]])
    names = [k for k in rows[0] if isinstance(rows[0][k], float)]
    figures = PchipInterpolator(places, [[r[k] for k in names] for r in rows])(at)
    shapes = PchipInterpolator(places, np.array(coords))(at)
    return ([dict(zip(names, map(float, f))) for f in figures], at, list(shapes))


def _untwisted(rows, places, coords):
    """More stations where straight lines between two would pinch a turned section."""
    out = [rows[0]], [places[0]], [coords[0]]
    for k in range(len(rows) - 1):
        turn = max(abs(rows[k + 1][key] - rows[k][key]) for key in ("twist_deg", "roll_deg"))
        n = max(1, math.ceil(turn / TWIST_STEP - 1e-9))
        for i in range(1, n + 1):
            p = places[k] + (places[k + 1] - places[k]) * i / n
            row, c = _between(rows, places, coords, p) if i < n else (rows[k + 1], coords[k + 1])
            for store, item in zip(out, (row, p, c)):
                store.append(item)
    return out[0], np.array(out[1]), out[2]


def _true_stations(skin, rows, places, coords):
    """The stations as the solid has them: the ones it was built through and, where straight lines
    between two stand off it (a wing drawn straight from a wide root to a narrow turned tip does
    not turn evenly on the way), more read off the skin, until a solver that takes the figures in
    proportion between stations is within 0.05 deg and 0.1% of the chord."""
    def read(p):
        head, chord, along, up, c = skin.at(p)
        return figures(head, head + chord * along, up)[0], np.asarray(af.resample(c, POINTS))

    def fill(a, b, depth):
        m = 0.5 * (a[0] + b[0])
        row, c = read(m)
        off = max(abs(row[k] - 0.5 * (a[1][k] + b[1][k])) / (row["chord_mm"] * 1e-3)
                  for k in ("chord_mm", "x_le_mm", "z_mm"))
        turn = abs(row["twist_deg"] - 0.5 * (a[1]["twist_deg"] + b[1]["twist_deg"]))
        if depth == 0 or (off < 1 and turn < 0.05):
            return []
        here = (m, row, c)
        return fill(a, here, depth - 1) + [here] + fill(here, b, depth - 1)

    known = list(zip(places, rows, coords))
    out = [known[0]]
    for a, b in zip(known, known[1:]):
        out += fill(a, b, 3) + [b]
    return [o[1] for o in out], [o[2] for o in out]


# ── inside a wing ───────────────────────────────────────────────────────────

def _hollow(coords, chord, wall, count=41):
    """The outline every point of which is *wall* mm inside the section, as (upper, lower) rows of
    mm from its front to its back, or None where nothing is left. Both ends are flat, a little
    high, so a tube of it is an ordinary solid."""
    fine = af._fine(coords) * chord
    upper, lower = af.sides(fine)
    least = max(0.3 * wall, 0.15)
    x = np.linspace(fine[:, 0].min() + wall, min(upper[-1, 0], lower[-1, 0]) - wall, 600)
    if x[-1] <= x[0]:
        return None

    def envelope(side, at, sign):
        gap = at[:, None] - side[None, :, 0]
        reach = np.sqrt(np.maximum(wall ** 2 - gap ** 2, 0.0))
        y = np.where(np.abs(gap) <= wall, sign * side[None, :, 1] - reach, np.inf)
        return sign * y.min(1)

    open_ = envelope(upper, x, 1) - envelope(lower, x, -1) > least
    if not open_.any():
        return None
    edges = np.flatnonzero(np.diff(np.concatenate([[0], open_.astype(int), [0]])))
    runs = edges.reshape(-1, 2)
    a, b = max(runs.tolist(), key=lambda r: r[1] - r[0])
    a, b = x[a], x[b - 1]
    if b - a < 2 * least:
        return None
    at = a + (b - a) * af.cosine(count)
    return np.column_stack([at, envelope(upper, at, 1)]), np.column_stack([at, envelope(lower, at, -1)])


def _cavity(skin, wall, lo, hi, who):
    """The hollow between two span places as a solid, cut short where the section is too thin.
    (solid or None, where it ends)."""
    def inner(p):
        head, chord, along, up, c = skin.at(p)
        got = _hollow(c, chord, wall)
        if got is None:
            return None
        return [head + g[:, :1] * along + g[:, 1:] * up for g in got]

    def last(a, b):
        for _ in range(12):
            m = 0.5 * (a + b)
            a, b = (m, b) if inner(m) is not None else (a, m)
        return a

    inside = [float(p) for p in skin.v if lo + 1e-6 < p < hi - 1e-6]
    places = [lo, *inside, hi]
    longest = max((hi - lo) / 24, 1.0)
    at = [lo]
    for a, b in zip(places, places[1:]):
        n = max(1, min(8, round((b - a) / max(longest, 0.7 * skin.at(a)[1]))))
        # the hollow is straight between its places: where the skin bows, they come closer
        while n < 32 and skin.bow(a, a + (b - a) / n, b) > 0.08 * wall:
            n *= 2
        at += [a + (b - a) * i / n for i in range(1, n + 1)]
    rows, good = [], []
    for p in at:
        got = inner(p)
        if got is None:
            if not good:
                return None, lo
            end = last(good[-1], p)
            if end - good[-1] > 0.5:
                good.append(end)
                rows.append(inner(end))
            break
        good.append(p)
        rows.append(got)
    if len(good) < 2:
        return None, lo
    up, low = (np.array([r[k] for r in rows]) for k in (0, 1))
    ends = [np.stack([a[:, i], b[:, i]], 1) for a, b, i in ((up, low, -1), (low, up, 0))]
    return _ring(good, [up, ends[0], low[:, ::-1], ends[1]], False, who), good[-1]


def _mid(coords, share):
    up, low = af.heights(coords, np.array([share]))
    return float(0.5 * (up[0] + low[0]))


def _point(skin, p, share):
    """The point half way through the section at a share of the chord, and the distance to the
    nearest skin there, in the section's own plane."""
    head, chord, along, up, c = skin.at(p)
    y = _mid(c, share)
    return (head + chord * (share * along + y * up),
            float(af.distance([[share, y]], c)[0]) * chord)


def _box(origin, axis, aft, size, start):
    """A box *size* = (along the axis, aft, up), beginning at *start* (the same three)."""
    axis, aft = V(*axis), V(*aft)
    box = Part.makeBox(*size, V(*start))
    up = axis.cross(aft)
    box.Placement = App.Placement(App.Matrix(
        axis.x, aft.x, up.x, origin[0], axis.y, aft.y, up.y, origin[1],
        axis.z, aft.z, up.z, origin[2], 0, 0, 0, 1)).multiply(box.Placement)
    return box


SPAR_KEYS = ("at", "d_mm", "w_mm", "h_mm", "from_mm", "to_mm")


def _spar(skin, spar, wall, lo, hi, bands, notes, who):
    """(the hole's solid, the sleeve round it, the figures) of one spar, straight from the root
    place to `to_mm`: a round hole `d_mm`, or a slot `w_mm` along the chord by `h_mm`."""
    _keys(spar, SPAR_KEYS, f"{who}: a spar")
    share = _num(spar.get("at", 0.3), f"{who}: spar at (share of the chord)", 0.02, 0.98)
    if (spar.get("d_mm") is None) == (spar.get("w_mm") is None or spar.get("h_mm") is None):
        raise LiftingError(f"{who}: a spar is a round hole `d_mm`, or a slot `w_mm` and `h_mm`")
    if spar.get("d_mm") is not None:
        w = h = _num(spar["d_mm"], f"{who}: spar d_mm", above=0)
        reach = w / 2
    else:
        w, h = (_num(spar[k], f"{who}: spar {k}", above=0) for k in ("w_mm", "h_mm"))
        reach = None
    start = _num(spar.get("from_mm", lo), f"{who}: spar from_mm", lo, hi)
    a = _point(skin, start, share)[0]

    def left(end):
        """The least skin left over the spar, from start to end."""
        b = _point(skin, end, share)[0]
        worst = math.inf
        for p in np.linspace(start, end, 13):
            head, chord, along, up, c = skin.at(p)
            f = (p - start) / (end - start)
            at = a + f * (b - a) - head
            at = np.array([at @ along, at @ up])
            if reach is not None:
                corners, less = [at], reach
            else:
                corners, less = [at + [i * w / 2, j * h / 2] for i in (-1, 0, 1) for j in (-1, 1)], 0
            for q in corners:
                x = np.array([q[0] / chord])
                hi_, lo_ = af.heights(c, x)
                inside = 0 < x[0] < 1 and lo_[0] < q[1] / chord < hi_[0]
                far = float(af.distance([q / chord], c)[0]) * chord
                worst = min(worst, (far if inside else -far) - less)
        return worst

    need = wall or 0.8
    if spar.get("to_mm") is not None:
        end = _num(spar["to_mm"], f"{who}: spar to_mm", start + 1e-3, hi)
    else:
        end = next((p for p in np.linspace(hi - (hi - lo) * 0.02, start, 40)[:-1]
                    if left(p) >= need), None)
        if end is None:
            end = start + 0.5 * (hi - start)
        notes.append(f"{who}: the spar at {share:g} of the chord goes to {end:.4g} mm, where "
                     f"{need:g} mm of skin is still over it; `to_mm` sets it")
    skin_left = left(end)
    if skin_left < 0:
        notes.append(f"{who}: the spar at {share:g} of the chord comes out through the skin by "
                     f"{-skin_left:.2f} mm between {start:g} and {end:.4g} mm")
    elif skin_left < need:
        notes.append(f"{who}: only {skin_left:.2f} mm of skin is left over the spar at "
                     f"{share:g} of the chord")
    b = _point(skin, end, share)[0]
    axis = (b - a) / np.linalg.norm(b - a)
    length = float(np.linalg.norm(b - a))
    before = 0.0 if start > lo + 1e-9 else 5.0 + max(w, h)
    aft = skin.at(start)[2]
    aft = aft - axis * (aft @ axis)
    aft /= np.linalg.norm(aft)

    def solid(more, extra):
        if reach is not None:
            return Part.makeCylinder(reach + more, length + before + extra,
                                     V(*(a - axis * before)), V(*axis))
        return _box(a, axis, aft, (length + before + extra, w + 2 * more, h + 2 * more),
                    (-before, -w / 2 - more, -h / 2 - more))

    record = {"at": share, "from_mm": start, "to_mm": float(end), "skin_left_mm": round(skin_left, 3),
              **({"d_mm": w} if reach is not None else {"w_mm": w, "h_mm": h})}
    # in a hollow wing the hole has a sleeve, run on past its end to the next rib or the tip: a
    # tube that stopped short would hang in the air
    on = min([p for p, _ in bands if p >= end] + [hi]) - end if wall else 0.0
    if on > 20:
        notes.append(f"{who}: the spar's sleeve runs on, solid, {on:.0f} mm past its end to the next "
                     f"rib or the tip, which hold it; a rib at {end:.4g} mm shortens it")
    return solid(0.0, 0.0), solid(wall or 0.0, on + 1.0), record


CONTROL_KEYS = ("name", "y_from", "y_to", "hinge", "gap_mm", "range", "straight")


class Control:
    """One control surface: its hinge line, what it takes out of the wing, and what it is."""

    def __init__(self, skin, given, lo, hi, notes, who):
        _keys(given, CONTROL_KEYS, f"{who}: a control")
        self.name = str(given.get("name") or "").strip()
        if not self.name:
            raise LiftingError(f"{who}: a control needs a `name`")
        who = f"{who}.{self.name}"
        self.y = [_num(given.get(k), f"{who} {k}", lo, hi) for k in ("y_from", "y_to")]
        if self.y[1] - self.y[0] < 1.0:
            raise LiftingError(f"{who}: y_from {self.y[0]:g} to y_to {self.y[1]:g} is no length")
        self.hinge = _num(given.get("hinge", 0.75), f"{who} hinge (share of the chord)", 0.3, 0.97)
        self.gap = _num(given.get("gap_mm", 0.5), f"{who} gap_mm", 0.05, 20)
        self.range = given.get("range")
        ends = [_point(skin, p, self.hinge) for p in self.y]
        self.a, self.b = ends[0][0], ends[1][0]
        self.r = [ends[0][1], ends[1][1]]
        if given.get("straight"):
            middle, run = 0.5 * (self.a + self.b), int(np.argmax(np.abs(self.b - self.a)))
            for p, end in zip((self.a, self.b), (0, 1)):
                p[np.arange(3) != run] = middle[np.arange(3) != run]
                head, chord, along, up, c = skin.at(self.y[end])
                q = np.array([(p - head) @ along, (p - head) @ up]) / chord
                hi_, lo_ = af.heights(c, q[:1])
                if not (0 < q[0] < 1 and lo_[0] < q[1] < hi_[0]):
                    raise LiftingError(f"{who}: a hinge line straight along {'xyz'[run]} leaves the wing at "
                                       f"y {self.y[end]:g} mm (the wing rises or sweeps too much)")
                self.r[end] = float(af.distance([q], c)[0]) * chord
            self.shares = [float((p - skin.at(y)[0]) @ skin.at(y)[2] / skin.at(y)[1])
                           for p, y in zip((self.a, self.b), self.y)]
        else:
            self.shares = [self.hinge, self.hinge]
        self.axis = (self.b - self.a) / np.linalg.norm(self.b - self.a)
        self.turns = int(np.argmax(np.abs(self.axis)))      # the world axis it lies nearest
        self.off = math.degrees(math.acos(min(1.0, abs(self.axis[self.turns]))))
        self.length = float(np.linalg.norm(self.b - self.a))
        aft = skin.at(0.5 * sum(self.y))[2]
        aft = aft - self.axis * (aft @ self.axis)
        self.aft = aft / np.linalg.norm(aft)
        self.size = 2 * max(skin.at(p)[1] for p in self.y)
        free = 2 * math.degrees(math.acos(max(self.r) / (max(self.r) + self.gap)))
        self.free = free
        if self.range is not None:
            try:
                lo_, hi_ = (float(v) for v in self.range)
            except (TypeError, ValueError):
                raise LiftingError(f"{who}: range is (least, most) degrees") from None
            if max(abs(lo_), abs(hi_)) > free:
                notes.append(f"{who}: with a {self.gap:g} mm gap it turns about {free:.0f} deg "
                             f"each way before its skin meets the wing's, less than the range "
                             f"stated; a wider `gap_mm` frees it")

    def solid(self, more, ends):
        """The space aft of the hinge with its round nose, grown by *more* and by *ends* along
        the hinge (less than nothing trims it)."""
        nose = _cone(self.r[0] + more, self.r[1] + more, self.a - self.axis * ends, self.axis,
                     self.length + 2 * ends)
        block = _box(self.a, self.axis, self.aft,
                     (self.length + 2 * ends, self.size + max(more, 0), 2 * self.size),
                     (-ends, -max(more - self.gap, 0.0), -self.size))
        return block.fuse(nose)


def _cone(r1, r2, base, axis, length):
    if abs(r1 - r2) < 1e-6:
        return Part.makeCylinder(r1, length, V(*base), V(*axis))
    return Part.makeCone(r1, r2, length, V(*base), V(*axis))


def _ribs(ribs, lo, hi, who):
    """[(from, to)] of each rib."""
    if ribs is None:
        return []
    _keys(ribs, ("count", "at", "mm"), f"{who}: ribs")
    t = _num(ribs.get("mm"), f"{who}: ribs mm (thickness)", above=0)
    if ribs.get("at") is not None:
        at = sorted(_num(p, f"{who}: a rib's place", lo, hi) for p in ribs["at"])
    else:
        n = int(_num(ribs.get("count"), f"{who}: ribs count", 1, 200))
        at = [lo + (hi - lo) * (i + 1) / (n + 1) for i in range(n)]
    return [(p - t / 2, p + t / 2) for p in at]


# ── the calls ───────────────────────────────────────────────────────────────

def _process_notes(who, process, min_mm, min_source, walls):
    """What is thinner than the process makes, and the figure's own source."""
    least = min_mm
    source = min_source or "no source given"
    if least is None:
        least = PROCESS_MIN.get(process)
        source = "an estimate: one line of a 0.4 mm nozzle; `min_mm` states yours"
    if least is None:
        if process:
            return [f"{who}: whether {process} makes a wall this thin was not checked; state the "
                    f"thinnest as `min_mm`"]
        return []
    thin = [f"{what} is {mm:.2f} mm" for what, mm in walls if mm is not None and mm < least - 1e-6]
    return ([f"{who}: {'; '.join(thin)}, under the {least:g} mm the process makes ({source}); "
             f"built as stated"] if thin else [])


def _file(name, shape, record, process, colour, finish):
    obj = model.add_body(name, shape)
    if process is not None:
        model.stamp(obj, "process", process)
    if colour is not None or finish is not None:
        looks.set_look(obj, colour, finish)
    model.stamp(obj, STAMP, record)
    return obj


def _sections(specs):
    """Sections of the specs given, each distinct one read once."""
    known, out = {}, []
    for spec in specs:
        key = repr(spec)
        if key not in known:
            known[key] = af.section(_spec(spec), POINTS)
        out.append(known[key])
    return out


def _record(rows, names, coords, **more):
    """The stamp: the stations, and the distinct sections they point to."""
    sections, index = [], []
    for name, c in zip(names, coords):
        flat = np.round(c, 7).tolist()
        for k, have in enumerate(sections):
            if have["coords"] == flat:
                index.append(k)
                break
        else:
            index.append(len(sections))
            sections.append({"name": name, "coords": flat})
    return {**more, "stations": [
        {**{k: round(float(v), 6) for k, v in r.items() if isinstance(v, (int, float))},
         "section": i} for r, i in zip(rows, index)], "sections": sections}


def _named(names, count):
    """One name for every station: the section's, or the first and last of several."""
    known = list(dict.fromkeys(names))
    return [known[0] if len(known) == 1 else " to ".join((known[0], known[-1]))] * count


def _plain(rows):
    return [{k: round(float(v), 6) for k, v in r.items()} for r in rows]


def _te(rows, coords, te_mm, notes, who):
    """The sections with their trailing edges as stated, all sharp or all blunt."""
    if te_mm is not None:
        te_mm = _num(te_mm, f"{who}: te_mm", 0, 1e4)
        out, capped = [], []
        for r, c in zip(rows, coords):
            got, most = _with_te(c, r["chord_mm"], te_mm)
            out.append(got)
            if most is not None:
                capped.append(most)
        if capped:
            notes.append(f"{who}: a trailing edge of {te_mm:g} mm is more than 0.6 of the "
                         f"thickness of {len(capped)} station(s), so it is {min(capped):.2f} mm "
                         f"at the thinnest")
        coords = out
    heights = _ends([(c, r["chord_mm"]) for r, c in zip(rows, coords)])
    sharp = [h < 1e-6 for h in heights]
    if any(sharp) and not all(sharp):
        least = min(h for h, s in zip(heights, sharp) if not s)
        coords = [_with_te(c, r["chord_mm"], least)[0] if s else c
                  for r, c, s in zip(rows, coords, sharp)]
        notes.append(f"{who}: sharp and blunt trailing edges cannot meet in one solid, so the "
                     f"sharp one(s) are {least:.3g} mm")
        heights = _ends([(c, r["chord_mm"]) for r, c in zip(rows, coords)])
    return coords, heights


def _fit(coords, chords, notes, who):
    """How far the curve through every second point lies from the points between, in mm."""
    worst = 0.0
    for c, chord in {id(c): (c, ch) for c, ch in zip(coords, chords)}.values():
        curve, _ = af._spline(c[::2])
        fine = curve(np.linspace(*curve.t[[0, -1]], 4001))
        worst = max(worst, float(af.distance(c[1::2], fine).max()) * chord)
    if worst > 0.05:
        notes.append(f"{who}: the smooth outline leaves the section's own points by up to "
                     f"{worst:.2f} mm (a fold, as a flap's, is rounded)")
    return worst


@_worded
def airfoil(section, chord_mm, at=(0, 0, 0), plane="xz", twist_deg=0.0, te_mm=None, wire=False):
    """A section as a flat face (or its closed wire), its leading edge at `at`. `plane` is the
    chord's axis and then the up axis: "xz" (a wing's), "xy", "yz". `twist_deg` lifts the nose."""
    chord = _num(chord_mm, "airfoil(chord_mm=)", above=0)
    axes = str(plane).lower()
    if len(axes) != 2 or axes[0] == axes[1] or set(axes) - set("xyz"):
        raise LiftingError(f"airfoil(plane=) is two axes, the chord's and up: xz, xy or yz, "
                           f"not {plane!r}")
    along, up = (np.eye(3)["xyz".index(a)] for a in axes)
    c = np.array(_sections([section])[0].coords)
    c = _with_te(c, chord, None if te_mm is None else _num(te_mm, "airfoil(te_mm=)", 0, 1e4))[0]
    t = math.radians(_num(twist_deg, "airfoil(twist_deg=)", -360, 360))
    c = c @ np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]]) * chord
    try:
        origin = np.array([float(v) for v in at])
        pts = origin + c[::POINTS // SKIN, :1] * along + c[::POINTS // SKIN, 1:] * up
    except (TypeError, ValueError):
        raise LiftingError(f"airfoil(at=) is three numbers of mm, not {at!r}") from None
    flat = np.stack([pts, pts + 1.0 * np.cross(along, up)])
    edges = [s.uIso(0).toShape() for s in _strips([0, 1], flat, False, True)[0]]
    if np.linalg.norm(pts[0] - pts[-1]) > 1e-6:
        edges.append(Part.makeLine(V(*pts[-1]), V(*pts[0])))
    outline = Part.Wire(Part.__sortEdges__(edges))
    return outline if wire else Part.Face(outline)


@_worded
def wing(name, stations=None, section="naca2412", span_mm=None, root_mm=None, tip_mm=None,
         sweep_deg=0.0, sweep_at=0.25, dihedral_deg=0.0, twist_deg=0.0, incidence_deg=0.0,
         twist_at=0.25, tip_section=None, symmetric=True, at=(0, 0, 0), te_mm=None, smooth=False,
         tip_round_mm=None, shell_mm=None, ribs=None, spars=None, controls=None, joints=True,
         process=None, min_mm=None, min_source=None, colour=None, finish=None):
    """A wing, fin, sail, rudder, hydrofoil or vane as one body called *name*, and a body for each
    control surface.

    Either `stations` (root first; each {y_mm, chord_mm} and x_le_mm, z_mm, twist_deg, roll_deg,
    section), or its overall figures: `span_mm` tip to tip (one side's length when not
    `symmetric`, or up the slope over 45 deg of dihedral), `root_mm`, `tip_mm`, `sweep_deg` of the line at `sweep_at` of the chord,
    `dihedral_deg` (90 with symmetric=False is a fin), `twist_deg` at the tip against the root
    (washout is negative) and `incidence_deg` of the root, both turned about `twist_at` of the
    chord, `tip_section`.

    `symmetric` mirrors it about its root. `te_mm` the trailing edge's height. `smooth` curves it
    through the stations. `tip_round_mm` rounds the tip off over that length. `shell_mm` hollows
    it, `ribs` {"count" | "at", "mm"} left in the hollow; `spars` [{at, d_mm | w_mm, h_mm,
    from_mm, to_mm}] holes, with a sleeve of the shell's thickness in a hollow wing. `controls`
    [{name, y_from, y_to, hinge, gap_mm, range, straight}] cut out as bodies of their own, each
    on a hinge joint, trailing edge down +, where its hinge line lies along y or z
    (`straight` True lays it so)."""
    who = f"wing {name!r}"
    process = _process(process)
    if (stations is None) == (span_mm is None):
        raise LiftingError(f"{who}: give `stations`, or `span_mm` with `root_mm` (and `tip_mm`)")
    if stations is None:
        rows = _simple(span_mm, root_mm, tip_mm, sweep_deg, _num(sweep_at, "sweep_at", 0, 1),
                       dihedral_deg, _num(twist_deg, "twist_deg", -90, 90),
                       _num(incidence_deg, "incidence_deg", -90, 90),
                       _num(twist_at, "twist_at", 0, 1), symmetric)
        specs = [section, tip_section if tip_section is not None else section]
    else:
        rows = _wing_rows(stations, section)
        specs = [r.pop("section") for r in rows]
    try:
        dx, dy, dz = (float(v) for v in at)
    except (TypeError, ValueError):
        raise LiftingError(f"{who}: `at` is three numbers of mm, not {at!r}") from None
    if symmetric and abs(rows[0]["y_mm"]) > 1e-6:
        raise LiftingError(f"{who}: a symmetric wing starts at y_mm 0 (its middle), not "
                           f"{rows[0]['y_mm']:g}; with symmetric=False it is one side")
    if symmetric and abs(rows[0].get("roll_deg", 0)) > 1e-6:
        raise LiftingError(f"{who}: a symmetric wing's middle section stands upright (roll_deg 0)")
    for r in rows:
        r.update(x_le_mm=r["x_le_mm"] + dx, y_mm=r["y_mm"] + dy, z_mm=r["z_mm"] + dz)
    notes = []
    got = _sections(specs)
    coords = [np.array(s.coords) for s in got]
    names = [s.name for s in got]
    places, along = _span_places(rows)
    if tip_round_mm is not None:
        rows, places, coords = _tip_round(rows, places, _num(tip_round_mm, "tip_round_mm", above=0),
                                          coords)
        names = names[:1] + [names[-1]] * (len(rows) - 1)
    coords, tails = _te(rows, coords, te_mm, notes, who)
    smooth = bool(smooth) and len(rows) > 2
    built = (_dense(rows, places, coords, 25) if smooth else _untwisted(rows, places, coords))
    every = POINTS // SKIN
    grid = np.array([place(r, c[::every]) for r, c in zip(built[0], built[2])])
    skin = Skin(built[1], grid, [place(r, CORNERS) for r in built[0]], smooth)
    off = _fit(coords, [r["chord_mm"] for r in rows], notes, who)
    solid = outer = _outer(built[1], grid, smooth, who)
    lo, hi = float(places[0]), float(places[-1])

    wall = None if shell_mm is None else _num(shell_mm, f"{who}: shell_mm", above=0)
    cut = [Control(skin, c, lo, hi, notes, who) for c in controls or []]
    if len({c.name for c in cut}) != len(cut):
        raise LiftingError(f"{who}: two controls have the same name")
    order = sorted(cut, key=lambda c: c.y[0])
    for a, b in zip(order, order[1:]):
        if a.y[1] + a.gap > b.y[0]:
            raise LiftingError(f"{who}: the controls {a.name!r} and {b.name!r} overlap")
    if isinstance(spars, dict):
        spars = [spars]
    if ribs is not None and wall is None:
        raise LiftingError(f"{who}: ribs are what is left in a hollow wing: state `shell_mm`")
    bands = _ribs(ribs, lo, hi, who)
    holes = [_spar(skin, s, wall, lo, hi, bands, notes, who) for s in spars or []]
    moving = []
    for c in cut:
        moving.append(_sound(outer.common(c.solid(0.0, -c.gap)), f"{who}: {c.name}", notes))
    for c in cut:
        solid = solid.cut(c.solid(c.gap, 0.0))
    hollow = None
    if wall is not None:
        edges = [lo - 1.0] + [e for b in bands for e in b] + [hi - wall]
        ends = []
        for a, b in zip(edges[::2], edges[1::2]):
            if b - a < 0.5:
                continue
            tube, end = _cavity(skin, wall, a, b, who)
            if tube is None:
                ends.append(a)
                break
            for c in cut:
                tube = tube.cut(c.solid(c.gap + wall, wall))
            for _, sleeve, _ in holes:
                tube = tube.cut(sleeve)
            solid = solid.cut(tube)
            hollow = end
            if end < b - 0.6:
                ends.append(end)
                break
        if hollow is None:
            notes.append(f"{who}: with a {wall:g} mm shell nothing is left to hollow, so it is solid")
        elif ends:
            notes.append(f"{who}: it is hollow to {hollow:.4g} mm along the span; beyond, the "
                         f"section is too thin for a {wall:g} mm shell on both sides and is solid")
        # the shell is laid off in each section's plane, so it thins where the skin faces along the span
        lean = max(math.atan2(abs(b["x_le_mm"] - a["x_le_mm"]), math.hypot(b["y_mm"] - a["y_mm"], b["z_mm"] - a["z_mm"]))
                   for a, b in zip(rows, rows[1:]))
        if hollow is not None and math.cos(lean) < 0.95:
            notes.append(f"{who}: the shell is {wall:g} mm in the plane of each section; near a leading edge swept "
                         f"{math.degrees(lean):.0f} deg it can be as thin as {wall * math.cos(lean):.2f} mm square to the skin")
        if cut:
            notes.append(f"{who}: its control surfaces are solid; the shell is the wing's")
    for hole, _, _ in holes:
        solid = solid.cut(hole)
    solid = _sound(solid, who, notes)

    walls = [("the trailing edge", min(tails)), ("the shell", wall if hollow is not None else None),
             ("the thickest place of its thinnest station",
              min(af.measure(c)[0] * r["chord_mm"] for r, c in zip(rows, coords)))]
    walls += [("the skin over a spar", h[2]["skin_left_mm"]) for h in holes]
    notes += _process_notes(who, process, None if min_mm is None else _num(min_mm, "min_mm", above=0),
                            min_source, walls)
    true_rows, true_coords = _true_stations(skin, *built)
    record = _record(
        true_rows, _named(names, len(true_rows)), true_coords, stated=_plain(rows), kind="wing", name=str(name), symmetric=bool(symmetric), mirror_y_mm=dy,
        smooth=smooth, along=along, te_mm=round(min(tails), 3), shell_mm=wall if hollow else None,
        hollow_to_mm=hollow, spars=[h[2] for h in holes], outline_off_mm=round(off, 5),
        controls=[{"name": c.name, "y_from": c.y[0], "y_to": c.y[1], "hinge": c.hinge, "deg": 0.0,
                   "gap_mm": c.gap, "hinge_line_mm": [c.a.tolist(), c.b.tolist()],
                   "hinge_at": [round(s, 5) for s in c.shares]} for c in cut])
    sides = [("", 1)] if not symmetric else [(".R", 1), (".L", -1)]
    if symmetric:
        solid = _sound(solid.fuse(solid.mirror(V(0, dy, 0), V(0, 1, 0))), who, notes)
    _file(name, solid, record, process, colour, finish)
    made = []
    for c, piece in zip(cut, moving):
        for tail, side in sides:
            body = f"{name}.{c.name}{tail}"
            shape = piece if side > 0 else piece.mirror(V(0, dy, 0), V(0, 1, 0))
            _file(body, shape, {"kind": "control", "of": str(name), "control": c.name,
                                "side": side}, process, colour, finish)
            made.append(body)
    if made and joints:
        _hinges(name, cut, sides, dy, notes, who)
    sandbox.NOTES.extend(f"note: {n}" for n in notes)
    return Lifting(name, made, record["stated"], notes)


def _hinges(name, cut, sides, dy, notes, who):
    """Each control a part on a hinge joint, positive trailing edge down; one whose hinge line is
    not along x, y or z has none, since a joint turns about a world axis."""
    plus.make_part(name, [name], grounded=not model.meta().get("grounded"))
    for c in cut:
        for tail, side in sides:
            body = f"{name}.{c.name}{tail}"
            plus.make_part(body, [body])
            if c.off > 0.1:
                continue
            # a mirror turns the sense about every axis but its own normal
            back = (c.axis[c.turns] < 0) != (side < 0 and c.turns != 1)
            word = ("-" if back else "+") + "XYZ"[c.turns]
            origin = (float(c.a[0]), float(c.a[1] if side > 0 else 2 * dy - c.a[1]), float(c.a[2]))
            plus.joint(f"hinge_{body}", moving=body, fixed=name, kind="revolute", origin=origin,
                       axis=word, range=c.range)
        if c.off > 0.1:
            letter = "xyz"[c.turns]
            notes.append(f"{who}: the hinge line of {c.name!r} lies {c.off:.1f} deg off {letter} and "
                         f"a joint turns about x, y or z, so it is a part with no joint; "
                         f"\"straight\": True lays the hinge along {letter} and joins it")


BLADE_KEYS = ("r_mm", "chord_mm", "pitch_deg", "pitch_mm", "sweep_mm", "rake_mm", "section")


def place_blade(station, coords, stack=0.25, sign=1.0):
    """A blade station's section as points: the first blade along +x, turning right-handed about
    +z, the point at *stack* of the chord on the radius (moved back by `sweep_mm` and up by
    `rake_mm`). *sign* 1 is a propeller (nose up by the pitch), -1 a turbine (nose down)."""
    b = math.radians(sign * station["pitch_deg"])
    along = np.array([0.0, -math.cos(b), -math.sin(b)])
    up = np.array([0.0, -math.sin(b), math.cos(b)])
    foot = np.array([station["r_mm"], -station.get("sweep_mm", 0.0), station.get("rake_mm", 0.0)])
    return foot + station["chord_mm"] * ((coords[:, :1] - stack) * along + coords[:, 1:] * up)


def _blade_rows(stations, section):
    if not isinstance(stations, (list, tuple)) or len(stations) < 2:
        raise LiftingError("blade(stations=) is a list of two stations or more from the root out, "
                           "each {r_mm, chord_mm, pitch_deg} (or pitch_mm, the advance a turn) "
                           "and, where not 0, sweep_mm and rake_mm; `section` where it differs")
    rows = []
    for k, st in enumerate(stations):
        what = f"station {k + 1}"
        _keys(st, BLADE_KEYS, what)
        r = _num(st.get("r_mm"), f"{what} r_mm", above=0)
        chord = _num(st.get("chord_mm"), f"{what} chord_mm", above=0)
        if (st.get("pitch_deg") is None) == (st.get("pitch_mm") is None):
            raise LiftingError(f"{what} needs its pitch: pitch_deg, or pitch_mm (the advance a "
                               f"turn), one of the two")
        pitch = (_num(st["pitch_deg"], f"{what} pitch_deg", -90, 90) if st.get("pitch_deg") is not None
                 else math.degrees(math.atan2(_num(st["pitch_mm"], f"{what} pitch_mm"), 2 * math.pi * r)))
        rows.append({"r_mm": r, "chord_mm": chord, "pitch_deg": pitch,
                     "sweep_mm": _num(st.get("sweep_mm") or 0.0, f"{what} sweep_mm"),
                     "rake_mm": _num(st.get("rake_mm") or 0.0, f"{what} rake_mm"),
                     "section": st.get("section", section)})
    r = [x["r_mm"] for x in rows]
    if min(np.diff(r)) < 1e-6:
        raise LiftingError(f"the stations go from the root out, each r_mm above the last, not "
                           f"{', '.join(f'{v:g}' for v in r)}")
    return rows


@_worded
def blade(name, stations, count=2, hub_mm=None, section="naca4412", hub_height_mm=None,
          bore_mm=None, te_mm=None, tip_round_mm=None, hand="right", mode="propeller", stack=0.25,
          root_fillet_mm=None, at=(0, 0, 0), process=None, min_mm=None, min_source=None,
          colour=None, finish=None):
    """A propeller, fan or turbine rotor as one body: `count` blades on a hub of RADIUS `hub_mm`
    (`hub_height_mm` high, a hole of DIAMETER `bore_mm` through it: a 14 mm hub with a 5 mm hole
    is hub_mm=7, bore_mm=5; the build says both back as diameters). With no `hub_mm` it is one
    blade by itself, whatever the count, and the record keeps the count.

    `stations` from the root out: {r_mm, chord_mm, pitch_deg | pitch_mm, sweep_mm (back, against
    the turning), rake_mm (along the axis), section}. `hand` "right" turns right-handed about +z
    (anticlockwise seen from above), thrust up. `mode` "turbine": the wind comes from below, and a
    positive pitch turns the nose into it. `stack` the share of the chord on the radius.
    `tip_round_mm` rounds the tip off, `root_fillet_mm` the join with the hub."""
    who = f"blade {name!r}"
    process = _process(process)
    count = int(_num(count, f"{who}: count", 1, 40))
    if hand not in ("right", "left") or mode not in ("propeller", "turbine"):
        raise LiftingError(f"{who}: `hand` is right or left and `mode` propeller or turbine, not "
                           f"{hand!r} and {mode!r}")
    stack = _num(stack, f"{who}: stack", 0, 1)
    rows = _blade_rows(stations, section)
    try:
        origin = V(*(float(v) for v in at))
    except (TypeError, ValueError):
        raise LiftingError(f"{who}: `at` is three numbers of mm, not {at!r}") from None
    notes = []
    got = _sections([r.pop("section") for r in rows])
    coords, names = [np.array(s.coords) for s in got], [s.name for s in got]
    tip = rows[-1]["r_mm"]
    hub = None if hub_mm is None else _num(hub_mm, f"{who}: hub_mm (its radius)", above=0)
    if hub is not None and hub >= tip:
        raise LiftingError(f"{who}: the hub's radius {hub:g} mm is not under the tip's {tip:g} mm "
                           f"(hub_mm is a radius)")
    places = np.array([r["r_mm"] for r in rows])
    dense, where, shapes = _dense(rows, places, coords, max(25, 2 * len(rows)))
    if tip_round_mm is not None:
        length = _num(tip_round_mm, f"{who}: tip_round_mm", 0, tip - places[0] - 1e-6)
        begin = tip - length
        keep = [i for i, p in enumerate(where) if p < begin - 1e-6]
        angles = np.linspace(0, math.asin(math.sqrt(1 - 0.2 ** 2)), 9)
        extra = [(_between(dense, where, shapes, begin + length * math.sin(a) / math.sin(angles[-1])),
                  math.cos(a)) for a in angles]
        # shrunk about the middle of the chord, wherever the blade is stacked
        extra = [({**r, "sweep_mm": r["sweep_mm"] + (0.5 - stack) * r["chord_mm"] * (1 - f),
                   "chord_mm": r["chord_mm"] * f}, c) for (r, c), f in extra]
        dense = [dense[i] for i in keep] + [e[0] for e in extra]
        shapes = [shapes[i] for i in keep] + [e[1] for e in extra]
        where = np.array([r["r_mm"] for r in dense])
        rows, coords = ([r for r in rows if r["r_mm"] < begin - 1e-6] + [e[0] for e in extra],
                        [c for r, c in zip(rows, coords) if r["r_mm"] < begin - 1e-6]
                        + [e[1] for e in extra])
        names = names[:len(rows) - len(extra)] + [names[-1]] * len(extra)
    first = len(notes)
    shapes, _ = _te(dense, shapes, te_mm, notes, who)
    del notes[first:]
    coords, tails = _te(rows, coords, te_mm, notes, who)
    sign = 1.0 if mode == "propeller" else -1.0
    every = POINTS // SKIN
    # `at` goes into the shape itself, not its placement: a later cut would drop a placement
    grid = np.array([place_blade(r, c[::every], stack, sign) for r, c in zip(dense, shapes)])
    grid = grid + np.array(origin)
    off = _fit(coords, [r["chord_mm"] for r in rows], notes, who)
    solid = _sound(_outer(where, grid, True, who), who, notes)
    height = None
    if hub is not None:
        root = grid[0]
        inside = [p for p in where if p <= hub]
        if inside:                                # the blade as it leaves the hub
            root = grid[len(inside) - 1]
        wide = np.abs(grid[:max(1, len(inside)), :, 1] - origin.y).max()
        low, high = root[:, 2].min(), root[:, 2].max()
        if hub_height_mm is None:
            height = 1.1 * (high - low) + 1.0
            notes.append(f"{who}: the hub is {height:.3g} mm high, just over its blades' roots; "
                         f"`hub_height_mm` sets it")
        else:
            height = _num(hub_height_mm, f"{who}: hub_height_mm", above=0)
            if height < high - low:
                notes.append(f"{who}: the hub, {height:g} mm high, is lower than its blades' roots "
                             f"({high - low:.2f} mm), which stand out above and below it")
        reach = math.sqrt(max((0.97 * hub) ** 2 - wide ** 2, (0.3 * hub) ** 2))
        if wide > 0.95 * hub:
            notes.append(f"{who}: the blades' roots reach {wide:.2f} mm to the side of a hub of "
                         f"radius {hub:g} mm, so they stand out beside it")
        if where[0] > reach:                      # carried in, unchanged, to where the hub holds it
            foot = np.array([grid[0], grid[0]])
            foot[0, :, 0] = origin.x + reach
            foot[1, :, 0] = origin.x + where[0]
            solid = solid.fuse(_outer([reach, where[0]], foot, False, who))
        middle = 0.5 * (low + high)
        core = Part.makeCylinder(hub, height, V(origin.x, origin.y, middle - height / 2))
        solids = []
        for k in range(count):
            one = solid.copy()
            one.rotate(origin, V(0, 0, 1), 360.0 * k / count)
            solids.append(one)
        solid = core.multiFuse(solids)
        if root_fillet_mm is not None:
            solid = _root_fillet(solid, origin, hub, _num(root_fillet_mm, "root_fillet_mm", above=0),
                                 notes, who)
        if bore_mm is not None:
            bore = _num(bore_mm, f"{who}: bore_mm (its diameter)", above=0)
            if bore >= 2 * hub:
                raise LiftingError(f"{who}: the bore's diameter {bore:g} mm is not under the hub's "
                                   f"{2 * hub:g} mm")
            box = solid.BoundBox
            solid = solid.cut(Part.makeCylinder(bore / 2, box.ZLength + 2, V(origin.x, origin.y, box.ZMin - 1)))
        solid = _sound(solid, who, notes)
    elif count > 1:
        notes.append(f"{who}: with no hub_mm it is one blade of the {count}")
    if hand == "left":
        solid = solid.mirror(origin, V(0, 1, 0))
    walls = [("the trailing edge", min(tails)),
             ("the thickest place of its thinnest station",
              min(af.measure(c)[0] * r["chord_mm"] for r, c in zip(rows, coords)))]
    notes += _process_notes(who, process, None if min_mm is None else _num(min_mm, "min_mm", above=0),
                            min_source, walls)
    record = _record(dense, _named(names, len(dense)), shapes, stated=_plain(rows), kind="blade", name=str(name), count=count, hub_mm=hub,
                     tip_mm=tip, hub_height_mm=height, bore_mm=bore_mm, hand=hand, mode=mode,
                     stack=stack, at_mm=[origin.x, origin.y, origin.z], te_mm=round(min(tails), 3),
                     blades_built=count if hub is not None else 1, outline_off_mm=round(off, 5))
    _file(name, solid, record, process, colour, finish)
    sandbox.NOTES.extend(f"note: {n}" for n in notes)
    if hub is not None:                       # a radius taken for a diameter shows here
        sandbox.NOTES.append(f"note: {who} is {2 * tip:g} mm across its tips, on a hub {2 * hub:g} mm across"
                             + (f" with a hole of {bore:g} mm" if bore_mm is not None else ""))
    return Lifting(name, [], record["stated"], notes)


def _root_fillet(solid, origin, hub, radius, notes, who):
    """The edges where the blades leave the hub's round side, rounded; said when it will not go."""
    edges = []
    for e in solid.Edges:
        pts = e.discretize(9)
        if all(abs(math.hypot(p.x - origin.x, p.y - origin.y) - hub) < 1e-3 for p in pts) \
                and type(e.Curve).__name__ not in ("Circle", "Line"):
            edges.append(e)
    try:
        got = solid.makeFillet(radius, edges)
        if got.isValid() and len(got.Solids) == 1 and got.Volume > solid.Volume:
            return got.Solids[0]
    except Exception:
        pass
    notes.append(f"{who}: a {radius:g} mm fillet at the blades' roots does not go on this shape "
                 f"({len(edges)} edges), so there is none; a smaller one may")
    return solid


def _process(value):
    try:
        return manufacture.check_process(value, "process")
    except ValueError as exc:
        raise LiftingError(str(exc)) from None


API = {"airfoil": airfoil, "wing": wing, "blade": blade}
