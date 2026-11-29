"""Geometry helpers shared by the operations and by hand-written scripts.

All lengths are millimetres. Outlines are lists of points in the plane they
are drawn in; a third number on a point is the BULGE of the edge leaving it:
the sagitta in mm, positive to the LEFT of travel. A list of plain pairs is a
polygon.
"""
import math

import FreeCAD as App
import Part

from . import model
from .model import KernelError

V = App.Vector


# ── outlines ────────────────────────────────────────────────────────────────

def _clean(points, who):
    """Validate an outline. Returns [(x, y, bulge), ...]."""
    out = []
    for i, p in enumerate(points):
        if len(p) not in (2, 3):
            raise KernelError(
                f"{who}: point {i} is {p!r}; a point is (x, y) or "
                f"(x, y, bulge)")
        out.append((float(p[0]), float(p[1]), float(p[2]) if len(p) == 3 else 0.0))
    if len(out) >= 2 and math.hypot(out[0][0] - out[-1][0],
                                    out[0][1] - out[-1][1]) < 1e-9:
        out.pop()                        # a repeated closing point is harmless
    # Two points enclose an area only when an edge between them is curved: a
    # half disc is one arc and its chord.
    if len(out) < 3 and not (len(out) == 2 and any(p[2] for p in out)):
        raise KernelError(
            f"{who}: {len(out)} point(s) cannot enclose an area; an outline "
            f"needs at least 3")
    for i in range(len(out) if len(out) > 2 else 1):
        a, b = out[i], out[(i + 1) % len(out)]
        if math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-7:
            raise KernelError(
                f"{who}: points {i} and {(i + 1) % len(out)} are the same "
                f"spot ({a[0]:g}, {a[1]:g}), so the edge between them has no "
                f"length. Two dimensions that were meant to differ have come "
                f"out equal")
    return out


def _arc_mid(a, b, bulge):
    """The point the arc from a to b passes through, for this bulge."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    return ((a[0] + b[0]) / 2.0 - dy / length * bulge,
            (a[1] + b[1]) / 2.0 + dx / length * bulge)


def _sampled(pts, per_arc=16):
    """The outline as a polyline, arcs sampled, for the crossing test."""
    out = []
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        out.append((a[0], a[1]))
        if abs(a[2]) > 1e-9:
            mid = _arc_mid(a, b, a[2])
            cx, cy, r = _circle_through((a[0], a[1]), mid, (b[0], b[1]))
            a0 = math.atan2(a[1] - cy, a[0] - cx)
            a1 = math.atan2(b[1] - cy, b[0] - cx)
            am = math.atan2(mid[1] - cy, mid[0] - cx)
            ccw = (a1 - a0) % (2 * math.pi)
            sweep = ccw if ((am - a0) % (2 * math.pi)) <= ccw else ccw - 2 * math.pi
            for k in range(1, per_arc):
                t = a0 + sweep * k / per_arc
                out.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return out


def _circle_through(p0, p1, p2):
    (x0, y0), (x1, y1), (x2, y2) = p0, p1, p2
    det = 2.0 * (x0 * (y1 - y2) + x1 * (y2 - y0) + x2 * (y0 - y1))
    if abs(det) < 1e-12:
        raise KernelError("three arc points are collinear: there is no arc")
    s0, s1, s2 = x0 * x0 + y0 * y0, x1 * x1 + y1 * y1, x2 * x2 + y2 * y2
    cx = (s0 * (y1 - y2) + s1 * (y2 - y0) + s2 * (y0 - y1)) / det
    cy = (s0 * (x2 - x1) + s1 * (x0 - x2) + s2 * (x1 - x0)) / det
    return cx, cy, math.hypot(x0 - cx, y0 - cy)


def _crosses(poly):
    """The first pair of non-adjacent edges that cross, or None."""
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = poly[j], poly[(j + 1) % n]
            o1, o2 = orient(a, b, c), orient(a, b, d)
            o3, o4 = orient(c, d, a), orient(c, d, b)
            if (o1 * o2 < -1e-12) and (o3 * o4 < -1e-12):
                return i, j
    return None


def outline_area(points):
    """Signed area the outline encloses, arcs included (mm2)."""
    pts = _clean(points, "outline")
    poly = _sampled(pts, per_arc=64)
    return 0.5 * sum(poly[i][0] * poly[(i + 1) % len(poly)][1]
                     - poly[(i + 1) % len(poly)][0] * poly[i][1]
                     for i in range(len(poly)))


def exact_area(points):
    """The area an outline encloses, exactly: the polygon through its points
    plus or minus each arc's circular segment."""
    pts = _clean(points, "outline")
    n = len(pts)
    shoelace = 0.5 * sum(pts[i][0] * pts[(i + 1) % n][1]
                         - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))
    segments = 0.0
    for i, (x, y, bulge) in enumerate(pts):
        if not bulge:
            continue
        nxt = pts[(i + 1) % n]
        half = math.hypot(nxt[0] - x, nxt[1] - y) / 2.0
        radius = (bulge * bulge + half * half) / (2.0 * abs(bulge))
        angle = 2.0 * math.atan2(half, radius - abs(bulge))
        segments += math.copysign(
            radius * radius / 2.0 * (angle - math.sin(angle)), bulge)
    return abs(shoelace - segments)


