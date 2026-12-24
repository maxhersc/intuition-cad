"""The sections of a wing or a propeller blade, read back off a body (docs/sim/lifting-shapes.md).

    stations(body, kind=None, flow="+X", up="+Z", span=None, axis=None, centre=None, count=None,
             hub_mm=None, mode=None, n=None, source="auto")

A body `wing(...)` or `blade(...)` built keeps its stations (`lifting_build.STAMP`); they are
read, moved to where the body now sits, and first checked to lie on its solid. Any other solid
(an imported wing, a propeller), or one that no longer matches its record, is SLICED: planes
across the span, or square to a blade's radius, each outline measured for its nose (the point
farthest from the trailing edge's middle), chord and twist, and brought to the coordinates of
`airfoil_shape`.

The answer holds plain dicts with the fields `wing_solver.Surface` and `prop_solver.Blade` take:

  {"measured", "kind": "wing", "source": "record" | "sliced", "surface": {"name", "stations":
   [{y_mm, x_le_mm, z_mm, chord_mm, twist_deg, roll_deg, coords}], "symmetric", "controls"},
   "warnings", "estimates"}
  {..., "kind": "blade", "blade": {"stations": [{r_mm, chord_mm, pitch_deg, sweep_mm, rake_mm,
   coords}], "hub_mm", "tip_mm", "count"}, "axis": {"centre_mm", "thrust"}, "hand", "mode"}

A wing's x runs along `flow` (where the air goes), z along `up`, y = up x flow, all from the
design's origin, so a wing and its tail come out in one frame. `span` is the direction to slice
along when it is not y (a fin: "+Z"). `roll_deg` is how far a section leans out of the x-z plane.
A blade's `sweep_mm` and `rake_mm` are where its quarter chord lies: back against the turning,
and along the thrust; `hub_mm` and `tip_mm` are radii. A figure that was assumed is in
`estimates`; what could not be read is in `warnings`, and a station that could not is left out."""
from __future__ import annotations

import math

import numpy as np

import FreeCAD as App
import Part

from . import airfoil_shape as af
from . import model, plus
from .lifting_build import STAMP, figures, place, place_blade
from .stress_inputs import NotMeasured, not_measured

V = App.Vector
WING_SLICES, BLADE_SLICES, MAX_SLICES = 13, 14, 60
#: A corner of the outline turns by more than this; two near the tail are a blunt trailing edge.
CORNER_DEG = 35.0


def summary(obj):
    """The figures `state` gives of a lifting body, without its coordinates; None for another."""
    rec = model.stamp_of(obj, STAMP)
    if not isinstance(rec, dict):
        return None
    if rec.get("kind") == "control":
        return {k: rec[k] for k in ("kind", "of", "control") if k in rec}
    rows = rec.get("stations") or []
    out = {"kind": rec.get("kind"), "stations": len(rows),
           "sections": sorted({s.get("name") for s in rec.get("sections") or []}),
           "te_mm": rec.get("te_mm")}
    if rec.get("kind") == "wing":
        path = np.array([[r["y_mm"], r["z_mm"]] for r in rows])
        step = np.hypot(*np.diff(path, axis=0).T)
        chord = np.array([r["chord_mm"] for r in rows])
        both = 2 if rec.get("symmetric") else 1
        if rec.get("along") == "y":
            step = np.diff(path[:, 0])
        out.update(symmetric=rec.get("symmetric"), span_mm=round(both * float(step.sum()), 3),
                   area_mm2=round(both * float((step * 0.5 * (chord[1:] + chord[:-1])).sum()), 1),
                   shell_mm=rec.get("shell_mm"), controls=[c["name"] for c in rec.get("controls") or []])
    else:
        out.update({k: rec.get(k) for k in ("count", "hand", "mode")}, bore_diameter_mm=rec.get("bore_mm"),
                   hub_radius_mm=rec.get("hub_mm"), tip_radius_mm=rec.get("tip_mm"))
    return out


# ── the record ──────────────────────────────────────────────────────────────

def _matrix(placement):
    m = placement.toMatrix()
    return (np.array([[m.A11, m.A12, m.A13], [m.A21, m.A22, m.A23], [m.A31, m.A32, m.A33]]),
            np.array([m.A14, m.A24, m.A34]))


