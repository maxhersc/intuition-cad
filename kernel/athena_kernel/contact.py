"""Whether two posed solids can share volume, told quickly from their meshes.

The exact answer is a boolean (`Shape.common`), which costs 0.1 to 0.3 s on a
gear of a few hundred faces. A sweep or a take-apart asks it thousands of times,
and almost every answer is "they share nothing". This module answers THAT case
from tessellations, in a few milliseconds, and leaves every other case to the
boolean:

    two closed surfaces that do not cross enclose either disjoint volumes or
    one volume inside the other; one point of each, tested against the other
    solid, tells which.

So `apart(a, b)` is True only when the meshes do not cross (`Mesh.section`,
which compares only the two meshes) AND neither contains a surface point of
the other. When it is True the caller skips the
boolean; when it is False the caller runs the boolean, which decides. It never
says two solids overlap: the exact answer is still the only one that does.

What this can miss, stated in every answer that relies on it (`NOTE`): the
mesh's facets are chords of the true surface, at most `DEFLECTION_MM` from it,
and each mesh is shrunk `SHRINK_MM` inward so that faces which only touch do
not cross, so two surfaces that penetrate by less than about `MISS_MM` can be
read as apart.

A body is tessellated ONCE in the placement it has when first seen; a later
placement of the same shape moves a copy of that mesh by the relative
transform, so a sweep of 500 poses tessellates each body one time. Two meshes
are not moved whole for the crossing test: only the facets of each that meet
the other's box can cross it, so only those are cut out, moved and sectioned
(`crossing`), which gives the same answer for a fraction of the facets.

A GAP TOO LARGE TO MATTER IS NOT MEASURED EXACTLY (`farther_than`,
`clear_of`): a sweep with `min_gap_mm` needs a pair's exact distance only
when it may be under that gap, and between two gears the exact distance is a
second or more. The meshes, compared facet to facet (`_tri_distance`), prove
the solids at least as far apart as asked when they are `GAP_MARGIN_MM`
farther apart than that; otherwise the exact distance is measured as before.

EXACT ANSWERS ARE KEPT, across queries and across edits (`cached`): the
shared volume (or distance) of two solids depends only on their geometry and
where one sits relative to the other, so it is keyed by a hash of each one's
exact BREP (in its own frame) and their relative placement. A program that
changes the lid and rebuilds everything re-measures only the pairs with the
lid in them; the take-apart, which slides the same body the same distance
against the same obstacle in every round, measures each such step once. The
kernel process keeps the cache for as long as it runs (`MAX_CACHED` entries).
"""
import hashlib
import time

import FreeCAD as App
import Mesh  # noqa: F401  (loads the module MeshPart builds into)
import MeshPart

from . import diskcache

#: Chord deflection of the meshes, mm. Penetration shallower than about this
#: can be read as none.
DEFLECTION_MM = 0.01
#: Angular deflection, radians: keeps a small hole from being drawn as a
#: triangle.
ANGULAR_RAD = 0.2
#: Each mesh is shrunk inward by this before the crossing test, so two faces
#: that only TOUCH (a link on the servo face that drives it, a screw head on
#: its seat) do not cross and are settled without the boolean: in an exp6 arm
#: sweep such pairs were 2,400 booleans that each found 0 mm3 (2026-11-28).
#: A real overlap deeper than twice this still crosses.
SHRINK_MM = 0.005
#: The deepest penetration that can be read as none.
MISS_MM = DEFLECTION_MM + 2 * SHRINK_MM
#: How much larger than a facet's own box the box is that `crossing` keeps
#: facets by: far above the section's own tolerance (1e-4 mm), so a facet
#: that meets another is never cut away.
CROSS_MARGIN_MM = 0.01
#: What separates the meshes' distance from the solids' in `farther_than`:
#: each mesh was shrunk `SHRINK_MM` inward, and the true surface is taken to
#: lie within three times `DEFLECTION_MM` of its facets (the tessellation's
#: own target is one). Two meshes this much farther apart than asked prove
#: the solids are at least as far apart as asked.
GAP_MARGIN_MM = 2 * SHRINK_MM + 2 * 3 * DEFLECTION_MM
#: The most facet pairs `farther_than` measures before it leaves the answer
#: to the exact distance.
MAX_FACET_PAIRS = 2_000_000