def outline_wire(points, to3d, who="outline"):
    """A closed wire through *points*. *to3d* maps (u, v) to a Vector."""
    pts = _clean(points, who)
    hit = _crosses(_sampled(pts))
    if hit is not None:
        raise KernelError(
            f"{who}: the outline crosses itself (around points {hit[0]} and "
            f"{hit[1]}), so it does not bound one region. The points are "
            f"probably out of order: list them walking once round the shape")
    edges = []
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        if abs(a[2]) > 1e-9:
            mid = _arc_mid(a, b, a[2])
            edges.append(Part.Arc(to3d(a[0], a[1]), to3d(*mid),
                                  to3d(b[0], b[1])).toShape())
        else:
            edges.append(Part.makeLine(to3d(a[0], a[1]), to3d(b[0], b[1])))
    wire = Part.Wire(edges)
    if not wire.isClosed():
        raise KernelError(f"{who}: the outline did not close into a loop")
    return wire


def face_xy(points, z=0.0, who="outline"):
    """A flat face in the XY plane at height *z*."""
    return Part.Face(outline_wire(points, lambda x, y: V(x, y, z), who))


def face_xz(points, who="profile"):
    """A flat face in the XZ plane: points are (radius, height) pairs."""
    return Part.Face(outline_wire(points, lambda r, z: V(r, 0.0, z), who))


