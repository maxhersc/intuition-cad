"""`print`: what a layer-by-layer printer would make of a body, at the settings the
person stated (PRINT_CHECK.md, steps 1 and 2).

    simulate("print", {body, layer_mm, line_width_mm, perimeters, overhang_deg,
                       bridge_mm, nozzle_mm, source, ...})

reached through the existing `measure` request (`mechanics.QUERIES`). Each body is
sliced at the middle of every layer from its own exact solid (`Shape.slice`), and the
outlines are compared in two dimensions (`print_slice.py`): what is narrower than one
line width, where fewer than the perimeter count fit, what overhangs, what bridges,
what starts in mid-air, the contact with the bed, and the volumes. It is a geometric
slice, not a slicer: no infill, seams, supports, G-code or time. Print time, filament
and support material come only with `slicer=true`, from a slicer already on the machine
(`print_slicer.py`), beside the geometric answer, which is the same either way.

IT READS AND NEVER WRITES: every shape is a copy, no document, transaction, log entry
or history step is touched (the tests compare the design's fingerprint).

EVERY PRINTING NUMBER IS THE CALLER'S (`print_inputs.py`): nothing has a default, a
missing setting leaves exactly the questions that need it NOT MEASURED, and a setting
that is the caller's own estimate (`guess`) is used and named. THE HARNESS INFORMS: no answer is a verdict, and no orientation is chosen.

Only MADE bodies are sliced unless a body is named (`kinds.py`): a bought part,
hardware, a reference or stock is named with its kind.

ONE TIME LIMIT (`time_limit_s`), bodies with the fewest faces first, each from the bed
up: what was not reached is `cut_short`, and every figure of a cut body is only what
was read, a lower bound. A section that cannot be read is listed too. A body sliced to
the end is kept by a hash of its exact BREP and the settings, so an unchanged body is
not sliced twice. Where every face crossing a height is vertical (flat or round walls
along Z), the section there is the section of the whole slab between two face edges
and is made once.

Units: millimetres, square and cubic millimetres, degrees from vertical.
"""
import hashlib
import math
import time

import FreeCAD as App
import Part

from . import kinds, measure, model, print_inputs, print_slicer, structural

V = App.Vector

#: Seconds the whole query may take unless asked otherwise, and the most it will.
DEFAULT_SECONDS = 45.0
MAX_SECONDS = 100.0
#: Chord deflection of the outlines' polygons.
DEFLECTION_MM = 0.003
#: Places listed per question; the count says how many there are.
PLACES = 8
#: The orientations side by side, each named by the body axis that points up.
UPS = (("+z", (0, 0, 1)), ("-z", (0, 0, -1)), ("+x", (1, 0, 0)), ("-x", (-1, 0, 0)),
       ("+y", (0, 1, 0)), ("-y", (0, -1, 0)))

_SLICES: dict = {}
MAX_KEPT = 500

ASSUMPTIONS = (
    "one section of the exact solid at the middle of every layer, +Z up, the bed at "
    "the body's lowest point (or `bed_z`): a flat feature thinner than a layer can fall "
    "between sections or count as a whole layer",
    "narrower than a width: the section shrunk by half of it and grown back with "
    "mitred corners; what does not come back (a width within 0.006 mm meets it)",
    "overhang, islands and bridges compare a layer with the layer under it only; "
    "outlines are polygons within 0.003 mm",
    "a geometric slice, not a slicer: no infill, seams, supports, shrinkage or machine "
    "limits",
)


def _r(value, places=3):
    return round(float(value), places) + 0.0


# ── sections ────────────────────────────────────────────────────────────────

def _is_vertical(face):
    surface = face.Surface
    kind = type(surface).__name__
    if kind == "Plane":
        return abs(surface.Axis.z) < 1e-9
    if kind == "Cylinder":
        axis = surface.Axis
        return math.hypot(axis.x, axis.y) < 1e-9
    if kind == "SurfaceOfExtrusion":
        d = surface.Direction
        return math.hypot(d.x, d.y) < 1e-9
    return False


def _edge_points(edge):
    if type(edge.Curve).__name__ in ("Line", "LineSegment"):
        found = edge.discretize(Number=2)
    else:
        found = edge.discretize(Deflection=DEFLECTION_MM)
    return [(p.x, p.y) for p in found]


