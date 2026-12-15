"""Measurements: numbers on demand, read from the body's own geometry.

Six questions models misjudge from a picture, answered from the exact solids
and changing nothing:

    distance(a, b)          how far apart two bodies, faces or points are
    clearance(a, b)         the gap between two bodies, with a verdict
    interference(a, b)      the volume two bodies share
    fit(body)               a placed library part against the design: what it
                            overlaps, the gap to the walls, how deep a screw
                            goes into its hole
    wall_thickness(body)    the thinnest wall, and where it is
    section(plane)          the cross-section at a plane: area and outline

THEY READ AND NEVER WRITE. Every shape is a copy (`model.shape_of`), no
transaction is opened, nothing is logged and nothing is remembered, so a
measurement cannot show up in the timeline or in a revert. The tests compare
the design's fingerprint before and after.

THEY ARE NOT ABOUT ANY KIND OF PART (but `fit`, which is about the bodies
`place_part` made and reads what they were mated to). A target is a body's name, a face of one,
or a point; a wall is whatever lies between a face and the material behind it.
Nothing here knows what a case, a mug or a gear is.

Every size comes from `model.bbox` (the exact box); `Shape.BoundBox` is loose on
curved faces. Lengths are millimetres, areas mm², volumes mm³.

A target is:

    "Case"                              a body, by name
    [x, y, z] or {"point": [x, y, z]}   a point
    {"body": "Case", "face": 3}         a face, by its place in the body's
                                        face list (the numbering the mesh and
                                        a picked face use)
    {"body": "Case", "face": "+z"}      the flat face facing +x, -x, +y, -y,
                                        +z or -z that reaches furthest that
                                        way ("top" and "bottom" for +z, -z)

A call that cannot be answered is refused with a sentence that says what to
send, as every operation here is.
"""
import hashlib
import inspect
import math
import time

import FreeCAD as App
import Part

from . import diskcache, kinds, model

V = App.Vector

#: Closer than this, two things touch. Millimetres.
TOUCH_MM = 1e-6
#: A shared volume smaller than this is a touch, not an overlap. mm³.
OVERLAP_MM3 = 1e-6
#: How far inside the material a wall ray starts, so it does not begin ON the
#: face it left. Millimetres.
RAY_START_MM = 1e-4
#: The longest a wall measurement may run before it returns what it has.
WALL_SECONDS = 20.0
#: Most wall rays cast in the first, coarse pass.
WALL_RAYS = 2400
#: A body's wall, measured to the end, kept by a hash of its exact BREP (where
#: it is included) and the region: a program rebuilt with the same housing gets
#: the housing's wall back at once (2026-11-28, exp7: each gearbox check
#: re-sampled every body for its full 20 s). A cut-short result is never kept.
_WALLS: dict = {}
MAX_WALLS_KEPT = 5000

_AXES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0),
         "+z": (0, 0, 1), "-z": (0, 0, -1), "top": (0, 0, 1),
         "bottom": (0, 0, -1)}

_KINDS = {"Plane": "plane", "Cylinder": "cylinder", "Cone": "cone",
          "Sphere": "sphere", "Toroid": "torus", "Torus": "torus"}


def _r(value, places=4):
    # `+ 0.0` turns -0.0 into 0.0: these are read by people.
    return round(float(value), places) + 0.0


def _pt(vector):
    return [_r(vector.x), _r(vector.y), _r(vector.z)]


def _box(shape):
    b = model.bbox(shape)
    return [_r(b.XMin), _r(b.YMin), _r(b.ZMin),
            _r(b.XMax), _r(b.YMax), _r(b.ZMax)]


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise model.KernelError(f"{name} must be a number, not {value!r}")
    if not math.isfinite(value):
        raise model.KernelError(f"{name} must be a finite number")
    return float(value)


def _vector(value, name):
    if (not isinstance(value, (list, tuple)) or len(value) != 3):
        raise model.KernelError(
            f"{name} must be three numbers [x, y, z] in mm, not {value!r}")
    return V(*(_number(c, name) for c in value))


# ── targets ─────────────────────────────────────────────────────────────────

class Target:
    """What a measurement is about: a shape, and a name to report it by."""

    def __init__(self, shape, label, kind, body=None, face=None):
        self.shape = shape
        self.label = label
        self.kind = kind            # "solid", "face" or "point"
        self.body = body            # the body's name, for a solid or a face
        self.face = face            # the face's index, for a face

    def describe(self):
        out = {"target": self.label, "kind": self.kind}
        if self.body is not None:
            out["body"] = self.body
        if self.face is not None:
            out["face"] = self.face
        return out


def _face_kind(face):
    try:
        return _KINDS.get(type(face.Surface).__name__, "other")
    except Exception:
        return "other"


def _face_by_word(shape, word, body):
    """The flat face of *shape* facing *word* that reaches furthest that way
    (the larger one when two reach equally)."""
    direction = V(*_AXES[word])
    best, best_key = None, None
    flat = 0
    for index, face in enumerate(shape.Faces):
        if not model.is_planar(face):
            continue
        flat += 1
        if V(*model.outward(face)).dot(direction) < 0.999:
            continue
        b = model.bbox(face)
        reach = (b.XMax * direction.x + b.XMin * direction.x
                 + b.YMax * direction.y + b.YMin * direction.y
                 + b.ZMax * direction.z + b.ZMin * direction.z) / 2.0
        key = (round(reach, 4), face.Area)
        if best_key is None or key > best_key:
            best, best_key = index, key
    if best is None:
        raise model.KernelError(
            f"body {body!r} has no flat face facing {word}: it has {flat} "
            f"flat face(s) in all. Name a face by its number instead "
            f"({{\"body\": {body!r}, \"face\": 0}} to "
            f"{{\"body\": {body!r}, \"face\": {len(shape.Faces) - 1}}}).")
    return best