NOTE = (f"a pair whose surfaces, tessellated to {DEFLECTION_MM:g} mm and "
        f"shrunk {SHRINK_MM:g} mm inward, do not cross and neither of which "
        f"holds the other is read as sharing nothing without the exact "
        f"boolean; faces that only touch are read that way, and a penetration "
        f"shallower than about {MISS_MM:g} mm can be missed")


#: Most exact answers kept; past it the cache starts again.
MAX_CACHED = 200_000
_CACHE: dict = {}
#: How often a kept answer was used and how often one was computed, for the
#: tests and the research notes.
STATS = {"hits": 0, "misses": 0}


def _relative(shape_a, shape_b):
    """Where *b* sits in *a*'s own frame, rounded to 1e-6 mm and 1e-9 of a
    quaternion (q and -q are the same turn, so the sign is fixed)."""
    return placement_key(shape_a.Placement.inverse().multiply(shape_b.Placement))


def placement_key(rel):
    """A placement as numbers rounded as `_relative` does (1e-6 mm, 1e-9)."""
    q = list(rel.Rotation.Q)
    lead = next((c for c in (q[3], q[0], q[1], q[2]) if abs(c) > 1e-12), 1.0)
    if lead < 0:
        q = [-c for c in q]
    return (tuple(round(c, 6) + 0.0 for c in rel.Base)
            + tuple(round(c, 9) + 0.0 for c in q))


def cached(kind, la, shape_a, lb, shape_b, keys, compute):
    """`compute()` for this pair at this relative placement, or the answer
    kept from the last time the same two solids sat the same way. *keys* is a
    `Meshes` (it hashes each body once per query). *kind* names the question
    (`volume`, `distance`), so answers to different ones never mix."""
    ka, kb = keys.key(la, shape_a), keys.key(lb, shape_b)
    if ka is None or kb is None:
        return compute()
    if ka <= kb:
        key = (kind, ka, kb, _relative(shape_a, shape_b))
    else:
        key = (kind, kb, ka, _relative(shape_b, shape_a))
    if key in _CACHE:
        STATS["hits"] += 1
        return _CACHE[key]
    # Beside the process's own memory, the files other kernels and earlier
    # runs wrote (`diskcache.py`); only an answer that took long is written.
    hit, value = diskcache.get("contact", key)
    if hit:
        STATS["hits"] += 1
    else:
        STATS["misses"] += 1
        t0 = time.monotonic()
        value = compute()
        if time.monotonic() - t0 >= diskcache.MIN_SECONDS:
            diskcache.put("contact", key, value)
    if len(_CACHE) >= MAX_CACHED:
        _CACHE.clear()
    _CACHE[key] = value
    return value


def valid(label, shape, keys):
    """Whether *shape* is a valid solid with volume, kept by its content hash
    (`isValid` on a gear of a thousand faces is a tenth of a second)."""
    key = keys.key(label, shape)
    if key is not None and ("valid", key) in _CACHE:
        STATS["hits"] += 1
        return _CACHE[("valid", key)]
    if key is not None:
        hit, got = diskcache.get("valid", key)
        if hit:
            _CACHE[("valid", key)] = bool(got)
            return bool(got)
    t0 = time.monotonic()
    fine = bool(shape.isValid() and shape.Volume > 1e-9)
    if key is not None:
        if time.monotonic() - t0 >= diskcache.MIN_SECONDS:
            diskcache.put("valid", key, fine)
        STATS["misses"] += 1
        _CACHE[("valid", key)] = fine
    return fine