def _record_points(rec, row, coords):
    if rec["kind"] == "wing":
        return place(row, coords)
    pts = place_blade(row, coords, rec.get("stack", 0.25), 1.0 if rec["mode"] == "propeller" else -1.0)
    if rec.get("hand") == "left":
        pts = pts * [1, -1, 1]
    return pts + np.array(rec.get("at_mm") or [0, 0, 0])


def _still_there(rec, sections, turn, move, shape):
    """The share of the record's own points that lie on the solid."""
    rows = rec["stations"]
    pick = sorted({int(round(i)) for i in np.linspace(0, len(rows) - 1, min(6, len(rows)))})
    if rec["kind"] == "blade" and rec.get("hub_mm"):
        pick = [i for i in pick if rows[i]["r_mm"] > 1.05 * rec["hub_mm"]] or pick
    hit = total = 0
    shell = Part.makeCompound(shape.Faces)
    for i in pick:
        c = sections[rows[i]["section"]]
        ahead = c[(c[:, 0] < 0.55) & (np.arange(len(c)) % 2 == 0)]
        for p in _record_points(rec, rows[i], ahead[:: max(1, len(ahead) // 7)]) @ turn.T + move:
            far = shell.distToShape(Part.Vertex(V(*p)))[0]
            hit += far < max(0.02, 2e-4 * rows[i]["chord_mm"]) + 1.5 * (rec.get("outline_off_mm") or 0)
            total += 1
    return hit / max(total, 1)


# ── a wing in the air's frame ───────────────────────────────────────────────

def _frame(flow, up):
    try:
        x, z = plus.direction(flow), plus.direction(up)
    except (plus.PlusError, TypeError, ValueError) as exc:
        raise NotMeasured(f"`flow` and `up` are directions: {exc}") from None
    if abs(x.dot(z)) > 1e-6:
        raise NotMeasured("`flow` and `up` are square to each other")
    y = z.cross(x)
    return np.array([list(x), list(y), list(z)])        # rows: world to frame


def _moved(row, coords, turn, move):
    corners = place(row, np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]])) @ turn.T + move
    got, yaw = figures(corners[0], corners[1], corners[2] - corners[0])
    return {**got, "coords": coords}, yaw


def _wing_from_record(rec, sections, turn, move, name, opened=False):
    warnings = []
    rows = [(r, sections[r["section"]]) for r in rec["stations"]]
    controls = [{k: c[k] for k in ("name", "y_from", "y_to", "hinge", "deg")}
                for c in rec.get("controls") or []]
    for c, given in zip(controls, rec.get("controls") or []):
        c["hinge"] = float(np.mean(given.get("hinge_at") or [c["hinge"]]))
    mirror = rec.get("mirror_y_mm") or 0.0
    across = turn[:, 1]
    both = bool(rec.get("symmetric"))
    keep = both and not opened and across[1] > 1 - 1e-9 and abs(turn[1] @ [0, mirror, 0] + move[1]) < 1e-6
    ends = [(c["y_from"], c["y_to"]) for c in controls]
    local = [r["y_mm"] for r, _ in rows]
    if rec.get("along") != "y":
        local = local[0] + np.concatenate([[0], np.cumsum(np.hypot(
            np.diff(local), np.diff([r["z_mm"] for r, _ in rows])))])
    if both and not keep:
        other = [({**r, "y_mm": 2 * mirror - r["y_mm"], "roll_deg": -r.get("roll_deg", 0.0)}, c)
                 for r, c in rows[:0:-1]]
        rows = other + rows
        local = np.concatenate([[2 * mirror - v for v in local[:0:-1]], local])
        left = [{**c, "name": c["name"] + ".L"} for c in controls]
        controls = [{**c, "name": c["name"] + ".R"} for c in controls] + left
        ends = ends + [(2 * mirror - b, 2 * mirror - a) for a, b in ends]
    out, yaws = [], []
    for r, c in rows:
        row, yaw = _moved(r, c, turn, move)
        out.append(row)
        yaws.append(yaw)
    y = np.array([r["y_mm"] for r in out])
    if rec.get("along") == "y":
        for c, (a, b) in zip(controls, ends):
            c["y_from"], c["y_to"] = sorted(float(np.interp(v, local, y)) for v in (a, b))
    if len(y) > 1 and (np.diff(y) < 0).all():
        out.reverse()
    if max(yaws) > 0.1:
        warnings.append(f"its sections stand up to {max(yaws):.1f} deg out of the plane of the "
                        f"flow, which a station cannot say: the angle is left out")
    if any(abs(r["twist_deg"]) > 90 for r in out):
        warnings.append("its trailing edge points into the flow as it sits; `flow` is where the "
                        "air goes")
    return {"name": name, "stations": out, "symmetric": keep, "controls": controls}, warnings