def target(spec):
    """The `Target` a request's *spec* names. See the module docstring."""
    if isinstance(spec, str):
        if not spec.strip():
            raise model.KernelError("a target needs a body name")
        shape = model.shape_of(spec)
        return Target(shape, spec, "solid", body=spec)
    if isinstance(spec, (list, tuple)):
        point = _vector(spec, "a point")
        return Target(Part.Vertex(point), f"point {_pt(point)}", "point")
    if isinstance(spec, dict):
        if "point" in spec:
            point = _vector(spec["point"], "point")
            return Target(Part.Vertex(point), f"point {_pt(point)}", "point")
        name = spec.get("body")
        if not isinstance(name, str):
            raise model.KernelError(
                "a target is a body name, a point [x, y, z], or a dict with "
                "a \"body\" (and optionally a \"face\") or a \"point\"; got "
                f"{spec!r}")
        shape = model.shape_of(name)
        if "face" not in spec or spec["face"] is None:
            return Target(shape, name, "solid", body=name)
        want = spec["face"]
        if isinstance(want, str):
            if want.strip().lower() not in _AXES:
                raise model.KernelError(
                    f"a face is named by its number or by one of "
                    f"{sorted(_AXES)}, not {want!r}")
            index = _face_by_word(shape, want.strip().lower(), name)
        else:
            if isinstance(want, bool) or not isinstance(want, int):
                raise model.KernelError(f"a face number is a whole number, "
                                        f"not {want!r}")
            index = want
        if not 0 <= index < len(shape.Faces):
            raise model.KernelError(
                f"body {name!r} has faces 0 to {len(shape.Faces) - 1}; "
                f"there is no face {index}")
        return Target(shape.Faces[index], f"{name} face {index}", "face",
                      body=name, face=index)
    raise model.KernelError(
        f"cannot read {spec!r} as a target: send a body name, a point "
        f"[x, y, z], or {{\"body\": name, \"face\": n}}")


def _solid_pair(a, b):
    return a.kind == "solid" and b.kind == "solid"


def _shared_volume(a_shape, b_shape):
    """The volume the two solids have in common, mm³."""
    try:
        common = a_shape.common(b_shape)
    except Exception as exc:
        raise model.KernelError(
            f"the kernel could not intersect these two bodies ({exc})")
    return common, abs(common.Volume)


# ── distance and clearance ──────────────────────────────────────────────────

def _nearest(a, b):
    """(distance, [(point on a, point on b), ...]) between two targets."""
    try:
        dist, pairs, _ = a.shape.distToShape(b.shape)
    except Exception as exc:
        raise model.KernelError(
            f"the kernel could not measure the distance between "
            f"{a.label} and {b.label} ({exc})")
    return dist, [(p, q) for p, q in pairs]


def _relation(a, b, dist):
    """apart, touching, overlapping (two solids) or inside (a point)."""
    if dist > TOUCH_MM:
        return "apart", {}
    if _solid_pair(a, b):
        _, volume = _shared_volume(a.shape, b.shape)
        if volume > OVERLAP_MM3:
            return "overlapping", {"overlap_mm3": _r(volume, 3)}
        return "touching", {}
    for point, solid in ((a, b), (b, a)):
        if point.kind == "point" and solid.kind == "solid":
            where = point.shape.Point
            if solid.shape.isInside(where, 1e-7, False):
                extra = {}
                try:
                    depth = solid.shape.OuterShell.distToShape(point.shape)[0]
                    extra["depth_mm"] = _r(depth)
                except Exception:
                    pass
                return "inside", extra
    return "touching", {}


def distance(a, b):
    """The shortest distance between two bodies, faces or points.

    Answers the two nearest points, the vector between them and how it splits
    along the axes. Two solids that share material are `overlapping` and a
    point in a solid is `inside` it, both at distance 0, with the volume or
    the depth beside it.
    """
    ta, tb = target(a), target(b)
    dist, pairs = _nearest(ta, tb)
    relation, extra = _relation(ta, tb, dist)
    out = {"a": ta.describe(), "b": tb.describe(),
           "distance_mm": _r(dist), "relation": relation, **extra}
    if pairs:
        p, q = pairs[0]
        delta = q - p
        out["from_mm"] = _pt(p)
        out["to_mm"] = _pt(q)
        out["delta_mm"] = _pt(delta)
        out["nearest_pairs"] = [[_pt(p), _pt(q)] for p, q in pairs[:4]]
    out["summary"] = _distance_summary(ta, tb, out)
    return out


def _distance_summary(ta, tb, out):
    if out["relation"] == "apart":
        return (f"{ta.label} to {tb.label}: {out['distance_mm']:.3f} mm "
                f"apart, nearest at {out['from_mm']} and {out['to_mm']}")
    if out["relation"] == "overlapping":
        return (f"{ta.label} and {tb.label} overlap by "
                f"{out['overlap_mm3']:.3f} mm3")
    if out["relation"] == "inside":
        return f"{ta.label} is inside {tb.label}" if ta.kind == "point" \
            else f"{tb.label} is inside {ta.label}"
    return f"{ta.label} and {tb.label} touch"


def _neighbours(name, limit=5):
    """The other bodies, nearest first, as (gap, other's name)."""
    mine = target(name)
    found = []
    for obj in model.bodies():
        if obj.Label == name:
            continue
        other = target(obj.Label)
        dist, _ = _nearest(mine, other)
        found.append((dist, obj.Label))
    found.sort()
    return found[:limit]


