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
transform, so a sweep of 500 poses tessellates each body one time.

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
        boolean)."""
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
            entry = (mesh, shape.Placement.toMatrix().inverse())
            self._base[key] = entry
        mesh, inverse = entry
        if mesh is None:
            return None
        moved = mesh.copy()
        moved.transform(shape.Placement.toMatrix().multiply(inverse))
        return moved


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
    """Whether the two meshes' surfaces cross (or cannot be told)."""
    if mesh_a is None or mesh_b is None:
        return True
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