class Meshes:
    """Tessellations of named shapes, each made once and moved after, and
    each one's content hash (`key`), made once."""

    def __init__(self):
        self._base = {}          # key -> (mesh, inverse of the placement it was made in)
        self._keys = {}
        self._faces = {}

    def faces(self, label, shape):
        """How many faces *shape* has, counted once."""
        if label not in self._faces:
            self._faces[label] = len(shape.Faces)
        return self._faces[label]

    def key(self, label, shape):
        """A hash of *shape*'s exact geometry in its own frame (its BREP with
        the placement taken off), or None when it cannot be written."""
        if label not in self._keys:
            place = shape.Placement
            try:
                shape.Placement = App.Placement()
                text = shape.exportBrepToString()
                self._keys[label] = hashlib.sha1(text.encode()).hexdigest()
            except Exception:
                self._keys[label] = None
            finally:
                shape.Placement = place
        return self._keys[label]

    def of(self, key, shape):
        """The mesh of *shape* (identified by *key*) where it now is, or None
        when the shape cannot be tessellated (then the caller uses the
        boolean). It is a `Placed`: moved only when a caller needs the whole
        mesh, and cut to the region that matters by `crossing`."""
        entry = self._base.get(key)
        if entry is None:
            try:
                mesh = MeshPart.meshFromShape(Shape=shape,
                                              LinearDeflection=DEFLECTION_MM,
                                              AngularDeflection=ANGULAR_RAD)
            except Exception:
                mesh = None
            if mesh is None or not mesh.CountFacets:
                self._base[key] = (None, None)
                return None
            try:
                mesh.offset(-SHRINK_MM)
            except Exception:
                self._base[key] = (None, None)      # the boolean decides
                return None
            entry = (_Base(mesh), shape.Placement.toMatrix().inverse())
            self._base[key] = entry
        base, inverse = entry
        if base is None:
            return None
        return Placed(base, shape.Placement.toMatrix().multiply(inverse))


class _Base:
    """A body's (shrunk) mesh as tessellated, and its facets' boxes in that
    frame as arrays, made once and read at every pose."""

    __slots__ = ("mesh", "_arrays")

    def __init__(self, mesh):
        self.mesh = mesh
        self._arrays = None

    def arrays(self):
        """(triangles (n, 3, 3), their boxes' low and high corners (n, 3))
        in the frame the mesh was made in, or None without numpy."""
        if self._arrays is None:
            try:
                import numpy as np
                points, facets = self.mesh.Topology
                pts = np.array([(p.x, p.y, p.z) for p in points], dtype=float)
                tri = pts[np.array(facets, dtype=np.int64).reshape(-1, 3)]
                self._arrays = (tri, tri.min(axis=1), tri.max(axis=1))
            except Exception:
                self._arrays = False
        return self._arrays or None


class Placed:
    """A body's mesh where the body now is: its `_Base` and the transform
    from the frame it was made in. `mesh` is the whole mesh, moved (made on
    first use, exactly as a copy moved by the transform)."""

    __slots__ = ("base", "matrix", "_mesh", "_m", "_inv")

    def __init__(self, base, matrix):
        self.base, self.matrix, self._mesh = base, matrix, None
        self._m = self._inv = None

    @property
    def mesh(self):
        if self._mesh is None:
            moved = self.base.mesh.copy()
            moved.transform(self.matrix)
            self._mesh = moved
        return self._mesh

    @property
    def BoundBox(self):
        return self.mesh.BoundBox

    @property
    def Points(self):
        return self.mesh.Points

    def _np(self):
        if self._m is None:
            import numpy as np
            self._m = np.array(self.matrix.A, dtype=float).reshape(4, 4)
        return self._m

    def _np_inverse(self):
        if self._inv is None:
            import numpy as np
            self._inv = np.linalg.inv(self._np())
        return self._inv

    def world_box(self, idx=None):
        """A box holding the facets *idx* (all of them by default) where the
        body now is: the corners of their box as made, moved. It can be
        larger than the tightest box, never smaller."""
        _, low, high = self.base.arrays()
        if idx is not None:
            low, high = low[idx], high[idx]
        lo, hi = low.min(axis=0), high.max(axis=0)
        return _moved_box(self._np(), lo, hi)

    def facets_near(self, box, margin):
        """The indices of the facets whose box, as made, meets *box* (a world
        box (low, high)) grown by *margin*."""
        import numpy as np
        _, low, high = self.base.arrays()
        lo, hi = _moved_box(self._np_inverse(), box[0] - margin, box[1] + margin)
        hit = np.all((high >= lo) & (low <= hi), axis=1)
        return np.nonzero(hit)[0]

    def triangles(self, idx):
        """The facets *idx* where the body now is, (k, 3, 3)."""
        tri = self.base.arrays()[0][idx]
        m = self._np()
        return tri @ m[:3, :3].T + m[:3, 3]


#: Which of (low, high) each of a box's 8 corners takes, per axis.
_CORNERS = [(i, j, k) for i in (0, 1) for j in (0, 1) for k in (0, 1)]