# ── slicing ─────────────────────────────────────────────────────────────────

class _Outline:
    """One closed run of edges a plane cut."""

    def __init__(self, edges):
        self.edges = edges
        box = Part.makeCompound(edges).BoundBox
        self.size, self.middle = box.DiagonalLength, box.Center

    def points(self):
        """Its points in order, none twice; None when its ends do not meet."""
        pts = []
        for edge in self.edges:
            straight = type(edge.Curve).__name__ in ("Line", "LineSegment")
            got = [] if straight else edge.discretize(QuasiDeflection=max(1e-5 * self.size, 1e-5))
            if len(got) < 60:
                got = edge.discretize(3 if straight else 60)
            pts.append(np.array([tuple(p) for p in got]))
        # each edge turned so that it begins where the last one ended
        if len(pts) > 1 and min(np.linalg.norm(pts[0][0] - q) for q in (pts[1][0], pts[1][-1])) \
                < min(np.linalg.norm(pts[0][-1] - q) for q in (pts[1][0], pts[1][-1])):
            pts[0] = pts[0][::-1]
        for k in range(1, len(pts)):
            if np.linalg.norm(pts[k][-1] - pts[k - 1][-1]) < np.linalg.norm(pts[k][0] - pts[k - 1][-1]):
                pts[k] = pts[k][::-1]
        if np.linalg.norm(pts[0][0] - pts[-1][-1]) > 1e-3 * self.size:
            return None
        loop = np.vstack(pts)
        return loop[np.linalg.norm(loop - np.roll(loop, 1, axis=0), axis=1) > 1e-6]


def _cut(faces, axis, at):
    """The outlines a plane square to *axis* (0 x, 1 y) leaves on *faces* [(face, box)], the
    largest first. Only the faces it meets are cut: a whole hollow wing takes five times longer."""
    low, high = ("XMin", "XMax") if axis == 0 else ("YMin", "YMax")
    met = [f for f, b in faces if getattr(b, low) - 1e-6 <= at <= getattr(b, high) + 1e-6]
    if not met:
        return []
    normal = V(1, 0, 0) if axis == 0 else V(0, 1, 0)
    edges = [e for w in Part.makeCompound(met).slice(normal, float(at)) for e in w.Edges
             if e.Length > 1e-6]
    if not edges:
        return []
    return sorted((_Outline(g) for g in Part.sortEdges(edges, 1e-3)), key=lambda o: -o.size)


def _boxed(shape):
    return [(f, f.BoundBox) for f in shape.Faces]


def _corners(loop):
    back, ahead = loop - np.roll(loop, 1, axis=0), np.roll(loop, -1, axis=0) - loop
    turn = np.arctan2(back[:, 0] * ahead[:, 1] - back[:, 1] * ahead[:, 0], (back * ahead).sum(1))
    return np.degrees(np.abs(turn))