def clearance(a, b=None, required_mm=None):
    """The gap between two bodies, with a verdict.

    `clear` (a gap), `touching` (zero gap, no shared material) or
    `interfering` (they share material: `interference` says how much).
    *required_mm* adds `meets`: whether the gap is at least that. With no *b*
    the answer is the nearest other body, and the nearest few are listed.
    """
    if required_mm is not None:
        required_mm = _number(required_mm, "required_mm")
    neighbours = None
    if b is None:
        if not isinstance(a, str):
            raise model.KernelError(
                "clearance with one target needs a body name, to find what "
                "it is nearest to")
        neighbours = _neighbours(a)
        if not neighbours:
            raise model.KernelError(
                f"{a!r} is the only body in the design: there is nothing "
                f"to measure a clearance to")
        b = neighbours[0][1]
    ta, tb = target(a), target(b)
    dist, pairs = _nearest(ta, tb)
    relation, extra = _relation(ta, tb, dist)
    verdict = {"apart": "clear", "touching": "touching",
               "overlapping": "interfering", "inside": "interfering"}[relation]
    out = {"a": ta.describe(), "b": tb.describe(), "verdict": verdict,
           "gap_mm": _r(dist) if verdict == "clear" else 0.0, **extra}
    if pairs:
        p, q = pairs[0]
        out["at_mm"] = _pt((p + q) * 0.5)
        out["from_mm"] = _pt(p)
        out["to_mm"] = _pt(q)
        out["delta_mm"] = _pt(q - p)
        # Every place the gap is that small, for a pin round a hole: the
        # gap is the same all the way round, and these are samples of it.
        out["tightest_points"] = [[_pt(p), _pt(q)] for p, q in pairs[:4]]
    if required_mm is not None:
        out["required_mm"] = _r(required_mm)
        out["meets"] = verdict == "clear" and dist >= required_mm - 1e-9
    if neighbours is not None:
        out["nearest_bodies"] = [{"body": n, "gap_mm": _r(d)}
                                 for d, n in neighbours]
    if verdict == "clear":
        out["summary"] = (f"{ta.label} to {tb.label}: clearance "
                          f"{out['gap_mm']:.3f} mm at {out['at_mm']}")
    elif verdict == "touching":
        out["summary"] = f"{ta.label} and {tb.label} touch: no clearance"
    else:
        out["summary"] = (f"{ta.label} and {tb.label} interfere"
                          + (f" by {out['overlap_mm3']:.3f} mm3"
                             if "overlap_mm3" in out else ""))
    if required_mm is not None:
        out["summary"] += (" (meets " if out["meets"] else " (short of ") \
            + f"{required_mm:g} mm)"
    return out


# ── interference ────────────────────────────────────────────────────────────

def _body_names(which, what):
    if which is None:
        return [o.Label for o in model.bodies()]
    if isinstance(which, str):
        return [which]
    if isinstance(which, (list, tuple)) and all(isinstance(n, str)
                                                for n in which):
        return list(which)
    raise model.KernelError(
        f"{what} is a body name or a list of them, not {which!r}")


def _boxes_meet(x, y, slack):
    return not (x.XMax + slack < y.XMin or y.XMax + slack < x.XMin
                or x.YMax + slack < y.YMin or y.YMax + slack < x.YMin
                or x.ZMax + slack < y.ZMin or y.ZMax + slack < x.ZMin)


def _centroid(compound):
    """The centre of mass of a compound of solids (it has none of its own)."""
    total, weighted = 0.0, V(0, 0, 0)
    for solid in compound.Solids:
        weighted = weighted + solid.CenterOfMass * solid.Volume
        total += solid.Volume
    return weighted * (1.0 / total) if total else V(0, 0, 0)


def interference(a=None, b=None):
    """The volume bodies share.

    With *a* and *b*: that pair. With only *a*: *a* against every other body.
    With neither: every pair of bodies in the design. Pairs whose boxes do
    not meet are not intersected. Bodies that merely touch share no volume
    and are not listed.
    """
    if b is not None and a is None:
        raise model.KernelError("interference with one body needs it as `a`")
    if a is not None and b is not None:
        pairs = [(a, b)]
        if not isinstance(a, str) or not isinstance(b, str):
            raise model.KernelError(
                "interference is between two bodies, named by string")
    else:
        names = _body_names(a, "a")
        every = [o.Label for o in model.bodies()]
        pairs = []
        for i, first in enumerate(names):
            for second in every:
                if second == first:
                    continue
                if a is None and every.index(second) < i:
                    continue            # each pair of the design once
                pairs.append((first, second))
    shapes = {}

    def shape(name):
        if name not in shapes:
            shapes[name] = model.shape_of(name)
        return shapes[name]

    found, skipped = [], 0
    for first, second in pairs:
        sa, sb = shape(first), shape(second)
        if first == second:
            raise model.KernelError("interference needs two different bodies")
        if not _boxes_meet(model.bbox(sa), model.bbox(sb), 1e-6):
            skipped += 1
            continue
        common, volume = _shared_volume(sa, sb)
        if volume <= OVERLAP_MM3:
            continue
        mine = min(abs(sa.Volume), abs(sb.Volume)) or 1.0
        entry = {"a": first, "b": second, "volume_mm3": _r(volume, 3),
                 "fraction_of_smaller": _r(volume / mine, 5),
                 "bbox_mm": _box(common),
                 "centroid_mm": _pt(_centroid(common))}
        for key, name in (("a_component", first), ("b_component", second)):
            part = model.part_of(model.get_body(name))
            if part is not None:
                entry[key] = part.Label
        found.append(entry)
    found.sort(key=lambda e: -e["volume_mm3"])
    total = sum(e["volume_mm3"] for e in found)
    out = {"pairs": found, "pairs_checked": len(pairs) - skipped,
           "pairs_skipped_far_apart": skipped,
           "interfering": bool(found), "total_volume_mm3": _r(total, 3)}
    if len(pairs) == 1:
        out["volume_mm3"] = found[0]["volume_mm3"] if found else 0.0
    out["summary"] = (
        "no bodies share any volume" if not found else
        "; ".join(f"{e['a']} and {e['b']} share {e['volume_mm3']:.3f} mm3"
                  for e in found[:5]) + (" ..." if len(found) > 5 else ""))
    return out