def _moved_box(m, lo, hi):
    """The box round the 8 corners of (lo, hi) moved by the 4x4 matrix *m*."""
    import numpy as np
    pick = np.stack((lo, hi))
    corners = np.array([(pick[i, 0], pick[j, 1], pick[k, 2]) for i, j, k in _CORNERS])
    moved = corners @ m[:3, :3].T + m[:3, 3]
    return moved.min(axis=0), moved.max(axis=0)


def _near_pair(a, b, margin):
    """(facets of *a*, facets of *b*) that can come within *margin* of each
    other, by their boxes: every facet of one that does not meet the box of
    what is left of the other is dropped, twice over. Either may be empty,
    and then no facet of one is within *margin* of the other. None when the
    arrays cannot be made."""
    if a.base.arrays() is None or b.base.arrays() is None:
        return None
    import numpy as np
    ib = b.facets_near(a.world_box(), margin)
    if not len(ib):
        return ib, ib
    ia = a.facets_near(b.world_box(ib), margin)
    if not len(ia):
        return ia, ia
    ib = np.intersect1d(ib, b.facets_near(a.world_box(ia), margin),
                        assume_unique=True)
    return ia, ib


def farther_than(mesh_a, mesh_b, need):
    """True only when the two solids are certainly at least *need* mm apart
    (surface to surface), told from their meshes: no facet of one comes
    within `need + GAP_MARGIN_MM` of a facet of the other. False means: ask
    the exact distance. It says nothing about one solid inside the other
    (`clear_of` adds that)."""
    if not (isinstance(mesh_a, Placed) and isinstance(mesh_b, Placed)):
        return False
    try:
        return _farther_than(mesh_a, mesh_b, need + GAP_MARGIN_MM)
    except Exception:
        return False


def clear_of(shape_a, mesh_a, shape_b, mesh_b, need):
    """True only when the two solids share no volume and are at least *need*
    mm apart: `farther_than`, and neither holds the other."""
    return (farther_than(mesh_a, mesh_b, need)
            and not _inside(shape_b, mesh_a) and not _inside(shape_a, mesh_b))


def _farther_than(a, b, reach):
    import numpy as np
    near = _near_pair(a, b, reach)
    if near is None:
        return False
    ia, ib = near
    if not len(ia) or not len(ib):
        return True
    ta, tb = a.triangles(ia), b.triangles(ib)
    # Facet pairs whose boxes come within reach, found by sorting one side's
    # boxes along an axis (so each facet of the other is compared only with
    # the run of boxes that overlap it there); the rest are measured facet
    # to facet.
    la, ha, lb, hb = ta.min(axis=1), ta.max(axis=1), tb.min(axis=1), tb.max(axis=1)
    pairs = _box_pairs(la, ha, lb, hb, reach)
    if pairs is None:
        return False
    i, j, gap2 = pairs
    # Nearest boxes first, in growing batches: two bodies that do come
    # within reach are told by the first batch.
    order = np.argsort(gap2, kind="stable")
    start, size = 0, 2_000
    while start < len(order):
        sl = order[start:start + size]
        if (_tri_distance(ta[i[sl]], tb[j[sl]]) < reach).any():
            return False
        start += size
        size = min(size * 4, 200_000)
    return True