def round_loop(points, radius, who="outline"):
    """*points* with every corner rounded at *radius* (a float, or one per
    corner), as an outline with bulges. A radius of 0 leaves a corner sharp."""
    pts = _clean(points, who)
    if any(abs(p[2]) > 1e-9 for p in pts):
        raise KernelError(
            f"{who}: corner radii and curved edges cannot be combined; a "
            f"corner radius is computed from two STRAIGHT edges")
    n = len(pts)
    radii = ([float(radius)] * n if isinstance(radius, (int, float))
             else [float(r) for r in radius])
    if len(radii) != n:
        raise KernelError(f"{who}: {len(radii)} radii for {n} corners")
    trims = []
    for i in range(n):
        r = radii[i]
        if r < 0:
            raise KernelError(f"{who}: the radius at point {i} is negative")
        p, v, q = pts[i - 1], pts[i], pts[(i + 1) % n]
        ux, uy = p[0] - v[0], p[1] - v[1]
        wx, wy = q[0] - v[0], q[1] - v[1]
        lu, lw = math.hypot(ux, uy), math.hypot(wx, wy)
        cosang = max(-1.0, min(1.0, (ux * wx + uy * wy) / (lu * lw)))
        ang = math.acos(cosang)
        if r == 0 or abs(math.pi - ang) < 1e-3:
            trims.append(None)
            continue
        d = r / math.tan(ang / 2.0)
        trims.append((d, lu, lw, (ux / lu, uy / lu), (wx / lw, wy / lw), ang, r))
    for i in range(n):
        j = (i + 1) % n
        need = (trims[i][0] if trims[i] else 0.0) + (trims[j][0] if trims[j] else 0.0)
        side = math.hypot(pts[j][0] - pts[i][0], pts[j][1] - pts[i][1])
        if need > side + 1e-9:
            share = side / need if need else 0.0
            biggest = min(r for r in (radii[i], radii[j]) if r > 0) * share
            raise KernelError(
                f"{who}: the corners at points {i} and {j} cannot both be "
                f"rounded at that radius; the side between them is "
                f"{side:.2f} mm and the two rounds need {need:.2f}. The "
                f"largest radius that fits there is about {biggest:.2f} mm")
    out = []
    for i in range(n):
        v = pts[i]
        t = trims[i]
        if t is None:
            out.append((v[0], v[1], 0.0))
            continue
        d, _lu, _lw, u, w, ang, r = t
        p1 = (v[0] + u[0] * d, v[1] + u[1] * d)
        p2 = (v[0] + w[0] * d, v[1] + w[1] * d)
        chord = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        sagitta = r - math.sqrt(max(0.0, r * r - (chord / 2.0) ** 2))
        # The round bows AWAY from the corner's inside, i.e. toward v.
        mx, my = (p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        left = (-dy / chord, dx / chord)
        toward = (v[0] - mx) * left[0] + (v[1] - my) * left[1]
        out.append((p1[0], p1[1], sagitta if toward > 0 else -sagitta))
        out.append((p2[0], p2[1], 0.0))
    return out


# ── picking by which way a thing looks ──────────────────────────────────────

def flat_faces(shape, direction):
    """Planar faces whose outward normal points along *direction* (x, y, z)."""
    dx, dy, dz = direction
    out = []
    for face in shape.Faces:
        if not model.is_planar(face):
            continue
        n = model.outward(face)
        if n[0] * dx + n[1] * dy + n[2] * dz > 1e-6:
            out.append(face)
    return out


def cap_face(shape, which):
    """The flat `top` or `bottom` cap, chosen by which way it LOOKS.

    Never by an extreme coordinate alone: a revolved side runs the whole
    height and ties with the cap, which is how thirteen mugs were shelled
    down their own side under Fusion.
    """
    up = 1.0 if which == "top" else -1.0
    flat = flat_faces(shape, (0.0, 0.0, up))
    if not flat:
        return None
    key = (lambda f: model.bbox(f).ZMax) if which == "top" else (
        lambda f: -model.bbox(f).ZMin)
    return max(flat, key=key)


def open_cavity_at_cap(shape, face, up):
    """Whether the flat cap *face* is a RIM: it rings an open cavity.

    A body that was already shelled open at that end has an annular cap, and
    the point just inside each hole of it lies in empty space, not in the
    wall. A second shell of such a body cannot work, and the reason is worth
    saying, because the failure otherwise reads as a problem with the profile
    (20261012_204700 re-ran a finished shell three times and was told to build
    the cavity as a separate solid each time).

    A cap with no holes, or whose holes are solid just beneath (a pad on top),
    is not one. Only ever asked after a shell has already failed, so it can
    never turn a shell that works into a refusal.
    """
    try:
        for wire in face.Wires:
            if wire.isSame(face.OuterWire):
                continue
            inner = Part.Face(wire)
            probe = inner.CenterOfMass + V(0.0, 0.0, -0.5 * up)
            if not shape.isInside(probe, 1e-6, False):
                return True
    except Exception:
        return False
    return False


#: Two faces whose normals along an edge are within this many degrees meet
#: SMOOTHLY: the edge is the seam of a round already there, not a corner.
SMOOTH_SEAM_DEG = 1.0


def _plane_axis(face, planes):
    """The axis of *face* if it is planar, else None, read once per face
    (`face.Surface` builds a new geometry object on every read)."""
    key = id(face)
    if key not in planes:
        surface = face.Surface
        planes[key] = (surface.Axis if isinstance(surface, Part.Plane) else None,
                       face, surface)
    return planes[key][0]


def _smooth(edge, faces, planes=None):
    """Whether *faces* meet tangentially along *edge* (an existing round).
    *planes*, a dict kept by the caller for one shape, saves reading each
    face's surface again for every edge it bounds."""
    planes = {} if planes is None else planes
    try:
        axes = [_plane_axis(face, planes) for face in faces]
        if all(a is not None for a in axes):
            # A plane's normal is its axis everywhere; the angle is taken
            # without its sign, so the face's orientation does not matter.
            normals = axes
        else:
            surfaces = [planes[id(face)][2] for face in faces]
            point = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2.0)
            normals = []
            for face, surface in zip(faces, surfaces):
                u, v = surface.parameter(point)
                normals.append(face.normalAt(u, v))
        cos = max(-1.0, min(1.0, normals[0].dot(normals[1])
                            / (normals[0].Length * normals[1].Length)))
        return math.degrees(math.acos(abs(cos))) < SMOOTH_SEAM_DEG
    except Exception:
        return False


