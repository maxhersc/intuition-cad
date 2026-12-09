"""The two-dimensional half of the print check: what one layer's outline, and the
outline under it, mean (PRINT_CHECK.md sections 2 and 5.1).

Millimetres and square millimetres, in the layer's plane. No FreeCAD: a layer arrives
as closed rings of (x, y). The geometry is `shapely` (GEOS), which the kernel's
FreeCAD bundles. FreeCAD's own `makeOffset2D`, which the design note named, is not
used: on this machine (FreeCAD 1.1.4) shrinking a ring 0.3 mm wide by 0.225 mm gave
62.9 mm2 instead of nothing, shrinking a ring 1 mm wide gave 44.8 mm2 instead of 15.6,
and a collapsing outline raised.

The definitions, which are the whole of what the answers mean:

  * NARROWER THAN a width w: shrink the layer by w/2, grow it back by w/2 with mitred
    corners, and what does not come back. A sharp corner comes back (so it is not
    reported); a tip sharper than about 23 degrees loses its point. A width within
    `EDGE_MM` of w meets it.
  * OVERHANG: the part of a layer farther than `grow` (layer x tan(angle)) from the
    layer under it.
  * ISLAND: a connected region of a layer that shares no area with the layer under it.
  * BRIDGE: a piece of overhang that straight lines cross from support to support: in
    some direction at least `BRIDGE_FRACTION` of the length of its parallel chords has
    both ends on the support. Its span is the longest such chord in the direction that
    makes that shortest, plus `grow` at each end (the support's own edge lies that far
    beyond the unsupported piece).
"""
import math

import numpy
import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

#: A piece of a result narrower on average (2 x area / outline) than this, or smaller
#: than MIN_AREA_MM2, is the polygons' own noise and is dropped.
MIN_WIDTH_MM = 0.01
MIN_AREA_MM2 = 0.001
#: A region sharing less than this with the layer under it has nothing under it.
ISLAND_MM2 = 1e-6
#: Mitred corners are bevelled past this ratio (a tip sharper than about 23 degrees).
MITRE_LIMIT = 5.0
#: A width within this of the limit meets it: a wall of exactly one line prints, and
#: the polygons of a curved wall are this far from the true one.
EDGE_MM = 0.006
#: The share of the chords' length that must run support to support.
BRIDGE_FRACTION = 0.9
BRIDGE_STEP_DEG = 5
BRIDGE_CHORDS = 24
#: An outline segment this close to the grown support's edge rests on it.
CONTACT_MM = 1e-4


def empty():
    return MultiPolygon()


def polygons(geom):
    """Every polygon in *geom*, whatever it is."""
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    out = []
    for part in getattr(geom, "geoms", ()):
        out += polygons(part)
    return out


def pieces(geom):
    """The polygons of *geom* that are more than noise."""
    return [p for p in polygons(geom)
            if p.area >= MIN_AREA_MM2 and p.length > 0
            and 2.0 * p.area / p.length >= MIN_WIDTH_MM]


def region(rings):
    """The layer the closed *rings* outline: a ring inside an odd number of others is
    a hole of the smallest of them."""
    shells = []
    for ring in rings:
        if len(ring) < 3:
            continue
        poly = Polygon(ring)
        if not poly.is_valid:
            poly = shapely.make_valid(poly)
        for p in polygons(poly):
            if p.area > 1e-9:
                shells.append(p)
    if not shells:
        return empty()
    if len(shells) == 1:
        return MultiPolygon(shells)
    tree = shapely.STRtree(shells)
    points = [p.representative_point() for p in shells]
    inside = [[] for _ in shells]
    for i, point in enumerate(points):
        for j in tree.query(point, predicate="intersects"):
            if j != i and shells[j].area > shells[i].area:
                inside[i].append(int(j))
    holes: dict = {}
    for i, around in enumerate(inside):
        if len(around) % 2:
            parent = min(around, key=lambda j: shells[j].area)
            holes.setdefault(parent, []).append(shells[i].exterior)
    out = []
    for i, around in enumerate(inside):
        if len(around) % 2 == 0:
            poly = Polygon(shells[i].exterior, holes.get(i, []))
            if not poly.is_valid:
                poly = shapely.make_valid(poly)
            out += polygons(poly)
    merged = unary_union(out) if len(out) > 1 else MultiPolygon(out)
    return MultiPolygon(polygons(merged))


def narrower_than(layer, width):
    """The pieces of *layer* narrower than *width*."""
    if layer.is_empty:
        return []
    half = max(width - EDGE_MM, 0.0) / 2.0
    grown = layer.buffer(-half).buffer(half, join_style="mitre", mitre_limit=MITRE_LIMIT)
    return pieces(layer.difference(grown))


def widest(piece):
    """The diameter of the largest circle inside *piece*: the width of a strip."""
    try:
        return 2.0 * shapely.maximum_inscribed_circle(piece, tolerance=0.002).length
    except Exception:
        return 2.0 * piece.area / piece.length