def _box_pairs(la, ha, lb, hb, reach):
    """(i, j, squared gap) of every pair of boxes (la[i], ha[i]) and
    (lb[j], hb[j]) that come within *reach*; None past `MAX_FACET_PAIRS`."""
    import numpy as np
    spread = hb.max(axis=0) - lb.min(axis=0)
    width = (hb - lb).mean(axis=0) + (ha - la).mean(axis=0) + 1e-9
    ax = int(np.argmax(spread / width))
    wb = hb[:, ax] - lb[:, ax]
    wide = wb > max(4 * float(np.median(wb)), reach, 1e-6)
    out_i, out_j = [], []
    narrow = np.nonzero(~wide)[0]
    if len(narrow):
        order = narrow[np.argsort(lb[narrow, ax], kind="stable")]
        keys = lb[order, ax]
        w = float(wb[narrow].max())
        lo = np.searchsorted(keys, la[:, ax] - reach - w, side="left")
        hi = np.searchsorted(keys, ha[:, ax] + reach, side="right")
        count = np.maximum(hi - lo, 0)
        total = int(count.sum())
        if total > 10 * MAX_FACET_PAIRS:
            return None
        rows = np.repeat(np.arange(len(la)), count)
        first = np.repeat(lo - np.cumsum(count) + count, count)
        out_i.append(rows)
        out_j.append(order[first + np.arange(total)])
    wide_j = np.nonzero(wide)[0]
    if len(wide_j):
        if len(la) * len(wide_j) > 10 * MAX_FACET_PAIRS:
            return None
        out_i.append(np.repeat(np.arange(len(la)), len(wide_j)))
        out_j.append(np.tile(wide_j, len(la)))
    i = np.concatenate(out_i) if out_i else np.zeros(0, dtype=np.int64)
    j = np.concatenate(out_j) if out_j else np.zeros(0, dtype=np.int64)
    g = np.maximum(0.0, np.maximum(lb[j] - ha[i], la[i] - hb[j]))
    gap2 = (g * g).sum(axis=1)
    near = gap2 <= reach * reach
    if int(near.sum()) > MAX_FACET_PAIRS:
        return None
    return i[near], j[near], gap2[near]


def _tri_distance(t1, t2):
    """The distance between triangles t1[k] and t2[k], (k,): 0 when an edge
    of one passes through the other, else the least of the six vertex to
    triangle and nine edge to edge distances."""
    import numpy as np
    best = np.full(len(t1), np.inf)
    for p, q in ((t1, t2), (t2, t1)):
        for v in range(3):
            best = np.minimum(best, _point_triangle(p[:, v], q))
            best = np.where(_segment_crosses(p[:, v], p[:, (v + 1) % 3], q),
                            0.0, best)
    for u in range(3):
        for v in range(3):
            best = np.minimum(best, _segment_segment(
                t1[:, u], t1[:, (u + 1) % 3], t2[:, v], t2[:, (v + 1) % 3]))
    return best


def _dot(x, y):
    return (x * y).sum(axis=1)


def _point_segment(p, a, b):
    import numpy as np
    ab = b - a
    den = _dot(ab, ab)
    t = np.clip(np.where(den > 1e-18, _dot(p - a, ab) / np.where(den > 1e-18, den, 1.0),
                         0.0), 0.0, 1.0)
    return np.sqrt(_dot(p - (a + ab * t[:, None]), p - (a + ab * t[:, None])))


def _point_triangle(p, tri):
    """Distance from points p (k, 3) to triangles tri (k, 3, 3)."""
    import numpy as np
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    v0, v1, v2 = b - a, c - a, p - a
    d00, d01, d11 = _dot(v0, v0), _dot(v0, v1), _dot(v1, v1)
    d20, d21 = _dot(v2, v0), _dot(v2, v1)
    den = d00 * d11 - d01 * d01
    ok = den > 1e-18
    safe = np.where(ok, den, 1.0)
    v = (d11 * d20 - d01 * d21) / safe
    w = (d00 * d21 - d01 * d20) / safe
    inside = ok & (v >= 0) & (w >= 0) & (v + w <= 1)
    n = np.cross(v0, v1)
    nn = np.sqrt(_dot(n, n))
    plane = np.abs(_dot(v2, n)) / np.where(nn > 0, nn, 1.0)
    edges = np.minimum(np.minimum(_point_segment(p, a, b), _point_segment(p, b, c)),
                       _point_segment(p, c, a))
    return np.where(inside, np.minimum(plane, edges), edges)


def _segment_crosses(p, q, tri):
    """Whether the segment p-q passes through the triangle (Moller-Trumbore)."""
    import numpy as np
    a = tri[:, 0]
    e1, e2 = tri[:, 1] - a, tri[:, 2] - a
    d = q - p
    h = np.cross(d, e2)
    det = _dot(e1, h)
    ok = np.abs(det) > 1e-18
    f = 1.0 / np.where(ok, det, 1.0)
    s = p - a
    u = f * _dot(s, h)
    qv = np.cross(s, e1)
    v = f * _dot(d, qv)
    t = f * _dot(e2, qv)
    return ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t >= 0) & (t <= 1)