def edge_faces(shape):
    """A function giving the faces of *shape* that hold an edge, as
    `shape.ancestorsOfType(edge, Part.Face)` does, from ONE pass over the
    faces. Asking `ancestorsOfType` once per edge searches the whole shape
    each time: 6,293 calls were 7 of a gearbox render's 12.7 s (2026-11-28)."""
    buckets = {}
    for face in shape.Faces:
        for e in face.Edges:
            bucket = buckets.setdefault(e.hashCode(), [])
            for held, faces in bucket:
                if held.isSame(e):
                    if not any(f.isSame(face) for f in faces):
                        faces.append(face)
                    break
            else:
                bucket.append((e, [face]))

    def faces_of(edge):
        for held, faces in buckets.get(edge.hashCode(), ()):
            if held.isSame(edge):
                return list(faces)
        return shape.ancestorsOfType(edge, Part.Face)   # not found: ask
    return faces_of


def _real_edges(shape, include_smooth=False):
    """Edges that bound two different faces: no seams, no degenerate edges,
    and — unless *include_smooth* — no edge where the faces already meet
    tangentially. The vertical edges of a rounded box are the seams of
    its rounded corners; a fillet across one has nothing to round and always
    fails, and every live run that asked for "the outer vertical edges" of a
    rounded box hit exactly that (FreeCAD 1.1.4, every radius tried)."""
    out = []
    faces_of = edge_faces(shape)
    planes = {}
    for edge in shape.Edges:
        if edge.Degenerated:
            continue
        faces = faces_of(edge)
        if len(faces) == 2 and not faces[0].isSame(faces[1]):
            if include_smooth or not _smooth(edge, faces, planes):
                out.append(edge)
    return out


EDGE_CHOICES = ("all", "top", "bottom", "vertical", "outer_vertical")


def pick_edges(shape, where, include_smooth=False):
    """(edges, description) for a `where` of the finishing actions."""
    every = _real_edges(shape, include_smooth)
    box = model.bbox(shape)
    lo, hi = box.ZMin, box.ZMax
    tol = 1e-3
    if where == "all":
        return every, "every edge"
    if where == "top":
        return ([e for e in every if e.BoundBox.ZMin >= hi - tol],
                "the top edges")
    if where == "bottom":
        base = [e for e in every if e.BoundBox.ZMax <= lo + tol]
        return base, "the edges in the base plane (%d of %d edges)" % (
            len(base), len(every))
    vert = [e for e in every
            if e.BoundBox.ZLength > 1e-3 and e.BoundBox.XLength < 1e-3
            and e.BoundBox.YLength < 1e-3]
    if where == "vertical" or not vert:
        return vert, "the vertical edges (%d of %d edges)" % (len(vert),
                                                             len(every))
    cx, cy = (box.XMin + box.XMax) / 2.0, (box.YMin + box.YMax) / 2.0
    radius = lambda e: math.hypot(e.BoundBox.Center.x - cx,   # noqa: E731
                                  e.BoundBox.Center.y - cy)
    # "Outermost" is measured over EVERY vertical edge, the smooth seams of a
    # rounded corner included: when those are the outermost, the outer
    # corners are already round, and the next ring in (a boss against a
    # wall) is not what "outer" asked for.
    all_vert = [e for e in _real_edges(shape, True)
                if e.BoundBox.ZLength > 1e-3 and e.BoundBox.XLength < 1e-3
                and e.BoundBox.YLength < 1e-3]
    far = max(radius(e) for e in all_vert)
    keep = [e for e in vert if radius(e) >= far - 0.05]
    return keep, ("the outermost vertical edges (%d of %d vertical, at "
                  "r=%.1f mm from the axis)" % (len(keep), len(vert), far))


def one_solid(shape):
    """*shape* tidied after a boolean: coplanar faces merged, and a compound
    holding one solid unwrapped to that solid.

    The tidy-up runs on a COPY and is kept only when it is still a valid
    solid of the same volume. Measured on FreeCAD 1.1.4: `removeSplitter` on
    a box fused with a hinge knuckle returned an INVALID shape 577 mm3
    heavier than what it was given, and left the shape it was called on
    invalid too. A cosmetic step must never be able to do that to a part.
    """
    if len(shape.Solids) == 1 and shape.ShapeType != "Solid":
        shape = shape.Solids[0]
    try:
        cleaned = shape.copy().removeSplitter()
        if len(cleaned.Solids) == 1 and cleaned.ShapeType != "Solid":
            cleaned = cleaned.Solids[0]
        if (cleaned.isValid() and len(cleaned.Solids) == len(shape.Solids)
                and abs(cleaned.Volume - shape.Volume)
                < 1e-6 * max(1.0, abs(shape.Volume))):
            return cleaned
    except Exception:
        pass
    return shape