# ── wall thickness ──────────────────────────────────────────────────────────
#
# A wall is the material between a face and whatever it meets going straight
# into the solid. So: from points on every face, cast a ray inward along the
# face's normal, take the first place it leaves the material, and the length
# is the thickness there. The thinnest of those is the wall.
#
# It is a SAMPLE of the faces, not a proof, and the answer says so. The first
# pass puts a grid of points on each face; the thinnest places found are then
# walked downhill in the face's own parameters, which is what finds a ligament
# between a hole and an edge that no grid point happened to point at. Faces
# that meet at an edge are ignored where they meet: every sharp corner is a
# wall of zero, and not one anybody asked about, so a ray that comes out
# through a face beside the one it left is dropped (the first live check, a
# tapered mug, read 0.14 mm at its rim for want of this).

_FRACTIONS = {
    2: (0.1, 0.9), 3: (0.05, 0.5, 0.95), 5: (0.04, 0.27, 0.5, 0.73, 0.96),
    7: (0.03, 0.18, 0.34, 0.5, 0.66, 0.82, 0.97)}


def _in_domain(face, u, v):
    try:
        return bool(face.isPartOfDomain(u, v))
    except Exception:
        return False


def _inward(face, u, v):
    """(point, inward direction) at (u, v) on *face*, or None off the face."""
    if not _in_domain(face, u, v):
        return None
    try:
        p = face.valueAt(u, v)
        n = face.normalAt(u, v)
    except Exception:
        return None
    if n.Length < 1e-9:
        return None
    n.normalize()
    return p, n * -1.0


def _cast(shape, p, d, length, beside=()):
    """How far from *p* the ray along *d* runs inside *shape* before it
    leaves, with the point where it leaves; None when it is not a clean
    crossing.

    *beside* are the faces that meet the one the ray left. A ray that comes
    out through one of those has cut a CORNER, not crossed a wall: the rim of
    a tapered mug, 0.07 mm below its top, points up and inward and leaves
    through the rim 0.14 mm away, in a mug whose wall is 3.5. It is dropped.
    """
    start = p + d * RAY_START_MM
    try:
        crossings = shape.section(Part.makeLine(start, p + d * length))
    except Exception:
        return None
    best = None
    for vertex in crossings.Vertexes:
        t = (vertex.Point - p).dot(d)
        if t >= RAY_START_MM * 0.999 and (best is None or t < best[0]):
            best = (t, vertex.Point)
    if best is None:
        return None
    # The stretch it measured has to be material, or the ray grazed a face.
    if not shape.isInside(p + d * (best[0] * 0.5), 1e-7, False):
        return None
    exit_point = Part.Vertex(best[1])
    for face in beside:
        try:
            if face.distToShape(exit_point)[0] <= 1e-4:
                return None
        except Exception:
            continue
    return best


def _samples(face, k):
    u0, u1, v0, v1 = face.ParameterRange
    out = []
    for fu in _FRACTIONS[k]:
        for fv in _FRACTIONS[k]:
            u, v = u0 + (u1 - u0) * fu, v0 + (v1 - v0) * fv
            if _in_domain(face, u, v):
                out.append((u, v))
    try:
        # A sliver of a face can miss every grid point; its middle is on it.
        u, v = face.Surface.parameter(face.CenterOfMass)
        if _in_domain(face, u, v):
            out.append((u, v))
    except Exception:
        pass
    return out


def _within(region, point):
    return (region is None or all(
        region[i] - 1e-9 <= c <= region[i + 3] + 1e-9
        for i, c in enumerate((point.x, point.y, point.z))))


def _region(region):
    if region is None:
        return None
    if (not isinstance(region, (list, tuple)) or len(region) != 6):
        raise model.KernelError(
            "region is a box [xmin, ymin, zmin, xmax, ymax, zmax] in mm")
    box = [_number(c, "region") for c in region]
    return [min(box[0], box[3]), min(box[1], box[4]), min(box[2], box[5]),
            max(box[0], box[3]), max(box[1], box[4]), max(box[2], box[5])]


def _beside(shape):
    """For each face (by index), the faces that share an edge with it."""
    owners = {}
    for index, face in enumerate(shape.Faces):
        for edge in face.Edges:
            bucket = owners.setdefault(edge.hashCode(), [])
            for known, members in bucket:
                if known.isSame(edge):
                    members.append(index)
                    break
            else:
                bucket.append((edge, [index]))
    out = {index: set() for index in range(len(shape.Faces))}
    for bucket in owners.values():
        for _, members in bucket:
            for i in members:
                out[i].update(m for m in members if m != i)
    return out


def _walk_down(shape, face, start, length, deadline, beside=()):
    """Slide a sample over *face* to where the wall behind it is thinnest.

    A pattern search in the face's own (u, v): try the eight neighbours at a
    step, move to the thinnest, halve the step when none is thinner."""
    u0, u1, v0, v1 = face.ParameterRange
    (u, v), best = start[0], start[1]
    su, sv = (u1 - u0) / 8.0, (v1 - v0) / 8.0
    for _ in range(12):
        moved = False
        for du, dv in ((1, 0), (-1, 0), (0, 1), (0, -1),
                       (1, 1), (1, -1), (-1, 1), (-1, -1)):
            if time.monotonic() > deadline:
                return (u, v), best
            ray = _inward(face, u + du * su, v + dv * sv)
            if ray is None:
                continue
            hit = _cast(shape, ray[0], ray[1], length, beside)
            if hit is not None and hit[0] < best[0] - 1e-9:
                (u, v), best, moved = (u + du * su, v + dv * sv), hit, True
                break
        if not moved:
            su, sv = su / 2.0, sv / 2.0
    return (u, v), best