def _gap(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _ring(wire):
    """The closed outline of a section wire as points, or None when it is open."""
    runs = [_edge_points(e) for e in wire.OrderedEdges if e.Length > 1e-7]
    if not runs:
        return []
    first = runs[0]
    if len(runs) > 1:
        ends = (runs[1][0], runs[1][-1])
        if min(_gap(first[0], p) for p in ends) < min(_gap(first[-1], p) for p in ends):
            first = first[::-1]
    chain = list(first)
    for run in runs[1:]:
        if _gap(chain[-1], run[-1]) < _gap(chain[-1], run[0]):
            run = run[::-1]
        if _gap(chain[-1], run[0]) > 1e-2:
            return None
        chain += run[1:]
    if _gap(chain[0], chain[-1]) > 1e-2:
        return None
    return chain


def section_at(flat, shape, z):
    """The section of *shape* at height *z* as a region of `print_slice` (*flat*), or None
    when it cannot be read."""
    try:
        rings = [_ring(wire) for wire in shape.slice(V(0, 0, 1), z)]
        return None if None in rings else flat.region(rings)
    except Exception:
        return None


class _Sections:
    """A body's cross-sections, each distinct one made once."""

    def __init__(self, shape):
        from . import print_slice
        self.flat = print_slice
        self.shape = shape
        spans = []
        breaks = set()
        for face in shape.Faces:
            box = model.bbox(face)
            breaks.add(round(box.ZMin, 6))
            breaks.add(round(box.ZMax, 6))
            if box.ZMax - box.ZMin > 1e-6 and not _is_vertical(face):
                spans.append((box.ZMin, box.ZMax))
        self.breaks = sorted(breaks)
        self.varying = spans
        self.constant: dict = {}
        self.kept: dict = {}
        self.made = 0

    def key(self, z):
        """What names the section at *z*: the slab it is constant over, or z."""
        import bisect
        k = bisect.bisect_right(self.breaks, z) - 1
        if 0 <= k < len(self.breaks) - 1:
            low, high = self.breaks[k], self.breaks[k + 1]
            if low + 2e-5 < z < high - 2e-5:
                if k not in self.constant:
                    self.constant[k] = not any(a < high - 2e-5 and b > low + 2e-5
                                               for a, b in self.varying)
                if self.constant[k]:
                    return ("slab", k)
        return ("at", z)

    def at(self, z):
        """The layer at *z* (a shapely region), or None when it cannot be read."""
        key = self.key(z)
        if key in self.kept:
            return key, self.kept[key]
        height = z
        # a section in the plane of a flat face is no outline: step off it
        if any(abs(z - b) < 2e-6 for b in self.breaks):
            height = z + 1e-5
        layer = section_at(self.flat, self.shape, height)
        self.made += 1
        if key[0] == "slab":
            self.kept[key] = layer
        return key, layer


# ── one body ────────────────────────────────────────────────────────────────

def _boxed(piece, zlo, zhi):
    x0, y0, x1, y1 = piece.bounds
    return [_r(x0), _r(y0), _r(zlo), _r(x1), _r(y1), _r(zhi)]


def _point_in(piece):
    c = piece.centroid
    if not piece.contains(c):
        c = piece.representative_point()
    return c.x, c.y


def _face_under(shape, x, y, z, reach):
    """The downward face of *shape* nearest (x, y, z): which surface overhangs."""
    vertex = Part.Vertex(V(x, y, z))
    best = None
    for index, face in enumerate(shape.Faces):
        box = face.BoundBox
        if not (box.XMin - reach <= x <= box.XMax + reach
                and box.YMin - reach <= y <= box.YMax + reach
                and box.ZMin - reach <= z <= box.ZMax + reach):
            continue
        try:
            distance, pairs, _ = face.distToShape(vertex)
            u, v = face.Surface.parameter(pairs[0][0])
            normal = face.normalAt(u, v)
        except Exception:
            continue
        if normal.z < -1e-6 and (best is None or distance < best[0]):
            best = (distance, index, face, normal)
    if best is None:
        return None
    _, index, face, normal = best
    return {"index": index,
            "kind": "plane" if model.is_planar(face) else type(face.Surface).__name__.lower(),
            "deg_from_vertical": _r(math.degrees(math.asin(min(1.0, -normal.z / normal.Length))),
                                    1)}


def _places(flat, items, h, bed, reach, volume=True, width=False, shape=None):
    """(how many places, the largest PLACES of them) among *items* [(layer, piece)]."""
    out = []
    for group in flat.places(items, reach):
        layers = [i for i, _ in group]
        area = sum(p.area for _, p in group)
        layer, big = max(group, key=lambda entry: entry[1].area)
        x, y = _point_in(big)
        x0 = min(p.bounds[0] for _, p in group)
        y0 = min(p.bounds[1] for _, p in group)
        x1 = max(p.bounds[2] for _, p in group)
        y1 = max(p.bounds[3] for _, p in group)
        low, high = bed + min(layers) * h, bed + (max(layers) + 1) * h
        entry = {"at_mm": [_r(x), _r(y), _r(bed + (layer + 0.5) * h)],
                 "z_mm": [_r(low), _r(high)], "layers": len(set(layers)),
                 "box_mm": [_r(x0), _r(y0), _r(low), _r(x1), _r(y1), _r(high)]}
        if volume:
            entry["volume_mm3"] = _r(area * h)
        else:
            entry["area_mm2"] = _r(area)
        if width:
            entry["widest_mm"] = _r(flat.widest(big))
        out.append((area, entry, (x, y, bed + layer * h)))
    out.sort(key=lambda row: -row[0])
    kept = []
    for area, entry, under in out[:PLACES]:
        if shape is not None:
            entry["face"] = _face_under(shape, *under, reach=2.0 * h + 0.1)
        kept.append(entry)
    return len(out), kept


def _slice(shape, vals, bed_z, deadline, detail=True):
    """Every figure of one body (as it stands, +Z up) at the settings *vals*."""
    from . import print_slice as flat
    started = time.monotonic()
    h = vals["layer_mm"]
    width = vals.get("line_width_mm")
    loops = vals.get("perimeters")
    angle = vals.get("overhang_deg")
    allowed_bridge = vals.get("bridge_mm")
    box = model.bbox(shape)
    bed = box.ZMin if bed_z is None else bed_z
    count = max(0, int(math.ceil((box.ZMax - bed) / h - 0.5 - 1e-9)))
    grow = None if angle is None else h * math.tan(math.radians(angle))
    sections = _Sections(shape)
    narrow, short, hang, floating, bridges = [], [], [], [], []
    widths: dict = {}
    below, below_key = flat.empty(), "below"
    layered = 0.0
    first = None
    unread = []
    cut_at = None
    read = 0
    for i in range(count):
        if time.monotonic() > deadline:
            cut_at = i
            break
        z = bed + (i + 0.5) * h
        if z < box.ZMin:
            key, layer = "below", flat.empty()
        else:
            key, layer = sections.at(z)
        if layer is None:
            unread.append(i)
            below, below_key = None, None
            continue
        read += 1
        layered += layer.area * h
        if i == 0:
            first = layer
        if width is not None:
            if key not in widths:
                widths[key] = (flat.narrower_than(layer, width),
                               None if loops is None
                               else flat.narrower_than(layer, 2.0 * loops * width))
            thin, few = widths[key]
            narrow += [(i, p) for p in thin]
            if few is not None:
                short += [(i, p) for p in few]
        # the layer on the bed rests on the bed; a layer cut from the same constant
        # slab as the one under it rests wholly on it
        if i > 0 and below is not None and key != below_key and not layer.is_empty:
            floating += [(i, p) for p in flat.islands(layer, below)]
            if grow is not None:
                support = flat.grown(below, grow)
                found = flat.overhang(layer, support)
                if found:
                    edge = flat.Support(support)
                    for piece in found:
                        over = flat.bridge(piece, edge, grow)
                        if over is not None:
                            bridges.append((i, piece, over[0], over[1]))
                        if over is None or allowed_bridge is None or over[0] > allowed_bridge:
                            hang.append((i, piece, True))
                        else:
                            hang.append((i, piece, False))
        below, below_key = layer, key
    complete = cut_at is None and not unread and count > 0
    out = {"layers": count, "layers_read": read, "bed_z_mm": _r(bed),
           "height_mm": _r(box.ZMax - bed), "volume_mm3": _r(shape.Volume),
           "layered_volume_mm3": _r(layered), "complete": complete,
           "unread_layers": [_r(bed + (i + 0.5) * h) for i in unread][:20],
           "unread_count": len(unread), "sections_made": sections.made}
    if count == 0:
        out["why_incomplete"] = (f"the body reaches {_r(box.ZMax - bed)} mm above the bed, "
                                 f"under half a layer: no section meets it")
    if cut_at is not None:
        out["cut_short"] = True
        out["cut_at_z_mm"] = _r(bed + cut_at * h)
    if bed - box.ZMin > 1e-6:
        out["below_bed_mm"] = _r(bed - box.ZMin)
    if first is not None:
        regions = flat.pieces(first)
        bed_out = {"area_mm2": _r(first.area), "regions": len(regions)}
        if regions:
            x0, y0, x1, y1 = first.bounds
            bed_out["box_mm"] = [_r(x0), _r(y0), _r(x1), _r(y1)]
            bed_out["largest"] = [
                {"area_mm2": _r(p.area), "at_mm": [_r(c) for c in _point_in(p)]}
                for p in sorted(regions, key=lambda p: -p.area)[:5]]
        out["bed"] = bed_out
    if width is not None:
        total = sum(p.area for _, p in narrow) * h
        out["unprinted"] = {"narrower_than_mm": _r(width), "volume_mm3": _r(total)}
        if detail:
            n, found = _places(flat, narrow, h, bed, 2.0 * width, width=True)
            out["unprinted"].update(places_count=n, places=found)
        if loops is not None:
            limit = 2.0 * loops * width
            total = sum(p.area for _, p in short) * h
            out["perimeters"] = {"count": loops, "narrower_than_mm": _r(limit),
                                 "volume_mm3": _r(total)}
            if detail:
                n, found = _places(flat, short, h, bed, 2.0 * width, width=True)
                for place in found:
                    place["lines_across"] = min(int(place["widest_mm"] / width + 1e-6),
                                                2 * loops - 1)
                out["perimeters"].update(places_count=n, places=found)
    out["islands"] = {"count": len(floating), "area_mm2": _r(sum(p.area for _, p in floating))}
    if detail:
        rows = sorted(floating, key=lambda e: -e[1].area)[:PLACES]
        out["islands"]["places"] = [
            {"at_mm": [_r(c) for c in _point_in(p)] + [_r(bed + (i + 0.5) * h)],
             "starts_z_mm": _r(bed + i * h), "area_mm2": _r(p.area)} for i, p in rows]
    if grow is not None:
        total = sum(p.area for _, p, _ in hang)
        loose = sum(p.area for _, p, counts in hang if counts)
        out["overhang"] = {"allowed_deg": angle, "grow_mm": _r(grow, 4),
                           "area_mm2": _r(total), "unsupported_mm2": _r(loose),
                           "within_bridge_mm2": _r(total - loose)}
        if detail:
            n, found = _places(flat, [(i, p) for i, p, counts in hang if counts], h, bed,
                               max(2.0 * grow, 2.0 * h), volume=False, shape=shape)
            out["overhang"].update(places_count=n, places=found)
        out["bridges"] = {"count": len(bridges),
                          "longest_span_mm": _r(max((b[2] for b in bridges), default=0.0)),
                          "area_mm2": _r(sum(p.area for _, p, _, _ in bridges))}
        if allowed_bridge is not None:
            out["bridges"]["over_bridge_mm"] = sum(1 for b in bridges if b[2] > allowed_bridge)
        if detail:
            rows = sorted(bridges, key=lambda b: -b[2])[:PLACES]
            out["bridges"]["places"] = [
                {"span_mm": _r(span), "across_deg": _r(direction, 1),
                 "at_mm": [_r(c) for c in _point_in(p)] + [_r(bed + (i + 0.5) * h)],
                 "z_mm": _r(bed + i * h), "area_mm2": _r(p.area)}
                for i, p, span, direction in rows]
    out["seconds"] = _r(time.monotonic() - started, 2)
    return out


def _kept(shape, vals, bed_z, deadline, detail):
    """`_slice`, or the answer kept for the same solid at the same settings."""
    try:
        text = shape.exportBrepToString()
    except Exception:
        return _slice(shape, vals, bed_z, deadline, detail)
    key = (hashlib.sha1(text.encode()).hexdigest(),
           tuple(sorted(vals.items())), bed_z, detail)
    if key in _SLICES:
        return dict(_SLICES[key], kept=True)
    got = _slice(shape, vals, bed_z, deadline, detail)
    if got["complete"]:
        if len(_SLICES) >= MAX_KEPT:
            _SLICES.clear()
        _SLICES[key] = got
    return got


def _turned(shape, up):
    """A copy of *shape* turned so the body axis *up* points along +Z."""
    copy = shape.copy()
    turn = App.Rotation(V(*up), V(0, 0, 1))
    if abs(turn.Angle) > 1e-12:
        copy.rotate(V(0, 0, 0), turn.Axis, math.degrees(turn.Angle))
    return copy


# ── the slicer's pass ───────────────────────────────────────────────────────

def _stl_writer(shape, bed_z):
    """A function that writes a copy of *shape*, its bed at z 0, as an STL."""
    def write(path):
        copy = shape.copy()
        low = model.bbox(copy).ZMin if bed_z is None else bed_z
        copy.translate(V(0, 0, -low))
        points, triangles = copy.tessellate(0.02)
        print_slicer.write_stl(path, [(p.x, p.y, p.z) for p in points], triangles)
    return write


def _slicer_pass(shapes, settings, given, bed_z, limit):
    extra, problems = print_slicer.parse(given)
    try:
        limit = min(structural.number(limit, "slicer_time_limit_s", positive=True),
                    print_slicer.MAX_SECONDS)
    except ValueError as exc:
        problems.append(f"{exc}; {print_slicer.DEFAULT_SECONDS:g} s was used")
        limit = print_slicer.DEFAULT_SECONDS
    return print_slicer.run({n: _stl_writer(s, bed_z) for n, s in shapes.items()},
                            {**settings, **extra}, problems, limit)


# ── the answer ──────────────────────────────────────────────────────────────

def _not_measured(reasons, **extra):
    reasons = [reasons] if isinstance(reasons, str) else list(reasons)
    return {"measured": False, "status": "NOT MEASURED", "reasons": reasons,
            "summary": "NOT MEASURED: " + "; ".join(reasons),
            "assumptions": list(ASSUMPTIONS), **extra}


def _total(rows, question, key, how=sum):
    found = [r[question][key] for r in rows if question in r]
    return how(found) if found else 0


def _answers(rows, settings, complete):
    """Each question over all the bodies: its figure, whether it was measured, and
    which settings under it are guesses."""
    gaps = print_inputs.not_measured(settings)
    out = {}
    for question, (needs, _) in print_inputs.QUESTIONS.items():
        if question in gaps:
            out[question] = {"measured": False, "why": gaps[question]}
            continue
        entry = {"measured": True, "complete": complete,
                 "guessed": print_inputs.guessed(settings, needs)}
        if question == "unprinted":
            entry["volume_mm3"] = _r(_total(rows, "unprinted", "volume_mm3"))
        elif question == "perimeters":
            entry["volume_mm3"] = _r(_total(rows, "perimeters", "volume_mm3"))
            entry["narrower_than_mm"] = _r(2.0 * settings["perimeters"].value
                                           * settings["line_width_mm"].value)
        elif question == "overhang":
            for key in ("area_mm2", "unsupported_mm2", "within_bridge_mm2"):
                entry[key] = _r(_total(rows, "overhang", key))
            if entry["within_bridge_mm2"] > 0:
                entry["guessed"] += print_inputs.guessed(settings, ("bridge_mm",))
        elif question == "bridges":
            entry["count"] = _total(rows, "bridges", "count")
            entry["longest_span_mm"] = _total(rows, "bridges", "longest_span_mm",
                                              lambda v: max(v))
            if "bridge_mm" in settings:
                entry["over_bridge_mm"] = _total(rows, "bridges", "over_bridge_mm")
                entry["guessed"] += print_inputs.guessed(settings, ("bridge_mm",))
        elif question == "islands":
            entry["count"] = _total(rows, "islands", "count")
            entry["area_mm2"] = _r(_total(rows, "islands", "area_mm2"))
        elif question == "bed":
            entry["area_mm2"] = _r(_total(rows, "bed", "area_mm2"))
            entry["regions"] = _total(rows, "bed", "regions")
        out[question] = entry
    return out


def _spot(place):
    return "z {:g}-{:g} at [{:g}, {:g}]".format(*place["z_mm"], *place["at_mm"][:2])


def _body_line(name, row, settings):
    """One body's findings in a phrase, or "" when it was read to the end and nothing
    asked of it was found."""
    if not row["layers_read"]:
        why = row.get("why_incomplete") or ("CUT SHORT before its first layer"
                                            if row.get("cut_short") else "no section could be read")
        return f"{name}: no layer was read ({why})"
    bits = []
    thin = row.get("unprinted")
    if thin and thin["volume_mm3"]:
        text = (f"would not print (narrower than {thin['narrower_than_mm']:g} mm) "
                f"{thin['volume_mm3']:g} mm3")
        if thin.get("places"):
            top = thin["places"][0]
            text += (f" in {thin['places_count']} place(s), largest {top['volume_mm3']:g} mm3 "
                     f"{_spot(top)}, {top['widest_mm']:g} mm wide")
        bits.append(text)
    few = row.get("perimeters")
    if few and few["volume_mm3"]:
        text = (f"fewer than {few['count']} perimeters (narrower than "
                f"{few['narrower_than_mm']:g} mm) {few['volume_mm3']:g} mm3")
        if few.get("places"):
            top = few["places"][0]
            across = top["lines_across"]
            across = ("under one line" if across < 1 else
                      f"{across} line{'' if across == 1 else 's'} across")
            text += (f" in {few['places_count']} place(s), largest {_spot(top)}, "
                     f"{top['widest_mm']:g} mm wide ({across})")
        bits.append(text)
    over = row.get("overhang")
    if over and over["area_mm2"]:
        text = f"overhang beyond {over['allowed_deg']:g} deg {over['area_mm2']:g} mm2"
        if over["within_bridge_mm2"]:
            text += (f", {over['within_bridge_mm2']:g} of it bridges within the stated length, "
                     f"{over['unsupported_mm2']:g} unsupported")
        if over.get("places"):
            top = over["places"][0]
            face = top.get("face")
            text += f", largest {top['area_mm2']:g} mm2 {_spot(top)}"
            if face:
                text += f" (face {face['index']}, {face['deg_from_vertical']:g} deg from vertical)"
        bits.append(text)
    spans = row.get("bridges")
    if spans and spans["count"]:
        text = f"{spans['count']} bridge(s), longest {spans['longest_span_mm']:g} mm"
        if spans.get("places"):
            top = spans["places"][0]
            text += " at [{:g}, {:g}, {:g}]".format(*top["at_mm"])
        if "over_bridge_mm" in spans:
            text += f", {spans['over_bridge_mm']} longer than {settings['bridge_mm'].value:g} mm"
        bits.append(text)
    air = row["islands"]
    if air["count"]:
        text = f"{air['count']} island(s)"
        if air.get("places"):
            top = air["places"][0]
            text += ", largest {:g} mm2 at [{:g}, {:g}] from z {:g}".format(
                top["area_mm2"], *top["at_mm"][:2], top["starts_z_mm"])
        bits.append(text)
    done = row["complete"]
    if not bits and done:
        return ""
    if "bed" in row:
        bits.append(f"first layer {row['bed']['area_mm2']:g} mm2")
    text = f"{name} ({row['layers_read']} of {row['layers']} layers): " + (
        "; ".join(bits) or "nothing found in what was read")
    if row.get("cut_short"):
        text += (f" - CUT SHORT at z {row['cut_at_z_mm']:g}: these are only what was read, "
                 f"lower bounds")
    if row.get("unread_count"):
        text += f" - {row['unread_count']} section(s) could not be read"
    return text


def _asked(settings):
    """What a body with no finding has none of, as the settings allow it to be asked."""
    gaps = print_inputs.not_measured(settings)
    out = []
    if "unprinted" not in gaps:
        out.append(f"nothing narrower than {settings['line_width_mm'].value:g} mm")
    if "perimeters" not in gaps:
        out.append(f"room for {settings['perimeters'].value} perimeters everywhere")
    if "overhang" not in gaps:
        out.append(f"no overhang beyond {settings['overhang_deg'].value:g} deg")
    out.append("no island")
    return ", ".join(out)


def _body_lines(results, settings):
    """The bodies with findings, the most that would not print first, then one line
    naming every body with none."""
    def weight(row):
        return tuple(-row.get(q, {}).get(k, 0) for q, k in
                     (("unprinted", "volume_mm3"), ("islands", "count"),
                      ("perimeters", "volume_mm3"), ("overhang", "area_mm2")))
    lines, clean = [], []
    for row in sorted(results, key=weight):
        text = _body_line(row["body"], row, settings)
        if text:
            lines.append(text)
        else:
            clean.append(f"{row['body']} ({row['layers']} layers, first layer "
                         f"{row.get('bed', {}).get('area_mm2', 0):g} mm2)")
    if clean:
        lines.append(f"With {_asked(settings)}: {', '.join(clean)}")
    return lines


#: The columns of the orientation line, in order, where the settings gave them.
_COLUMNS = (("unprinted_mm3", "would not print mm3"), ("few_perimeters_mm3", "under perimeters mm3"),
            ("unsupported_mm2", "unsupported overhang mm2"), ("bridges", "bridges"),
            ("islands", "islands"), ("bed_mm2", "bed mm2"))


def _orientation_line(table):
    columns = [(k, words) for k, words in _COLUMNS if k in table[0]]
    return ("Each body turned so this axis is up, its lowest point on the bed (none is "
            "chosen), as " + " / ".join(words for _, words in columns) + ": " + " | ".join(
                row["up"] + " " + " / ".join(f"{row[k]:g}" for k, _ in columns)
                + ("" if row["complete"] else " (cut short)") for row in table))


def print_check(body=None, nozzle_mm=None, nozzle_source=None, layer_mm=None,
                layer_source=None, line_width_mm=None, line_width_source=None,
                perimeters=None, perimeters_source=None, overhang_deg=None,
                overhang_source=None, bridge_mm=None, bridge_source=None, source=None,
                bed_z=None, orientations=False, time_limit_s=DEFAULT_SECONDS,
                settings_notes=None, slicer=False, infill_pct=None, infill_source=None,
                supports=None, supports_source=None, density_g_cm3=None,
                density_source=None, filament_mm=None, filament_source=None,
                slicer_time_limit_s=print_slicer.DEFAULT_SECONDS):
    """What would not print, where, at the stated settings. See the module."""
    started = time.monotonic()
    given = dict(nozzle_mm=nozzle_mm, nozzle_source=nozzle_source, layer_mm=layer_mm,
                 layer_source=layer_source, line_width_mm=line_width_mm,
                 line_width_source=line_width_source, perimeters=perimeters,
                 perimeters_source=perimeters_source, overhang_deg=overhang_deg,
                 overhang_source=overhang_source, bridge_mm=bridge_mm,
                 bridge_source=bridge_source, source=source)
    settings, problems = print_inputs.parse({k: v for k, v in given.items() if v is not None})
    slicer_given = dict(infill_pct=infill_pct, infill_source=infill_source, supports=supports,
                        supports_source=supports_source, density_g_cm3=density_g_cm3,
                        density_source=density_source, filament_mm=filament_mm,
                        filament_source=filament_source, source=source)
    problems = [str(n) for n in (settings_notes or [])] + problems
    try:
        limit = min(structural.number(time_limit_s, "time_limit_s", positive=True), MAX_SECONDS)
        bed_z = None if bed_z is None else structural.number(bed_z, "bed_z")
    except ValueError as exc:
        return _not_measured(str(exc))
    names = measure._body_names(body, "body")
    skipped_kind, not_solid, named_other = {}, [], {}
    shapes = {}
    for name in names:
        obj = model.get_body(name)
        shape = model.shape_of(obj)
        kind = kinds.kind_of(obj)[0]
        if body is None and kind != "made":
            skipped_kind[name] = kind
            continue
        if not shape.Solids:
            not_solid.append(name)
            continue
        if kind != "made":
            named_other[name] = kind
        shapes[name] = shape
    extra = {"settings": print_inputs.describe(settings),
             "missing": print_inputs.missing(settings)}
    if skipped_kind:
        extra["skipped_kind"] = [{"body": n, "kind": k} for n, k in sorted(skipped_kind.items())]
    if not_solid:
        extra["skipped_not_solid"] = not_solid
    left_out = ""
    if skipped_kind:
        left_out = "Not made here, so not sliced: " + ", ".join(
            f"{n} ({k})" for n, k in sorted(skipped_kind.items()))
    if not shapes:
        return _not_measured(
            ["there is no made solid body to slice"] + ([left_out] if left_out else []), **extra)
    if "layer_mm" not in settings:
        reason = ("no layer height (`layer_mm`, with a source) was stated, so nothing can be "
                  "sliced. State it as an argument or in `[print]` of project.toml")
        if slicer:
            extra["slicer"] = _slicer_pass(shapes, settings, slicer_given, bed_z,
                                           slicer_time_limit_s)
        return _not_measured(
            [reason] + problems, answers=_answers([], settings, False),
            bodies=[{"body": n, "volume_mm3": _r(s.Volume)} for n, s in shapes.items()], **extra)
    try:
        from . import print_slice  # noqa: F401
    except ImportError as exc:
        return _not_measured(f"the kernel's Python cannot load the 2D geometry it needs "
                             f"(shapely): {exc}", **extra)
    vals = {n: settings[n].value for n in print_inputs.SETTINGS
            if n in settings and n != "nozzle_mm"}
    deadline = started + limit
    order = sorted(shapes, key=lambda n: len(shapes[n].Faces))
    rows = {}
    for name in order:
        rows[name] = _kept(shapes[name], vals, bed_z, deadline, True)
    results = [dict(rows[n], body=n) for n in shapes]
    complete = all(r["complete"] for r in results)
    out = {"measured": True, "status": "MEASURED", **extra, "bodies": results,
           "complete": complete, "answers": _answers(results, settings, complete)}
    cut = [r["body"] for r in results if r.get("cut_short")]
    if cut:
        out["cut_short"] = cut
    unfinished = [r["body"] for r in results if not r["complete"]]
    if unfinished:
        out["incomplete"] = unfinished
    if named_other:
        out["not_made"] = named_other
    lines = [f"print check at {print_inputs.words(settings)}"]
    lines += _body_lines(results, settings)
    lines.append(f"Solid volume {_r(sum(r['volume_mm3'] for r in results)):g} mm3")
    gaps = print_inputs.not_measured(settings)
    lines += sorted(set(gaps.values()))
    if left_out:
        lines.append(left_out)
    if named_other:
        lines.append("Sliced because named, though not made here: " + ", ".join(
            f"{n} ({k})" for n, k in named_other.items()))
    warnings = list(problems)
    guesses = [n for n, s in settings.items() if s.tag == "guess"]
    if guesses:
        warnings.append(f"the caller's own estimate (source `guess` or none): "
                        f"{', '.join(guesses)}; used as stated")
    if cut:
        warnings.append(f"the {limit:g} s time limit cut short {', '.join(cut)}: their figures "
                        f"are lower bounds. Name one `body` or raise `time_limit_s` "
                        f"(at most {MAX_SECONDS:g})")
    if orientations:
        table, partial = [], False
        for label, up in UPS:
            parts = []
            for name in order:
                parts.append(_kept(_turned(shapes[name], up), vals, None, deadline, False))
            whole = all(p["complete"] for p in parts)
            partial = partial or not whole
            row = {"up": label, "complete": whole,
                   "layers": sum(p["layers"] for p in parts),
                   "bed_mm2": _r(_total(parts, "bed", "area_mm2")),
                   "islands": _total(parts, "islands", "count")}
            if "line_width_mm" in vals:
                row["unprinted_mm3"] = _r(_total(parts, "unprinted", "volume_mm3"))
                if "perimeters" in vals:
                    row["few_perimeters_mm3"] = _r(_total(parts, "perimeters", "volume_mm3"))
            if "overhang_deg" in vals:
                row["overhang_mm2"] = _r(_total(parts, "overhang", "area_mm2"))
                row["unsupported_mm2"] = _r(_total(parts, "overhang", "unsupported_mm2"))
                row["bridges"] = _total(parts, "bridges", "count")
            table.append(row)
        out["orientations"] = table
        lines.append(_orientation_line(table))
        if partial:
            warnings.append("not every orientation was read to the end in the time limit: those "
                            "rows are lower bounds")
    out["warnings"] = warnings
    out["assumptions"] = list(ASSUMPTIONS)
    if slicer:
        out["slicer"] = _slicer_pass(shapes, settings, slicer_given, bed_z,
                                     slicer_time_limit_s)
        lines.append(out["slicer"]["summary"])
    out["summary"] = ". ".join(lines)
    out["seconds"] = _r(time.monotonic() - started, 2)
    return out