def _measure(loop, aft=None):
    """(nose, tail's middle, the points once round from the tail) of one outline in its plane, the
    points anticlockwise. *aft* is the way the trailing edge lies; without it the thinner end is it."""
    loop = np.asarray(loop, float)
    if aft is None:
        aft = _thin_end(loop)
    reach = loop @ aft
    size = np.ptp(reach)
    end = loop[np.argmax(reach)]
    turn = _corners(loop)
    near = np.flatnonzero((turn > CORNER_DEG) & (np.hypot(*(loop - end).T) < 0.15 * size)
                          & (reach > reach.max() - 0.06 * size))
    cross = loop[:, 0] * np.roll(loop[:, 1], -1) - np.roll(loop[:, 0], -1) * loop[:, 1]
    if cross.sum() < 0:
        loop, turn = loop[::-1], turn[::-1]
        near = np.sort(len(loop) - 1 - near)
    if len(near) >= 2:
        # the two farthest apart are its corners; the upper side leaves the one that comes last
        gaps = [(np.hypot(*(loop[a] - loop[b])), a, b) for a in near for b in near if a < b]
        _, a, b = max(gaps)
        inside = b - a < len(loop) - (b - a)
        start, stop = (b, a) if inside else (a, b)
        pts = np.roll(loop, -start, axis=0)
        pts = pts[:(stop - start) % len(loop) + 1]
    else:
        start = int(near[0]) if len(near) else int(np.argmax(reach))
        pts = np.roll(loop, -start, axis=0)
        pts = np.vstack([pts, pts[:1]])
    tail = 0.5 * (pts[0] + pts[-1])
    pts, head = af.with_nose(pts, tail)
    return head, tail, pts


def _thin_end(loop):
    """The direction from an outline's thick end to its thin one."""
    far = loop[np.argmax(np.hypot(*(loop - loop.mean(0)).T))]
    other = loop[np.argmax(np.hypot(*(loop - far).T))]
    far = loop[np.argmax(np.hypot(*(loop - other).T))]
    along = (far - other) / np.hypot(*(far - other))
    s = (loop - other) @ along / np.hypot(*(far - other))
    h = (loop - other) @ np.array([-along[1], along[0]])
    ends = [np.ptp(h[(s > a) & (s < b)]) if ((s > a) & (s < b)).sum() > 1 else 0.0
            for a, b in ((0.02, 0.15), (0.85, 0.98))]
    return along if ends[1] <= ends[0] else -along


def _normal(pts, head, tail, n=af.section.__defaults__[0]):
    chord = tail - head
    size = np.hypot(*chord)
    c, s = chord / size
    local = (pts - head) @ np.array([[c, -s], [s, c]]) / size
    return af.resample(local, n)


def _wing_slice(faces, y):
    """A station of a body that sits with x downstream and z up, at one y; or None."""
    found = _cut(faces, 1, y)
    pts = found[0].points() if found else None
    if pts is None or len(pts) < 12:
        return None
    pts = pts[:, [0, 2]]
    try:
        head, tail, pts = _measure(pts, np.array([1.0, 0.0]))
        coords = _normal(pts, head, tail)
        af._made(coords, "a slice", "")
    except (NotMeasured, ValueError, IndexError):
        return None
    c = tail - head
    return {"y_mm": float(y), "x_le_mm": float(head[0]), "z_mm": float(head[1]),
            "chord_mm": float(np.hypot(*c)), "twist_deg": math.degrees(math.atan2(-c[1], c[0])),
            "roll_deg": 0.0, "coords": coords}


def _refined(cut, places, most):
    """Slices at *places*, and between two where the wing is not straight from one to the next."""
    got = {p: cut(p) for p in places}
    for _ in range(3):
        at = [p for p in sorted(got) if got[p]]
        more = []
        for a, b, c in zip(at, at[1:], at[2:]):
            f = (b - a) / (c - a)
            for key, scale in (("chord_mm", None), ("x_le_mm", None), ("z_mm", None), ("twist_deg", 1)):
                want = (1 - f) * got[a][key] + f * got[c][key]
                if abs(want - got[b][key]) > (0.01 * got[b]["chord_mm"] if scale is None else 0.3):
                    more += [0.5 * (a + b), 0.5 * (b + c)]
                    break
        more = [m for m in dict.fromkeys(more) if m not in got][:max(0, most - len(got))]
        if not more:
            break
        got.update({m: cut(m) for m in more})
    return [got[p] for p in sorted(got) if got[p]], [p for p in sorted(got) if not got[p]]