def _face_at(shape, point, tolerance=1e-3):
    """The index of the face *point* lies on, or None."""
    vertex = Part.Vertex(point)
    best = None
    for index, face in enumerate(shape.Faces):
        try:
            d = face.distToShape(vertex)[0]
        except Exception:
            continue
        if d <= tolerance and (best is None or d < best[0]):
            best = (d, index)
    return None if best is None else best[1]


def _wall_key(shape, region):
    try:
        text = shape.exportBrepToString()
    except Exception:
        return None
    return (hashlib.sha1(text.encode()).hexdigest(), repr(region))


def _wall_kept(name, region, deadline):
    """`_wall_of`, or the answer kept for the same solid in the same place."""
    shape = model.shape_of(name)
    key = _wall_key(shape, region)
    if key is not None and key in _WALLS:
        return dict(_WALLS[key], body=name, kept=True)
    if key is not None:
        # a finished wall another kernel or an earlier run kept (`diskcache.py`)
        hit, kept = diskcache.get("wall", key)
        if hit and isinstance(kept, dict) and kept.get("complete"):
            _WALLS[key] = kept
            return dict(kept, body=name, kept=True)
    got = _wall_of(name, region, deadline, shape)
    if key is not None and got["complete"]:
        if len(_WALLS) >= MAX_WALLS_KEPT:
            _WALLS.clear()
        _WALLS[key] = got
        diskcache.put("wall", key, got)
    return got


def _wall_of(name, region, deadline, shape=None):
    shape = model.shape_of(name) if shape is None else shape
    faces = shape.Faces
    if not shape.Solids:
        raise model.KernelError(f"{name!r} is not a solid: it has no walls")
    b = model.bbox(shape)
    length = math.dist((b.XMin, b.YMin, b.ZMin), (b.XMax, b.YMax, b.ZMax))
    k = 7
    while k > 2 and len(faces) * (k * k + 1) > WALL_RAYS:
        k = {7: 5, 5: 3, 3: 2}[k]
    neighbours = _beside(shape)
    near = {i: [faces[j] for j in sorted(js)] for i, js in neighbours.items()}
    best_per_face = {}
    cast = 0
    complete = True
    for index, face in enumerate(faces):
        for u, v in _samples(face, k):
            if time.monotonic() > deadline:
                complete = False
                break
            ray = _inward(face, u, v)
            if ray is None or not _within(region, ray[0]):
                continue
            hit = _cast(shape, ray[0], ray[1], length, near[index])
            cast += 1
            if hit is None:
                continue
            kept = best_per_face.get(index)
            if kept is None or hit[0] < kept[1][0]:
                best_per_face[index] = ((u, v), hit)
        if not complete:
            break
    # Walk the thinnest places on the thinnest faces to their true minimum.
    ranked = sorted(best_per_face.items(), key=lambda kv: kv[1][1][0])[:8]
    for index, start in ranked:
        if time.monotonic() > deadline:
            complete = False
            break
        best_per_face[index] = _walk_down(shape, faces[index], start, length,
                                          deadline, near[index])
    places = {}
    for index, ((u, v), (t, q)) in best_per_face.items():
        p = faces[index].valueAt(u, v)
        if not _within(region, p):
            continue
        other = _face_at(shape, q) if index in dict(ranked) else None
        key = frozenset((index, other)) if other is not None else (index,)
        if key not in places or t < places[key]["thickness_mm"]:
            places[key] = {
                "thickness_mm": _r(t), "at_mm": _pt((p + q) * 0.5),
                "from_mm": _pt(p), "to_mm": _pt(q),
                "face": index, "face_kind": _face_kind(faces[index]),
                "through_to_face": other}
    ordered = sorted(places.values(), key=lambda e: e["thickness_mm"])
    return {"body": name, "faces": len(faces), "rays_cast": cast,
            "sampled": True, "complete": complete,
            "thinnest": ordered[:5],
            "min_mm": ordered[0]["thickness_mm"] if ordered else None,
            "at_mm": ordered[0]["at_mm"] if ordered else None}