# ── what a revolved outline must weigh ──────────────────────────────────────
#
# Green's theorem: the first moment of the enclosed area about the axis is the
# contour integral of x^2/2 dy, so V = pi * |integral of x^2 dy|, and that
# integral is elementary for both kinds of edge an outline has. It is what
# lets an arbitrary curved silhouette assert its own outcome: a revolve that
# came out mirrored, or with an arc collapsed to its chord, builds cleanly
# and weighs something else. Ported unchanged from the Fusion action, where
# it was checked against a cylinder, a cone, a frustum, a sphere and a torus.

def _arc_sweep(a, b, bulge):
    """Centre, radius, start angle and SIGNED sweep of the arc as drawn."""
    mid = _arc_mid((a[0], a[1], bulge), b, bulge)
    cx, cy, radius = _circle_through((a[0], a[1]), mid, (b[0], b[1]))

    def ang(p):
        return math.atan2(p[1] - cy, p[0] - cx)

    def wrap(t):
        return (t + math.pi) % (2.0 * math.pi) - math.pi

    start = ang(a)
    to_end = wrap(ang(b) - start)
    to_mid = wrap(ang(mid) - start)
    if (to_end == 0.0 or (to_mid > 0.0) != (to_end > 0.0)
            or abs(to_mid) > abs(to_end)):
        to_end -= math.copysign(2.0 * math.pi, to_end or 1.0)
    return (cx, cy), radius, start, to_end


def revolved_volume(loop):
    """Volume (mm3) of a closed (x, y[, bulge]) loop revolved about x = 0."""
    total = 0.0
    n = len(loop)
    for i in range(n):
        a, b = loop[i], loop[(i + 1) % n]
        bulge = a[2] if len(a) > 2 else 0.0
        x0, y0, x1, y1 = a[0], a[1], b[0], b[1]
        if not bulge:
            total += (y1 - y0) * (x0 * x0 + x0 * x1 + x1 * x1) / 3.0
            continue
        (cx, _cy), r, start, to_end = _arc_sweep((x0, y0), (x1, y1), bulge)

        def f(t):
            return r * (cx * cx * math.sin(t)
                        + cx * r * (t + math.sin(2.0 * t) / 2.0)
                        + r * r * (math.sin(t) - math.sin(t) ** 3 / 3.0))

        total += f(start + to_end) - f(start)
    return abs(math.pi * total)


def loop_min_x(loop):
    """(smallest x anywhere on the loop, the edge it is on). An arc between
    two good stations can still swing past the axis."""
    best, where = None, 0
    n = len(loop)
    for i in range(n):
        a, b = loop[i], loop[(i + 1) % n]
        bulge = a[2] if len(a) > 2 else 0.0
        candidates = [a[0], b[0]]
        if bulge:
            (cx, _cy), r, start, to_end = _arc_sweep(
                (a[0], a[1]), (b[0], b[1]), bulge)
            lo, hi = min(start, start + to_end), max(start, start + to_end)
            k = math.ceil((lo - math.pi) / (2.0 * math.pi))
            if lo <= math.pi + 2.0 * math.pi * k <= hi:
                candidates.append(cx - r)
        here = min(candidates)
        if best is None or here < best:
            best, where = here, i
    return best, where


def points(value, who):
    """An outline given as a list of tuples, or as `x,y; x,y,bulge; ...`."""
    if isinstance(value, str):
        value = [[n.strip() for n in group.split(",")]
                 for group in value.split(";") if group.strip()]
    try:
        return [tuple(float(n) for n in point) for point in value]
    except (TypeError, ValueError):
        raise KernelError(
            f"{who}: give the points as `x,y; x,y; ...` in mm, or as a list "
            f"of (x, y) pairs") from None


def need_solid(shape, what):
    if shape is None or shape.isNull() or not shape.isValid():
        raise KernelError(f"{what} produced an invalid solid")
    if len(shape.Solids) < 1:
        raise KernelError(f"{what} produced no solid")
    return shape