def islands(layer, below):
    """The regions of *layer* with nothing under them."""
    return [p for p in pieces(layer)
            if below.is_empty or p.intersection(below).area < ISLAND_MM2]


def grown(below, grow):
    if below.is_empty or grow <= 0:
        return below
    return below.buffer(grow, quad_segs=16)


def overhang(layer, support):
    """The pieces of *layer* outside *support* (the layer below, already grown)."""
    if layer.is_empty:
        return []
    return pieces(layer.difference(support))


def _segments(poly):
    """(n, 4) array of the segments of every ring of *poly*."""
    out = []
    for ring in [poly.exterior, *poly.interiors]:
        pts = numpy.asarray(ring.coords)[:, :2]
        out.append(numpy.hstack([pts[:-1], pts[1:]]))
    return numpy.vstack(out)


class Support:
    """The edge of a grown layer, asked which segments of an overhang rest on it."""

    def __init__(self, support):
        lines = []
        for p in polygons(support):
            segs = _segments(p)
            lines.append(shapely.linestrings(segs.reshape(-1, 2, 2)))
        self.tree = shapely.STRtree(numpy.concatenate(lines)) if lines else None

    def touching(self, segments):
        """Which of *segments* (n, 4) have their middle on the support's edge."""
        rests = numpy.zeros(len(segments), dtype=bool)
        if self.tree is None:
            return rests
        middles = shapely.points((segments[:, 0] + segments[:, 2]) / 2.0,
                                 (segments[:, 1] + segments[:, 3]) / 2.0)
        hit, _ = self.tree.query(middles, predicate="dwithin", distance=CONTACT_MM)
        rests[hit] = True
        return rests


def bridge(piece, support, grow):
    """(span mm, direction deg) when *piece* of overhang is a bridge over *support*
    (a `Support`), else None."""
    segments = _segments(piece)
    rests = support.touching(segments)
    if not rests.any():
        return None
    lengths = numpy.hypot(segments[:, 2] - segments[:, 0], segments[:, 3] - segments[:, 1])
    angles = set(range(0, 180, BRIDGE_STEP_DEG))
    for i in numpy.argsort(lengths)[::-1][:6]:
        a = math.degrees(math.atan2(segments[i, 3] - segments[i, 1],
                                    segments[i, 2] - segments[i, 0]))
        angles.add(round(a % 180.0, 3))
        angles.add(round((a + 90.0) % 180.0, 3))
    best = None
    for angle in sorted(angles):
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        x1 = segments[:, 0] * c + segments[:, 1] * s
        y1 = -segments[:, 0] * s + segments[:, 1] * c
        x2 = segments[:, 2] * c + segments[:, 3] * s
        y2 = -segments[:, 2] * s + segments[:, 3] * c
        low, high = min(y1.min(), y2.min()), max(y1.max(), y2.max())
        if high - low <= 0:
            continue
        total = supported = longest = 0.0
        for k in range(BRIDGE_CHORDS):
            y = low + (high - low) * (k + 0.5) / BRIDGE_CHORDS
            cross = numpy.nonzero((y1 <= y) != (y2 <= y))[0]
            if len(cross) < 2:
                continue
            xs = x1[cross] + (y - y1[cross]) * (x2[cross] - x1[cross]) / (y2[cross] - y1[cross])
            order = numpy.argsort(xs)
            xs, cross = xs[order], cross[order]
            for n in range(0, len(xs) - 1, 2):
                run = float(xs[n + 1] - xs[n])
                total += run
                if rests[cross[n]] and rests[cross[n + 1]]:
                    supported += run
                    longest = max(longest, run)
        if total > 0 and supported >= BRIDGE_FRACTION * total:
            if best is None or longest < best[0]:
                best = (longest, angle)
    if best is None:
        return None
    return best[0] + 2.0 * grow, best[1]


def places(items, reach):
    """*items* [(layer index, polygon)] grouped into places: pieces of the same or the
    next layer whose boxes come within *reach* belong together. Each group is a list."""
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_layer: dict = {}
    for n, (layer, _) in enumerate(items):
        by_layer.setdefault(layer, []).append(n)
    boxes = numpy.array([p.bounds for _, p in items]) if items else None
    for layer, here in by_layer.items():
        near = here + by_layer.get(layer - 1, [])
        tree = shapely.STRtree(shapely.box(boxes[near, 0] - reach, boxes[near, 1] - reach,
                                           boxes[near, 2] + reach, boxes[near, 3] + reach))
        asked = shapely.box(boxes[here, 0], boxes[here, 1], boxes[here, 2], boxes[here, 3])
        left, right = tree.query(asked, predicate="intersects")
        for a, b in zip(left, right):
            parent[find(here[a])] = find(near[b])
    groups: dict = {}
    for n in range(len(items)):
        groups.setdefault(find(n), []).append(items[n])
    return list(groups.values())