def wall_thickness(body=None, region=None, min_mm=None):
    """The thinnest wall of a body, and where.

    *body* is one name, a list, or None for every body. *region* is a box
    [xmin, ymin, zmin, xmax, ymax, zmax]; only walls starting inside it count.
    *min_mm* adds `meets`: whether the wall is at least that thick. `thinnest`
    lists up to five distinct places, each with the pair of faces the wall
    runs between, so a second thin place is not hidden behind the first.

    SAMPLED: points on every face, then the thinnest walked to their minimum.
    A wall thinner than the sampling can find reads thicker than it is, never
    thinner; `rays_cast` says how much was looked at and `complete` whether
    the time limit cut it short.
    """
    region = _region(region)
    if min_mm is not None:
        min_mm = _number(min_mm, "min_mm")
    names = _body_names(body, "body")
    skipped, library, not_made = [], [], {}
    if body is None:
        # Asked about the whole design, a sheet or a wire in it is not a
        # reason to refuse: it has no wall, so it is passed over and named.
        skipped = [n for n in names if not model.shape_of(n).Solids]
        # A library fastener's walls are its standard's, not the design's
        # (an ISO 4762 socket head is 1.3 mm thick round its hex): it is
        # passed over and named, and measured only when named.
        library = [o.Label for o in model.bodies()
                   if o.Label in names and model.stamp_of(o, "library")]
        # And a body that is not MADE here (PART_KINDS.md): a bought servo's
        # case is the maker's, so a printed-wall rule does not describe it. It
        # is passed over and named with its kind, whoever drew it.
        for o in model.bodies():
            if o.Label in names:
                kind, _ = kinds.kind_of(o)
                if kind in kinds.NOT_MEASURED or o.Label in library:
                    not_made[o.Label] = kind
        names = [n for n in names if n not in skipped and n not in not_made]
        # The fewest faces first, so a time limit leaves the largest bodies
        # (a gear of a thousand faces) unmeasured rather than the housing.
        names.sort(key=lambda n: len(model.shape_of(n).Faces))
    if not names and not not_made:
        # (with every solid passed over for what it is, the answer below says
        # which: there is no printed wall here, which is not a failure)
        raise model.KernelError("the design holds no solid bodies to measure")
    deadline = time.monotonic() + WALL_SECONDS
    per_body = [_wall_kept(name, region, deadline) for name in names]
    measured = [w for w in per_body if w["min_mm"] is not None]
    if len(per_body) == 1:
        out = dict(per_body[0])
    else:
        out = {"bodies": per_body, "sampled": True,
               "complete": all(w["complete"] for w in per_body)}
        cut = [w["body"] for w in per_body if not w["complete"]]
        if cut:
            out["cut_short"] = cut
        if measured:
            worst = min(measured, key=lambda w: w["min_mm"])
            out.update(min_mm=worst["min_mm"], at_mm=worst["at_mm"],
                       body=worst["body"], thinnest=worst["thinnest"])
        else:
            out.update(min_mm=None, at_mm=None, body=None, thinnest=[])
    if skipped:
        out["skipped_not_solid"] = skipped
    if library:
        out["skipped_library"] = library
    if not_made:
        # ONE list of everything passed over for what it is, with its kind
        out["skipped_kind"] = [{"body": n, "kind": k} for n, k in sorted(not_made.items())]
    if body is not None:
        named = {}
        for n in names:
            obj = model.find_body(n)
            kind = kinds.kind_of(obj)[0] if obj is not None else "made"
            if kind in kinds.NOT_MEASURED:
                named[n] = kind
        if named:
            out["not_made"] = named
    if out["min_mm"] is None:
        out["summary"] = ("no wall found: no face has material behind it "
                          "inside the region" if region else
                          "no wall found")
    else:
        out["summary"] = (f"{out['body']}: thinnest wall {out['min_mm']:.3f} "
                          f"mm at {out['at_mm']}")
        if min_mm is not None:
            out["required_mm"] = _r(min_mm)
            out["meets"] = out["min_mm"] >= min_mm - 1e-9
            out["summary"] += (" (meets " if out["meets"] else " (short of ") \
                + f"{min_mm:g} mm)"
    if out.get("cut_short"):
        out["summary"] += ("; the time limit cut short "
                           + ", ".join(out["cut_short"]))
    if library:
        out["summary"] += "; library parts not measured: " + ", ".join(library)
    others = [f"{n} ({k})" for n, k in sorted(not_made.items()) if n not in library]
    if others:
        out["summary"] += ("; not made here, so no printed wall is measured on them: "
                           + ", ".join(others))
    if out.get("not_made"):
        out["summary"] += ("; measured because named, though "
                           + ", ".join(f"{n} is {k}" for n, k in out["not_made"].items())
                           + ": its walls are the maker's, not the design's")
    return out


# ── section ─────────────────────────────────────────────────────────────────

def _plane(plane):
    """(point on the plane, unit normal) from the forms a request may use."""
    if isinstance(plane, str):
        text = plane.replace(" ", "").lower()
        if "=" in text:
            axis, _, at = text.partition("=")
            plane = {"axis": axis, "at": float(at)} if axis in "xyz" and \
                len(axis) == 1 and at.replace(".", "", 1).lstrip("-").isdigit() \
                else None
        else:
            plane = None
        if plane is None:
            raise model.KernelError(
                "a plane is {\"axis\": \"z\", \"at\": 10} (or \"z=10\"), or "
                "{\"point\": [x, y, z], \"normal\": [x, y, z]}")
    if not isinstance(plane, dict):
        raise model.KernelError(
            "a plane is {\"axis\": \"z\", \"at\": 10} (or \"z=10\"), or "
            "{\"point\": [x, y, z], \"normal\": [x, y, z]}")
    if "axis" in plane:
        axis = str(plane["axis"]).lower()
        if axis not in ("x", "y", "z"):
            raise model.KernelError(f"axis is x, y or z, not {axis!r}")
        at = _number(plane.get("at", 0.0), "at")
        normal = V(*[1.0 if c == axis else 0.0 for c in "xyz"])
        return normal * at, normal
    if "point" in plane and "normal" in plane:
        normal = _vector(plane["normal"], "normal")
        if normal.Length < 1e-9:
            raise model.KernelError("the plane's normal has no length")
        normal.normalize()
        return _vector(plane["point"], "point"), normal
    raise model.KernelError(
        "a plane is {\"axis\": \"z\", \"at\": 10} (or \"z=10\"), or "
        "{\"point\": [x, y, z], \"normal\": [x, y, z]}")


def _outline(wire, deflection):
    pts = wire.discretize(Deflection=deflection)
    while len(pts) > 401:
        deflection *= 2.0
        pts = wire.discretize(Deflection=deflection)
    if len(pts) > 1 and pts[0].distanceToPoint(pts[-1]) < 1e-9:
        pts = pts[:-1]
    return [_pt(p) for p in pts]