def _slice_wing(shape, frame, span, n, name):
    warnings = []
    turn = frame
    if span is not None:
        s = np.array(list(plus.direction(span)))
        if abs(s @ frame[0]) > 1e-6:
            raise NotMeasured("`span` is square to `flow`")
        turn = np.array([frame[0], s, np.cross(frame[0], s)])
    move = App.Placement(App.Matrix(*turn[0], 0, *turn[1], 0, *turn[2], 0, 0, 0, 0, 1))
    shape = shape.copy()
    shape.Placement = move.multiply(shape.Placement)
    box = model.bbox(shape)
    faces = _boxed(shape)
    lo, hi = box.YMin, box.YMax
    size = hi - lo
    if not size > 0:
        raise NotMeasured("the body has no span")
    inset = 5e-4 * size
    middle, both = 0.5 * (lo + hi), False
    if box.XLength < size * 20:
        both = all((a := _wing_slice(faces, middle - f * size)) and (b := _wing_slice(faces, middle + f * size))
                   and all(abs(a[k] - b[k]) < 2e-3 * a["chord_mm"] for k in ("x_le_mm", "z_mm", "chord_mm"))
                   and abs(a["twist_deg"] - b["twist_deg"]) < 0.1 for f in (0.13, 0.31, 0.44))
        # one that is the same everywhere is mirrored about any place: only a middle at 0 counts
        both = both and abs(middle) < 1e-3 * size
    begin = middle + 1e-3 if both else lo + inset
    rows, bad = _refined(lambda y: _wing_slice(faces, y), np.linspace(begin, hi - inset, n), MAX_SLICES)
    if len(rows) < 2:
        raise NotMeasured("no two slices across the span gave a closed section: is it a wing, and "
                          "does its span run along y = up x flow? `span` says where else")
    if bad:
        warnings.append(f"no section could be read at {', '.join(f'{b:.4g}' for b in bad[:6])} mm "
                        f"along the span; those places are left out")
    if both:
        rows[0]["y_mm"] = 0.0
    if any(abs(b["z_mm"] - a["z_mm"]) > b["y_mm"] - a["y_mm"] for a, b in zip(rows, rows[1:])):
        warnings.append("part of it rises more steeply than 45 deg, where cuts across y are not "
                        "square to it: its chord, thickness and twist there are read aslant "
                        "(`span` slices that part along its own way)")
    else:
        for a, b in zip(rows, rows[1:]):
            if abs(a["chord_mm"] - b["chord_mm"]) > 0.08 * max(a["chord_mm"], b["chord_mm"]) \
                    and b["y_mm"] - a["y_mm"] < 0.02 * size:
                warnings.append(f"the chord steps from {a['chord_mm']:.4g} to {b['chord_mm']:.4g} mm at "
                                f"y {b['y_mm']:.4g}: a cut-out there (a control surface that is its own "
                                f"body?) is read as missing chord")
                break
    if span is not None and np.abs(turn - frame).max() > 1e-9:
        rows = [_moved(r, r["coords"], frame @ turn.T, np.zeros(3))[0] for r in rows]
    return {"name": name, "stations": rows, "symmetric": bool(both), "controls": []}, warnings


# ── a propeller ─────────────────────────────────────────────────────────────

def _round_faces(shape, axis):
    """(radius, centre) of the faces of cylinders along *axis*."""
    out = []
    for face in shape.Faces:
        s = face.Surface
        if type(s).__name__ == "Cylinder" and abs(abs(s.Axis.dot(axis)) - 1) < 1e-4:
            out.append((s.Radius, s.Center))
    return out


def _blades(points, tip):
    """(count, angle of each blade in degrees) from the points on the outer part of a rotor."""
    r = np.hypot(points[:, 0], points[:, 1])
    angle = np.sort(np.degrees(np.arctan2(points[:, 1], points[:, 0]))[(r > 0.6 * tip) & (r < 0.85 * tip)])
    if len(angle) < 3:
        return 0, []
    gaps = np.diff(np.concatenate([angle, [angle[0] + 360]]))
    cuts = np.flatnonzero(gaps > max(4.0, 0.25 * gaps.max()))
    if not len(cuts):
        return 0, []
    middles = []
    for k, cut in enumerate(cuts):
        first = angle[(cut + 1) % len(angle)]
        last = angle[cuts[(k + 1) % len(cuts)]]
        middles.append((first + ((last - first) % 360) / 2) % 360)
    return len(cuts), sorted(middles)