def _segment_segment(p1, q1, p2, q2):
    """Distance between segments p1-q1 and p2-q2 (Ericson, 5.1.9)."""
    import numpy as np
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = _dot(d1, d1), _dot(d2, d2), _dot(d2, r)
    c, b = _dot(d1, r), _dot(d1, d2)
    eps = 1e-18
    sa, se = np.where(a > eps, a, 1.0), np.where(e > eps, e, 1.0)
    den = a * e - b * b
    s = np.where(den > eps, np.clip((b * f - c * e) / np.where(den > eps, den, 1.0),
                                    0.0, 1.0), 0.0)
    t = (b * s + f) / se
    s = np.where(t < 0, np.clip(-c / sa, 0.0, 1.0),
                 np.where(t > 1, np.clip((b - c) / sa, 0.0, 1.0), s))
    t = np.clip(t, 0.0, 1.0)
    # a segment that is a point
    s = np.where(a <= eps, 0.0, s)
    t = np.where(a <= eps, np.clip(f / se, 0.0, 1.0), t)
    s = np.where((e <= eps) & (a > eps), np.clip(-c / sa, 0.0, 1.0), s)
    t = np.where(e <= eps, 0.0, t)
    gap = (p1 + d1 * s[:, None]) - (p2 + d2 * t[:, None])
    return np.sqrt(_dot(gap, gap))


def _inside(shape, mesh):
    """Whether a surface point of *mesh* lies in or on *shape*. A body whose
    box is not inside the other's box cannot be inside it, which settles
    most cases with no point test."""
    outer, inner = shape.BoundBox, mesh.BoundBox
    tol = 2 * DEFLECTION_MM
    if not (outer.XMin - tol <= inner.XMin and inner.XMax <= outer.XMax + tol
            and outer.YMin - tol <= inner.YMin and inner.YMax <= outer.YMax + tol
            and outer.ZMin - tol <= inner.ZMin and inner.ZMax <= outer.ZMax + tol):
        return False
    p = mesh.Points[0]
    try:
        return shape.isInside(App.Vector(p.x, p.y, p.z), 1e-6, True)
    except Exception:
        return True              # cannot tell: let the boolean decide


def crossing(mesh_a, mesh_b):
    """Whether the two meshes' surfaces cross (or cannot be told).

    Two `Placed` meshes are cut first to the facets that can meet at all (a
    facet of one that crosses a facet of the other lies in that facet's box,
    so in the other's box; `_near_pair`), and only those are moved and
    sectioned: the same answer as the whole meshes', for a fraction of the
    facets. Nothing left on one side is no crossing."""
    if mesh_a is None or mesh_b is None:
        return True
    if isinstance(mesh_a, Placed) and isinstance(mesh_b, Placed):
        try:
            near = _near_pair(mesh_a, mesh_b, CROSS_MARGIN_MM)
        except Exception:
            near = None
        if near is not None:
            ia, ib = near
            if not len(ia) or not len(ib):
                return False
            try:
                sub_a = mesh_a.base.mesh.meshFromSegment(ia.tolist())
                sub_b = mesh_b.base.mesh.meshFromSegment(ib.tolist())
                sub_a.transform(mesh_a.matrix)
                sub_b.transform(mesh_b.matrix)
                return bool(sub_a.section(sub_b, ConnectLines=False, MinDist=1e-4))
            except Exception:
                return True
    mesh_a = mesh_a.mesh if isinstance(mesh_a, Placed) else mesh_a
    mesh_b = mesh_b.mesh if isinstance(mesh_b, Placed) else mesh_b
    try:
        return bool(mesh_a.section(mesh_b, ConnectLines=False, MinDist=1e-4))
    except Exception:
        return True


def apart(shape_a, mesh_a, shape_b, mesh_b, was_apart=False):
    """True only when the two solids certainly share no volume (to within
    `DEFLECTION_MM`). False means: ask the boolean.

    *was_apart*: the caller knows the pair was apart at a pose so close to
    this one that neither could have passed wholly into the other between
    them (it moved less than either is thick). Then surfaces that still do
    not cross are still apart, and the containment test is skipped."""
    if crossing(mesh_a, mesh_b):
        return False
    if was_apart:
        return True
    return not _inside(shape_b, mesh_a) and not _inside(shape_a, mesh_b)