def section(plane, bodies=None, deflection_mm=0.1):
    """The cross-section of the bodies at a plane: area, centroid, outline.

    Per body: the area the cut encloses, its centroid, box and perimeter, and
    each closed loop of its outline as an `outer` boundary or a `hole`, with
    the loop's points (a closed polygon, finer where the curve bends; at most
    400 a loop). A plane that misses a body gives it area 0 and no loops.
    """
    point, normal = _plane(plane)
    deflection = _number(deflection_mm, "deflection_mm")
    if deflection <= 0:
        raise model.KernelError("deflection_mm must be above zero")
    names = _body_names(bodies, "bodies")
    if not names:
        raise model.KernelError("the design holds no bodies to cut")
    distance_along = normal.dot(point)
    results, total = [], 0.0
    for name in names:
        shape = model.shape_of(name)
        try:
            wires = shape.slice(normal, distance_along)
        except Exception as exc:
            raise model.KernelError(
                f"the kernel could not cut {name!r} at that plane ({exc})")
        entry = {"body": name, "cuts": bool(wires), "area_mm2": 0.0,
                 "loops": []}
        if wires:
            try:
                made = Part.makeFace(wires, "Part::FaceMakerBullseye")
            except Exception as exc:
                raise model.KernelError(
                    f"the cut of {name!r} could not be closed into a face "
                    f"({exc})")
            area = sum(f.Area for f in made.Faces)
            centre = V(0, 0, 0)
            for f in made.Faces:
                centre = centre + f.CenterOfMass * f.Area
            entry.update(area_mm2=_r(area, 3), bbox_mm=_box(made),
                         centroid_mm=_pt(centre * (1.0 / area)) if area else None,
                         perimeter_mm=_r(sum(w.Length for w in wires), 3))
            for f in made.Faces:
                outer = f.OuterWire
                for wire in f.Wires:
                    is_outer = wire.isSame(outer)
                    loop = Part.Face(wire)
                    entry["loops"].append({
                        "role": "outer" if is_outer else "hole",
                        "length_mm": _r(wire.Length, 3),
                        "area_mm2": _r(abs(loop.Area), 3),
                        "centroid_mm": _pt(loop.CenterOfMass),
                        "points_mm": _outline(wire, deflection)})
        total += entry["area_mm2"]
        results.append(entry)
    out = {"plane": {"point_mm": _pt(point), "normal": _pt(normal)},
           "sections": results, "total_area_mm2": _r(total, 3)}
    if len(results) == 1:
        out.update({k: v for k, v in results[0].items() if k != "body"})
    cut = [e for e in results if e["cuts"]]
    out["summary"] = (
        "the plane misses every body" if not cut else
        "; ".join(f"{e['body']}: {e['area_mm2']:.3f} mm2 in "
                  f"{len(e['loops'])} loop(s)" for e in cut))
    return out


# ── the entry point ─────────────────────────────────────────────────────────

# ── fit: a placed library part against the design ───────────────────────────

def _axis_mate(record, placement):
    """The face a placed part's axis (shank or bore) is mated to, read AGAIN
    against the design as it is now, so a hole that has since moved, closed or
    gone is seen: (interface, mate, face, where the axis starts, the way it
    runs), or None when the part has no axis mate."""
    from . import pick
    item = next((i for i in record["interfaces"]
                 if i["kind"] in ("shaft", "bore")
                 and any(m["interface"] == i["name"] for m in record["mates"])), None)
    if item is None:
        return None
    mate = next(m for m in record["mates"] if m["interface"] == item["name"])
    origin = placement.multVec(V(*item["origin"]))
    run = placement.Rotation.multVec(V(*item["axis"]))
    run.normalize()
    obj = model.get_body(mate["body"])
    sel = pick.resolve(model.shape_of(obj), mate["selector"], "faces", obj,
                       f"the mate for {mate['interface']!r}")
    if len(sel) != 1:
        raise model.KernelError(
            f"the mate {mate['body']}:{mate['selector']} now matches {len(sel)} "
            f"faces, not one: the design has changed under the placed part")
    return item, mate, sel.items()[0], origin, run