def _blade_slice(faces, r, near=0.0):
    """A station of a blade that lies along +x, at radius r. None when no section is there."""
    found = _cut(faces, 0, r)
    pts = min(found, key=lambda o: abs(o.middle.y - near)).points() if found else None
    if pts is None or len(pts) < 12:
        return None
    pts = pts[:, [1, 2]]
    try:
        aft = _thin_end(pts)
        if aft @ (1, 0) == 0:
            return None
        # looking so that the nose is on the left: y (or -y) to the right, z up
        side = 1.0 if aft[0] > 0 else -1.0
        head, tail, pts = _measure(pts * [side, 1.0], aft * [side, 1.0])
        coords = _normal(pts, head, tail)
        section = af._made(coords, "a slice", "")
    except (NotMeasured, ValueError, IndexError):
        return None
    c = tail - head
    pitch = math.degrees(math.atan2(-c[1], c[0]))
    quarter = head + 0.25 * c
    return {"r_mm": float(r), "chord_mm": float(np.hypot(*c)), "pitch_deg": pitch, "side": side,
            "sweep_mm": float(quarter[0]), "rake_mm": float(quarter[1]), "camber": section.camber,
            "coords": coords}


def _slice_blade(shape, axis, centre, count, hub, mode, n):
    warnings, estimates = [], []
    axis_v = plus.direction(axis if axis is not None else "+Z")
    if axis is None:
        estimates.append("the axis it turns about is taken as z; `axis` states it")
    rounds = _round_faces(shape, axis_v)
    given = centre is not None
    if not given:
        if rounds:
            centre = max(rounds, key=lambda c: c[0])[1]
            estimates.append("the centre is the middle of its largest round face; `centre` states it")
        else:
            raise NotMeasured("it has no round hub or bore to take the centre from: state `centre`, "
                              "a point [x, y, z] on the axis it turns about")
    centre = V(*centre)
    # sit it with the axis on z through the origin
    turn = App.Rotation(axis_v, V(0, 0, 1))
    shape = shape.copy()
    shape.Placement = App.Placement(V(0, 0, 0), turn).multiply(
        App.Placement(centre * -1, App.Rotation())).multiply(shape.Placement)
    verts, _ = shape.tessellate(max(shape.BoundBox.DiagonalLength * 5e-4, 0.01))
    points = np.array([(p.x, p.y, p.z) for p in verts])
    tip = float(np.hypot(points[:, 0], points[:, 1]).max())
    found, angles = _blades(points, tip)
    if not found:
        raise NotMeasured("no separate blades were found between 0.6 and 0.85 of the tip's radius: "
                          "state the `axis` and `centre` it turns about")
    if count is None:
        count = found
    elif count != found:
        warnings.append(f"{found} blade(s) were found on the body; the count stated ({count}) is used")
    if hub is None:
        radii = [r for r, _ in rounds if r < 0.6 * tip]
        hub = max(radii) if radii else None
    begin = hub * 1.02 if hub else 0.2 * tip
    angle = angles[0] if min(angles[0], 360 - angles[-1]) > 180 / found else \
        min(angles, key=lambda a: min(a, 360 - a))

    def laid(a):
        out = shape.copy()
        out.rotate(V(0, 0, 0), V(0, 0, 1), -a)
        return out

    inner = begin + 0.03 * (tip - begin)
    for _ in range(4):                 # turned until its innermost quarter chord is on the radius
        lying = laid(angle)
        near = _blade_slice(_boxed(lying), inner)
        if near is None:
            break
        off = math.degrees(math.atan2(near["side"] * near["sweep_mm"], inner))
        angle += off
        if abs(off) < 1e-4:
            break
    faces = _boxed(laid(angle))
    a = math.radians(angle)
    out = points[:, 0] * math.cos(a) + points[:, 1] * math.sin(a)
    tip = float(out.max())                         # along the blade, as its stations are
    rows, bad = [], []
    y = 0.0
    for r in np.concatenate([[inner], np.linspace(begin, tip, n + 1)[1:-1], [tip - 2e-3 * (tip - begin)]]):
        if rows and r <= rows[-1]["r_mm"] + 1e-6:
            continue
        got = _blade_slice(faces, r, y)
        if got is None:
            bad.append(r)
        else:
            rows.append(got)
            y = got["side"] * got["sweep_mm"]
    if len(rows) < 2:
        raise NotMeasured("no two cuts across a blade gave a closed section")
    if bad:
        warnings.append(f"no section could be read at radius {', '.join(f'{b:.4g}' for b in bad[:6])} "
                        f"mm; those places are left out")
    sides = {r["side"] for r in rows}
    if len(sides) > 1:
        most = max(sides, key=lambda s: sum(r["side"] == s for r in rows))
        warnings.append(f"which edge leads could not be told at every radius; "
                        f"{sum(r['side'] != most for r in rows)} station(s) are left out")
        rows = [r for r in rows if r["side"] == most]
    side = rows[0]["side"]
    # which way it pushes: the way its sections arch, or for flat ones the way the nose is raised
    arch = float(np.median([r["camber"] for r in rows]))
    mean = float(np.median([r["pitch_deg"] for r in rows]))
    if abs(arch) > 2e-3:
        up = 1.0 if arch > 0 else -1.0
    else:
        up = 1.0 if mean >= 0 else -1.0
        estimates.append("its sections have no camber, so it is taken to push the way its leading "
                         "edges are raised")
    if up < 0:
        for r in rows:
            r["pitch_deg"], r["rake_mm"] = -r["pitch_deg"], -r["rake_mm"]
            r["coords"] = r["coords"][::-1] * [1, -1]
    if mode is None:
        mode = "propeller" if up * mean > 0 or abs(mean) < 1e-9 else "turbine"
        estimates.append(f"it is read as a {mode} from which way its sections arch and pitch; "
                         f"`mode` states it")
    if mode == "turbine":
        for r in rows:
            r["pitch_deg"] = -r["pitch_deg"]
    if not given:                     # its height on the axis: the root's quarter chord
        level = rows[0]["rake_mm"]
        for r in rows:
            r["rake_mm"] -= level
        centre = centre + axis_v * (up * level)
    if hub is None:
        hub = float(rows[0]["r_mm"])
        estimates.append(f"no round hub was found; `hub_mm` is the first station's radius {hub:.4g}")
    thrust = axis_v * up
    # the nose is at -side along y: turning towards it about +z is right-handed when that is +y
    hand = "right" if -side * up > 0 else "left"
    for r in rows:
        r.pop("side"), r.pop("camber")
    return ({"stations": rows, "hub_mm": float(hub), "tip_mm": tip, "count": int(count)},
            {"centre_mm": [float(c) for c in centre], "thrust": [float(c) for c in thrust],
             "first_blade": list(turn.inverted().multVec(V(math.cos(a), math.sin(a), 0)))},
            hand, mode, warnings, estimates)


# ── the call ────────────────────────────────────────────────────────────────

def _blade_from_record(rec, sections, turn, move):
    stack, sign = rec.get("stack", 0.25), 1.0 if rec["mode"] == "propeller" else -1.0
    rows = []
    for r in rec["stations"]:
        b, d = math.radians(sign * r["pitch_deg"]), (0.25 - stack) * r["chord_mm"]
        rows.append({"r_mm": r["r_mm"], "chord_mm": r["chord_mm"], "pitch_deg": r["pitch_deg"],
                     "sweep_mm": r.get("sweep_mm", 0.0) + d * math.cos(b),
                     "rake_mm": r.get("rake_mm", 0.0) - d * math.sin(b),
                     "coords": sections[r["section"]]})
    centre = turn @ np.array(rec.get("at_mm") or [0, 0, 0]) + move
    return ({"stations": rows, "hub_mm": rec["hub_mm"] if rec.get("hub_mm") else rows[0]["r_mm"],
             "tip_mm": rec["tip_mm"], "count": rec["count"]},
            {"centre_mm": centre.tolist(), "thrust": turn[:, 2].tolist(),
             "first_blade": turn[:, 0].tolist()})


def stations(body, kind=None, flow="+X", up="+Z", span=None, axis=None, centre=None, count=None,
             hub_mm=None, mode=None, n=None, source="auto", posed=None, opened=False):
    """A body's (a name, or a `Part.Shape`) stations; see the module. NOT MEASURED, with what to
    state, when they cannot be read. *posed*: (its solid, its placement) where a pose has them, in
    place of where the design does. *opened*: a wing built with both its halves is given from tip to
    tip, its controls `.R` and `.L`, so that the two sides can be set apart."""
    try:
        return _stations(body, kind, flow, up, span, axis, centre, count, hub_mm, mode, n, source,
                         posed, opened)
    except NotMeasured as exc:
        return not_measured(str(exc), assumptions=[])