def fit(body, min_engagement_mm=None, min_clearance_mm=None):
    """A placed library part against the rest of the design.

    Three things, each from the exact solids: the volume it shares with every
    other body (any is a finding); the gap to each body it does not touch and
    the bodies it rests against; and, for a screw, how much of its shank lies
    inside the hole it was mated to (`engagement_mm`) against a stated minimum.
    `fits` is true when none of those is a finding. A screw in a tapped hole
    reads as interference: the thread's helix is not modelled, so the shank's
    full diameter overlaps the tap drill's.
    """
    from . import parts
    if min_engagement_mm is not None:
        min_engagement_mm = _number(min_engagement_mm, "min_engagement_mm")
    if min_clearance_mm is not None:
        min_clearance_mm = _number(min_clearance_mm, "min_clearance_mm")
    obj = model.get_body(body)
    record = parts.placed(obj)
    if record is None:
        raise model.KernelError(
            f"{body!r} is not a placed library part. fit is for a body "
            f"`place_part` made; for other bodies use clearance and "
            f"interference")
    shape = model.shape_of(obj)
    placement = shape.Placement
    box = model.bbox(shape)
    findings, shared, apart, resting = [], [], [], []
    for other in model.bodies():
        if other.Label == body:
            continue
        theirs = model.shape_of(other)
        if not _boxes_meet(box, model.bbox(theirs), 1e-6):
            dist = shape.distToShape(theirs)[0]
            apart.append((dist, other.Label))
            continue
        common, volume = _shared_volume(shape, theirs)
        if volume > OVERLAP_MM3:
            shared.append({"with": other.Label, "volume_mm3": _r(volume, 3),
                           "bbox_mm": _box(common)})
            continue
        dist = shape.distToShape(theirs)[0]
        (resting if dist <= TOUCH_MM else apart).append(
            other.Label if dist <= TOUCH_MM else (dist, other.Label))
    apart.sort()
    shared.sort(key=lambda e: -e["volume_mm3"])
    total = sum(e["volume_mm3"] for e in shared)
    for e in shared:
        findings.append(f"{body} overlaps {e['with']} by {e['volume_mm3']:.3f} mm3")
    out = {"body": body, "part": record["id"], "revision": record["revision"],
           "role": record["role"],
           "interference": {"interfering": bool(shared), "total_volume_mm3": _r(total, 3),
                            "with": shared},
           "resting_on": sorted(resting)}
    gap = apart[0][0] if apart else None
    out["clearance"] = {"gap_mm": None if gap is None else _r(gap),
                        "nearest": None if gap is None else apart[0][1],
                        "others": [{"body": n, "gap_mm": _r(d)} for d, n in apart[:5]]}
    if min_clearance_mm is not None:
        out["clearance"]["required_mm"] = _r(min_clearance_mm)
        out["clearance"]["meets"] = bool(not shared and (gap is None or gap >= min_clearance_mm - 1e-9))
        if gap is not None and gap < min_clearance_mm - 1e-9:
            findings.append(f"{body} is {gap:.3f} mm from {apart[0][1]}, short of "
                            f"{min_clearance_mm:g} mm")
    mated = _axis_mate(record, placement)
    if mated is not None:
        item, mate, face, origin, run = mated
        # the gap all round between the part's axis and the face it lines up
        # with: a hole's radius less a shank's. Negative is an overlap.
        try:
            across = 2.0 * float(face.Surface.Radius)
            if item.get("dia") is not None:
                axis_gap = (across - float(item["dia"])) / 2.0
                out["clearance"]["axis_gap_mm"] = _r(axis_gap)
                out["clearance"]["axis_face_dia_mm"] = _r(across)
                if min_clearance_mm is not None:
                    out["clearance"]["meets"] = bool(
                        out["clearance"]["meets"] and axis_gap >= min_clearance_mm - 1e-9)
                    if axis_gap < min_clearance_mm - 1e-9:
                        findings.append(
                            f"{body}'s {item['name']} is {axis_gap:.3f} mm clear all round of "
                            f"{mate['body']}:{mate['selector']}, short of {min_clearance_mm:g} mm")
        except Exception:
            pass
    if mated is not None and mated[0]["kind"] == "shaft":
        shaft, mate, face, origin, run = mated
        along = [(v.Point - origin).dot(run) for v in face.Vertexes]
        lo, hi = min(along), max(along)
        length = float(record.get("length_mm") or 0.0)
        engaged = max(0.0, min(length, hi) - max(0.0, lo))
        engagement = {"mated_to": f"{mate['body']}:{mate['selector']}",
                      "shank_length_mm": _r(length), "engagement_mm": _r(engaged),
                      "hole_from_mm": _r(lo), "hole_to_mm": _r(hi),
                      "beyond_hole_mm": _r(max(0.0, length - max(hi, 0.0)))}
        if min_engagement_mm is not None:
            engagement["required_mm"] = _r(min_engagement_mm)
            engagement["meets"] = engaged >= min_engagement_mm - 1e-9
            if not engagement["meets"]:
                findings.append(f"{body} goes {engaged:.3f} mm into its hole, short "
                                f"of {min_engagement_mm:g} mm")
        out["engagement"] = engagement
    elif min_engagement_mm is not None:
        raise model.KernelError(
            f"{body!r} has no shank mated to a hole, so it has no engagement "
            f"to compare with min_engagement_mm")
    out["findings"] = findings
    out["fits"] = not findings
    out["summary"] = (
        f"{body} ({record['id']}) fits" if not findings else
        f"{body} ({record['id']}) does not fit: " + "; ".join(findings))
    if "engagement" in out:
        out["summary"] += f"; {out['engagement']['engagement_mm']:.3f} mm in its hole"
    return out


QUERIES = {
    "distance": distance, "measure": distance, "clearance": clearance,
    "interference": interference, "wall_thickness": wall_thickness,
    "section": section, "fit": fit,
}


def run(query, args=None):
    """Answer *query* with *args* (a dict of its keyword arguments).

    The one door the request handler uses, so an unknown query or a stray
    argument is refused with what exists, not with a Python traceback.
    """
    function = QUERIES.get(str(query or "").strip().lower())
    if function is None:
        from . import mechanics      # the machine tests answer here too
        function = mechanics.QUERIES.get(str(query or "").strip().lower())
    if function is None:
        from . import integrate      # and so do the assembly's (`integrate.py`)
        function = integrate.QUERIES.get(str(query or "").strip().lower())
    if function is None:
        from . import integrate, mechanics
        raise model.KernelError(
            f"there is no measurement called {query!r}. The measurements "
            f"are: {', '.join(sorted(set(QUERIES) - {'measure'}))}; the "
            f"machine tests are: {', '.join(sorted(mechanics.QUERIES))}; the "
            f"assembly's are: {', '.join(sorted(integrate.QUERIES))}.")
    args = {} if args is None else args
    if not isinstance(args, dict):
        raise model.KernelError("a measurement's arguments are a dict")
    accepted = inspect.signature(function).parameters
    stray = sorted(set(args) - set(accepted))
    if stray:
        raise model.KernelError(
            f"{function.__name__} has no argument {stray[0]!r}. Its "
            f"arguments are: {', '.join(accepted)}.")
    missing = [n for n, p in accepted.items()
               if p.default is inspect.Parameter.empty and n not in args]
    if missing:
        raise model.KernelError(
            f"{function.__name__} needs {', '.join(missing)}. Its arguments "
            f"are: {', '.join(accepted)}.")
    return function(**args)