def _stations(body, kind, flow, up, span, axis, centre, count, hub, mode, n, source, posed, opened):
    if kind not in (None, "wing", "blade"):
        raise NotMeasured(f"`kind` is wing or blade, not {kind!r}")
    if source not in ("auto", "record", "slice"):
        raise NotMeasured(f"`source` is auto, record or slice, not {source!r}")
    if mode not in (None, "propeller", "turbine"):
        raise NotMeasured(f"`mode` is propeller or turbine, not {mode!r}")
    frame = _frame(flow, up)
    rec, warnings, name = None, [], "the shape"
    if isinstance(body, str):
        obj = model.find_body(body)
        if obj is None:
            raise NotMeasured(f"no body is called {body!r}; the bodies are {model.body_names()}")
        shape, name, rec = model.shape_of(obj), body, model.stamp_of(obj, STAMP)
        if isinstance(rec, dict) and rec.get("kind") == "control":
            raise NotMeasured(f"{body!r} is a control surface of {rec.get('of')!r}: read that body, "
                              f"whose stations hold it")
        placement = obj.getGlobalPlacement()
        if posed is not None:
            shape, placement = posed
    else:
        shape = body
    if not getattr(shape, "Solids", None):
        raise NotMeasured(f"{name} holds no solid")
    if isinstance(rec, dict) and rec.get("kind") in ("wing", "blade") and source != "slice" \
            and kind in (None, rec["kind"]):
        turn, move = _matrix(placement)
        sections =[np.array(s["coords"], float) for s in rec["sections"]]
        there = _still_there(rec, sections, turn, move, shape)
        if there >= 0.6 or source == "record":
            if there < 0.6:
                warnings.append(f"only {there:.0%} of the record's points lie on {name!r} as it is "
                                f"now: it was changed after `{rec['kind']}(...)` made it")
            if rec["kind"] == "wing":
                surface, more = _wing_from_record(rec, sections, frame @ turn, frame @ move, name, opened)
                return {"measured": True, "kind": "wing", "source": "record", "surface": surface,
                        "on_solid": there, "warnings": warnings + more, "estimates": []}
            blade, where = _blade_from_record(rec, sections, turn, move)
            if count is not None:
                blade["count"] = int(count)
            return {"measured": True, "kind": "blade", "source": "record", "blade": blade,
                    "axis": where, "hand": rec["hand"], "mode": rec["mode"], "on_solid": there,
                    "warnings": warnings, "estimates": []}
        warnings.append(f"only {there:.0%} of the points {name!r} was built from lie on it now, so "
                        f"it was sliced instead of read from its record")
        kind = kind or rec["kind"]
    elif source == "record":
        raise NotMeasured(f"{name} has no record of stations: it was not built by `wing(...)` or "
                          f"`blade(...)`; source \"slice\" measures it")
    if kind is None:
        raise NotMeasured(f"{name} was not built by `wing(...)` or `blade(...)`: say which it is "
                          f"with `kind` (wing or blade), and it is sliced")
    try:
        n = int(n if n is not None else (WING_SLICES if kind == "wing" else BLADE_SLICES))
    except (TypeError, ValueError):
        raise NotMeasured(f"`n` is a number of slices, not {n!r}") from None
    n = min(max(n, 3), MAX_SLICES)
    if kind == "wing":
        surface, more = _slice_wing(shape, frame, span, n, name)
        return {"measured": True, "kind": "wing", "source": "sliced", "surface": surface,
                "warnings": warnings + more, "estimates": []}
    blade, where, hand, mode, more, estimates = _slice_blade(shape, axis, centre, count, hub, mode, n)
    return {"measured": True, "kind": "blade", "source": "sliced", "blade": blade, "axis": where,
            "hand": hand, "mode": mode, "warnings": warnings + more, "estimates": estimates}
