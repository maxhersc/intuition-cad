"""The scorer's measuring half. Runs inside a one-shot `freecadcmd`.

    ATHENA_MEASURE_JOB=job.json freecadcmd measure.py

`scorer.py` writes the job (sheets, STEP paths) and reads the results back
from the file the job names, because `freecadcmd` prints its banner on
stdout. Everything here is FreeCAD's own `Part` API on `Part.read(step)`:
nothing from `kernel/athena_kernel`, nothing from the harness. Written fresh,
on purpose, so Intuition CAD is not graded by its own measurements (`BENCHMARK.md`).

Four primitives do the work:

  * the exact bounding box (`optimalBoundingBox`; the loose one is wrong on
    curved faces, which the kernel spike measured);
  * rays: a line intersected with a solid gives the stretches inside it.
    Exact rays cost 3.7 ms each on the B-rep, so a scan of thousands (a face
    raster, the wall rays) runs on a fine mesh of the solid (0.01 mm
    deflection, 0.45 ms a ray), and every number reported comes from an
    exact ray or a boolean: an opening's edges are bisected exactly, the
    thinnest wall is re-measured exactly, and a plug is tried as a solid;
  * slices: a section at a height, read in polar form round the part's axis;
  * booleans: the volume two solids share.

Every measurement either returns its numbers or raises `CouldNotMeasure`
with the reason. It never guesses a number to fill a gap.

Runs on FreeCAD's bundled Python (3.11), so nothing newer than that here.
"""
import json
import math
import os
import sys
import traceback

try:
    import FreeCAD as App
    import Mesh
    import Part
except ImportError:         # the tests import the pure helpers without FreeCAD
    App = Mesh = Part = None

#: Below this a shared volume is touching, not overlap (mm³).
TOUCH_MM3 = 0.01
#: A wall crossing counts only when the ray leaves through faces within 30° of
#: square to it. A ray grazing a fillet or a hole's tangent is not a wall.
COS_SQUARE = math.cos(math.radians(30.0))
#: A cylinder is a hole only when its faces cover this much of a turn round
#: one axis: a fillet is a quarter turn.
HOLE_COVER_DEG = 270.0
#: Two axes are parallel within this.
PARALLEL_DEG = 2.0
#: Two hole faces lie on one axis line within this (mm).
SAME_LINE_MM = 0.05

AXIS_INDEX = {"X": 0, "Y": 1, "Z": 2}
AXIS_NAME = "XYZ"


class CouldNotMeasure(Exception):
    """The measurement could not be made. Never a fail: the D0 rule."""


# ── pure helpers (no FreeCAD) ───────────────────────────────────────────────

def merge_spans(spans, gap=1e-6):
    """Sorted, merged (start, end) intervals."""
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def in_range(value, rng):
    """*value* inside [lo, hi], either end None for no bound."""
    lo, hi = rng
    return (lo is None or value >= lo - 1e-9) and (hi is None or value <= hi + 1e-9)


def components(cells, keep):
    """4-connected regions of the True cells of a 2-D grid (list of rows by u).

    *keep(region)* decides whether a region (a list of (i, j)) is returned.
    """
    nu = len(cells)
    nv = len(cells[0]) if nu else 0
    seen = [[False] * nv for _ in range(nu)]
    out = []
    for i in range(nu):
        for j in range(nv):
            if not cells[i][j] or seen[i][j]:
                continue
            stack, region = [(i, j)], []
            seen[i][j] = True
            while stack:
                a, b = stack.pop()
                region.append((a, b))
                for c, d in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
                    if 0 <= c < nu and 0 <= d < nv and cells[c][d] and not seen[c][d]:
                        seen[c][d] = True
                        stack.append((c, d))
            if keep(region):
                out.append(region)
    return out


def rolling(values, half, pick):
    """*pick* (min or max) over a circular window of +-*half* entries."""
    n = len(values)
    return [pick(values[(k + d) % n] for d in range(-half, half + 1))
            for k in range(n)]


def ribs_in_profile(radii, bin_deg, window_deg, min_height):
    """Ribs in one slice: peaks of r(theta) above the body's own radius.

    The body is the profile with every peak narrower than the window removed
    (a morphological opening: the rolling minimum, then the rolling maximum
    of that). Returns (body radius per bin, [(angle_deg, height_mm), ...]).
    """
    half = max(1, int(round(window_deg / bin_deg)))
    body = rolling(rolling(radii, half, min), half, max)
    excess = [r - b for r, b in zip(radii, body)]
    n = len(radii)
    above = [e >= min_height for e in excess]
    if all(above) or not any(above):
        return body, []
    start = above.index(False)      # walk the circle from a gap
    ribs, run = [], []
    for k in range(1, n + 1):
        idx = (start + k) % n
        if above[idx]:
            run.append(idx)
        elif run:
            peak = max(run, key=lambda m: excess[m])
            ribs.append((peak * bin_deg, excess[peak]))
            run = []
    return body, ribs


def angle_gap(a, b):
    """Smallest angle between two bearings, degrees."""
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def solve_translation(ref_pts, found_pts):
    """Translation putting *ref_pts* on *found_pts* best, and the residuals.

    Every found point is tried as the match for the first reference point;
    the rest are matched to their nearest, and the pairing with the smallest
    total error is refined to the mean offset. 2-D.
    """
    best = None
    for fx, fy in found_pts:
        tx, ty = fx - ref_pts[0][0], fy - ref_pts[0][1]
        pairs, total = [], 0.0
        for rx, ry in ref_pts:
            near = min(found_pts, key=lambda f: (f[0] - rx - tx) ** 2
                       + (f[1] - ry - ty) ** 2)
            pairs.append(((rx, ry), near))
            total += math.hypot(near[0] - rx - tx, near[1] - ry - ty)
        if best is None or total < best[0]:
            best = (total, pairs)
    pairs = best[1]
    tx = sum(f[0] - r[0] for r, f in pairs) / len(pairs)
    ty = sum(f[1] - r[1] for r, f in pairs) / len(pairs)
    residuals = [math.hypot(f[0] - r[0] - tx, f[1] - r[1] - ty) for r, f in pairs]
    return (tx, ty), residuals


def frame_permutation(extents, spec):
    """Which source axis becomes X, Y and Z, and the sign of each.

    *spec* is ["longest", "middle", "shortest"] in some order, or "as_built".
    Only right-angle turns: an odd permutation flips X so the result is a
    rotation, never a mirror image. X and not Z, because Z is up: flipping it
    turned a vase upside down, and its open top became an open bottom.
    """
    if spec in (None, "as_built"):
        return [0, 1, 2], [1, 1, 1]
    ranked = sorted(range(3), key=lambda i: (-extents[i], i))
    by_word = {"longest": ranked[0], "middle": ranked[1], "shortest": ranked[2]}
    perm = [by_word[w] for w in spec]
    inversions = sum(1 for a in range(3) for b in range(a + 1, 3)
                     if perm[a] > perm[b])
    signs = [-1 if inversions % 2 else 1, 1, 1]
    return perm, signs


# ── FreeCAD primitives ──────────────────────────────────────────────────────

def vec(x, y, z):
    return App.Vector(float(x), float(y), float(z))


def axis_vec(i, sign=1.0):
    v = [0.0, 0.0, 0.0]
    v[i] = float(sign)
    return vec(*v)


def coord(v, i):
    return (v.x, v.y, v.z)[i]


def with_coord(v, i, value):
    c = [v.x, v.y, v.z]
    c[i] = value
    return vec(*c)


class Box:
    """An exact bounding box as plain lists."""

    def __init__(self, lo, hi):
        self.lo, self.hi = list(lo), list(hi)

    @classmethod
    def of(cls, shapes):
        lo, hi = [math.inf] * 3, [-math.inf] * 3
        for s in shapes:
            b = s.optimalBoundingBox()
            for i, (a, z) in enumerate(((b.XMin, b.XMax), (b.YMin, b.YMax),
                                        (b.ZMin, b.ZMax))):
                lo[i], hi[i] = min(lo[i], a), max(hi[i], z)
        if lo[0] == math.inf:
            raise CouldNotMeasure("there is no solid to measure")
        return cls(lo, hi)

    def size(self, i):
        return self.hi[i] - self.lo[i]

    def centre(self):
        return vec(*[(a + b) / 2 for a, b in zip(self.lo, self.hi)])

    def diagonal(self):
        return math.sqrt(sum(self.size(i) ** 2 for i in range(3)))


def ray(solids, p0, d, length):
    """Stretches (t0, t1) of p0 + t*d, 0 <= t <= length, inside the solids."""
    p1 = p0 + d * length
    edge = Part.LineSegment(p0, p1).toShape()
    spans = []
    for s in solids:
        if not s.BoundBox.intersect(p0, d):
            continue
        for e in s.common(edge).Edges:
            a = (e.Vertexes[0].Point - p0).dot(d)
            b = (e.Vertexes[-1].Point - p0).dot(d)
            spans.append((min(a, b), max(a, b)))
    return merge_spans(spans)


#: Mesh tessellation of each solid, by id. The solids live as long as the job.
_MESHES = {}
MESH_DEFLECTION = 0.01


def _mesh(solid):
    """The solid's mesh and its facet normals (read once: `Facets` copies all)."""
    key = id(solid)
    if key not in _MESHES:
        m = Mesh.Mesh(solid.tessellate(MESH_DEFLECTION))
        _MESHES[key] = (solid, m, [f.Normal for f in m.Facets])
    return _MESHES[key][1], _MESHES[key][2]


def mesh_hits(solid, p0, d, length):
    """Where the line p0 + t*d meets the solid's mesh: sorted (t, normal).

    Two facets meeting on an edge report the same point; those collapse to
    one hit.
    """
    m, normals = _mesh(solid)
    hits = []
    for facet, point in m.foraminate(p0, d).items():
        t = (vec(*point) - p0).dot(d)
        if -1e-6 <= t <= length + 1e-6:
            hits.append((t, facet))
    hits.sort()
    out = []
    for t, facet in hits:
        if out and t - out[-1][0] < 1e-4:
            continue
        out.append((t, normals[facet]))
    return out


def fast_ray(solids, p0, d, length):
    """`ray` on the mesh: stretches inside the solids, approximately.

    For a scan only. Where the hits do not pair up (a ray along an edge),
    the exact ray answers instead.
    """
    spans = []
    for s in solids:
        if not s.BoundBox.intersect(p0, d):
            continue
        hits = mesh_hits(s, p0, d, length)
        if len(hits) % 2:
            spans += ray([s], p0, d, length)
            continue
        spans += [(hits[k][0], hits[k + 1][0]) for k in range(0, len(hits), 2)]
    return merge_spans(spans)


def inside(solids, p):
    return any(s.isInside(p, 1e-6, True) for s in solids)


def shared_volume(a_solids, b_solids):
    total = 0.0
    for a in a_solids:
        for b in b_solids:
            if a.isSame(b):
                continue
            if not a.BoundBox.intersect(b.BoundBox):
                continue
            total += a.common(b).Volume
    return total


def perpendiculars(d):
    """Two unit vectors square to *d* and to each other."""
    helper = vec(0, 0, 1) if abs(d.z) < 0.9 else vec(1, 0, 0)
    e1 = d.cross(helper)
    e1.normalize()
    e2 = d.cross(e1)
    e2.normalize()
    return e1, e2


def ray_grid(box, d, grid):
    """Start points and a length covering *box* with rays along *d*."""
    e1, e2 = perpendiculars(d)
    c = box.centre()
    corners = [vec(x, y, z) for x in (box.lo[0], box.hi[0])
               for y in (box.lo[1], box.hi[1]) for z in (box.lo[2], box.hi[2])]
    r1 = [(p - c).dot(e1) for p in corners]
    r2 = [(p - c).dot(e2) for p in corners]
    reach = box.diagonal() / 2 + 1.0
    # An irrational offset keeps the rays off the edges a grid would hit.
    off = 0.371 * grid
    out = []
    a = min(r1) + off
    while a < max(r1):
        b = min(r2) + off
        while b < max(r2):
            out.append(c + e1 * a + e2 * b - d * reach)
            b += grid
        a += grid
    return out, 2 * reach


def face_normal_square(solid, p, d):
    """Whether the surface at *p* (on *solid*) is within 30° of square to *d*."""
    info = solid.distToShape(Part.Vertex(p))[2][0]
    kind, index = info[0], info[1]
    if kind == "Face":
        faces = [solid.Faces[index]]
    elif kind == "Edge":
        faces = solid.ancestorsOfType(solid.Edges[index], Part.Face)
    else:
        faces = solid.ancestorsOfType(solid.Vertexes[index], Part.Face)
    for f in faces:
        try:
            u, v = f.Surface.parameter(p)
            if abs(f.normalAt(u, v).dot(d)) >= COS_SQUARE:
                return True
        except Exception:      # noqa: BLE001 — a face that will not say is not square
            continue
    return False


# ── the part ────────────────────────────────────────────────────────────────

def load_solids(path):
    try:
        shape = Part.read(str(path))
    except Exception as exc:   # noqa: BLE001
        raise CouldNotMeasure(f"could not read the STEP: {exc}")
    solids = [s for s in shape.Solids if s.Volume > 1e-6]
    if not solids:
        raise CouldNotMeasure("the STEP holds no solid")
    return solids


def frame_matrix(solids, spec):
    box = Box.of(solids)
    perm, signs = frame_permutation([box.size(i) for i in range(3)], spec)
    m = App.Matrix()
    rows = [[0.0] * 3 for _ in range(3)]
    for t in range(3):
        rows[t][perm[t]] = float(signs[t])
    (m.A11, m.A12, m.A13), (m.A21, m.A22, m.A23), (m.A31, m.A32, m.A33) = rows
    return m


def framed(solids, matrix):
    out = []
    for s in solids:
        c = s.copy()
        c.transformShape(matrix)
        out.append(c)
    return out


class Model:
    """The solids of one part, in the sheet's frame, and its named bodies."""

    def __init__(self, solids, sheet):
        self.solids = solids
        self.bodies = sheet.get("bodies") or {}
        self._holes = {}
        self._openings = {}

    def select(self, name):
        if name in (None, "all"):
            return list(self.solids)
        sel = self.bodies[name]
        rank = int(sel.get("rank", 1))
        # A tie (two bodies on the same plane, to a micron) goes to the larger
        # body: the plate, not the arm that lies level with it.
        key = {"volume": lambda s: -s.Volume,
               "zmax": lambda s: (-round(s.optimalBoundingBox().ZMax, 3),
                                  -s.Volume),
               "zmin": lambda s: (round(s.optimalBoundingBox().ZMin, 3),
                                  -s.Volume)}[sel["by"]]
        ordered = sorted(self.solids, key=key)
        if rank > len(ordered):
            raise CouldNotMeasure(
                f"body {name!r} is rank {rank} by {sel['by']}, and the part "
                f"has {len(ordered)} solid(s)")
        return [ordered[rank - 1]]

    def holes(self, name):
        if name not in self._holes:
            self._holes[name] = find_holes(self.select(name))
        return self._holes[name]

    def openings(self, name, face, grid, depth, clear_of=None):
        key = (name, face, grid, depth, clear_of)
        if key not in self._openings:
            body = self.select(name)
            others = ([s for s in self.solids if not any(s.isSame(b) for b in body)]
                      if clear_of == "all" else [])
            self._openings[key] = raster_openings(body, face, grid, depth, others)
        return self._openings[key]


# ── holes ───────────────────────────────────────────────────────────────────

def _canonical(axis):
    a = vec(axis.x, axis.y, axis.z)
    a.normalize()
    big = max(range(3), key=lambda i: abs(coord(a, i)))
    return a * -1 if coord(a, big) < 0 else a


def find_holes(solids):
    """Every round hole: concave cylinders round one axis covering >= 270°.

    A face is concave when material lies just outside its radius and none
    just inside, tested at the face's own middle point: a hollow standoff's
    outer wall is a boss, not a hole, though its axis is in air.
    Faces on one axis line that touch along it are one hole (a counterbore
    and its bore, or a bore split into two half-faces). Its diameter is the
    smallest radius that covers >= 270°.
    """
    holes = []
    for solid in solids:
        faces = []
        for f in solid.Faces:
            cyl = cylinder_of(f)
            if cyl is None:
                continue
            centre, orig, r, span_deg, (tv0, tv1) = cyl
            u0, u1, v0, v1 = f.ParameterRange
            pm = f.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
            foot = centre + orig * (pm - centre).dot(orig)
            radial = pm - foot
            if radial.Length < 1e-9:
                continue
            radial.normalize()
            eps = min(0.05, r * 0.25)
            if not (solid.isInside(pm + radial * eps, 1e-7, True)
                    and not solid.isInside(pm - radial * eps, 1e-7, True)):
                continue
            axis = _canonical(orig)
            q = centre - axis * centre.dot(axis)        # the line, nearest origin
            ts = [(centre + orig * v - q).dot(axis) for v in (tv0, tv1)]
            faces.append({"axis": axis, "q": q, "r": r,
                          "span": span_deg,
                          "t0": min(ts), "t1": max(ts)})
        lines = []
        for f in faces:
            for line in lines:
                g = line[0]
                if (abs(g["axis"].dot(f["axis"])) > math.cos(math.radians(0.5))
                        and (g["q"] - f["q"]).Length < SAME_LINE_MM):
                    line.append(f)
                    break
            else:
                lines.append([f])
        for line in lines:
            line.sort(key=lambda f: f["t0"])
            clusters = []
            for f in line:
                if clusters and f["t0"] <= clusters[-1][-1]["t1"] + 0.1:
                    clusters[-1].append(f)
                else:
                    clusters.append([f])
            for cl in clusters:
                cover = {}
                for f in cl:
                    key = round(f["r"], 3)
                    cover[key] = cover.get(key, 0.0) + f["span"]
                radii = [r for r, deg in cover.items() if deg >= HOLE_COVER_DEG - 1]
                if not radii:
                    continue
                axis, q = cl[0]["axis"], cl[0]["q"]
                t0 = min(f["t0"] for f in cl)
                t1 = max(f["t1"] for f in cl)
                lo, hi = q + axis * t0, q + axis * t1
                through = (not solid.isInside(q + axis * (t0 - 0.1), 1e-7, True)
                           and not solid.isInside(q + axis * (t1 + 0.1), 1e-7, True))
                holes.append({"solid": solid, "axis": axis,
                              "centre": q + axis * ((t0 + t1) / 2),
                              "ends": (lo, hi), "diameter": 2 * min(radii),
                              "depth": t1 - t0, "through": through})
    return holes


def is_flat(face):
    """Is *face* a plane, whatever its surface type says?

    `transformGeometry` (agents mirror with it) turns EVERY face into a
    BSplineSurface, planes included, and a test of the type name then finds no
    flat face at all on a mirrored plate. An exact `Plane` is read directly;
    any other surface is sampled: every normal parallel to the first, and every
    point on the plane through the first within 1e-4 of the face's size.
    """
    name = type(face.Surface).__name__
    if name == "Plane":
        return True
    if name in ("Cylinder", "Cone", "Sphere", "Toroid"):
        return False
    try:
        u0, u1, v0, v1 = face.ParameterRange
        grid = [(u0 + (u1 - u0) * i / 4, v0 + (v1 - v0) * j / 4)
                for i in range(5) for j in range(5)]
        pts = [face.valueAt(u, v) for u, v in grid]
        nrm = [face.normalAt(u, v) for u, v in grid]
    except Exception:
        return False
    n0, p0 = nrm[0], pts[0]
    size = max(face.BoundBox.DiagonalLength, 1e-6)
    return (all(n.dot(n0) > 0.99999 for n in nrm)
            and all(abs((p - p0).dot(n0)) <= 1e-4 * size + 1e-6 for p in pts))


def circle_of(edge):
    """An edge's circle as (centre, radius), or None.

    An exact `Circle` is read directly; a B-spline edge (what a mirrored
    circle becomes) is sampled: three points give the circle, and every sample
    must lie on it, and in its plane, within 0.2 % of the radius.
    """
    curve = edge.Curve
    if type(curve).__name__ == "Circle":
        return curve.Center, curve.Radius
    if type(curve).__name__ in ("Line", "Ellipse"):
        return None
    try:
        a, b = edge.FirstParameter, edge.LastParameter
        pts = [edge.valueAt(a + (b - a) * k / 12) for k in range(13)]
    except Exception:
        return None
    p, q, r = pts[0], pts[4], pts[8]
    pq, pr = q - p, r - p
    n = pq.cross(pr)
    if n.Length < 1e-9:
        return None
    centre = p + (n.cross(pq) * pr.dot(pr) + pr.cross(n) * pq.dot(pq)) * (1.0 / (2 * n.dot(n)))
    radius = (p - centre).Length
    unit = vec(n.x, n.y, n.z)
    unit.normalize()
    tol = 0.002 * radius + 1e-4
    if radius < 1e-6 or any(abs((x - centre).Length - radius) > tol
                            or abs((x - centre).dot(unit)) > tol for x in pts):
        return None
    return centre, radius


def cone_about(face, centre, axis):
    """The half angle in degrees of *face* as a cone about the line through
    *centre* along *axis*, or None when it is not one.

    An exact `Cone` is read directly (its axis must be parallel and its apex on
    the line). Any other surface (a B-spline, as a mirrored countersink is) is
    sampled: every normal at the same angle to the axis, and the distance from
    the line growing linearly along it, within 0.2 %.
    """
    surf = face.Surface
    if type(surf).__name__ == "Cone":
        ax = vec(surf.Axis.x, surf.Axis.y, surf.Axis.z)
        ax.normalize()
        if (abs(ax.dot(axis)) < math.cos(math.radians(PARALLEL_DEG))
                or distance_to_line(surf.Apex, centre, axis) > 0.05):
            return None
        return math.degrees(abs(surf.SemiAngle))
    if type(surf).__name__ in ("Plane", "Cylinder", "Sphere", "Toroid"):
        return None
    try:
        u0, u1, v0, v1 = face.ParameterRange
        grid = [(u0 + (u1 - u0) * i / 6, v0 + (v1 - v0) * j / 4)
                for i in range(7) for j in range(5)]
        pts = [face.valueAt(u, v) for u, v in grid]
        nrm = [face.normalAt(u, v) for u, v in grid]
    except Exception:
        return None
    sines = [abs(n.dot(axis)) for n in nrm]
    if not (0.05 < sines[0] < 0.995) or max(sines) - min(sines) > 0.002:
        return None
    ts = [(p - centre).dot(axis) for p in pts]
    rs = [distance_to_line(p, centre, axis) for p in pts]
    k = max(range(len(ts)), key=lambda i: ts[i])
    m = min(range(len(ts)), key=lambda i: ts[i])
    if ts[k] - ts[m] < 1e-6:
        return None
    slope = (rs[k] - rs[m]) / (ts[k] - ts[m])
    if any(abs(rs[m] + slope * (t - ts[m]) - r) > 0.002 * max(rs) + 1e-4
           for t, r in zip(ts, rs)):
        return None
    return math.degrees(math.atan(abs(slope)))


def cylinder_of(face):
    """A face's cylinder as (centre, unit axis, radius, angular span in degrees,
    (t0, t1) along the axis from the centre), or None.

    An exact `Cylinder` surface is read directly. Any other surface (a
    B-spline, as `transformGeometry` turns a mirrored cylinder into, exp2
    2026-11-26) is SAMPLED: normals give the axis, three points give the
    circle, and every sample must lie on it within 0.2 % of the radius, so a
    cylinder made any way is measured as the cylinder it is.
    """
    surf = face.Surface
    u0, u1, v0, v1 = face.ParameterRange
    if type(surf).__name__ == "Cylinder":
        axis = vec(surf.Axis.x, surf.Axis.y, surf.Axis.z)
        axis.normalize()
        c = surf.Center
        ts = (v0, v1)
        return (vec(c.x, c.y, c.z), axis, surf.Radius, math.degrees(u1 - u0), ts)
    if type(surf).__name__ in ("Plane", "Cone", "Sphere", "Toroid"):
        return None
    try:
        grid = [(u0 + (u1 - u0) * i / 6, v0 + (v1 - v0) * j / 4)
                for i in range(7) for j in range(5)]
        pts = [face.valueAt(u, v) for u, v in grid]
        nrm = [face.normalAt(u, v) for u, v in grid]
    except Exception:
        return None
    axis, best = None, 0.0
    for a in nrm[::3]:
        for b in nrm[1::3]:
            c = a.cross(b)
            if c.Length > best:
                best, axis = c.Length, c
    if axis is None or best < 0.05:
        return None
    axis.normalize()
    if any(abs(n.dot(axis)) > 0.01 for n in nrm):
        return None
    # The circle through three spread points, in the plane across the axis.
    def flat(p):
        return p - axis * p.dot(axis)
    # Points a third of the face apart round it (indices: i * 5 + j, i the
    # step across u): the ends coincide on a full-circle face.
    a, b, c = flat(pts[0 * 5 + 2]), flat(pts[2 * 5 + 2]), flat(pts[4 * 5 + 2])
    ab, ac = b - a, c - a
    n = ab.cross(ac)
    if n.Length < 1e-9:
        return None
    centre = a + (n.cross(ab) * ac.dot(ac) + ac.cross(n) * ab.dot(ab)) * (1.0 / (2 * n.dot(n)))
    r = (a - centre).Length
    if r < 1e-6 or any(abs((flat(p) - centre).Length - r) > 0.002 * r + 1e-4 for p in pts):
        return None
    ref = a - centre
    ref.normalize()
    side = axis.cross(ref)
    angs = sorted(math.degrees(math.atan2((flat(p) - centre).dot(side),
                                          (flat(p) - centre).dot(ref))) % 360 for p in pts)
    gaps = [angs[i + 1] - angs[i] for i in range(len(angs) - 1)] + [angs[0] + 360 - angs[-1]]
    span = 360 - max(gaps)
    # Samples miss up to one step of the span at each end: add it back.
    span = min(360.0, span * 7 / 6)
    ts = [p.dot(axis) for p in pts]
    base = centre.dot(axis)
    return (centre, axis, r, span, (min(ts) - base, max(ts) - base))


def parallel_to(v, axis_name):
    return abs(coord(v, AXIS_INDEX[axis_name])) >= math.cos(
        math.radians(PARALLEL_DEG))


def distance_to_line(p, point, axis):
    d = p - point
    return (d - axis * d.dot(axis)).Length


def main_cylinder(solids, convex=True):
    """The largest-area cylindrical face that is a boss (or a hole)."""
    best = None
    for solid in solids:
        for f in solid.Faces:
            cyl = cylinder_of(f)
            if cyl is None:
                continue
            centre, axis, radius, _, _ = cyl
            u0, u1, v0, v1 = f.ParameterRange
            pm = f.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
            foot = centre + axis * (pm - centre).dot(axis)
            radial = pm - foot
            if radial.Length < 1e-9:
                continue
            radial.normalize()
            eps = min(0.05, radius * 0.25)
            boss = solid.isInside(pm - radial * eps, 1e-7, True)
            if boss != convex:
                continue
            if best is None or f.Area > best[0]:
                best = (f.Area, {"axis": _canonical(axis),
                                 "point": vec(centre.x, centre.y, centre.z),
                                 "radius": radius})
    if best is None:
        raise CouldNotMeasure("the body has no cylindrical "
                              + ("boss" if convex else "bore"))
    return best[1]


# ── openings ────────────────────────────────────────────────────────────────

def face_axes(face):
    """(normal axis, outward sign, u axis, v axis) of a face name like '-Y'."""
    n = AXIS_INDEX[face[1]]
    sign = 1 if face[0] == "+" else -1
    u, v = [i for i in range(3) if i != n]
    return n, sign, u, v


def _face_ray(solids, box, face, u_val, v_val, depth, exact=False):
    n, sign, u, v = face_axes(face)
    outer = box.hi[n] if sign > 0 else box.lo[n]
    p = [0.0, 0.0, 0.0]
    p[n], p[u], p[v] = outer + sign * 1.0, u_val, v_val
    cast = ray if exact else fast_ray
    return cast(solids, vec(*p), axis_vec(n, -sign), depth + 1.0)


def raster_openings(solids, face, grid, depth, others=()):
    """Through-openings on a face, from rays along its inward normal.

    A cell is open when its ray meets no material within *depth* of the
    outer face. Open cells are joined into regions. A region touching the
    grid's side borders, or its bottom, is the air beside a rounded corner
    or under a step, not an opening. A notch running up to the top edge of a
    vertical face (a case whose lid is separate) is kept.

    *others* are solids that are not the body but block a ray all the same
    (the arm lying over a strap slot): the face and the cells are the body's,
    the rays meet the body's material and theirs.
    """
    box = Box.of(solids)
    solids = list(solids) + list(others)
    n, sign, u, v = face_axes(face)
    # Off the cells' exact middles, so no ray runs along a mesh edge.
    us = [box.lo[u] + grid * (k + 0.5) + 0.0137
          for k in range(int(box.size(u) / grid))]
    vs = [box.lo[v] + grid * (k + 0.5) + 0.0137
          for k in range(int(box.size(v) / grid))]
    if not us or not vs:
        raise CouldNotMeasure(f"the {face} face is smaller than one cell")
    cells = [[not _face_ray(solids, box, face, a, b, depth) for b in vs]
             for a in us]
    vertical = n != 2

    def keep(region):
        for i, j in region:
            if i in (0, len(us) - 1) or j == 0:
                return False
            if j == len(vs) - 1 and not vertical:
                return False
        return True

    out = []
    for region in components(cells, keep):
        u0, u1, v0, v1 = _refine(solids, box, face, region, us, vs, depth)
        out.append({"u": [u0, u1], "v": [v0, v1],
                    "centre": [(u0 + u1) / 2, (v0 + v1) / 2],
                    "size": [u1 - u0, v1 - v0],
                    "area": len(region) * grid * grid,
                    "cells": [(us[i], vs[j]) for i, j in region]})
    return {"face": face, "box": box, "openings": out, "grid": grid}


def _refine(solids, box, face, region, us, vs, depth):
    """An opening's edges to 0.02 mm, bisected along its middle row and column.

    The 1 mm raster alone places an edge to half a cell, and a centre to the
    same, which is coarser than the 0.5 mm position tolerance a port item
    asks for. Returns (u0, u1, v0, v1).
    """
    n, sign, u_axis, v_axis = face_axes(face)
    cells = set(region)
    cols = sorted({i for i, _ in region})
    ci = cols[len(cols) // 2]
    rows = sorted(j for i, j in region if i == ci)
    cj = rows[len(rows) // 2]

    def edge(along_u, step):
        line, axis = (us, u_axis) if along_u else (vs, v_axis)
        i, j = ci, cj
        while True:
            ni, nj = (i + step, j) if along_u else (i, j + step)
            if (ni, nj) not in cells:
                break
            i, j = ni, nj
        k = i if along_u else j
        if not 0 <= k + step < len(line):     # it runs off the face
            return box.lo[axis] if step < 0 else box.hi[axis]
        open_at, shut_at = line[k], line[k + step]
        for _ in range(7):
            mid = (open_at + shut_at) / 2
            at = (mid, vs[cj]) if along_u else (us[ci], mid)
            if _face_ray(solids, box, face, at[0], at[1], depth, exact=True):
                shut_at = mid
            else:
                open_at = mid
        return (open_at + shut_at) / 2

    return edge(True, -1), edge(True, 1), edge(False, -1), edge(False, 1)


def rect_open(solids, box, face, centre, size, depth):
    """Whether a rectangle on *face* is open through *depth* (it admits a plug).

    Tried as a solid: the plug's prism from outside the face to *depth* in,
    shrunk 0.05 mm all round, must share no volume with the part.
    """
    n, sign, u, v = face_axes(face)
    outer = box.hi[n] if sign > 0 else box.lo[n]
    lo, hi = [0.0] * 3, [0.0] * 3
    lo[u], hi[u] = centre[0] - size[0] / 2 + 0.05, centre[0] + size[0] / 2 - 0.05
    lo[v], hi[v] = centre[1] - size[1] / 2 + 0.05, centre[1] + size[1] / 2 - 0.05
    a, b = outer + sign * 1.0, outer - sign * depth
    lo[n], hi[n] = min(a, b), max(a, b)
    plug = Part.makeBox(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], vec(*lo))
    for s in solids:
        if not s.BoundBox.intersect(plug.BoundBox):
            continue
        c = s.common(plug)
        if c.Solids and c.Volume > TOUCH_MM3:
            m = c.optimalBoundingBox().Center
            return False, (round(coord(m, u), 2), round(coord(m, v), 2))
    return True, None


# ── references ──────────────────────────────────────────────────────────────

class Placed:
    """A reference box placed in the part: its pose and its solid."""

    def __init__(self, dims, theta, flip, centre, radius):
        self.dims, self.theta, self.flip = list(dims), theta, flip
        self.centre = centre
        b = Part.makeBox(*dims)
        if radius:
            vertical = [e for e in b.Edges
                        if abs((e.Vertexes[1].Point - e.Vertexes[0].Point).z)
                        > 1e-6]
            b = b.makeFillet(radius, vertical)
        b.translate(vec(-dims[0] / 2, -dims[1] / 2, -dims[2] / 2))
        if flip:
            b.rotate(vec(0, 0, 0), vec(1, 0, 0), 180)
        b.rotate(vec(0, 0, 0), vec(0, 0, 1), theta)
        b.translate(centre)
        self.shape = b

    def rotate_vec(self, p):
        x, y, z = p
        if self.flip:
            y, z = -y, -z
        c, s = math.cos(math.radians(self.theta)), math.sin(math.radians(self.theta))
        return vec(x * c - y * s, x * s + y * c, z)

    def to_part(self, p_ref):
        """A point in the reference's own frame (from its min corner)."""
        q = [p_ref[i] - self.dims[i] / 2 for i in range(3)]
        return self.centre + self.rotate_vec(q)

    def side_face(self, side):
        """The part-frame face name a side of the reference faces."""
        d = [0.0, 0.0, 0.0]
        d[AXIS_INDEX[side[1]]] = 1.0 if side[0] == "+" else -1.0
        w = self.rotate_vec(d)
        i = max(range(3), key=lambda k: abs(coord(w, k)))
        return ("+" if coord(w, i) > 0 else "-") + AXIS_NAME[i]

    def box(self):
        return Box.of([self.shape])

    def describe(self):
        return {"centre_mm": [round(self.centre.x, 2), round(self.centre.y, 2),
                              round(self.centre.z, 2)],
                "turned_deg": self.theta, "flipped": self.flip}


def side_gap(placed, against, face):
    """Distance from one side of a placed reference to the material beyond.

    Measured from the reference's own flat face on that side, pushed out as a
    prism: a phone's rounded corners sit inside its bounding box, and a slab
    cut from the box would meet the case's rounded inner corners and read a
    gap of nothing. inf when nothing lies beyond.
    """
    n, sign, u, v = face_axes(face)
    d = axis_vec(n, sign)
    pb = placed.box()
    plane = pb.hi[n] if sign > 0 else pb.lo[n]
    flats = [f for f in placed.shape.Faces
             if is_flat(f)
             and abs(coord(f.CenterOfMass, n) - plane) < 1e-6]
    if not flats:
        raise CouldNotMeasure(f"the reference has no flat {face} side")
    side = max(flats, key=lambda f: f.Area).copy()
    side.scale(1.0 - 1e-4, side.CenterOfMass)       # off the side edges
    prism = side.extrude(d * 2000.0)
    best = math.inf
    for s in against:
        if not s.BoundBox.intersect(prism.BoundBox):
            continue
        c = s.common(prism)
        if not c.Solids:
            if c.Faces:            # face to face: touching, a gap of 0
                best = 0.0
            continue
        cb = c.optimalBoundingBox()
        near = (cb.XMin, cb.YMin, cb.ZMin)[n] if sign > 0 else (cb.XMax, cb.YMax, cb.ZMax)[n]
        gap = near - plane if sign > 0 else plane - near
        best = min(best, max(0.0, gap))
    return best


def cavity_point(solids, box):
    """A point inside the cavity, and whether the cavity is open on top."""
    c = box.centre()
    for i in (0, 1):
        p0 = with_coord(c, i, box.lo[i] - 1.0)
        spans = ray(solids, p0, axis_vec(i), box.size(i) + 2.0)
        gaps = [(spans[k][1], spans[k + 1][0]) for k in range(len(spans) - 1)]
        if gaps:
            a, b = max(gaps, key=lambda g: g[1] - g[0])
            c = with_coord(c, i, box.lo[i] - 1.0 + (a + b) / 2)
    p0 = with_coord(c, 2, box.lo[2] - 1.0)
    spans = ray(solids, p0, axis_vec(2), box.size(2) + 2.0)
    if not spans:
        raise CouldNotMeasure("no floor under the cavity's centre")
    gaps = [(spans[k][1], spans[k + 1][0]) for k in range(len(spans) - 1)]
    if gaps:
        a, b = max(gaps, key=lambda g: g[1] - g[0])
        return with_coord(c, 2, box.lo[2] - 1.0 + (a + b) / 2), False
    return with_coord(c, 2, box.lo[2] - 1.0 + spans[-1][1]), True


def cavity_height(solids, box, w):
    """The middle of the cavity's height under a footprint's edges, or None.

    Read with vertical rays just inside the footprint's edges and corners:
    a phone case's lip covers only the edges, so a ray at the centre sees an
    open top while the edges see floor and lip. The tightest stretch of air
    is the cavity. Starting there keeps a centred reference from beginning
    inside the lip, where every gap reads zero and nothing can move it.
    """
    lows, highs = [], []
    xs = (w.lo[0] + 1.0, (w.lo[0] + w.hi[0]) / 2, w.hi[0] - 1.0)
    ys = (w.lo[1] + 1.0, (w.lo[1] + w.hi[1]) / 2, w.hi[1] - 1.0)
    for x in xs:
        for y in ys:
            p0 = vec(x + 0.0137, y + 0.0137, box.lo[2] - 1.0)
            spans = ray(solids, p0, vec(0, 0, 1), box.size(2) + 2.0)
            gaps = [(spans[k][1], spans[k + 1][0]) for k in range(len(spans) - 1)]
            if gaps:
                a, b = max(gaps, key=lambda g: g[1] - g[0])
                lows.append(a)
                highs.append(b)
    if not lows or min(highs) <= max(lows):
        return None
    return box.lo[2] - 1.0 + (max(lows) + min(highs)) / 2


def rest_height(placed, solids):
    """Lower a placed box onto whatever lies under its footprint."""
    b = placed.box()
    # The box's own outline (rounded, if it is) extruded from under the part
    # to its top: whatever of the part lies inside that is what it rests on.
    prism_lo = Box.of(solids).lo[2] - 1.0
    bottoms = [f for f in placed.shape.Faces
               if is_flat(f)
               and abs(f.CenterOfMass.z - b.lo[2]) < 1e-6]
    if not bottoms:
        raise CouldNotMeasure("the reference has no flat underside")
    base = bottoms[0].copy()
    base.translate(vec(0, 0, prism_lo - b.lo[2]))
    tall = base.extrude(vec(0, 0, b.hi[2] - prism_lo))
    top = -math.inf
    for s in solids:
        if not s.BoundBox.intersect(tall.BoundBox):
            continue
        c = s.common(tall)
        if c.Solids and c.Volume > 1e-9:
            top = max(top, c.optimalBoundingBox().ZMax)
    return top


def place_ref(ref, model, theta, flip, notes):
    """Place one reference in one orientation, or None with a reason noted.

    An open-topped cavity is tried first by lowering the reference in, as
    gravity would. When that leaves it resting on something over the cavity
    (a phone case's lip), it is tried again centred between floor and lip.
    """
    solids = model.select(ref.get("in", "all"))
    box = Box.of(solids)
    start, open_top = cavity_point(solids, box)
    if open_top:
        tried = []
        placed = _place(ref, model, theta, flip, tried, solids, box, start, True)
        if placed is not None:
            return placed
        middle = with_coord(start, 2, (start.z + box.hi[2]) / 2)
        placed = _place(ref, model, theta, flip, tried, solids, box, middle,
                        False)
        if placed is None:
            notes += tried
        return placed
    return _place(ref, model, theta, flip, notes, solids, box, start, False)


def _place(ref, model, theta, flip, notes, solids, box, start, open_top):
    dims = list(ref["box_mm"])
    if ref.get("register"):
        reg = ref["register"]
        lo, hi = reg["diameter_mm"]
        holes = [h for h in model.holes(ref.get("in", "all"))
                 if parallel_to(h["axis"], "Z") and lo <= h["diameter"] <= hi]
        if len(holes) < 2:
            notes.append(f"found {len(holes)} vertical hole(s) of "
                         f"{lo}-{hi} mm to register on")
            return None
        probe = Placed(dims, theta, flip, vec(0, 0, 0), 0)
        ref_pts = [probe.to_part((x, y, 0)) for x, y in reg["holes_at_mm"]]
        (tx, ty), residuals = solve_translation(
            [(p.x, p.y) for p in ref_pts],
            [(h["centre"].x, h["centre"].y) for h in holes])
        start = vec(tx, ty, start.z)
    w = Placed(dims, theta, flip, start, 0).box()
    if open_top:
        start = vec(start.x, start.y, box.hi[2] + 1.0 + (w.hi[2] - w.lo[2]) / 2)
    else:
        z = cavity_height(solids, box, w)
        if z is not None:
            start = with_coord(start, 2, z)
    placed = Placed(dims, theta, flip, start, ref.get("corner_radius_mm", 0))

    def settle(p):
        if not open_top:
            return p
        top = rest_height(p, solids)
        if top == -math.inf:
            notes.append("nothing under the reference to rest on")
            return None
        pb = p.box()
        c = p.centre + vec(0, 0, top - pb.lo[2])
        return Placed(dims, theta, flip, c, ref.get("corner_radius_mm", 0))

    axes = [] if ref.get("register") else [0, 1]
    if not open_top:
        axes.append(2)
    placed = settle(placed)
    for _ in range(3):
        if placed is None:
            return None
        moved = False
        for i in axes:
            g_lo = side_gap(placed, solids, "-" + AXIS_NAME[i])
            g_hi = side_gap(placed, solids, "+" + AXIS_NAME[i])
            if math.isfinite(g_lo) and math.isfinite(g_hi):
                shift = (g_hi - g_lo) / 2
                if abs(shift) > 1e-3:
                    placed = Placed(dims, theta, flip,
                                    placed.centre + axis_vec(i, shift),
                                    ref.get("corner_radius_mm", 0))
                    moved = True
        if open_top:
            lifted = Placed(dims, theta, flip,
                            with_coord(placed.centre, 2, start.z),
                            ref.get("corner_radius_mm", 0))
            placed = settle(lifted)
        if not moved:
            break
    if placed is None:
        return None
    pb = placed.box()
    if open_top and pb.lo[2] >= box.hi[2] - 0.01:
        notes.append("comes to rest on top of the walls, not inside them")
        return None
    overlap = shared_volume([placed.shape], solids)
    if overlap > TOUCH_MM3:
        notes.append(f"intersects the part by {overlap:.1f} mm³ wherever it "
                     f"is placed")
        return None
    return placed


def place_candidates(ref, model):
    """Every orientation the reference can be placed in: [(placed, notes)]."""
    out, notes = [], []
    flips = [False, True] if ref.get("flip") else [False]
    for flip in flips:
        for theta in (0, 90, 180, 270):
            n = []
            p = place_ref(ref, model, theta, flip, n)
            if p is not None:
                out.append(p)
            else:
                notes += [f"turned {theta}°{' flipped' if flip else ''}: {x}"
                          for x in n]
    return out, notes


# ── the measurements ────────────────────────────────────────────────────────

def _result(passed, measured, why=""):
    return {"result": "pass" if passed else "fail", "measured": measured,
            "why": why}


def _count_ok(item, n):
    if "equals" in item and n != item["equals"]:
        return False, f"{n}, not {item['equals']}"
    if "min" in item and n < item["min"]:
        return False, f"{n}, fewer than {item['min']}"
    if "max" in item and n > item["max"]:
        return False, f"{n}, more than {item['max']}"
    return True, ""


def _tols(item):
    t = item["tol_mm"]
    return list(t) if isinstance(t, list) else [t, t, t]


def m_size_extent(item, ctx):
    solids = ctx.model.select(item.get("body", "all"))
    if item.get("by", "bbox") == "faces":
        # The OUTERMOST large flat face each way. "Largest" alone picked a
        # shelled box's inner wall (larger than its outer face once the outer
        # corners are rounded) and read a 60 mm box as 2 mm (pilot run,
        # 2026-11-26). A face counts as large at a quarter of the largest
        # facing that way, which still leaves out a knuckle's or boss's end.
        ext = []
        for i in range(3):
            pos, neg = [], []
            for s in solids:
                for f in s.Faces:
                    if not is_flat(f):
                        continue
                    nrm = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
                    c = coord(nrm, i)
                    at = coord(f.CenterOfMass, i)
                    if c > 0.999:
                        pos.append((f.Area, at))
                    if c < -0.999:
                        neg.append((f.Area, at))
            if not pos or not neg:
                raise CouldNotMeasure(f"no flat outer face facing ±{AXIS_NAME[i]}")
            big_p, big_n = max(a for a, _ in pos), max(a for a, _ in neg)
            top = max(at for a, at in pos if a >= 0.25 * big_p)
            bottom = min(at for a, at in neg if a >= 0.25 * big_n)
            ext.append(top - bottom)
    else:
        box = Box.of(solids)
        ext = [box.size(i) for i in range(3)]
    tol = _tols(item)
    off = [e - m for e, m in zip(ext, item["mm"])]
    bad = [f"{AXIS_NAME[i]} {ext[i]:.2f} (wanted {item['mm'][i]} ± {tol[i]})"
           for i in range(3) if abs(off[i]) > tol[i] + 1e-9]
    return _result(not bad, {"mm": [round(e, 3) for e in ext]},
                   "; ".join(bad))


def m_size_hole(item, ctx):
    ranges = item["diameter_mm"]
    if "at_mm" in item:
        placed = ctx.ref(item.get("ref"))
        ref = ctx.sheet["refs"][item["ref"]]
        holes = ctx.model.holes(ref.get("in", "all"))
        found, bad = [], []
        for x, y in item["at_mm"]:
            p = placed.to_part((x, y, 0))
            near = [h for h in holes if parallel_to(h["axis"], "Z")]
            near = sorted(near, key=lambda h: distance_to_line(p, h["centre"], h["axis"]))
            if not near or distance_to_line(p, near[0]["centre"], near[0]["axis"]) > item.get("tol_mm", 1.0):
                bad.append(f"no hole at ({x}, {y})")
                found.append(None)
                continue
            d = near[0]["diameter"]
            found.append(round(d, 3))
            if not any(lo <= d <= hi for lo, hi in ranges):
                bad.append(f"the hole at ({x}, {y}) is {d:.2f} mm")
        return _result(not bad, {"diameters_mm": found}, "; ".join(bad))
    holes = ctx.model.holes(item.get("body", "all"))
    if "axis" in item:
        holes = [h for h in holes if parallel_to(h["axis"], item["axis"])]
    if not holes:
        return _result(False, {"diameters_mm": []}, "no round holes")
    ds = [round(h["diameter"], 3) for h in holes]
    bad = [d for d in ds if not any(lo <= d <= hi for lo, hi in ranges)]
    return _result(not bad, {"diameters_mm": ds},
                   f"out of range: {bad}" if bad else "")


def m_count_bodies(item, ctx):
    floor = item.get("min_volume_mm3", 1.0)
    vols = sorted((round(s.Volume, 1) for s in ctx.model.solids
                   if s.Volume >= floor), reverse=True)
    ok, why = _count_ok(item, len(vols))
    return _result(ok, {"count": len(vols), "volumes_mm3": vols}, why)


def m_count_holes(item, ctx):
    holes = ctx.model.holes(item.get("body", "all"))
    if "axis" in item:
        holes = [h for h in holes if parallel_to(h["axis"], item["axis"])]
    if "diameter_mm" in item:
        lo, hi = item["diameter_mm"]
        holes = [h for h in holes if lo <= h["diameter"] <= hi]
    if item.get("through"):
        holes = [h for h in holes if h["through"]]
    ok, why = _count_ok(item, len(holes))
    return _result(ok, {"count": len(holes),
                        "diameters_mm": sorted(round(h["diameter"], 3)
                                               for h in holes)}, why)


def _faces_for(face):
    return [face] if face in ("+X", "-X", "+Y", "-Y", "+Z", "-Z") else \
        ["+" + face, "-" + face]


def m_count_openings(item, ctx):
    grid, depth = item.get("grid_mm", 1.0), item.get("depth_mm", 5.0)
    min_w, min_h = item.get("min_mm", [0.0, 0.0])
    tried = {}
    for face in _faces_for(item["face"]):
        found = ctx.model.openings(item.get("body", "all"), face, grid, depth,
                                   item.get("clear_of"))
        # "At least 16 x 3 mm" says nothing of which way the slot runs, so
        # sizes are compared longer side to longer side. Compared in the face's
        # own axis order, a 4 x 20 mm slot along Y failed it (exp1 and exp2,
        # 2026-11-26: every strap slot cut along Y read as no opening).
        lo, hi = sorted((min_w, min_h))
        ops = [o for o in found["openings"]
               if max(o["size"]) >= hi and min(o["size"]) >= lo]
        ok, why = _count_ok(item, len(ops))
        tried[face] = {"count": len(ops),
                       "sizes_mm": [[round(x, 1) for x in o["size"]] for o in ops]}
        if ok:
            return _result(True, {"face": face, **tried[face]})
    return _result(False, tried, "; ".join(
        f"{f}: {t['count']} opening(s)" for f, t in tried.items()))


def _port_uv(placed, port, face):
    n, sign, u, v = face_axes(face)
    p = placed.to_part(port["at_mm"])
    return [coord(p, u), coord(p, v)]


def _port_size(placed, port, face):
    """admits_mm [w, h] as (u, v) sizes on a part face."""
    w, h = port["admits_mm"]
    n, sign, u, v = face_axes(face)
    if n != 2:
        return [w, h]
    # A horizontal face: w runs along the reference's x.
    along = placed.rotate_vec((1.0, 0.0, 0.0))
    return [w, h] if abs(coord(along, u)) >= abs(coord(along, v)) else [h, w]


def _check_port(item, ctx, placed, port, body, allow_bump=False):
    face = placed.side_face(port["side"])
    grid, depth = item.get("grid_mm", 1.0), item.get("depth_mm", 5.0)
    found = ctx.model.openings(body, face, grid, depth)
    target = _port_uv(placed, port, face)
    rec = {"name": port["name"], "face": face,
           "port_at_mm": [round(x, 2) for x in target]}
    why = ""
    ok = False
    if found["openings"]:
        best = min(found["openings"], key=lambda o: math.hypot(
            o["centre"][0] - target[0], o["centre"][1] - target[1]))
        off = math.hypot(best["centre"][0] - target[0],
                         best["centre"][1] - target[1])
        rec.update(opening_at_mm=[round(x, 2) for x in best["centre"]],
                   opening_mm=[round(x, 2) for x in best["size"]],
                   off_mm=round(off, 2))
        ok = off <= item["tol_mm"] + 1e-9
        if not ok:
            why = f"{port['name']}: nearest opening is {off:.2f} mm off"
        if ok and "admits_mm" in port:
            size = _port_size(placed, port, face)
            fits, blocked = rect_open(ctx.model.select(body), found["box"],
                                      face, target, size, depth)
            rec["admits"] = fits
            if not fits:
                ok = False
                why = (f"{port['name']}: a {port['admits_mm'][0]} x "
                       f"{port['admits_mm'][1]} mm plug is blocked at {blocked}")
    else:
        why = f"{port['name']}: no opening on {face}"
    if not ok and allow_bump:
        solids = ctx.model.select(body)
        box = found["box"]
        at = _face_ray(solids, box, face, target[0], target[1], 50.0)
        ring = []
        for k in range(8):
            a = math.radians(45 * k)
            s = _face_ray(solids, box, face, target[0] + 4 * math.cos(a),
                          target[1] + 4 * math.sin(a), 50.0)
            if s:
                ring.append(s[0][0])
        if at and ring:
            ring.sort()
            raised = ring[len(ring) // 2] - at[0][0]
            rec["raised_mm"] = round(raised, 2)
            if raised >= item.get("bump_mm", 0.3):
                ok, why = True, ""
    return ok, rec, why


def _ports(item, ctx, allow_bump):
    placed = ctx.ref(item["ref"])
    body = ctx.sheet["refs"][item["ref"]].get("in", "all")
    recs, bad = [], []
    for port in item["ports"]:
        ok, rec, why = _check_port(item, ctx, placed, port, body, allow_bump)
        recs.append(rec)
        if not ok:
            bad.append(why)
    return _result(not bad, {"ports": recs}, "; ".join(bad))


def m_position_opening(item, ctx):
    return _ports(item, ctx, False)


def m_position_opening_or_bump(item, ctx):
    return _ports(item, ctx, True)


def m_position_open_area(item, ctx):
    placed = ctx.ref(item["ref"])
    face = placed.side_face(item["side"])
    grid, depth = item.get("grid_mm", 1.0), item.get("depth_mm", 5.0)
    found = ctx.model.openings(item["body"], face, grid, depth)
    n, sign, u, v = face_axes(face)
    x0, y0, x1, y1 = item["region_mm"]
    corners = [placed.to_part((x, y, 0)) for x in (x0, x1) for y in (y0, y1)]
    ulo = min(coord(c, u) for c in corners)
    uhi = max(coord(c, u) for c in corners)
    vlo = min(coord(c, v) for c in corners)
    vhi = max(coord(c, v) for c in corners)
    cells = sum(1 for o in found["openings"] for a, b in o["cells"]
                if ulo <= a <= uhi and vlo <= b <= vhi)
    area = cells * grid * grid
    return _result(area >= item["min_area_mm2"],
                   {"open_area_mm2": round(area, 1), "face": face},
                   "" if area >= item["min_area_mm2"] else
                   f"{area:.0f} mm² open over the region, wanted "
                   f"{item['min_area_mm2']}")


def m_position_hole(item, ctx):
    placed = ctx.ref(item["ref"])
    ref = ctx.sheet["refs"][item["ref"]]
    holes = [h for h in ctx.model.holes(ref.get("in", "all"))
             if parallel_to(h["axis"], "Z")]
    if "diameter_mm" in item:
        lo, hi = item["diameter_mm"]
        holes = [h for h in holes if lo <= h["diameter"] <= hi]
    offs, bad = [], []
    for x, y in item["at_mm"]:
        p = placed.to_part((x, y, 0))
        if not holes:
            offs.append(None)
            bad.append(f"no hole for ({x}, {y})")
            continue
        off = min(distance_to_line(p, h["centre"], h["axis"]) for h in holes)
        offs.append(round(off, 3))
        if off > item["tol_mm"] + 1e-9:
            bad.append(f"({x}, {y}): nearest hole {off:.2f} mm away")
    return _result(not bad, {"off_mm": offs}, "; ".join(bad))


def m_position_axis(item, ctx):
    cyl = main_cylinder(ctx.model.select(item["body"]), convex=True)
    axis = cyl["axis"]
    measured = {"axis": [round(axis.x, 4), round(axis.y, 4), round(axis.z, 4)]}
    if not parallel_to(axis, item["parallel_to"]):
        return _result(False, measured, f"the axis is not along {item['parallel_to']}")
    if "near_edge_mm" in item:
        box = Box.of(ctx.model.select(item.get("of_body", "all")))
        n = AXIS_INDEX[item["parallel_to"]]
        a, b = [i for i in range(3) if i != n]
        pa, pb = coord(cyl["point"], a), coord(cyl["point"], b)
        best = min(math.hypot(pa - ea, pb - eb)
                   for ea in (box.lo[a], box.hi[a]) for eb in (box.lo[b], box.hi[b]))
        measured["edge_mm"] = round(best, 2)
        if best > item["near_edge_mm"]:
            return _result(False, measured,
                           f"the axis is {best:.1f} mm from the nearest edge")
    return _result(True, measured)


def m_clearance_ref(item, ctx):
    name = item["ref"]
    placed = ctx.ref(name, required=False)
    if placed is None:
        return _result(False, {}, f"{name} cannot be placed: "
                       + "; ".join(ctx.ref_notes.get(name, [])))
    ref = ctx.sheet["refs"][name]
    against = ctx.model.select(item.get("against", ref.get("in", "all")))
    measured = {"placed": placed.describe(), "gaps_mm": {}}
    bad = []
    overlap = shared_volume([placed.shape], against)
    if overlap > TOUCH_MM3:
        bad.append(f"it intersects by {overlap:.1f} mm³")
    for face, rng in (item.get("gap_mm") or {}).items():
        gap = side_gap(placed, against, face)
        measured["gaps_mm"][face] = None if math.isinf(gap) else round(gap, 3)
        if math.isinf(gap):
            if rng[1] is not None:
                bad.append(f"{face}: open, nothing to clear")
        elif not in_range(gap, rng):
            bad.append(f"{face}: {gap:.2f} mm, wanted {rng}")
    keep = item.get("retains")
    if keep:
        frac = _retained(placed, against, keep)
        measured["retained"] = frac
        short = {e: f for e, f in frac.items() if f < keep["min_fraction"]}
        if short:
            bad.append(f"nothing retains it over {sorted(short)}")
    return _result(not bad, measured, "; ".join(bad))


def _retained(placed, against, keep):
    """Share of each edge of a face with material over it, inset."""
    face = keep["side"]
    n, sign, u, v = face_axes(face)
    pb = placed.box()
    plane = pb.hi[n] if sign > 0 else pb.lo[n]
    inset = keep["inset_mm"]
    out = {}
    for edge, (axis, at) in {"u-": (v, pb.lo[u] + inset),
                             "u+": (v, pb.hi[u] - inset),
                             "v-": (u, pb.lo[v] + inset),
                             "v+": (u, pb.hi[v] - inset)}.items():
        fixed = u if edge[0] == "u" else v
        lo, hi = pb.lo[axis], pb.hi[axis]
        samples = [lo + (hi - lo) * (0.1 + 0.8 * k / 19) for k in range(20)]
        hit = 0
        for s in samples:
            p = [0.0, 0.0, 0.0]
            p[n], p[fixed], p[axis] = plane, at, s
            if fast_ray(against, vec(*p), axis_vec(n, sign), 5.0):
                hit += 1
        out[edge] = round(hit / len(samples), 2)
    return out


def m_clearance_edge_distance(item, ctx):
    holes = ctx.model.holes(item.get("body", "all"))
    if "diameter_mm" in item:
        lo, hi = item["diameter_mm"]
        holes = [h for h in holes if lo <= h["diameter"] <= hi]
    if not holes:
        return _result(False, {}, "no holes")
    worst, where = math.inf, None
    for h in holes:
        solid, axis = h["solid"], h["axis"]
        for f in solid.Faces:
            if not is_flat(f):
                continue
            nrm = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
            if abs(nrm.dot(axis)) < 0.999:
                continue
            circles = [(e, circle_of(e)) for e in f.Edges]
            rims = [c for e, c in circles if c is not None
                    and distance_to_line(c[0], h["centre"], axis) < 0.05]
            if not rims:
                continue
            rim_c, rim_r = max(rims, key=lambda c: c[1])
            centre = Part.Vertex(rim_c)
            for e, c in circles:
                if e.isClosed() and c is not None:
                    continue
                d = e.distToShape(centre)[0] - rim_r
                if d < worst:
                    worst = d
                    where = [round(x, 2) for x in (rim_c.x, rim_c.y, rim_c.z)]
    if not math.isfinite(worst):
        raise CouldNotMeasure("no flat face round any hole")
    return _result(worst >= item["min_mm"] - 1e-9,
                   {"min_mm": round(worst, 2), "at_mm": where},
                   "" if worst >= item["min_mm"] - 1e-9 else
                   f"a hole rim is {worst:.2f} mm from an edge")


def _directions(axes):
    out = [axis_vec(AXIS_INDEX[a]) for a in axes]
    if "X" in axes and "Y" in axes:
        r = 1 / math.sqrt(2)
        out += [vec(r, r, 0), vec(r, -r, 0)]
    return out


def _fasteners(ctx):
    """The ids of the solids the run's state.json marks as a library
    fastener; empty without a state. A bought screw is not printed, so its
    head is no wall of the design, and with no thread modelled its shank must
    overlap the hole it is screwed into: the wall and pairwise items leave
    them out (exp5, 2026-11-28: every gearbox's 1.5 mm "wall" was an M3's hex
    socket, and the arms' overlaps their M2s' threads)."""
    if getattr(ctx, "_fastener_ids", None) is None:
        ids = set()
        bodies = (ctx.state or {}).get("bodies") if isinstance(ctx.state, dict) else None
        marked = [b for b in bodies or []
                  if ((b.get("library") or {}).get("category")) == "fastener"]
        if marked:
            infos = []
            for sol in ctx.model.solids:
                bb = sol.optimalBoundingBox()
                infos.append((sol.Volume, (bb.XMin, bb.YMin, bb.ZMin),
                              (bb.XMax, bb.YMax, bb.ZMax)))
            found, _ = match_bodies(bodies, infos)
            names = {b["name"] for b in marked}
            ids = {id(ctx.model.solids[k]) for n, k in found.items() if n in names}
        ctx._fastener_ids = ids
    return ctx._fastener_ids


def _wall_solids(item, ctx):
    """The solids a wall item reads: a body of the sheet, or, with
    `part: grounded`, every body of every part `joints.json` marks grounded
    (a housing, whose walls are the thing, not the gears turning in it)."""
    if item.get("part") == "grounded":
        m = _machine(ctx)
        m._need_doc()
        names = [p["name"] for p in m.doc.get("parts") or [] if p.get("is_grounded")]
        if not names:
            raise CouldNotMeasure("no part is marked grounded, so there is no "
                                  "housing to measure")
        out = [s for n in names for s in m.solids_of(n)]
    else:
        out = ctx.model.select(item.get("body", "all"))
    skip = _fasteners(ctx)
    return [s for s in out if id(s) not in skip]


def m_wall_min(item, ctx):
    """The thinnest wall crossing, scanned on the mesh, confirmed exactly.

    Every stretch of a ray inside the material is a crossing. The scan keeps
    those whose ends leave through facets within 30° of square to the ray;
    the shortest kept ones are then re-cast on the B-rep, and the first that
    is still square there, measured exactly, is the answer.
    """
    grid = item.get("grid_mm", 2.0)
    segs = []
    for solid in _wall_solids(item, ctx):
        box = Box.of([solid])
        for d in _directions(item.get("axes", ["X", "Y", "Z"])):
            starts, length = ray_grid(box, d, grid)
            for p0 in starts:
                if not solid.BoundBox.intersect(p0, d):
                    continue
                hits = mesh_hits(solid, p0, d, length)
                if len(hits) % 2:
                    continue
                for k in range(0, len(hits), 2):
                    (t0, n0), (t1, n1) = hits[k], hits[k + 1]
                    if abs(n0.dot(d)) >= COS_SQUARE and abs(n1.dot(d)) >= COS_SQUARE:
                        segs.append((t1 - t0, solid, p0, d, length, t0, t1))
    segs.sort(key=lambda s: s[0])
    for approx, solid, p0, d, length, a0, a1 in segs[:200]:
        for t0, t1 in ray([solid], p0, d, length):
            if t1 < a0 - 0.05 or t0 > a1 + 0.05:
                continue
            if not (face_normal_square(solid, p0 + d * t0, d)
                    and face_normal_square(solid, p0 + d * t1, d)):
                continue
            thick = t1 - t0
            at = p0 + d * ((t0 + t1) / 2)
            ok = thick >= item["min_mm"] - 1e-9
            return _result(ok, {"min_mm": round(thick, 3),
                                "at_mm": [round(at.x, 2), round(at.y, 2),
                                          round(at.z, 2)],
                                "crossings": len(segs)},
                           "" if ok else f"a wall {thick:.2f} mm thick")
    raise CouldNotMeasure("no ray crossed a wall square-on")


def m_wall_faces(item, ctx):
    """The typical wall behind each face: the median first crossing of rays in.

    An axis letter here means both of its faces (the side walls), not either.
    """
    grid, depth = item.get("grid_mm", 2.0), item.get("depth_mm", 10.0)
    solids = ctx.model.select(item.get("body", "all"))
    box = Box.of(solids)
    measured, bad = {}, []
    for face in [f for name in item["faces"] for f in _faces_for(name)]:
        n, sign, u, v = face_axes(face)
        firsts = []
        a = box.lo[u] + grid * 0.5 + 0.0137
        while a < box.hi[u]:
            b = box.lo[v] + grid * 0.5 + 0.0137
            while b < box.hi[v]:
                spans = _face_ray(solids, box, face, a, b, depth)
                if spans and spans[0][0] <= depth:
                    firsts.append(spans[0][1] - spans[0][0])
                b += grid
            a += grid
        if not firsts:
            raise CouldNotMeasure(f"no wall found behind {face}")
        firsts.sort()
        typical = firsts[len(firsts) // 2]
        measured[face] = round(typical, 3)
        if not in_range(typical, item["range_mm"]):
            bad.append(f"{face} {typical:.2f} mm")
    return _result(not bad, {"typical_mm": measured},
                   f"outside {item['range_mm']}: " + ", ".join(bad) if bad else "")


def m_interference_overlap(item, ctx):
    a = ctx.model.select(item["a"])
    b = ctx.model.select(item["b"])
    vol = shared_volume(a, b)
    measured = {"overlap_mm3": round(vol, 3)}
    bad = []
    if vol > item.get("max_mm3", TOUCH_MM3):
        bad.append(f"they share {vol:.1f} mm³")
    if "max_gap_mm" in item:
        # The rim is the highest LEVEL of upward flat faces that together
        # span the body (at least 80 % of its footprint each way): a rim cut
        # into pieces by a hinge is still the rim. Not the body's very top
        # (hinge knuckles stand above the rim) and not one face (no single
        # piece spans the box, so the floor was taken and a closed lid read
        # as a 28 mm gap; pilot and exp1, 2026-11-26). A floor spans the body
        # too, but lies lower.
        box_a = Box.of(a)
        span = (box_a.size(0), box_a.size(1))
        levels: dict = {}
        for s in a:
            for f in s.Faces:
                if not is_flat(f):
                    continue
                nrm = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
                if nrm.z <= 0.99:
                    continue
                fb = f.optimalBoundingBox()
                key = round(fb.ZMax / 0.05)
                levels.setdefault(key, []).append((fb, f))
        pts = []
        for key in sorted(levels, reverse=True):
            fbs = [fb for fb, _ in levels[key]]
            x = max(b.XMax for b in fbs) - min(b.XMin for b in fbs)
            y = max(b.YMax for b in fbs) - min(b.YMin for b in fbs)
            if x >= 0.8 * span[0] and y >= 0.8 * span[1]:
                for _, f in levels[key]:
                    pts += [vv.Point for vv in f.Vertexes]
                    pts += f.tessellate(1.0)[0]
                break
        if not pts:
            raise CouldNotMeasure("no flat rim on top of the first body")
        step = max(1, len(pts) // 300)
        worst = 0.0
        for p in pts[::step]:
            d = min(s.distToShape(Part.Vertex(p))[0] for s in b)
            worst = max(worst, d)
        measured["max_gap_mm"] = round(worst, 3)
        if worst > item["max_gap_mm"] + 1e-9:
            bad.append(f"a {worst:.2f} mm gap at the rim")
    return _result(not bad, measured, "; ".join(bad))


def m_interference_fit(item, ctx):
    shaft = main_cylinder(ctx.model.select(item["shaft"]), convex=True)
    fits = []
    for name in item["bores"]:
        for h in ctx.model.holes(name):
            if (abs(h["axis"].dot(shaft["axis"])) > math.cos(math.radians(PARALLEL_DEG))
                    and distance_to_line(h["centre"], shaft["point"], shaft["axis"]) < 0.5):
                fits.append(round(h["diameter"] - 2 * shaft["radius"], 3))
    if not fits:
        return _result(False, {"shaft_mm": round(2 * shaft["radius"], 3)},
                       "no bore round the shaft")
    bad = [f for f in fits if not in_range(f, item["diametral_mm"])]
    return _result(not bad, {"shaft_mm": round(2 * shaft["radius"], 3),
                             "diametral_mm": fits},
                   f"clearance out of range: {bad}" if bad else "")


def m_motion_turn(item, ctx):
    cyl = main_cylinder(ctx.model.select(item["axis_from"]), convex=True)
    moving = ctx.model.select(item["moving"])
    fixed = [s for name in item["fixed"] for s in ctx.model.select(name)]
    step = item.get("step_deg", 2.0)
    limit = item.get("max_mm3", TOUCH_MM3)
    reached = {}
    for sign in (1, -1):
        angle = 0.0
        while angle < item["min_deg"] - 1e-9:
            nxt = min(item["min_deg"], angle + step)
            turned = []
            for s in moving:
                c = s.copy()
                c.rotate(cyl["point"], cyl["axis"], sign * nxt)
                turned.append(c)
            if shared_volume(turned, fixed) > limit:
                break
            angle = nxt
        reached["+" if sign > 0 else "-"] = round(angle, 1)
    best = max(reached.values())
    ok = best >= item["min_deg"] - 1e-9
    return _result(ok, {"reached_deg": reached},
                   "" if ok else f"collides at {best + step:.0f}° at most")


def _slices(solids, levels):
    box = Box.of(solids)
    cx, cy = box.centre().x, box.centre().y
    height = box.size(2)
    out = []
    for k in range(levels):
        z = box.lo[2] + height * (k + 0.5) / levels
        radii = polar(solids, z, cx, cy)
        out.append(((k + 0.5) / levels, z, radii))
    return out, box


BIN_DEG = 0.5


def polar(solids, z, cx, cy):
    """Outer radius per 0.5° bin of the section at height *z*."""
    bins = int(360 / BIN_DEG)
    radii = [None] * bins
    for s in solids:
        for w in s.slice(vec(0, 0, 1), z):
            for p in w.discretize(Distance=0.2):
                a = math.degrees(math.atan2(p.y - cy, p.x - cx)) % 360.0
                k = int(a / BIN_DEG) % bins
                r = math.hypot(p.x - cx, p.y - cy)
                if radii[k] is None or r > radii[k]:
                    radii[k] = r
    if all(r is None for r in radii):
        return None
    for k in range(bins):          # fill a bin no point fell in
        if radii[k] is None:
            for d in range(1, bins):
                near = radii[(k - d) % bins] or radii[(k + d) % bins]
                if near is not None:
                    radii[k] = near
                    break
    return radii


def m_size_profile(item, ctx):
    slices, box = _slices(ctx.model.select(item.get("body", "all")),
                          item.get("levels", 50))
    window = item.get("body_window_deg", 10.0)
    dia = []
    for frac, z, radii in slices:
        if radii is None:
            continue
        body, _ = ribs_in_profile(radii, BIN_DEG, window, math.inf)
        body.sort()
        dia.append((frac, 2 * body[len(body) // 2]))
    if len(dia) < 3:
        raise CouldNotMeasure("too few sections to read a profile")
    widest = max(dia, key=lambda d: d[1])
    base = dia[0][1]
    above = [d for d in dia if d[0] > widest[0]]
    neck = min(above, key=lambda d: d[1])[1] if above else widest[1]
    lo, hi = item["widest_in"]
    bad = []
    if not lo <= widest[0] <= hi:
        bad.append(f"widest at {widest[0]:.0%} of the height")
    need = item["over_ends_min"]
    if widest[1] < need * base - 1e-9:
        bad.append(f"widest {widest[1]:.1f} is only {widest[1] / base:.2f}x the base")
    if widest[1] < need * neck - 1e-9:
        bad.append(f"widest {widest[1]:.1f} is only {widest[1] / neck:.2f}x the neck")
    return _result(not bad, {"widest_mm": round(widest[1], 2),
                             "widest_at": round(widest[0], 3),
                             "base_mm": round(base, 2), "neck_mm": round(neck, 2)},
                   "; ".join(bad))


def m_count_ribs(item, ctx):
    n_want = item["equals"]
    slices, box = _slices(ctx.model.select(item.get("body", "all")),
                          item.get("levels", 40))
    window = item.get("body_window_deg", 10.0)
    min_h = item.get("min_height_mm", 0.5)
    per_level = []
    for frac, z, radii in slices:
        if radii is None:
            per_level.append((frac, []))
            continue
        _, ribs = ribs_in_profile(radii, BIN_DEG, window, min_h)
        per_level.append((frac, ribs))
    counts = [len(r) for _, r in per_level if r]
    if not counts:
        return _result(False, {"count": 0}, "no ribs at any height")
    mode = max(set(counts), key=lambda c: (counts.count(c), c))
    measured = {"count": mode,
                "counts_by_height": [len(r) for _, r in per_level]}
    bad = []
    if mode != n_want:
        bad.append(f"{mode} ribs, not {n_want}")
    full = [(f, r) for f, r in per_level if len(r) == n_want]
    if full and not bad:
        mid = full[len(full) // 2][1]
        angles = sorted(a for a, _ in mid)
        gaps = [angle_gap(angles[k], angles[(k + 1) % n_want])
                for k in range(n_want)]
        measured["spacing_deg"] = [round(g, 1) for g in gaps]
        tol = item.get("spacing_tol_deg")
        if tol is not None and any(abs(g - 360.0 / n_want) > tol for g in gaps):
            bad.append(f"spacing {min(gaps):.1f}-{max(gaps):.1f}°")
        mid_frac = full[len(full) // 2][0]
        tracks = [[(mid_frac, h)] for _, h in mid]
        bearings = [a for a, _ in mid]
        for f, ribs in per_level:
            if f == mid_frac:
                continue
            for k, b in enumerate(bearings):
                near = [r for r in ribs if angle_gap(r[0], b) < 180.0 / n_want]
                if near:
                    tracks[k].append((f, min(near, key=lambda r: angle_gap(r[0], b))[1]))
        cover = [len(t) / len(per_level) for t in tracks]
        vary = [max(h for _, h in t) - min(h for _, h in t) for t in tracks]
        measured["coverage"] = [round(c, 2) for c in cover]
        measured["height_variation_mm"] = [round(v, 2) for v in vary]
        if "min_coverage" in item and min(cover) < item["min_coverage"]:
            bad.append(f"a rib covers only {min(cover):.0%} of the height")
        if ("height_variation_max_mm" in item
                and max(vary) > item["height_variation_max_mm"]):
            bad.append(f"a rib's height varies by {max(vary):.2f} mm")
    elif not full and not bad:
        bad.append("no height shows every rib")
    return _result(not bad, measured, "; ".join(bad))


def m_present_vessel(item, ctx):
    solids = ctx.model.select(item.get("body", "all"))
    box = Box.of(solids)
    c = box.centre()
    top = vec(c.x, c.y, box.hi[2] + 1.0)
    down = ray(solids, top, vec(0, 0, -1), box.size(2) + 2.0)
    if not down:
        return _result(False, {}, "no bottom on the axis")
    floor_z = top.z - down[0][0]
    rim = box.hi[2] - item.get("rim_margin_mm", 3.0)
    reach = box.diagonal()
    step_a = item.get("angle_step_deg", 5.0)
    step_h = item.get("height_step_mm", 4.0)
    leaks, inner = [], []
    z = floor_z + 0.5
    while z < rim:
        a = 0.37               # off 0°, where a revolved surface has its seam
        while a < 360.0:
            d = vec(math.cos(math.radians(a)), math.sin(math.radians(a)), 0)
            spans = fast_ray(solids, vec(c.x, c.y, z), d, reach)
            if not spans:
                leaks.append([round(a), round(z, 1)])
            else:
                inner.append(spans[0][0])
            a += step_a
        z += step_h
    if not inner:
        raise CouldNotMeasure("no side wall found round the axis")
    r = min(inner) * 0.8
    for k in range(5):
        rr = r * k / 4
        for a in range(0, 360, 30):
            p = vec(c.x + rr * math.cos(math.radians(a)),
                    c.y + rr * math.sin(math.radians(a)), floor_z + 0.5)
            if not fast_ray(solids, p, vec(0, 0, -1), box.size(2) + 2.0):
                leaks.append(["floor", round(rr, 1), a])
    above = ray(solids, vec(c.x, c.y, floor_z + 0.5), vec(0, 0, 1),
                box.size(2) + 2.0)
    bad = []
    if above:
        bad.append("closed on top")
    if leaks:
        bad.append(f"{len(leaks)} ray(s) escaped, first at {leaks[0]}")
    return _result(not bad, {"floor_mm": round(floor_z - box.lo[2], 2),
                             "leaks": leaks[:10]}, "; ".join(bad))


def m_present_countersink(item, ctx):
    solids = ctx.model.select(item.get("body", "all"))
    holes = ctx.model.holes(item.get("body", "all"))
    if "holes_diameter_mm" in item:
        lo, hi = item["holes_diameter_mm"]
        holes = [h for h in holes if lo <= h["diameter"] <= hi]
    if not holes:
        return _result(False, {}, "no holes to countersink")
    total = sum(s.Volume for s in solids)
    centroid = vec(0, 0, 0)
    for s in solids:
        centroid += s.CenterOfMass * (s.Volume / total)
    on = item.get("on", "outer")
    recs, bad = [], []
    for h in holes:
        lo_end, hi_end = h["ends"]
        if on == "outer":
            want = max((lo_end, hi_end), key=lambda e: (e - centroid).Length)
        else:
            i, sign = AXIS_INDEX[on[1]], (1 if on[0] == "+" else -1)
            want = max((lo_end, hi_end), key=lambda e: sign * coord(e, i))
        other = hi_end if want is lo_end else lo_end
        found = None
        for f in h["solid"].Faces:
            half = cone_about(f, h["centre"], h["axis"])
            if half is None:
                continue
            cm = f.CenterOfMass
            if (cm - want).Length > (cm - other).Length:
                continue
            circles = [c[1] for c in map(circle_of, f.Edges) if c is not None]
            if circles:
                found = (2 * max(circles), 2 * half)
        where = [round(x, 1) for x in (h["centre"].x, h["centre"].y, h["centre"].z)]
        if found is None:
            recs.append({"hole_at_mm": where, "countersink": None})
            bad.append(f"the hole at {where} has no countersink on that side")
            continue
        dia, deg = found
        recs.append({"hole_at_mm": where, "top_mm": round(dia, 2),
                     "angle_deg": round(deg, 1)})
        if not in_range(dia, item["diameter_mm"]):
            bad.append(f"the countersink at {where} is {dia:.1f} mm across")
        if abs(deg - item["deg"]) > item["tol_deg"]:
            bad.append(f"the countersink at {where} is {deg:.0f}°")
    return _result(not bad, {"holes": recs}, "; ".join(bad))


def m_present_corner_web(item, ctx):
    solids = ctx.model.select(item.get("body", "all"))
    grid = item.get("grid_mm", 1.0)
    box = Box.of(solids)
    thin = min(range(3), key=box.size)
    a, b = [i for i in range(3) if i != thin]
    na, nb = int(box.size(a) / grid), int(box.size(b) / grid)
    filled = []
    for i in range(na):
        row = []
        for j in range(nb):
            p = [0.0, 0.0, 0.0]
            p[thin] = box.lo[thin] - 1.0
            # Off the cell's exact middle, so no ray runs along a face.
            p[a] = box.lo[a] + grid * (i + 0.5) + 0.0137
            p[b] = box.lo[b] + grid * (j + 0.5) + 0.0137
            row.append(bool(fast_ray(solids, vec(*p), axis_vec(thin),
                                box.size(thin) + 2.0)))
        filled.append(row)
    # Put the L's outer corner at (0, 0): the arms lie along the fuller ends.
    cols = [sum(r) for r in filled]
    rows = [sum(r[j] for r in filled) for j in range(nb)]
    q_a, q_b = max(1, na // 4), max(1, nb // 4)
    if sum(cols[-q_a:]) > sum(cols[:q_a]):
        filled = filled[::-1]
    if sum(rows[-q_b:]) > sum(rows[:q_b]):
        filled = [r[::-1] for r in filled]

    def run_from(cells):
        """Filled cells from the first filled one onward, contiguous."""
        n, started = 0, False
        for cell in cells:
            if cell:
                started = True
                n += 1
            elif started:
                break
        return n

    # Each column's run up from the arm along a, each row's run out from the
    # upright along b: the arm's own thickness, plus the web where there is
    # one. Read per line, so an arm that is not square is still followed.
    col_run = [run_from(filled[i]) for i in range(na)]
    row_run = [run_from([filled[i][j] for i in range(na)]) for j in range(nb)]
    if max(col_run[:q_a]) < 0.6 * nb or max(row_run[:q_b]) < 0.6 * na:
        raise CouldNotMeasure("the silhouette is not an L")
    t_a = sorted(col_run[na // 2:])[len(col_run[na // 2:]) // 2]
    t_b = sorted(row_run[nb // 2:])[len(row_run[nb // 2:]) // 2]

    def leg(runs, full, thick):
        start = next((k for k, r in enumerate(runs) if r < 0.8 * full), len(runs))
        n = 0
        for r in runs[start:]:
            if r < thick + 2:
                break
            n += 1
        return n, len(runs) - start

    leg_a, arm_a = leg(col_run, nb, t_a)
    leg_b, arm_b = leg(row_run, na, t_b)
    frac_a = leg_a / max(1, arm_a)
    frac_b = leg_b / max(1, arm_b)
    measured = {"legs_mm": [round(leg_a * grid, 1), round(leg_b * grid, 1)],
                "fractions": [round(frac_a, 2), round(frac_b, 2)],
                "solids": len(solids)}
    bad = []
    if len(solids) != 1:
        bad.append(f"{len(solids)} bodies, not one")
    if min(frac_a, frac_b) < item["min_leg_fraction"]:
        bad.append(f"a web leg reaches only {min(frac_a, frac_b):.0%} of its arm")
    return _result(not bad, measured, "; ".join(bad))


def m_present_region(item, ctx):
    solids = ctx.model.select(item.get("body", "all"))
    box = Box.of(solids)
    x0, y0, z0, x1, y1, z1 = item["region_mm"]
    lo = [box.lo[0] + x0, box.lo[1] + y0, box.lo[2] + z0]
    hi = [box.lo[0] + x1, box.lo[1] + y1, box.lo[2] + z1]
    g = item.get("grid_mm", 1.0)
    total = hit = 0
    x = lo[0] + g / 2
    while x < hi[0]:
        y = lo[1] + g / 2
        while y < hi[1]:
            z = lo[2] + g / 2
            while z < hi[2]:
                total += 1
                hit += inside(solids, vec(x, y, z))
                z += g
            y += g
        x += g
    if not total:
        raise CouldNotMeasure("the region is smaller than one sample")
    frac = hit / total
    need = item.get("min_fraction", 0.9)
    ok = frac >= need if item["filled"] else frac <= 1 - need
    return _result(ok, {"solid_fraction": round(frac, 3)},
                   "" if ok else f"{frac:.0%} of the region is solid")


def m_size_angle(item, ctx):
    solids = ctx.model.select(item.get("body", "all"))
    picks = []
    for name in item["between"]:
        i = AXIS_INDEX[name]
        best = None
        for s in solids:
            for f in s.Faces:
                if not is_flat(f):
                    continue
                nrm = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
                if abs(coord(nrm, i)) >= math.cos(math.radians(10)):
                    if best is None or f.Area > best[0]:
                        best = (f.Area, nrm)
        if best is None:
            raise CouldNotMeasure(f"no flat face facing {name}")
        picks.append(best[1])
    deg = math.degrees(math.acos(min(1.0, abs(picks[0].dot(picks[1])))))
    # Faces at deg between their normals; 90 is square.
    ok = abs(deg - item["deg"]) <= item["tol_deg"] + 1e-9
    return _result(ok, {"deg": round(deg, 3)},
                   "" if ok else f"{deg:.2f}°, wanted {item['deg']} ± {item['tol_deg']}")


def m_edit_unchanged(item, ctx):
    if ctx.before is None:
        raise CouldNotMeasure("no starting part to compare with")
    a, b = ctx.before, ctx.model.solids
    box_a, box_b = Box.of(a), Box.of(b)
    lo = [min(x, y) - 5 for x, y in zip(box_a.lo, box_b.lo)]
    hi = [max(x, y) + 5 for x, y in zip(box_a.hi, box_b.hi)]
    outside = Part.makeBox(*[h - l for l, h in zip(lo, hi)], vec(*lo))
    for x0, y0, z0, x1, y1, z1 in item.get("except", []):
        cut = Part.makeBox(x1 - x0, y1 - y0, z1 - z0,
                           vec(box_a.lo[0] + x0, box_a.lo[1] + y0, box_a.lo[2] + z0))
        outside = outside.cut(cut)

    def fused(solids):
        shape = solids[0]
        for s in solids[1:]:
            shape = shape.fuse(s)
        return shape

    fa, fb = fused(a), fused(b)
    changed = fa.cut(fb).common(outside).Volume + fb.cut(fa).common(outside).Volume
    sizes_a = [box_a.size(i) for i in range(3)]
    sizes_b = [box_b.size(i) for i in range(3)]
    drift = max(abs(x - y) for x, y in zip(sizes_a, sizes_b))
    bad = []
    if changed > item["tol_mm3"]:
        bad.append(f"{changed:.1f} mm³ changed outside the edited region")
    if drift > item["size_tol_mm"]:
        bad.append(f"overall size moved by {drift:.2f} mm")
    return _result(not bad, {"changed_mm3": round(changed, 2),
                             "size_before_mm": [round(x, 2) for x in sizes_a],
                             "size_after_mm": [round(x, 2) for x in sizes_b]},
                   "; ".join(bad))


#: One function per `kind/of` in `scorer.SPEC` (`test_benchmark_sheets` pins it).
# ── whole-assembly kinds: patterns of holes across bodies, pairs, discs ─────
# Added for the quad-frame brief (`TREE_BRIEFS.md`): a design built as several
# bodies by several agents is right or wrong at the INTERFACES between them,
# which no single-body kind above can read.

def _solid_index(model, solid):
    for k, s in enumerate(model.solids):
        if s.isSame(solid):
            return k
    return -1


def hole_sites(item, ctx):
    """Where round holes of the stated size are, seen along the item's axis.

    Holes whose centres fall within `tol_mm` of one another in the plane
    across that axis are ONE site, which remembers every body it goes through:
    a bolt hole that runs through an arm and the plate under it is one site
    of two bodies, and two holes 1 mm out of line are two sites of one body
    each. Returns (sites, the two plane axes).
    """
    axis = item.get("axis", "Z")
    i = AXIS_INDEX[axis]
    u, v = [k for k in range(3) if k != i]
    lo, hi = item["diameter_mm"]
    tol = item["tol_mm"]
    sites = []
    for h in ctx.model.holes(item.get("body", "all")):
        if not (parallel_to(h["axis"], axis) and lo <= h["diameter"] <= hi):
            continue
        p = (coord(h["centre"], u), coord(h["centre"], v))
        k = _solid_index(ctx.model, h["solid"])
        for s in sites:
            if math.hypot(p[0] - s["uv"][0], p[1] - s["uv"][1]) <= tol:
                s["solids"].add(k)
                s["tops"].append(h["solid"].optimalBoundingBox())
                break
        else:
            sites.append({"uv": p, "solids": {k},
                          "tops": [h["solid"].optimalBoundingBox()]})
    return sites


def pattern_occurrences(sites, pattern, rotations_deg, tol):
    """Every place the pattern of points fits the sites, within *tol* each.

    The pattern is tried turned by each of *rotations_deg* about its first
    point, laid with that point on each site in turn. An occurrence is the
    set of sites it uses, so the same four holes found from each of their
    corners, or turned a quarter turn, are one occurrence.
    """
    found = {}
    p0 = pattern[0]
    for deg in rotations_deg:
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        rel = [((x - p0[0]) * c - (y - p0[1]) * s,
                (x - p0[0]) * s + (y - p0[1]) * c) for x, y in pattern]
        for anchor in sites:
            ids = []
            for dx, dy in rel:
                tx, ty = anchor["uv"][0] + dx, anchor["uv"][1] + dy
                best = min(range(len(sites)), key=lambda k: math.hypot(
                    sites[k]["uv"][0] - tx, sites[k]["uv"][1] - ty))
                if math.hypot(sites[best]["uv"][0] - tx,
                              sites[best]["uv"][1] - ty) > tol:
                    break
                ids.append(best)
            else:
                if len(set(ids)) == len(ids):
                    found.setdefault(tuple(sorted(ids)), deg)
    out = []
    for key, deg in sorted(found.items()):
        pts = [sites[k]["uv"] for k in key]
        out.append({"sites": key, "rotation_deg": deg,
                    "centre": (sum(p[0] for p in pts) / len(pts),
                               sum(p[1] for p in pts) / len(pts)),
                    "bodies": min(len(sites[k]["solids"]) for k in key)})
    return out


def _rotations(item):
    return item.get("rotations_deg", [0, 90, 180, 270])


def m_count_hole_patterns(item, ctx):
    sites = hole_sites(item, ctx)
    occ = pattern_occurrences(sites, item["pattern_mm"], _rotations(item),
                              item["tol_mm"])
    need = item.get("in_bodies_min", 1)
    kept = [o for o in occ if o["bodies"] >= need]
    ok, why = _count_ok(item, len(kept))
    measured = {"count": len(kept), "found": len(occ), "sites": len(sites),
                "bodies_per_occurrence": [o["bodies"] for o in occ],
                "centres_mm": [[round(o["centre"][0], 2), round(o["centre"][1], 2)]
                               for o in kept]}
    if len(occ) > len(kept):
        why += (("; " if why else "")
                + f"{len(occ) - len(kept)} occurrence(s) go through fewer "
                  f"than {need} bodies, so the holes do not line up across them")
    return _result(ok, measured, why)


def m_interference_pairwise(item, ctx):
    limit = item.get("max_mm3", TOUCH_MM3)
    solids = ctx.model.solids
    skip = _fasteners(ctx)
    worst, bad = 0.0, []
    for a in range(len(solids)):
        for b in range(a + 1, len(solids)):
            if id(solids[a]) in skip or id(solids[b]) in skip:
                continue
            if not solids[a].BoundBox.intersect(solids[b].BoundBox):
                continue
            vol = solids[a].common(solids[b]).Volume
            worst = max(worst, vol)
            if vol > limit:
                ca, cb = solids[a].CenterOfMass, solids[b].CenterOfMass
                bad.append(f"body {a} (volume {solids[a].Volume:.0f}, near "
                           f"{ca.x:.0f},{ca.y:.0f},{ca.z:.0f}) and body {b} "
                           f"(near {cb.x:.0f},{cb.y:.0f},{cb.z:.0f}) share "
                           f"{vol:.1f} mm³")
    return _result(not bad, {"bodies": len(solids), "fasteners_left_out": len(skip),
                             "worst_overlap_mm3": round(worst, 3)},
                   "; ".join(bad[:5]))


def m_size_volume(item, ctx):
    vol = sum(s.Volume for s in ctx.model.select(item.get("body", "all")))
    bad = []
    if vol > item["max_mm3"]:
        bad.append(f"{vol:.0f} mm³, more than {item['max_mm3']}")
    if "min_mm3" in item and vol < item["min_mm3"]:
        bad.append(f"{vol:.0f} mm³, less than {item['min_mm3']}")
    return _result(not bad, {"volume_mm3": round(vol, 1)}, "; ".join(bad))


def _motors(item, ctx):
    """(centres, the highest top among each motor mount's bodies) or raise."""
    if item.get("axis", "Z") != "Z":
        raise CouldNotMeasure("props are read for a frame standing on Z")
    sites = hole_sites(item, ctx)
    occ = pattern_occurrences(sites, item["pattern_mm"], _rotations(item),
                              item["tol_mm"])
    if len(occ) != item["motors"]:
        raise CouldNotMeasure(
            f"found {len(occ)} motor mount(s) of that hole pattern, and the "
            f"item needs {item['motors']} to place the props")
    tops = []
    for o in occ:
        tops.append(max(b.ZMax for k in o["sites"] for b in sites[k]["tops"]))
    return [o["centre"] for o in occ], tops


def m_clearance_props_apart(item, ctx):
    centres, _ = _motors(item, ctx)
    gaps = [math.hypot(a[0] - b[0], a[1] - b[1]) - item["prop_diameter_mm"]
            for n, a in enumerate(centres) for b in centres[n + 1:]]
    least = min(gaps)
    ok = least >= item["min_gap_mm"] - 1e-9
    return _result(ok, {"motors": len(centres),
                        "least_tip_gap_mm": round(least, 2)},
                   "" if ok else f"two prop discs come within {least:.1f} mm "
                                 f"of each other (wanted {item['min_gap_mm']})")


def m_clearance_props_frame(item, ctx):
    centres, tops = _motors(item, ctx)
    r = item["prop_diameter_mm"] / 2 + item["margin_mm"]
    lo, hi = item["plane_mm"]
    worst, bad = 0.0, []
    for n, ((cx, cy), top) in enumerate(zip(centres, tops)):
        disc = Part.makeCylinder(r, hi - lo, vec(cx, cy, top + lo),
                                 vec(0, 0, 1))
        for k, s in enumerate(ctx.model.solids):
            if not s.BoundBox.intersect(disc.BoundBox):
                continue
            vol = s.common(disc).Volume
            worst = max(worst, vol)
            if vol > item.get("max_mm3", TOUCH_MM3):
                bad.append(f"motor {n}'s prop disc cuts body {k} "
                           f"({vol:.1f} mm³)")
    return _result(not bad, {"motors": len(centres), "worst_mm3": round(worst, 3)},
                   "; ".join(bad[:5]))


# ── machines: joints, servos and the sweeps (`joints.json`) ─────────────────
#
# The run folder's `joints.json` says which part moves about which axis. Its
# bodies are NAMES, and a STEP solid has none after `Part.read`, so a body is
# found by what it is: its volume and its exact bounding box, both in the
# run's `state.json`. Two bodies that are identical AND coincide cannot be told
# apart, and need not be: they are the same geometry, so either assignment of
# the two names gives the same poses and the same overlaps.

#: A state's volume is rounded to 1e-4 cm3 (0.1 mm3) and its box to 1e-3 mm.
MATCH_VOL_MM3, MATCH_VOL_REL, MATCH_BOX_MM = 0.5, 1e-3, 0.05
#: Two joint axes (or a servo's and a joint's) are parallel within this.
AXIS_PARALLEL_DEG = 2.0
#: Tessellation of a link, for its farthest point (mm; the reach reads a
#: curved link at most this much short).
REACH_DEFLECTION = 0.05


def match_bodies(bodies, infos):
    """{body name: index into infos} and the names that matched nothing.

    *bodies* are the state's (`name`, `volume_cm3`, `bounding_box_mm`),
    *infos* are (volume_mm3, lo, hi) of the STEP's solids. Cheapest first,
    each solid taken once.
    """
    cands = []
    for n, body in enumerate(bodies):
        box = body.get("bounding_box_mm") or {}
        if body.get("volume_cm3") is None or "min" not in box:
            continue
        for k, (vol, lo, hi) in enumerate(infos):
            dv = abs(vol - 1000.0 * body["volume_cm3"])
            db = max([abs(lo[i] - box["min"][i]) for i in range(3)]
                     + [abs(hi[i] - box["max"][i]) for i in range(3)])
            if dv <= MATCH_VOL_MM3 + MATCH_VOL_REL * vol and db <= MATCH_BOX_MM:
                cands.append((db + dv / max(vol, 1.0), n, k))
    cands.sort()
    out, used = {}, set()
    for _, n, k in cands:
        if bodies[n]["name"] in out or k in used:
            continue
        out[bodies[n]["name"]] = k
        used.add(k)
    return out, [b.get("name") for b in bodies if b.get("name") not in out]


def axis_of(joint):
    """(unit vector, letter or None) of a joint record's axis.

    The record holds a world axis LETTER ("x"); a vector is read too. The
    letter is None when the vector is not along an axis.
    """
    a = joint.get("axis")
    if isinstance(a, str):
        s = a.strip().lower()
        sign = -1.0 if s.startswith("-") else 1.0
        letter = s.lstrip("+-")[:1]
        if letter in ("x", "y", "z"):
            v = [0.0, 0.0, 0.0]
            v[("x", "y", "z").index(letter)] = sign
            return v, letter
    elif (isinstance(a, (list, tuple)) and len(a) == 3
          and all(isinstance(x, (int, float)) for x in a)):
        n = math.sqrt(sum(x * x for x in a))
        if n > 1e-9:
            v = [x / n for x in a]
            hot = [i for i in range(3) if abs(v[i]) > 1 - 1e-6]
            return v, ("xyz"[hot[0]] if hot else None)
    raise CouldNotMeasure(f"joint {joint.get('name')!r} has an axis this "
                          f"scorer cannot read: {a!r}")


def order_chain(joints, parts):
    """(joints in chain order, [what is wrong]) for the active joints.

    A chain starts at a part that is fixed in a joint and never moves in one,
    and each joint's fixed part is the previous joint's moving part. The first
    part must be grounded when the parts say whether it is.
    """
    problems = []
    moving = {}
    for j in joints:
        if j["part_one"] in moving:
            problems.append(f"{j['part_one']} moves in two joints")
        moving[j["part_one"]] = j
    fixed_by = {}
    for j in joints:
        fixed_by.setdefault(j["part_two"], []).append(j)
    for part, js in fixed_by.items():
        if len(js) > 1:
            problems.append(f"{part} carries {len(js)} joints (a branch, not a chain)")
    roots = [p for p in fixed_by if p not in moving]
    if len(roots) != 1:
        problems.append(f"{len(roots)} fixed starting parts, a chain has one")
        return [], problems
    ordered, at = [], roots[0]
    while at in fixed_by and len(ordered) <= len(joints):
        j = fixed_by[at][0]
        ordered.append(j)
        at = j["part_one"]
    if len(ordered) != len(joints):
        problems.append(f"only {len(ordered)} of {len(joints)} joints are "
                        f"reached from {roots[0]}")
    known = {p.get("name"): p for p in parts or []}
    root = known.get(roots[0])
    if root is not None and root.get("is_grounded") is False:
        problems.append(f"the first part, {roots[0]}, is not grounded")
    return ordered, problems


def fits_bed(extents, bed, max_height):
    """Some axis can stand up (<= max_height) while the other two lie on the
    bed, in either order. Returns the axis index that does, or None."""
    for up in range(3):
        a, b = [extents[i] for i in range(3) if i != up]
        if extents[up] <= max_height + 1e-6 and (
                (a <= bed[0] + 1e-6 and b <= bed[1] + 1e-6)
                or (b <= bed[0] + 1e-6 and a <= bed[1] + 1e-6)):
            return up
    return None


def line_distance(point, origin, direction):
    """Distance from *point* to the line through *origin* along unit *direction*."""
    d = [point[i] - origin[i] for i in range(3)]
    t = sum(d[i] * direction[i] for i in range(3))
    return math.sqrt(max(0.0, sum((d[i] - t * direction[i]) ** 2 for i in range(3))))


def parallel_within(a, b, deg):
    dot = abs(sum(a[i] * b[i] for i in range(3)))
    return dot >= math.cos(math.radians(deg))


def sweep_angles(limit_deg, step_deg):
    """Equal steps of at most *step_deg* up to *limit_deg*, smallest first."""
    n = max(1, int(math.ceil(limit_deg / step_deg - 1e-9)))
    return [limit_deg * k / n for k in range(1, n + 1)]


def merge_rigid(doc):
    """*doc* (a run's `joints.json`) with every `rigid` joint taken out and the
    two parts it joins made one. A rigid joint moves nothing: a bought servo
    mounted on a link (a part of its own, joined to the link rigidly) is that
    link for every question a sheet asks about a mechanism. The merged part
    keeps the grounded member's name, else the name of a member that no rigid
    joint hangs from another, and `merged` records what went into it. Anything
    that is not a document with such a joint comes back as it was."""
    if not isinstance(doc, dict):
        return doc
    joints = doc.get("joints") or []
    rigid = [j for j in joints
             if j.get("motion") == "rigid" and not j.get("is_suppressed")]
    if not rigid:
        return doc
    parent = {}

    def top(n):
        while parent.setdefault(n, n) != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for j in rigid:
        parent[top(j["part_one"])] = top(j["part_two"])
    groups = {}
    for n in list(parent):
        groups.setdefault(top(n), []).append(n)
    parts = {p["name"]: p for p in doc.get("parts") or []}
    hung = {j["part_one"] for j in rigid}
    name_of, made = {}, {}
    for members in groups.values():
        members.sort()
        keep = next((m for m in members if parts.get(m, {}).get("is_grounded")),
                    next((m for m in members if m not in hung), members[0]))
        order = [keep] + [m for m in members if m != keep]
        bodies = []
        for m in order:
            bodies += parts[m].get("bodies") or [] if m in parts else [m]
        record = dict(parts.get(keep) or {"name": keep})
        record.update(name=keep, bodies=bodies, body_count=len(bodies),
                      is_grounded=any(parts.get(m, {}).get("is_grounded") for m in order),
                      merged=order[1:])
        made[keep] = record
        name_of.update({m: keep for m in members})
    out_parts = [made.pop(p["name"], p) for p in doc.get("parts") or []
                 if name_of.get(p["name"], p["name"]) == p["name"]]
    out_parts += list(made.values())
    out_joints = []
    for j in joints:
        if j in rigid:
            continue
        j = dict(j)
        for end in ("part_one", "part_two"):
            if end in j:
                j[end] = name_of.get(j[end], j[end])
        out_joints.append(j)
    return {**doc, "joints": out_joints, "parts": out_parts,
            "loose_bodies": [b for b in doc.get("loose_bodies") or [] if b not in name_of]}


class Machine:
    """The parts of a run folder's `joints.json`, found among the STEP's solids."""

    def __init__(self, sheet, joints_doc, state, solids):
        self.sheet, self.state, self.solids = sheet, state, solids
        self.doc = merge_rigid(joints_doc)
        self._map = None
        self._rest = {}

    # -- what must be there -------------------------------------------------
    def _need_doc(self):
        if self.sheet.get("frame") not in (None, "as_built"):
            raise CouldNotMeasure("joints are in world coordinates, so the sheet's "
                                  "frame must be as_built")
        if not isinstance(self.doc, dict):
            raise CouldNotMeasure("no joints.json was given")

    def active(self):
        self._need_doc()
        js = [j for j in self.doc.get("joints") or [] if not j.get("is_suppressed")]
        if not js:
            raise CouldNotMeasure("joints.json lists no joints")
        return js

    def chain(self):
        """(ordered joints, problems)."""
        return order_chain(self.active(), self.doc.get("parts"))

    def joint(self, n):
        """The n-th joint (from 1) of the chain."""
        ordered, problems = self.chain()
        if problems:
            raise CouldNotMeasure("the joints do not form a chain, so there is no "
                                  f"joint {n}: " + "; ".join(problems))
        if not 1 <= n <= len(ordered):
            raise CouldNotMeasure(f"the chain has {len(ordered)} joint(s), not {n}")
        return ordered[n - 1]

    # -- bodies and parts ---------------------------------------------------
    def mapping(self):
        if self._map is None:
            self._need_doc()
            bodies = (self.state or {}).get("bodies")
            if not bodies:
                raise CouldNotMeasure("no state.json (or none with bodies), so "
                                      "joints.json's body names cannot be matched "
                                      "to the STEP's solids")
            infos = []
            for s in self.solids:
                b = s.optimalBoundingBox()
                infos.append((s.Volume, (b.XMin, b.YMin, b.ZMin),
                              (b.XMax, b.YMax, b.ZMax)))
            found, missing = match_bodies(bodies, infos)
            if missing:
                raise CouldNotMeasure("no STEP solid matches the volume and box of "
                                      f"body {missing[:4]} in state.json")
            self._map = {name: self.solids[k] for name, k in found.items()}
        return self._map

    def part_names(self):
        self._need_doc()
        names = [p["name"] for p in self.doc.get("parts") or []]
        return names + [b for b in self.doc.get("loose_bodies") or []
                        if b not in names]

    def solids_of(self, part):
        for p in self.doc.get("parts") or []:
            if p["name"] == part:
                names = p.get("bodies") or []
                break
        else:
            names = [part]            # a loose body is a part of one body
        mapping = self.mapping()
        absent = [n for n in names if n not in mapping]
        if absent:
            raise CouldNotMeasure(f"part {part!r} names bodies the state does not "
                                  f"have: {absent}")
        return [mapping[n] for n in names]

    def below(self, part):
        """*part* and every part that moves with it (further down the chain)."""
        out, todo = {part}, [part]
        while todo:
            at = todo.pop()
            for j in self.active():
                if j["part_two"] == at and j["part_one"] not in out:
                    out.add(j["part_one"])
                    todo.append(j["part_one"])
        return out

    # -- poses --------------------------------------------------------------
    def pose(self, turns):
        """{part: solids} and {part: which turns moved it} with each (joint, deg)
        of *turns* applied about its exported axis, the joint furthest down the
        chain first, so an upstream turn carries the downstream axes with it."""
        ordered, _ = self.chain()
        depth = {j["name"]: k for k, j in enumerate(ordered)}
        out = {p: list(self.solids_of(p)) for p in self.part_names()}
        moved = {p: () for p in out}
        for n in sorted(range(len(turns)), key=lambda n: -depth[turns[n][0]["name"]]):
            j, deg = turns[n]
            axis, _ = axis_of(j)
            base = vec(*j["origin"])
            about = vec(*axis)
            for p in self.below(j["part_one"]):
                copies = []
                for s in out[p]:
                    c = s.copy()
                    c.rotate(base, about, deg)
                    copies.append(c)
                out[p] = copies
                moved[p] += (n,)
        return out, moved

    def rest_overlap(self, p, q):
        if (p, q) not in self._rest:
            self._rest[(p, q)] = shared_volume(self.solids_of(p), self.solids_of(q))
        return self._rest[(p, q)]

    def collision(self, turns, limit):
        """The first pair of parts that overlap by more than *limit* mm3 beyond
        what they overlapped in the exported pose, or None."""
        out, moved = self.pose(turns)
        names = sorted(out)
        for a in range(len(names)):
            for b in range(a + 1, len(names)):
                p, q = names[a], names[b]
                if moved[p] == moved[q]:
                    continue                   # they turned together
                excess = shared_volume(out[p], out[q]) - self.rest_overlap(p, q)
                if excess > limit:
                    return {"parts": [p, q], "overlap_mm3": round(excess, 3)}
        return None


# -- held: does the machine hold together -----------------------------------
# The scorer's own reading of "would it fall apart": each body slid along each
# axis inside its part, and each joint's moving side against the rest, must
# gain an overlap with something. Written apart from the kernel's `held` (it
# shares nothing with Intuition CAD's judgement); a fastener is a body the state marks
# as a library `fastener`, taken as held by its thread.
#
# The table is the plane z = 0 (Z up, as in every brief): a body or group whose
# lowest point is within HELD_TABLE_MM of it, above or below, rests on it and
# cannot be slid down (-z). Nothing else is ground. Without this a base standing
# on the table read as able to slide out -z (the step 9 robot-arm-4 run). Applied
# in `m_held_parts`; deliberately NOT in `m_apart`, see the comment there.

HELD_MOVE_MM = 1.5
HELD_HIT_MM3 = 0.5
HELD_NEAR_MM = 0.6
HELD_TABLE_MM = 0.05
HELD_DIRS = (("+x", (1, 0, 0)), ("-x", (-1, 0, 0)), ("+y", (0, 1, 0)),
             ("-y", (0, -1, 0)), ("+z", (0, 0, 1)), ("-z", (0, 0, -1)))


def _held_overlap(a, b):
    if not a.BoundBox.intersect(b.BoundBox):
        return 0.0
    try:
        return a.common(b).Volume
    except Exception:
        return HELD_HIT_MM3


def _held_near(a, b):
    box = a.BoundBox
    box.enlarge(HELD_NEAR_MM)
    if not box.intersect(b.BoundBox):
        return False
    try:
        return a.distToShape(b)[0] <= HELD_NEAR_MM
    except Exception:
        return False


class _Held:
    def __init__(self, solid_of, fasteners, others, move):
        self.solid, self.move = solid_of, move
        self.rest = {}
        groups = []                       # a bolt and its nut are one
        for f in sorted(fasteners):
            mine = [g for g in groups if any(
                _held_overlap(solid_of[f], solid_of[h]) > HELD_HIT_MM3
                or _held_near(solid_of[f], solid_of[h]) for h in g)]
            merged = {f}.union(*mine) if mine else {f}
            groups = [g for g in groups if g not in mine] + [merged]
        self.groups = []
        for g in groups:
            screwed = {o for o in others for f in g
                       if self.overlap0(f, o) > HELD_HIT_MM3}
            touching = {o for o in others for f in g
                        if o not in screwed and _held_near(solid_of[f], solid_of[o])}
            self.groups.append((sorted(g), screwed, touching))

    def overlap0(self, a, b):
        key = tuple(sorted((a, b)))
        if key not in self.rest:
            self.rest[key] = _held_overlap(self.solid[a], self.solid[b])
        return self.rest[key]

    def free(self, movers, fixed, dirs):
        """(directions left free, True when a fastener is screwed into both)."""
        go, stay = list(movers), list(fixed)
        for g, screwed, touching in self.groups:
            if screwed & movers and screwed & fixed:
                return [], True
            if (screwed & movers) or (not screwed and touching & movers
                                      and not touching & fixed):
                go += g
            else:
                stay += g
        out = []
        down = any(abs(self.solid[a].optimalBoundingBox().ZMin) <= HELD_TABLE_MM
                   for a in go)
        for label, d in dirs:
            if down and d[0] == 0 and d[1] == 0 and d[2] < 0:
                continue                  # the table is under it
            v = vec(*d) * self.move
            hit = False
            for a in go:
                moved = self.solid[a].copy()
                moved.translate(v)
                for b in stay:
                    if _held_overlap(moved, self.solid[b]) - self.overlap0(a, b) > HELD_HIT_MM3:
                        hit = True
                        break
                if hit:
                    break
            if not hit:
                out.append(label)
        return out, False


def m_held_parts(item, ctx):
    """Whether the machine holds together (see above). With `across_axis`
    only each joint is tested and its own axis is left out, revolute or not:
    "does the joint keep its moving side on", whatever the joint is made of (a
    pin, a snap, a living hinge), without asking whether a pin is retained
    along its axis or a body is held inside its part."""
    m = _machine(ctx)
    m._need_doc()
    move = float(item.get("move_mm", HELD_MOVE_MM))
    across = bool(item.get("across_axis"))
    mapping = m.mapping()
    marks = {b["name"]: b for b in (m.state or {}).get("bodies") or []}
    fasteners = {n for n in mapping
                 if ((marks.get(n) or {}).get("library") or {}).get("category") == "fastener"}
    part_of = {}
    for p in m.doc.get("parts") or []:
        for b in p.get("bodies") or []:
            if b not in mapping:
                raise CouldNotMeasure(f"part {p['name']!r} names body {b!r}, which "
                                      f"the state does not have")
            part_of[b] = p["name"]
    # a body in no part is an object of its own: neither tested nor in the way
    others = {n for n in mapping if n not in fasteners and n in part_of}
    h = _Held(mapping, fasteners, others, move)
    loose, report = [], {"bodies": {}, "joints": {}, "fasteners": sorted(fasteners),
                         "on_table": sorted(
                             n for n, s in mapping.items()
                             if abs(s.optimalBoundingBox().ZMin) <= HELD_TABLE_MM)}
    groups = {}
    for b in sorted(others):
        groups.setdefault(part_of[b], []).append(b)
    for part, bodies in groups.items():
        if len(bodies) < 2 or across:
            continue
        for b in bodies:
            free, _ = h.free({b}, set(bodies) - {b}, HELD_DIRS)
            report["bodies"][b] = free
            if free:
                loose.append(f"{b} slides out of {part} "
                             f"{', '.join(free)}")
    below = {}
    live = [j for j in m.doc.get("joints") or [] if not j.get("is_suppressed")]
    for j in live:
        below.setdefault(j["part_two"], []).append(j["part_one"])
    for j in live:
        carried, todo = {j["part_one"]}, [j["part_one"]]
        while todo:
            for c in below.get(todo.pop(), []):
                if c not in carried:
                    carried.add(c)
                    todo.append(c)
        movers = {b for b in others if part_of.get(b) in carried}
        fixed = others - movers
        if not movers or not fixed:
            continue
        axis, letter = axis_of(j)
        if across or j.get("motion") in ("slider", "cylindrical"):
            dirs = [(k, d) for k, d in HELD_DIRS
                    if abs(abs(sum(a * b for a, b in zip(d, axis))) - 1) > 1e-3]
        else:
            dirs = list(HELD_DIRS)
            if letter is None:
                dirs += [("+axis", tuple(axis)), ("-axis", tuple(-a for a in axis))]
        free, _ = h.free(movers, fixed, dirs)
        report["joints"][_label(j)] = free
        if free:
            loose.append(f"joint {_label(j)} comes apart {', '.join(free)}")
    report["move_mm"] = move
    report["across_axis"] = across
    return _result(not loose, report, "; ".join(loose[:6]))


# -- apart: can it be taken apart, so put together ---------------------------
# The scorer's own reading of "can it be built" (exp4, 2026-11-28: nine of ten
# designs held by sealing their servos in solid plastic). Every library
# fastener out; then any solid that slides clear of all that is left along
# +-X, +-Y or +-Z is taken out, repeatedly. Taking one out never traps another,
# so a design that leaves solids none of which can go has no such order at all.
# No snap or glue is credited: the scorer reads only the solids.
#
# The table (z = 0) is NOT a wall here, on purpose. `held` asks whether the
# finished machine stays together where it stands, so a body resting on the
# table cannot drop. `apart` asks whether an assembly ORDER exists, and a solid
# that rests on the table can still be lifted off it, turned over or built up
# from the other side; letting the table block -z would call a base, or an insert
# whose only way out is down, sealed in when nothing is sealed. A design whose
# only exit is -z therefore still passes: that is the looser reading, chosen
# because the item is a necessary condition for being buildable, never a proof.

APART_STEP_MM = 2.0
APART_FLOOR_MM = 0.25


def _apart_way(name, solid, rest, hit):
    """An axis *solid* leaves *rest* along, or None."""
    box = solid.BoundBox
    lows = (box.XMin, box.YMin, box.ZMin)
    highs = (box.XMax, box.YMax, box.ZMax)
    best = []
    for label, d in HELD_DIRS:
        i = next(k for k in range(3) if d[k])
        sign = d[i]
        own_lo = lows[i] if sign > 0 else -highs[i]
        far = [(o.BoundBox.XMax, o.BoundBox.YMax, o.BoundBox.ZMax)[i] if sign > 0
               else -(o.BoundBox.XMin, o.BoundBox.YMin, o.BoundBox.ZMin)[i]
               for _, o in rest]
        travel = max(far, default=own_lo) - own_lo
        best.append((travel, label, d, highs[i] - lows[i]))
    for travel, label, d, thick in sorted(best):
        if travel <= 0:
            return label
        step = max(APART_FLOOR_MM, min(APART_STEP_MM, thick / 2))
        k, clear = 1, True
        while clear and (k - 1) * step <= travel:
            moved = solid.copy()
            moved.translate(vec(*d) * min(k * step, travel + 0.01))
            for other, o in rest:
                if _held_overlap(moved, o) - hit(name, other) > HELD_HIT_MM3:
                    clear = False
                    break
            k += 1
        if clear:
            return label
    return None


def m_apart(item, ctx):
    m = _machine(ctx)
    m._need_doc()
    mapping = m.mapping()
    marks = {b["name"]: b for b in (m.state or {}).get("bodies") or []}
    left = {n: s for n, s in mapping.items()
            if ((marks.get(n) or {}).get("library") or {}).get("category") != "fastener"}
    rest0 = {}

    def hit(a, b):
        key = tuple(sorted((a, b)))
        if key not in rest0:
            rest0[key] = _held_overlap(mapping[a], mapping[b])
        return rest0[key]

    order = []
    while len(left) > 1:
        gone = None
        for n in sorted(left, key=lambda k: abs(left[k].Volume)):
            way = _apart_way(n, left[n], [(o, left[o]) for o in left if o != n], hit)
            if way:
                gone = (n, way)
                break
        if gone is None:
            break
        order.append(f"{gone[0]} {gone[1]}")
        del left[gone[0]]
    sealed = sorted(left) if len(left) > 1 else []
    report = {"taken_out": order, "sealed": sealed,
              "fasteners_out": sorted(set(mapping) - set(left) - {o.split()[0] for o in order})}
    return _result(not sealed, report,
                   f"with the fasteners out, {', '.join(sealed)} cannot be taken apart "
                   f"along X, Y or Z" if sealed else "")


def _machine(ctx):
    if ctx.machine is None:
        ctx.machine = Machine(ctx.sheet, ctx.joints, ctx.state, ctx.model.solids)
    return ctx.machine


def _label(j):
    return j.get("name") or "?"


def m_count_joints(item, ctx):
    m = _machine(ctx)
    js = m.active()
    if "motion" in item:
        js = [j for j in js if j.get("motion") == item["motion"]]
    ok, why = _count_ok(item, len(js))
    measured = {"joints": [_label(j) for j in js]}
    if item.get("chained"):
        ordered, problems = order_chain(m.active(), m.doc.get("parts"))
        if problems:
            ok, why = False, "; ".join(problems)
        else:
            measured["chain"] = [f"{j['part_two']} -> {j['part_one']}" for j in ordered]
    return _result(ok, measured, why)


def m_position_joint_axis(item, ctx):
    j = _machine(ctx).joint(item["joint"])
    _, letter = axis_of(j)
    origin = j.get("origin")
    if not (isinstance(origin, list) and len(origin) == 3):
        raise CouldNotMeasure(f"joint {_label(j)!r} has no origin")
    want = item["axis"].lower()
    bad = []
    if letter != want:
        bad.append(f"axis {letter or 'not along an axis'}, not {want}")
    # The point is given in the two coordinates square to the axis.
    keep = [i for i in range(3) if "xyz"[i] != want]
    off = math.hypot(origin[keep[0]] - item["through_mm"][0],
                     origin[keep[1]] - item["through_mm"][1])
    if off > item["tol_mm"] + 1e-9:
        bad.append(f"the axis passes {off:.2f} mm from the point, over "
                   f"{item['tol_mm']}")
    return _result(not bad, {"joint": _label(j), "axis": letter,
                             "origin_mm": origin, "off_mm": round(off, 3)},
                   "; ".join(bad))


def m_position_joint_axes_alike(item, ctx):
    m = _machine(ctx)
    letters = {}
    for n in item["joints"]:
        j = m.joint(n)
        letters[_label(j)] = axis_of(j)[1]
    bad = []
    if len(set(letters.values())) != 1 or None in letters.values():
        bad.append(f"the axes differ: {letters}")
    elif item.get("horizontal") and "z" in letters.values():
        bad.append("the axes are vertical")
    return _result(not bad, {"axes": letters}, "; ".join(bad))


def _horizontal_points(solid):
    pts = [v.Point for v in solid.Vertexes]
    try:
        pts += solid.tessellate(REACH_DEFLECTION)[0]
    except Exception:   # noqa: BLE001 — the vertices alone still bound it
        pass
    return pts


def m_size_reach(item, ctx):
    m = _machine(ctx)
    base = m.joint(item["from_joint"])
    last = m.joint(item["to_joint"])
    _, letter = axis_of(base)
    if letter != "z":
        raise CouldNotMeasure("reach is horizontal distance from a vertical axis; "
                              f"joint {_label(base)!r} turns about {letter}")
    cx, cy = base["origin"][0], base["origin"][1]
    best = (-1.0, None)
    for part in m.below(last["part_one"]):
        for s in m.solids_of(part):
            for p in _horizontal_points(s):
                d = math.hypot(p.x - cx, p.y - cy)
                if d > best[0]:
                    best = (d, p)
    reach, p = best
    want = item.get("towards", [1.0, 0.0])
    angle = abs(math.degrees(math.atan2(p.y - cy, p.x - cx)
                             - math.atan2(want[1], want[0])))
    angle = min(angle, 360.0 - angle)
    bad = []
    if reach < item["min_mm"] - 1e-9:
        bad.append(f"reaches {reach:.1f} mm from the base axis, under {item['min_mm']}")
    tol = item.get("tol_deg", 10.0)
    if angle > tol + 1e-9:
        bad.append(f"the tip is {angle:.1f} deg off the wanted direction, over {tol}")
    return _result(not bad, {"reach_mm": round(reach, 2), "off_deg": round(angle, 2),
                             "tip_mm": [round(p.x, 2), round(p.y, 2), round(p.z, 2)]},
                   "; ".join(bad))


def servo_bodies(solids, item):
    """The solids that match the servo stand-in: bounding box in some
    axis-aligned orientation, and volume."""
    want = sorted(item["box_mm"])
    tol = item["tol_mm"]
    frac = item.get("volume_tol", 0.04)
    found = []
    for s in solids:
        box = Box.of([s])
        got = sorted(box.size(i) for i in range(3))
        if (all(abs(a - b) <= tol + 1e-9 for a, b in zip(got, want))
                and abs(s.Volume - item["volume_mm3"]) <= frac * item["volume_mm3"]):
            found.append(s)
    return found


def m_count_servos(item, ctx):
    found = servo_bodies(ctx.model.solids, item)
    ok, why = _count_ok(item, len(found))
    return _result(ok, {"servos": len(found)}, why)


def _shaft_axes(solid, item):
    """(point on axis, unit direction) of each cylinder face of the shaft's size."""
    out = []
    lo = (item["shaft_mm"] - item["shaft_tol_mm"]) / 2.0
    hi = (item["shaft_mm"] + item["shaft_tol_mm"]) / 2.0
    for f in solid.Faces:
        cyl = cylinder_of(f)
        if cyl is None:
            continue
        c, a, r, _, _ = cyl
        if lo - 1e-9 <= r <= hi + 1e-9:
            out.append(((c.x, c.y, c.z), (a.x, a.y, a.z)))
    return out


def m_position_servo_axes(item, ctx):
    m = _machine(ctx)
    servos = servo_bodies(ctx.model.solids, item)
    if not servos:
        return _result(False, {"servos": 0}, "no servo stand-in to drive a joint")
    shafts = [_shaft_axes(s, item) for s in servos]
    joints = m.chain()[0] or m.active()
    tol = item["axis_tol_mm"]
    reach = []
    for j in joints:
        direction, _ = axis_of(j)
        ok = []
        for k, axes in enumerate(shafts):
            for point, d in axes:
                if (parallel_within(direction, d, AXIS_PARALLEL_DEG)
                        and line_distance(point, j["origin"], direction) <= tol + 1e-9):
                    ok.append(k)
                    break
        reach.append(set(ok))

    def assign(n, taken):
        # Each joint needs a servo of its own: try the assignments.
        if n == len(joints):
            return True
        return any(assign(n + 1, taken | {k}) for k in reach[n] - taken)

    ok = assign(0, frozenset())
    names = {_label(j): len(r) for j, r in zip(joints, reach)}
    bad = []
    if not ok:
        none = [_label(j) for j, r in zip(joints, reach) if not r]
        bad.append("no servo shaft on the axis of " + ", ".join(none) if none
                   else "the joints cannot each have a servo of their own")
    return _result(ok, {"servos": len(servos), "joints": len(joints),
                        "servos_on_axis": names}, "; ".join(bad))


def m_motion_sweep(item, ctx):
    m = _machine(ctx)
    step = item.get("step_deg", 5.0)
    limit = item.get("max_mm3", 1.0)
    first = None
    report, chosen = [], {}
    for sw in item["sweeps"]:
        j = m.joint(sw["joint"])
        both = "both_ways_deg" in sw
        deg = sw["both_ways_deg"] if both else sw["either_way_deg"]
        reached = {}
        for sign in (1, -1):
            clear, hit = 0.0, None
            for a in sweep_angles(deg, step):
                hit = m.collision([(j, sign * a)], limit)
                if hit:
                    hit = dict(hit, joint=_label(j), angle_deg=sign * a)
                    break
                clear = a
            reached[sign] = (clear, hit)
        if both:
            for sign in (1, -1):
                if first is None and reached[sign][1]:
                    first = reached[sign][1]
        else:
            # whichever sign is more favourable: clear furthest, a tie going to +
            pick = max((1, -1), key=lambda s: (reached[s][0], s == 1))
            chosen[sw["joint"]] = pick
            if first is None and reached[pick][1]:
                first = reached[pick][1]
        report.append({"joint": _label(j),
                       "clear_to_deg": {"+": reached[1][0], "-": reached[-1][0]},
                       **({} if both else {"chosen_sign": chosen[sw["joint"]]})})
    combined = None
    if item.get("combined"):
        turns = [(m.joint(c["joint"]), chosen.get(c["joint"], 1) * c["deg"])
                 for c in item["combined"]]
        hit = m.collision(turns, limit)
        combined = {"turns": [[_label(j), a] for j, a in turns], "collides": bool(hit)}
        if hit and first is None:
            first = dict(hit, joint="combined", angle_deg=[a for _, a in turns])
    why = ""
    if first:
        a = first["angle_deg"]
        at = (f"at {a:+g} deg" if not isinstance(a, list)
              else "with " + ", ".join(f"{n} at {g:+g} deg"
                                       for (n, _), g in zip(combined["turns"], a)))
        why = (f"{first['joint']} collides {at}: {first['parts'][0]} and "
               f"{first['parts'][1]} overlap by {first['overlap_mm3']} mm3 more "
               f"than at rest")
    return _result(first is None, {"sweeps": report, "combined": combined,
                                   "first_collision": first}, why)


def m_size_envelope(item, ctx):
    bed, tall = item["bed_mm"], item["max_height_mm"]
    bad, worst = [], []
    for s in ctx.model.select(item.get("body", "all")):
        box = Box.of([s])
        ext = [box.size(i) for i in range(3)]
        worst.append([round(e, 1) for e in ext])
        if fits_bed(ext, bed, tall) is None:
            bad.append(f"a body {ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm fits no "
                       f"way up on {bed[0]:g} x {bed[1]:g} mm and {tall:g} mm tall")
    return _result(not bad, {"bodies": len(worst), "extents_mm": worst},
                   "; ".join(bad[:5]))


def m_size_footprint(item, ctx):
    """The grounded part's extent in plan (x and y) against a rectangle it must
    fit within, as built: every body of every part `joints.json` marks
    grounded, else the part the chain starts from."""
    m = _machine(ctx)
    m._need_doc()
    names = [p["name"] for p in m.doc.get("parts") or [] if p.get("is_grounded")]
    if not names:
        ordered, problems = m.chain()
        if not ordered:
            raise CouldNotMeasure("no part is marked grounded and the joints "
                                  "are no chain, so there is no base to measure"
                                  + (": " + "; ".join(problems) if problems else ""))
        names = [ordered[0]["part_two"]]
    box = Box.of([s for n in names for s in m.solids_of(n)])
    ext = [box.size(0), box.size(1)]
    cap = item["max_mm"]
    ok = ((ext[0] <= cap[0] + 1e-6 and ext[1] <= cap[1] + 1e-6)
          or (ext[0] <= cap[1] + 1e-6 and ext[1] <= cap[0] + 1e-6))
    why = ("" if ok else f"the grounded part ({', '.join(names)}) is "
           f"{ext[0]:.1f} x {ext[1]:.1f} mm in plan, over {cap[0]:g} x {cap[1]:g}")
    return _result(ok, {"parts": names, "extent_mm": [round(e, 2) for e in ext],
                        "lowest_mm": round(box.lo[2], 2)}, why)


# ── a hinged box and a payload arm: kinds written for the two briefs that are
#    asked the way a person asks (`jewellery-box`, `arm-payload`; BENCHMARK.md
#    3.3). Every one that reads a joint goes through `Machine`. ───────────────

#: Standard gravity (m/s2), for the statics.
GRAVITY = 9.81
#: A joint's axis is "the hinge's" when a cylinder lies on its line this closely.
HINGE_LINE_MM = 0.5


def convex_hull(points):
    """The convex hull of 2-D points as a counter-clockwise list (Andrew)."""
    pts = sorted(set((round(x, 6), round(y, 6)) for x, y in points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def hull_margin(point, hull):
    """Signed distance (mm) from *point* to the nearest edge line of a
    counter-clockwise *hull*: positive inside, negative outside (for a point
    outside, the distance to the worst edge's line, which is at most its
    distance to the polygon, so the sign is exact and the size a bound)."""
    if len(hull) < 3:
        raise CouldNotMeasure("the support outline has fewer than three corners")
    worst = math.inf
    for k in range(len(hull)):
        a, b = hull[k], hull[(k + 1) % len(hull)]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length < 1e-9:
            continue
        d = ((b[0] - a[0]) * (point[1] - a[1])
             - (b[1] - a[1]) * (point[0] - a[0])) / length
        worst = min(worst, d)
    return worst


def line_crosses_box(origin, direction, lo, hi, pad=0.0):
    """Whether the infinite line through *origin* along *direction* meets the
    box lo..hi grown by *pad* on every side (the slab method)."""
    t0, t1 = -math.inf, math.inf
    for i in range(3):
        a, b = lo[i] - pad, hi[i] + pad
        if abs(direction[i]) < 1e-12:
            if not a - 1e-9 <= origin[i] <= b + 1e-9:
                return False
            continue
        u, v = (a - origin[i]) / direction[i], (b - origin[i]) / direction[i]
        t0, t1 = max(t0, min(u, v)), min(t1, max(u, v))
    return t0 <= t1 + 1e-9


def static_terms(origin, direction, masses, payload=None):
    """The gravity torque about a horizontal axis, term by term.

    *masses* are (name, grams, (x, y, z) in mm); *payload* the same or None.
    Each term's lever is the horizontal offset square to the axis, signed, and
    its torque is grams x 1e-3 x g x lever x 1e-3 in N.m (about the axis, as
    `axis . (r x F)` with F straight down). Returns (terms, signed total N.m).
    """
    terms, total = [], 0.0
    for name, grams, com in list(masses) + ([payload] if payload else []):
        r = [com[i] - origin[i] for i in range(3)]
        # axis . (r x (0, 0, -f)) = f * (dy*rx - dx*ry)
        lever = direction[1] * r[0] - direction[0] * r[1]
        nm = grams * 1e-3 * GRAVITY * lever * 1e-3
        total += nm
        terms.append({"body": name, "grams": round(grams, 3),
                      "lever_mm": round(lever, 2), "torque_nm": round(nm, 5)})
    return terms, total


def m_size_outside(item, ctx):
    """The outside of the closed box, whichever way up it was built, read TWO
    ways, because "about 80 x 60 x 45 outside" reads two ways: the box body
    (the three outermost large flat-face distances, as `size/extent` by faces
    reads them, so a hinge knuckle's end does not count) and the whole part
    (its bounding box, knuckles and all). Either one within the tolerance of
    the stated sizes (both sorted) passes, and the result says which. exp3
    (2026-11-27): every agent sized the WHOLE part, hinge included, to 60 mm,
    and the body-only reading failed all nine runs."""
    body = m_size_extent({"by": "faces", "mm": [0, 0, 0], "tol_mm": 1e9,
                          "body": "all"}, ctx)["measured"]["mm"]
    box = Box.of(ctx.model.solids)
    whole = [box.size(i) for i in range(3)]
    want = sorted(item["mm"])
    tol = item["tol_mm"]

    def misses(got):
        return [f"{h:.1f} where {w:g} +- {tol:g} was asked"
                for h, w in zip(sorted(got), want) if abs(h - w) > tol + 1e-9]

    bad_body, bad_whole = misses(body), misses(whole)
    ok = not bad_body or not bad_whole
    reading = ("the box body" if not bad_body else "the whole part, hinge included"
               if not bad_whole else None)
    return _result(ok, {"body_mm": [round(e, 2) for e in body],
                        "whole_mm": [round(e, 2) for e in whole],
                        "sorted_mm": [round(e, 2) for e in sorted(body)],
                        "passed_as": reading},
                   "" if ok else "the box body: " + "; ".join(bad_body)
                   + "; the whole part: " + "; ".join(bad_whole))


def m_position_joint_orientation(item, ctx):
    j = _machine(ctx).joint(item["joint"])
    _, letter = axis_of(j)
    want = item["axis"]
    ok = (letter == "z") if want == "Z" else (letter in ("x", "y"))
    return _result(ok, {"joint": _label(j), "axis": letter},
                   "" if ok else f"turns about {letter or 'a slanted axis'}, "
                   f"not {'the vertical' if want == 'Z' else 'a horizontal axis'}")


def m_position_joint_at_edge(item, ctx):
    """The joint's axis is horizontal, level with the box's height, and in
    plan within a fraction of the box's length of one of its sides: it is AT
    an edge. Where the pin sits in height is not read (the lid split, the rim
    and the top edge are all hinges at the back)."""
    m = _machine(ctx)
    j = m.joint(item["joint"])
    _, letter = axis_of(j)
    box = Box.of(ctx.model.solids)
    o = j.get("origin")
    if not (isinstance(o, list) and len(o) == 3):
        raise CouldNotMeasure(f"joint {_label(j)!r} has no origin")
    bad = []
    measured = {"joint": _label(j), "axis": letter, "origin_mm": o}
    if letter not in ("x", "y"):
        bad.append(f"the axis is {letter or 'slanted'}, not horizontal")
    else:
        across = 1 if letter == "x" else 0
        near = min(o[across] - box.lo[across], box.hi[across] - o[across])
        frac = near / max(box.size(across), 1e-9)
        measured.update(edge_mm=round(near, 2), fraction=round(frac, 3),
                        across_mm=round(box.size(across), 2))
        if frac > item["within_fraction"] + 1e-9:
            bad.append(f"the axis is {near:.1f} mm from the nearest side, "
                       f"{100 * frac:.0f} % of the box across it (over "
                       f"{100 * item['within_fraction']:.0f} %)")
        if not box.lo[2] - 1e-6 <= o[2] <= box.hi[2] + 1e-6:
            bad.append(f"the axis is at height {o[2]:.1f}, outside the box")
    return _result(not bad, measured, "; ".join(bad))


def _coaxial_cylinders(solids, origin, direction, tol):
    """Every cylindrical face lying on the line through *origin* along
    *direction*: its solid's index, radius, whether it is a boss (convex) or a
    bore, and its extent along the line."""
    out = []
    d = vec(*direction)
    o = vec(*origin)
    for k, solid in enumerate(solids):
        for f in solid.Faces:
            cyl = cylinder_of(f)
            if cyl is None:
                continue
            centre, axis, radius, span, ts = cyl
            if abs(axis.dot(d)) < math.cos(math.radians(AXIS_PARALLEL_DEG)):
                continue
            if distance_to_line(centre, o, d) > tol:
                continue
            u0, u1, v0, v1 = f.ParameterRange
            pm = f.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
            foot = centre + axis * (pm - centre).dot(axis)
            radial = pm - foot
            if radial.Length < 1e-9:
                continue
            radial.normalize()
            eps = min(0.05, radius * 0.25)
            boss = solid.isInside(pm - radial * eps, 1e-7, True)
            base = (centre - o).dot(d)
            ends = [base + t * axis.dot(d) for t in ts]
            out.append({"solid": k, "radius": radius, "boss": boss,
                        "span_deg": span, "a0": min(ends), "a1": max(ends)})
    return out


def m_interference_hinge_fit(item, ctx):
    """The pin and the bores it turns in, read off the joint's own axis: each
    bore on that line is paired with the largest boss on it, from ANOTHER
    solid, that goes into it (radius no bigger, the two overlapping along the
    axis), and the diametral clearance of each pair must be in the range. A pin
    printed onto the lid counts as a pin; so does a separate one."""
    m = _machine(ctx)
    j = m.joint(item["joint"])
    direction, _ = axis_of(j)
    cyls = _coaxial_cylinders(ctx.model.solids, j["origin"], direction,
                              item.get("axis_tol_mm", HINGE_LINE_MM))
    bosses = [c for c in cyls if c["boss"]]
    bores = [c for c in cyls if not c["boss"]]
    if not bores:
        return _result(False, {"bosses": len(bosses), "bores": 0},
                       "no bore lies on the joint's axis")
    pairs, loose = [], []
    for b in bores:
        fits = [c for c in bosses
                if c["solid"] != b["solid"] and c["radius"] <= b["radius"] + 1e-6
                and min(c["a1"], b["a1"]) - max(c["a0"], b["a0"]) > 0.5]
        if not fits:
            loose.append(round(2 * b["radius"], 3))
            continue
        pin = max(fits, key=lambda c: c["radius"])
        pairs.append(round(2 * (b["radius"] - pin["radius"]), 3))
    pairs = sorted(set(pairs))
    bad = []
    if not pairs:
        bad.append("no pin lies in a bore on the joint's axis")
    if loose:
        bad.append(f"bore(s) of {sorted(set(loose))} mm on the axis hold no pin")
    out = [c for c in pairs if not in_range(c, item["diametral_mm"])]
    if out:
        bad.append(f"diametral clearance {out} mm is outside "
                   f"{item['diametral_mm']}")
    return _result(not bad, {"diametral_mm": pairs, "bores": len(bores),
                             "bosses": len(bosses), "bores_without_pin": loose},
                   "; ".join(bad))


def m_interference_joint_closed(item, ctx):
    """The two parts a joint joins, as exported (closed): they share at most
    `max_mm3`, and the lower one's top rim is nowhere more than `max_gap_mm`
    from the other (the rim rule of `interference/overlap`, run on the pair).
    The base is the part whose lowest point is lower."""
    m = _machine(ctx)
    j = m.joint(item["joint"])
    one, two = j["part_one"], j["part_two"]
    sets = {one: m.solids_of(one), two: m.solids_of(two)}
    low, high = sorted((one, two), key=lambda p: Box.of(sets[p]).lo[2])
    import types
    shim = types.SimpleNamespace(model=types.SimpleNamespace(
        select=lambda name: sets[name]))
    res = m_interference_overlap({"a": low, "b": high,
                                  "max_mm3": item.get("max_mm3", 1.0),
                                  "max_gap_mm": item["max_gap_mm"]}, shim)
    res["measured"].update(base=low, lid=high)
    return res


def _tip(m, base, last):
    """(horizontal distance from the base axis, the point) of the farthest
    point of the last joint's moving side."""
    _, letter = axis_of(base)
    if letter != "z":
        raise CouldNotMeasure("reach is horizontal distance from a vertical "
                              f"axis; joint {_label(base)!r} turns about {letter}")
    cx, cy = base["origin"][0], base["origin"][1]
    best = (-1.0, None)
    for part in m.below(last["part_one"]):
        for s in m.solids_of(part):
            for p in _horizontal_points(s):
                d = math.hypot(p.x - cx, p.y - cy)
                if d > best[0]:
                    best = (d, p)
    return best


def m_size_reach_distance(item, ctx):
    m = _machine(ctx)
    reach, p = _tip(m, m.joint(item["from_joint"]), m.joint(item["to_joint"]))
    bad = []
    if reach < item["min_mm"] - 1e-9:
        bad.append(f"reaches {reach:.1f} mm from the base axis, under {item['min_mm']}")
    if "max_mm" in item and reach > item["max_mm"] + 1e-9:
        bad.append(f"reaches {reach:.1f} mm from the base axis, over {item['max_mm']}")
    return _result(not bad, {"reach_mm": round(reach, 2),
                             "tip_mm": [round(p.x, 2), round(p.y, 2), round(p.z, 2)]},
                   "; ".join(bad))


def m_position_arm_level(item, ctx):
    """As exported, the arm is straight out: the line from the shoulder's axis
    to the far tip is within `max_deg` of horizontal."""
    m = _machine(ctx)
    shoulder = m.joint(item["shoulder_joint"])
    _, p = _tip(m, m.joint(item["base_joint"]), m.joint(item["to_joint"]))
    o = shoulder["origin"]
    run = math.hypot(p.x - o[0], p.y - o[1])
    slope = math.degrees(math.atan2(p.z - o[2], max(run, 1e-9)))
    ok = abs(slope) <= item["max_deg"] + 1e-9
    return _result(ok, {"slope_deg": round(slope, 2), "run_mm": round(run, 1),
                        "rise_mm": round(p.z - o[2], 1)},
                   "" if ok else f"the tip is {slope:+.1f} deg off horizontal "
                   f"from the shoulder, over {item['max_deg']}")


def m_position_servo_on_axis(item, ctx):
    """Each joint of the chain has a servo block of its own that its axis
    passes through (the box grown by `axis_tol_mm`): a servo drives a joint
    where its body is on the joint's line. The shaft is not read: the brief's
    stand-in is a plain block."""
    m = _machine(ctx)
    servos = servo_bodies(ctx.model.solids, item)
    if not servos:
        return _result(False, {"servos": 0}, "no servo stand-in to drive a joint")
    boxes = [Box.of([s]) for s in servos]
    joints = m.chain()[0] or m.active()
    tol = item["axis_tol_mm"]
    reach = []
    for j in joints:
        direction, _ = axis_of(j)
        reach.append({k for k, b in enumerate(boxes)
                      if line_crosses_box(j["origin"], direction, b.lo, b.hi, tol)})

    def assign(n, taken):
        if n == len(joints):
            return True
        return any(assign(n + 1, taken | {k}) for k in reach[n] - taken)

    ok = assign(0, frozenset())
    bad = []
    if not ok:
        none = [_label(j) for j, r in zip(joints, reach) if not r]
        bad.append("no servo body on the axis of " + ", ".join(none) if none
                   else "the joints cannot each have a servo of their own")
    return _result(ok, {"servos": len(servos), "joints": len(joints),
                        "servos_on_axis": {_label(j): len(r)
                                           for j, r in zip(joints, reach)}},
                   "; ".join(bad))


def _part_bodies(m, part):
    names = next((p.get("bodies") for p in m.doc.get("parts") or []
                  if p["name"] == part), None)
    return names or [part]


def _body_masses(m, item, ctx):
    """[(name, grams, centre of mass, how)] for EVERY body of the machine.

    A servo stand-in weighs `servo_g`; any other body weighs its volume times
    `density_g_cm3`. Every solid of the STEP must be a body of the state and
    every body a part's, or the weight of something would be left out of the
    sum: that is could-not-measure, never a lighter arm."""
    mapping = m.mapping()
    if len(mapping) != len(ctx.model.solids):
        raise CouldNotMeasure(
            f"the STEP has {len(ctx.model.solids)} solids and state.json "
            f"{len(mapping)} bodies that match them, so some weight would be "
            f"left out")
    servo_ids = {id(s) for s in servo_bodies(ctx.model.solids, item)}
    out, seen = [], set()
    for part in m.part_names():
        for name, s in zip(_part_bodies(m, part), m.solids_of(part)):
            seen.add(name)
            c = s.CenterOfMass
            if id(s) in servo_ids:
                out.append((name, item["servo_g"], (c.x, c.y, c.z), "servo"))
            else:
                out.append((name, s.Volume / 1000.0 * item["density_g_cm3"],
                            (c.x, c.y, c.z), "volume x density"))
    left = sorted(set(mapping) - seen)
    if left:
        raise CouldNotMeasure(f"bodies {left[:4]} are in no part of joints.json, "
                              f"so their weight cannot be placed")
    return out


def m_motion_static_torque(item, ctx):
    """The torque each horizontal joint must hold, as exported, from gravity.

    Outboard of a joint: its moving part and every part further down the
    chain. Each body weighs what `_body_masses` says, at its exact centre of
    mass; the payload hangs at the far tip. Every term is reported with its
    lever. Static only (no acceleration, no wires, no friction), the printed
    parts solid at the stated density."""
    m = _machine(ctx)
    chain, problems = m.chain()
    if problems:
        raise CouldNotMeasure("the joints are no chain: " + "; ".join(problems))
    masses = _body_masses(m, item, ctx)
    by_name = {n: (n, g, c) for n, g, c, _ in masses}
    how = {n: h for n, _, _, h in masses}
    _, tip = _tip(m, m.joint(item["base_joint"]), chain[-1])
    payload = ("payload", item["payload_g"], (tip.x, tip.y, tip.z))
    wanted = ([m.joint(n) for n in item["joints"]] if "joints" in item else chain)
    wanted = [j for j in wanted if axis_of(j)[1] in ("x", "y")]
    if not wanted:
        raise CouldNotMeasure("no joint turns about a horizontal axis")
    rating, report, bad = item["rating_nm"], [], []
    for j in wanted:
        direction, _ = axis_of(j)
        outboard = [n for part in m.below(j["part_one"])
                    for n in _part_bodies(m, part)]
        terms, total = static_terms(j["origin"], direction,
                                    [by_name[n] for n in outboard], payload)
        for t in terms:
            t["how"] = how.get(t["body"], "payload")
        held = abs(total)
        report.append({"joint": _label(j), "origin_mm": j["origin"],
                       "torque_nm": round(held, 5), "rating_nm": rating,
                       "margin_nm": round(rating - held, 5), "terms": terms})
        if held > rating + 1e-9:
            bad.append(f"{_label(j)} must hold {held:.4f} N.m, over the "
                       f"{rating} N.m the servo is given")
    return _result(not bad, {"payload_g": item["payload_g"], "joints": report},
                   "; ".join(bad))


def m_position_balance(item, ctx):
    """The centre of mass of the whole machine and its payload, as exported,
    over the base's footprint: the convex hull, in plan, of the grounded
    part's points within `foot_band_mm` of its lowest. The margin is signed
    (mm to the nearest edge line). As exported only: the arm turned another
    way is not tried."""
    m = _machine(ctx)
    chain, problems = m.chain()
    if problems:
        raise CouldNotMeasure("the joints are no chain: " + "; ".join(problems))
    masses = _body_masses(m, item, ctx)
    _, tip = _tip(m, m.joint(item["base_joint"]), chain[-1])
    allm = [(g, c) for _, g, c, _ in masses] + [(item["payload_g"],
                                                 (tip.x, tip.y, tip.z))]
    total = sum(g for g, _ in allm)
    com = [sum(g * c[i] for g, c in allm) / total for i in range(3)]
    grounded = [p["name"] for p in m.doc.get("parts") or [] if p.get("is_grounded")]
    if not grounded:
        grounded = [chain[0]["part_two"]]
    solids = [s for n in grounded for s in m.solids_of(n)]
    low = Box.of(solids).lo[2]
    band = item.get("foot_band_mm", 1.0)
    pts = [(p.x, p.y) for s in solids for p in _horizontal_points(s)
           if p.z <= low + band]
    hull = convex_hull(pts)
    margin = hull_margin((com[0], com[1]), hull)
    need = item.get("min_margin_mm", 0.0)
    ok = margin >= need - 1e-9
    if ok:
        why = ""
    elif margin < 0:
        why = f"the centre of mass is {-margin:.1f} mm outside the base's footprint"
    else:
        why = f"the centre of mass is {margin:.1f} mm inside the edge, under {need}"
    return _result(ok, {"total_g": round(total, 1),
                        "com_mm": [round(c, 1) for c in com],
                        "foot_corners": len(hull), "margin_mm": round(margin, 1),
                        "grounded": grounded}, why)

# ── a cantilever, read off the sections (shelf-bracket-load) ───────────────

#: Stations a cantilever is cut at between the bracket's back and the load.
CANTILEVER_STATIONS = 80
#: Wire discretisation of a section's outline (mm): a round hole of 5 mm
#: diameter is read to 0.2 % of its area.
SECTION_DEFLECTION_MM = 0.02


def polygon_moments(pts):
    """(area, first moment about v = 0, second moment about v = 0) of the
    closed polygon *pts* of (u, v), the area positive whichever way it is
    wound. Pure arithmetic: the shoelace sums."""
    a = sv = ivv = 0.0
    n = len(pts)
    for k in range(n):
        u0, v0 = pts[k]
        u1, v1 = pts[(k + 1) % n]
        cross = u0 * v1 - u1 * v0
        a += cross
        sv += cross * (v0 + v1)
        ivv += cross * (v0 * v0 + v0 * v1 + v1 * v1)
    a, sv, ivv = a / 2.0, sv / 6.0, ivv / 12.0
    if a < 0:
        a, sv, ivv = -a, -sv, -ivv
    return a, sv, ivv


def point_in_polygon(p, pts):
    """Even-odd test of the point *p* against the polygon *pts*."""
    x, y = p
    inside = False
    n = len(pts)
    for k in range(n):
        x0, y0 = pts[k]
        x1, y1 = pts[(k + 1) % n]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


def section_properties(polygons):
    """The cross-section made of *polygons* (closed outlines of (u, v)): an
    outline inside an odd number of others is a hole. Returns area, the
    centroid's v, the second moment about the horizontal axis through that
    centroid, and the lowest and highest v of the material.

    Several disjoint pieces are ONE section (the parallel-axis theorem is in
    the sums), which is what a beam of two joined pieces is.
    """
    area = sv = ivv = 0.0
    vmin, vmax = math.inf, -math.inf
    for i, pts in enumerate(polygons):
        depth = sum(1 for j, other in enumerate(polygons)
                    if j != i and point_in_polygon(pts[0], other))
        sign = 1.0 if depth % 2 == 0 else -1.0
        a, s, iv = polygon_moments(pts)
        area, sv, ivv = area + sign * a, sv + sign * s, ivv + sign * iv
        if sign > 0:
            vmin = min(vmin, min(p[1] for p in pts))
            vmax = max(vmax, max(p[1] for p in pts))
    if area <= 1e-9:
        return None
    vc = sv / area
    return {"area": area, "centroid_v": vc, "i": ivv - area * vc * vc,
            "vmin": vmin, "vmax": vmax}


def cantilever_numbers(stations, force_n, load_at, e_mpa):
    """The tip deflection and the largest bending stress of a cantilever
    whose section at each station is known.

    *stations* are (s, h, i, c): the distance from the wall, the station's
    length, the section's second moment (mm4) and its farthest fibre from the
    neutral axis (mm). The load F acts at *load_at* mm from the wall, so the
    moment at s is F (load_at - s) and the unit-load method gives the
    deflection under the load, y = sum F (L - s)^2 h / (E I), exact for any
    I(s) up to the stations' own sampling. A uniform section is F L^3 /
    (3 E I). Stress is M c / I at each station.
    """
    y = 0.0
    worst = (0.0, None)
    for s, h, i, c in stations:
        arm = load_at - s
        y += force_n * arm * arm * h / (e_mpa * i)
        stress = force_n * arm * c / i
        if stress > worst[0]:
            worst = (stress, s)
    return y, worst


def _outline(wire):
    pts = wire.discretize(Deflection=SECTION_DEFLECTION_MM)
    return [(p.x, p.y, p.z) for p in pts]


def cantilever_report(item, ctx):
    """The beam arithmetic of a `size/cantilever` item, cached per sheet."""
    key = ("cantilever", item["axis"], item["up"], item["wall_at_mm"],
           item["load_at_mm"], item["load_n"], item["e_gpa"])
    cache = ctx.__dict__.setdefault("cache", {})
    if key in cache:
        return cache[key]
    a, up = AXIS_INDEX[item["axis"]], AXIS_INDEX[item["up"]]
    if a == up:
        raise CouldNotMeasure("the beam axis and the up axis are the same")
    u = ({0, 1, 2} - {a, up}).pop()
    solids = ctx.model.solids
    box = Box.of(solids)
    wall, load_at = item["wall_at_mm"], item["load_at_mm"]
    s0 = max(box.lo[a] - wall, 0.0)
    s1 = min(box.hi[a] - wall, load_at)
    if s1 - s0 < 1.0:
        raise CouldNotMeasure(f"the part spans {s1 - s0:.2f} mm of the beam "
                              f"between the wall and the load")
    n = CANTILEVER_STATIONS
    h = (s1 - s0) / n
    stations, rows, empty = [], [], []
    for k in range(n):
        s = s0 + (k + 0.5) * h
        polygons = []
        for solid in solids:
            for w in solid.slice(axis_vec(a), wall + s):
                if not w.isClosed():
                    raise CouldNotMeasure(f"the section at {s:.1f} mm from the "
                                          f"wall is not a closed outline")
                polygons.append([(p[u], p[up]) for p in _outline(w)])
        sec = section_properties(polygons) if polygons else None
        if sec is None or sec["i"] <= 1e-9:
            empty.append(round(wall + s, 2))
            continue
        c = max(sec["vmax"] - sec["centroid_v"], sec["centroid_v"] - sec["vmin"])
        stations.append((s, h, sec["i"], c))
        rows.append((s, sec))
    out = {"empty": empty}
    if not empty:
        e_mpa = item["e_gpa"] * 1000.0
        tip, (stress, at) = cantilever_numbers(stations, item["load_n"], load_at, e_mpa)
        s_first, sec0 = rows[0]
        i0 = sec0["i"]
        c0 = max(sec0["vmax"] - sec0["centroid_v"], sec0["centroid_v"] - sec0["vmin"])
        out.update({
            "tip_mm": tip, "stress_mpa": stress,
            "stress_at_mm_from_wall": at,
            "root": {"at_mm_from_wall": round(s_first, 2), "i_mm4": i0,
                     "c_mm": c0,
                     "uniform_tip_mm": item["load_n"] * load_at ** 3 / (3 * e_mpa * i0),
                     "stress_mpa": item["load_n"] * load_at * c0 / i0},
            "tip_to_end": s1 < load_at - 1e-6,
            "from_mm": s0, "to_mm": s1})
    cache[key] = out
    return out


def m_size_cantilever(item, ctx):
    """The part as a cantilever from the wall, loaded where the shelf's front
    edge is: tip deflection or bending stress, from the part's own sections.
    The arithmetic and its limits are in `BENCHMARK.md` 3.3."""
    r = cantilever_report(item, ctx)
    assumptions = [
        "Euler-Bernoulli beam: plane sections, linear elastic, no shear",
        "the section at each station is cut from the solid itself; pieces in "
        "one cut act as one beam; holes are left out",
        f"load {item['load_n']:g} N downward at {item['load_at_mm']:g} mm from "
        f"the wall, carried by a rigid shelf",
        f"E = {item['e_gpa']:g} GPa, yield {item['yield_mpa']:g} MPa, both the "
        f"brief's own",
        "stress is bending only, at the fibre furthest from the neutral axis, "
        "with no stress concentration at holes or corners and no layer "
        "anisotropy"]
    if r["empty"]:
        return _result(False, {"assumptions": assumptions},
                       "no material in the section at x = "
                       + ", ".join(f"{x:g}" for x in r["empty"][:5])
                       + " mm: the part is broken between the wall and the load")
    measured = {"tip_mm": round(r["tip_mm"], 3),
                "max_stress_mpa": round(r["stress_mpa"], 3),
                "stress_at_mm_from_wall": round(r["stress_at_mm_from_wall"], 1),
                "root_section": {k: (round(v, 3) if isinstance(v, float) else v)
                                 for k, v in r["root"].items()},
                "stations": CANTILEVER_STATIONS,
                "formula": "tip = sum F (L - s)^2 h / (E I(s)); stress = "
                           "max F (L - s) c(s) / I(s)",
                "assumptions": assumptions}
    if item["check"] == "deflection":
        ok = r["tip_mm"] <= item["max_mm"] + 1e-9
        why = "" if ok else (f"the tip sinks {r['tip_mm']:.2f} mm under "
                             f"{item['load_n']:g} N, over {item['max_mm']:g}")
    else:
        allowed = item["max_fraction_of_yield"] * item["yield_mpa"]
        ok = r["stress_mpa"] <= allowed + 1e-9
        why = "" if ok else (f"{r['stress_mpa']:.1f} MPa at {r['stress_at_mm_from_wall']:.0f} "
                             f"mm from the wall, over {allowed:g} "
                             f"({item['max_fraction_of_yield']:g} of {item['yield_mpa']:g})")
    if r["tip_to_end"]:
        measured["note"] = ("the part ends before the load: the shelf is read "
                            "as rigid from there")
    return _result(ok, measured, why)


def m_size_wall_contact(item, ctx):
    """Flat faces on the wall: the area of the planar faces facing the given
    way that lie on the plane `at_mm`."""
    face = item["face"]
    a = AXIS_INDEX[face[1]]
    sign = 1.0 if face[0] == "+" else -1.0
    area, n = 0.0, 0
    nearest = math.inf
    for s in ctx.model.solids:
        for f in s.Faces:
            if not is_flat(f):
                continue
            nrm = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
            if coord(nrm, a) * sign < 0.999:
                continue
            off = abs(coord(f.CenterOfMass, a) - item["at_mm"])
            nearest = min(nearest, off)
            if off <= item["tol_mm"]:
                area += f.Area
                n += 1
    ok = area >= item["min_area_mm2"] - 1e-9
    why = "" if ok else (
        f"{area:.0f} mm2 of flat face on the wall plane, under "
        f"{item['min_area_mm2']:g}" if n else
        "no flat face on the wall plane" + (
            f" (the nearest is {nearest:.1f} mm off it)"
            if math.isfinite(nearest) else ""))
    return _result(ok, {"area_mm2": round(area, 1), "faces": n}, why)


def m_size_depth(item, ctx):
    """How far the part reaches from a plane, along an axis, on its far side."""
    a = AXIS_INDEX[item["axis"]]
    box = Box.of(ctx.model.solids)
    depth = box.hi[a] - item["from_mm"]
    bad = []
    if depth < item["min_mm"] - 1e-9:
        bad.append(f"reaches {depth:.1f} mm from {item['axis'].lower()} = "
                   f"{item['from_mm']:g}, under {item['min_mm']:g}")
    if "max_mm" in item and depth > item["max_mm"] + 1e-9:
        bad.append(f"reaches {depth:.1f} mm, over {item['max_mm']:g}")
    return _result(not bad, {"depth_mm": round(depth, 2)}, "; ".join(bad))


# ── a gearbox, read off the teeth (gearbox) ─────────────────────────────────

#: A section is a gear's when it has at least this many evenly spaced teeth.
GEAR_MIN_TEETH = 8
#: ...whose tips stand at least this far above their roots (mm).
GEAR_MIN_RELIEF_MM = 0.4
#: ...and the gaps between successive teeth differ by at most this ratio.
GEAR_EVEN = 1.3
#: Angular samples of a section's outline (the radius at each, by angle).
GEAR_THETA_SAMPLES = 2880
#: Sections cut along a body to find where its teeth are (mm), and how many
#: are cut to decide whether it has any.
GEAR_STEP_MM = 1.0
GEAR_PROBES = 9
#: Mesh tessellation of a body for its sections (mm).
GEAR_MESH_DEFLECTION = 0.02
#: Two gears share a stretch of their shaft's axis at least this long to mesh.
GEAR_MIN_OVERLAP_MM = 1.0
#: Meshing gears have module within this fraction of each other.
GEAR_MODULE_REL = 0.05
#: Pairs of gears at most this far apart on one axis line are one shaft.
GEAR_SAME_AXIS_MM = 0.3


def polygon_centroid(pts):
    """Area centroid and area of the closed polygon *pts*."""
    a = cx = cy = 0.0
    n = len(pts)
    for k in range(n):
        x0, y0 = pts[k]
        x1, y1 = pts[(k + 1) % n]
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    if abs(a) < 1e-12:
        return None, 0.0
    return (cx / (3 * a), cy / (3 * a)), a / 2.0


def _turn(d):
    while d > math.pi:
        d -= 2 * math.pi
    while d < -math.pi:
        d += 2 * math.pi
    return d


def polar_radii(pts, centre, samples=GEAR_THETA_SAMPLES):
    """The outline's radius about *centre* at *samples* equal angles, by
    linear interpolation between its vertices; None when the outline does not
    go once round the centre."""
    ang, rad = [], []
    prev = 0.0
    for x, y in pts:
        a = math.atan2(y - centre[1], x - centre[0])
        ang.append(a if not ang else ang[-1] + _turn(a - prev))
        prev = a
        rad.append(math.hypot(x - centre[0], y - centre[1]))
    a0 = math.atan2(pts[0][1] - centre[1], pts[0][0] - centre[0])
    end = ang[-1] + _turn(a0 - prev)
    if abs(abs(end - ang[0]) - 2 * math.pi) > 0.3:
        return None
    if end < ang[0]:                       # wound clockwise: run it the other way
        ang = [-a for a in ang]
        end = -end
    ang.append(end)
    rad.append(rad[0])
    out, j = [], 0
    for k in range(samples):
        t = ang[0] + 2 * math.pi * k / samples
        while j < len(ang) - 2 and ang[j + 1] < t:
            j += 1
        span = ang[j + 1] - ang[j]
        f = 0.0 if abs(span) < 1e-12 else (t - ang[j]) / span
        out.append(rad[j] + (rad[j + 1] - rad[j]) * min(max(f, 0.0), 1.0))
    return out


def count_teeth(radii):
    """(teeth, median radius, tip radius, root radius) of the radii of an
    outline round its centre, or None when it is not a toothed wheel: the
    teeth are the upward crossings of the middle radius, at least
    `GEAR_MIN_TEETH` of them, evenly spaced, standing `GEAR_MIN_RELIEF_MM`
    above their roots, every one reaching the same tip and root circles. The
    median radius is the radius at which a tooth is as wide as its space."""
    lo, hi = min(radii), max(radii)
    if hi - lo < GEAR_MIN_RELIEF_MM:
        return None
    mid = (lo + hi) / 2.0
    n = len(radii)
    ups = [k for k in range(n) if radii[k - 1] < mid <= radii[k]]
    if len(ups) < GEAR_MIN_TEETH:
        return None
    gaps = [(ups[(k + 1) % len(ups)] - ups[k]) % n or n for k in range(len(ups))]
    if max(gaps) > GEAR_EVEN * min(gaps):
        return None
    # every tooth reaches the tip circle and every gap the root circle: a
    # comb (a cut across a row of teeth) does not
    for k in range(len(ups)):
        a, b = ups[k], ups[(k + 1) % len(ups)]
        run = radii[a:b] if b > a else radii[a:] + radii[:b]
        if max(run) < lo + 0.8 * (hi - lo) or min(run) > lo + 0.2 * (hi - lo):
            return None
    ordered = sorted(radii)
    pitch = (ordered[n // 2 - 1] + ordered[n // 2]) / 2.0
    return len(ups), pitch, hi, lo


def _loops(mesh, a, position):
    """The closed outlines of the mesh cut by the plane square to axis *a* at
    *position*, as lists of (u, v) in the other two axes' order."""
    o = [i for i in range(3) if i != a]
    base = vec(*[position if i == a else 0.0 for i in range(3)])
    out = []
    for loop in mesh.crossSections([(base, axis_vec(a))], 1e-4)[0]:
        pts = [(coord(p, o[0]), coord(p, o[1])) for p in loop]
        if len(pts) > 1 and (pts[0][0] - pts[-1][0]) ** 2 + (pts[0][1] - pts[-1][1]) ** 2 < 1e-8:
            pts = pts[:-1]
        if len(pts) >= 3:
            out.append(pts)
    return out


def _tooth_section(mesh, a, position):
    """The teeth of the section at *position* along axis *a*, or None."""
    loops = _loops(mesh, a, position)
    if not loops:
        return None
    best = max(loops, key=lambda p: abs(polygon_centroid(p)[1]))
    centre, area = polygon_centroid(best)
    if centre is None:
        return None
    radii = polar_radii(best, centre)
    if radii is None:
        return None
    teeth = count_teeth(radii)
    if teeth is None:
        return None
    n, median, tip, root = teeth
    # The PITCH radius is read from the tip circle of a full-depth tooth,
    # whose addendum is one module: tip = pitch + m = pitch (N + 2) / N. The
    # median radius (where a tooth is as wide as its space) is reported beside
    # it but not used: backlash thins the tooth and pulls it 0.2 mm or more
    # inside the true pitch circle.
    return {"teeth": n, "pitch_r": n * tip / (n + 2.0), "median_r": median,
            "tip_r": tip, "root_r": root,
            "centre": centre}


def gear_layers(solid, index):
    """Every toothed layer of one solid: for each axis the solid is cut square
    to, the stretches along it whose sections are toothed wheels with the
    same tooth count and centre. [] for a solid with no teeth."""
    m = Mesh.Mesh(solid.tessellate(GEAR_MESH_DEFLECTION))
    box = solid.optimalBoundingBox()
    out = []
    for a in range(3):
        lo = (box.XMin, box.YMin, box.ZMin)[a]
        hi = (box.XMax, box.YMax, box.ZMax)[a]
        if hi - lo < GEAR_STEP_MM:
            continue
        probes = [lo + (k + 0.5) * (hi - lo) / GEAR_PROBES for k in range(GEAR_PROBES)]
        if not any(_tooth_section(m, a, p) for p in probes):
            continue
        n = max(int(math.ceil((hi - lo) / GEAR_STEP_MM)), 1)
        step = (hi - lo) / n
        run = []
        runs = []
        for k in range(n):
            p = lo + (k + 0.5) * step
            sec = _tooth_section(m, a, p)
            if sec and run and sec["teeth"] == run[-1][1]["teeth"] and math.hypot(
                    sec["centre"][0] - run[-1][1]["centre"][0],
                    sec["centre"][1] - run[-1][1]["centre"][1]) < GEAR_SAME_AXIS_MM:
                run.append((p, sec))
                continue
            if run:
                runs.append(run)
                run = []
            if sec:
                run.append((p, sec))
        if run:
            runs.append(run)
        for r in runs:
            secs = [s for _, s in r]
            pitch = sorted(s["pitch_r"] for s in secs)[len(secs) // 2]
            out.append({"solid": index, "axis": a,
                        "centre_uv": secs[len(secs) // 2]["centre"],
                        "teeth": secs[0]["teeth"], "pitch_r": pitch,
                        "median_r": sorted(s["median_r"] for s in secs)[len(secs) // 2],
                        "tip_r": max(s["tip_r"] for s in secs),
                        "root_r": min(s["root_r"] for s in secs),
                        "lo": r[0][0] - step / 2, "hi": r[-1][0] + step / 2,
                        "module": 2 * pitch / secs[0]["teeth"]})
    return out


def gears_of(ctx):
    """Every gear (toothed layer) of every solid, cached for the sheet."""
    cache = ctx.__dict__.setdefault("cache", {})
    if "gears" not in cache:
        gears = []
        for i, s in enumerate(ctx.model.solids):
            gears += gear_layers(s, i)
        cache["gears"] = gears
    return cache["gears"]


def gear_point(g):
    """A gear's centre in 3 dimensions: on its axis, half way along its layer."""
    o = [i for i in range(3) if i != g["axis"]]
    p = [0.0] * 3
    p[g["axis"]] = (g["lo"] + g["hi"]) / 2.0
    p[o[0]], p[o[1]] = g["centre_uv"]
    return p


def gear_label(g):
    return (f"{g['teeth']}-tooth gear on {AXIS_NAME[g['axis']].lower()} at "
            + "/".join(f"{x:.1f}" for x in gear_point(g)))


def gear_meshes(gears, tol_mm):
    """[(i, j, centre distance, pitch radii sum)] of gears (indices into
    *gears*) that mesh: parallel axes, a stretch of axis in common, module
    within 5 %, and centres apart by the sum of the pitch radii within
    *tol_mm*. Pairs on one shaft (centres together) never mesh."""
    out = []
    for i in range(len(gears)):
        for j in range(i + 1, len(gears)):
            g, h = gears[i], gears[j]
            if g["axis"] != h["axis"]:
                continue
            if min(g["hi"], h["hi"]) - max(g["lo"], h["lo"]) < GEAR_MIN_OVERLAP_MM:
                continue
            d = math.hypot(g["centre_uv"][0] - h["centre_uv"][0],
                           g["centre_uv"][1] - h["centre_uv"][1])
            if d < GEAR_SAME_AXIS_MM:
                continue
            want = g["pitch_r"] + h["pitch_r"]
            if abs(g["module"] - h["module"]) > GEAR_MODULE_REL * max(g["module"], h["module"]):
                continue
            if abs(d - want) <= tol_mm + 1e-9:
                out.append((i, j, d, want))
    return out


def best_partner(gears, i):
    """For a gear that meshes with nothing: the nearest candidate and how far
    its centre distance is from the pitch radii's sum, or None."""
    best = None
    g = gears[i]
    for j, h in enumerate(gears):
        if j == i or h["axis"] != g["axis"]:
            continue
        if min(g["hi"], h["hi"]) - max(g["lo"], h["lo"]) < GEAR_MIN_OVERLAP_MM:
            continue
        d = math.hypot(g["centre_uv"][0] - h["centre_uv"][0],
                       g["centre_uv"][1] - h["centre_uv"][1])
        if d < GEAR_SAME_AXIS_MM:
            continue
        e = d - (g["pitch_r"] + h["pitch_r"])
        if best is None or abs(e) < abs(best[1]):
            best = (j, e)
    return best


def gear_groups(ctx, gears):
    """{gear index: the part it turns with}. With joints.json it is the part
    that holds the gear's solid; without, the solid itself."""
    m = ctx.machine if ctx.machine is not None else (
        _machine(ctx) if isinstance(ctx.joints, dict) and ctx.state else None)
    if m is None or not isinstance(m.doc, dict) or not (m.state or {}).get("bodies"):
        return {i: f"body {g['solid']}" for i, g in enumerate(gears)}, None
    try:
        owner = {}
        for p in m.part_names():
            for s in m.solids_of(p):
                owner[id(s)] = p
    except CouldNotMeasure:
        return {i: f"body {g['solid']}" for i, g in enumerate(gears)}, None
    return ({i: owner.get(id(ctx.model.solids[g["solid"]]), f"body {g['solid']}")
             for i, g in enumerate(gears)}, m)


def gear_train(ctx, tol_mm):
    """The gears as a train: shafts (a shaft is every gear that turns
    together), the meshes between them, and, when they form ONE path from a
    shaft to another, the ends and the speed ratio between them.

    Returns a dict: gears, groups, meshes, problems (why it is no single
    train, [] if it is one), and for a path: ends, order, ratio (>= 1, the
    faster end over the slower), input (the faster end's part) and output.
    """
    gears = gears_of(ctx)
    groups, machine = gear_groups(ctx, gears)
    meshes = gear_meshes(gears, tol_mm)
    out = {"gears": gears, "groups": groups, "meshes": meshes, "machine": machine,
           "problems": [], "ratio": None}
    if not gears:
        out["problems"].append("the part has no gears")
        return out
    names = sorted(set(groups.values()))
    edges = []                     # (group a, gear in a, group b, gear in b)
    for i, j, _, _ in meshes:
        if groups[i] == groups[j]:
            out["problems"].append(f"two gears of {groups[i]} mesh with each other")
            continue
        edges.append((groups[i], i, groups[j], j))
    meshed = {g for e in edges for g in (e[1], e[3])}
    for i in range(len(gears)):
        if i not in meshed and groups[i] not in {groups[k] for k in meshed}:
            out["problems"].append(f"{gear_label(gears[i])} ({groups[i]}) meshes with nothing")
    adj = {n: [] for n in names}
    for a, i, b, j in edges:
        adj[a].append((b, i, j))
        adj[b].append((a, j, i))
    nodes = [n for n in names if adj[n]]
    if not nodes:
        out["problems"].append("no two gears mesh")
        return out
    # components
    seen, comps = set(), []
    for n in nodes:
        if n in seen:
            continue
        comp, todo = [], [n]
        while todo:
            at = todo.pop()
            if at in seen:
                continue
            seen.add(at)
            comp.append(at)
            todo += [b for b, _, _ in adj[at]]
        comps.append(comp)
    if len(comps) > 1:
        out["problems"].append("the gears form " + str(len(comps)) +
                               " separate trains: " + "; ".join(", ".join(c) for c in comps))
    branches = [n for n in nodes if len(adj[n]) > 2]
    if branches:
        out["problems"].append("a shaft drives two others: " + ", ".join(branches))
    nedges = len(edges)
    if len(comps) == 1 and not branches and nedges != len(nodes) - 1:
        out["problems"].append("the gears form a closed loop")
    if out["problems"]:
        return out
    ends = [n for n in nodes if len(adj[n]) == 1]
    order = [ends[0]]
    ratio = 1.0
    prev = None
    at = ends[0]
    steps = []
    while True:
        nxt = [(b, i, j) for b, i, j in adj[at] if b != prev]
        if not nxt:
            break
        b, i, j = nxt[0]
        factor = gears[i]["teeth"] / float(gears[j]["teeth"])
        ratio *= factor
        steps.append({"from": at, "to": b, "driver_teeth": gears[i]["teeth"],
                      "driven_teeth": gears[j]["teeth"], "speed_factor": factor,
                      "gears": [i, j]})
        prev, at = at, b
        order.append(b)
    # `ratio` is the second end's speed over the first's
    fast, slow = (order[0], order[-1]) if ratio <= 1 else (order[-1], order[0])
    out.update({"ends": [order[0], order[-1]], "order": order, "steps": steps,
                "ratio": max(ratio, 1.0 / ratio), "input": fast, "output": slow})
    return out


def _gear_tol(item):
    return item.get("tol_mm", 0.6)


def m_count_gears(item, ctx):
    gears = gears_of(ctx)
    ok, why = _count_ok(item, len(gears))
    return _result(ok, {"count": len(gears), "gears": [
        {"label": gear_label(g), "pitch_radius_mm": round(g["pitch_r"], 3),
         "median_radius_mm": round(g["median_r"], 3),
         "module_mm": round(g["module"], 3),
         "tip_root_mm": [round(g["tip_r"], 2), round(g["root_r"], 2)],
         "span_mm": [round(g["lo"], 1), round(g["hi"], 1)]} for g in gears],
        "how": "each solid is cut square to each axis; a section is a gear's "
               "when it has 8 or more evenly spaced teeth"}, why)


def m_position_gear_joints(item, ctx):
    gears = gears_of(ctx)
    if not gears:
        return _result(False, {}, "the part has no gears")
    m = _machine(ctx)
    groups, _ = gear_groups(ctx, gears)
    if all(str(v).startswith("body ") for v in groups.values()):
        raise CouldNotMeasure("joints.json and state.json are needed to know "
                              "which part each gear belongs to")
    grounded = {p["name"] for p in m.doc.get("parts") or [] if p.get("is_grounded")}
    active = m.active()
    tol = item.get("tol_mm", 0.5)
    bad, found = [], {}
    for i, g in enumerate(gears):
        part = groups[i]
        label = f"{gear_label(g)} ({part})"
        if part in grounded:
            bad.append(f"{label} is part of the fixed housing, so it cannot turn")
            continue
        js = [j for j in active if j.get("part_one") == part and j.get("motion") == "revolute"]
        if not js:
            bad.append(f"{label} has no revolute joint")
            continue
        centre = gear_point(g)
        best = None
        for j in js:
            vector, letter = axis_of(j)
            origin = j.get("origin")
            if not (isinstance(origin, list) and len(origin) == 3):
                continue
            off = line_distance(centre, origin, vector)
            if letter == "xyz"[g["axis"]] and (best is None or off < best[1]):
                best = (j, off)
        if best is None:
            bad.append(f"{label}: no revolute joint turns about its axis "
                       f"({AXIS_NAME[g['axis']].lower()})")
        elif best[1] > tol + 1e-9:
            bad.append(f"{label}: its joint {_label(best[0])!r} is {best[1]:.2f} mm "
                       f"off the gear's axis, over {tol:g}")
        else:
            found[gear_label(g)] = {"part": part, "joint": _label(best[0]),
                                    "off_mm": round(best[1], 3)}
    return _result(not bad, {"gears": len(gears), "joints": found}, "; ".join(bad))


def m_position_gear_mesh(item, ctx):
    gears = gears_of(ctx)
    if not gears:
        return _result(False, {}, "the part has no gears")
    tol = _gear_tol(item)
    meshes = gear_meshes(gears, tol)
    has = {k for i, j, _, _ in meshes for k in (i, j)}
    bad = []
    for i, g in enumerate(gears):
        if i in has:
            continue
        near = best_partner(gears, i)
        bad.append(f"{gear_label(g)} meshes with nothing"
                   + (f": the nearest gear, {gear_label(gears[near[0]])}, is "
                      f"{near[1]:+.2f} mm from its pitch radii's sum (over {tol:g})"
                      if near else ""))
    return _result(not bad, {"meshes": [
        {"a": gear_label(gears[i]), "b": gear_label(gears[j]),
         "centre_distance_mm": round(d, 3), "pitch_radii_sum_mm": round(w, 3),
         "error_mm": round(d - w, 3)} for i, j, d, w in meshes],
        "tol_mm": tol,
        "how": "a pitch radius is N/(N+2) of the tip radius (a full-depth tooth's "
               "addendum is one module); two gears "
               "mesh when their axes are parallel, they share a stretch of "
               "axis, their modules agree to 5 % and the centre distance is "
               "the sum of the pitch radii within tol_mm"}, "; ".join(bad))


def m_size_gear_ratio(item, ctx):
    t = gear_train(ctx, _gear_tol(item))
    if t["problems"]:
        return _result(False, {"gears": len(t["gears"]), "meshes": len(t["meshes"])},
                       "no single train of gears from one shaft to another: "
                       + "; ".join(t["problems"][:4]))
    want, tol = item["ratio"], item.get("tol_rel", 0.05)
    got = t["ratio"]
    ok = abs(got - want) <= tol * want + 1e-9
    return _result(ok, {"ratio": round(got, 4), "input": t["input"],
                        "output": t["output"], "stages": [
                            f"{s['from']} ({s['driver_teeth']} teeth) -> {s['to']} "
                            f"({s['driven_teeth']} teeth)" for s in t["steps"]],
                        "how": "the product of driven over driver tooth counts "
                               "along the train, the faster end over the slower"},
                   "" if ok else f"{got:.3f}:1, not {want:g}:1 within {tol * 100:g} %")


def m_size_shaft_ends(item, ctx):
    t = gear_train(ctx, item.get("tol_mm", 0.6))
    if t["problems"]:
        raise CouldNotMeasure("the two ends of the train cannot be found: "
                              + "; ".join(t["problems"][:3]))
    m = t["machine"]
    if m is None:
        raise CouldNotMeasure("joints.json and state.json are needed to know the housing")
    grounded = [p["name"] for p in m.doc.get("parts") or [] if p.get("is_grounded")]
    if not grounded:
        raise CouldNotMeasure("no part is marked grounded, so there is no housing")
    hbox = Box.of([s for p in grounded for s in m.solids_of(p)])
    bad, ends = [], {}
    for end in t["ends"]:
        gear_axes = {g["axis"] for i, g in enumerate(t["gears"]) if t["groups"][i] == end}
        a = gear_axes.pop() if len(gear_axes) == 1 else None
        if a is None:
            raise CouldNotMeasure(f"{end} has gears about different axes")
        ebox = Box.of(m.solids_of(end))
        out = max(ebox.hi[a] - hbox.hi[a], hbox.lo[a] - ebox.lo[a])
        ends[end] = round(out, 2)
        if out < item["min_mm"] - 1e-9:
            bad.append(f"{end} comes out of the housing by {out:.1f} mm, under "
                       f"{item['min_mm']:g}")
    return _result(not bad, {"out_mm": ends, "housing": grounded}, "; ".join(bad))


def _swept_box(box, axis_letter, point):
    """A box round the turning of *box* about the line through *point* along
    the axis: the farthest corner's distance becomes the radius."""
    a = AXIS_INDEX[axis_letter.upper()]
    o = [i for i in range(3) if i != a]
    r = max(math.hypot(x - point[o[0]], y - point[o[1]])
            for x in (box.lo[o[0]], box.hi[o[0]])
            for y in (box.lo[o[1]], box.hi[o[1]]))
    lo, hi = list(box.lo), list(box.hi)
    for i in o:
        lo[i], hi[i] = point[i] - r, point[i] + r
    return Box(lo, hi)


def _boxes_meet(a, b):
    return all(a.lo[i] <= b.hi[i] and b.lo[i] <= a.hi[i] for i in range(3))


def m_motion_gear_turn(item, ctx):
    """The train turned as a train: the input shaft through `turn_deg`, every
    other shaft by its ratio, and no two parts may overlap by more than
    `max_mm3` at any step (the first is the exported pose)."""
    t = gear_train(ctx, item.get("tol_mm", 0.6))
    if t["problems"]:
        raise CouldNotMeasure("there is no single train to turn: "
                              + "; ".join(t["problems"][:3]))
    m = t["machine"]
    if m is None:
        raise CouldNotMeasure("joints.json and state.json are needed to turn the parts")
    limit = item.get("max_mm3", 1.0)
    # each shaft's speed relative to the input's, and the way it turns
    seq = t["steps"]
    if t["order"][0] != t["input"]:
        seq = [{"from": x["to"], "to": x["from"], "gears": [x["gears"][1], x["gears"][0]]}
               for x in reversed(t["steps"])]
    speed = {t["input"]: 1.0}
    for x in seq:
        gi, gj = x["gears"]
        speed[x["to"]] = -speed[x["from"]] * t["gears"][gi]["teeth"] / float(t["gears"][gj]["teeth"])
    active = m.active()
    joint_of, held = {}, []
    for part in speed:
        js = [j for j in active if j.get("part_one") == part and j.get("motion") == "revolute"]
        if js:
            joint_of[part] = js[0]
        else:
            held.append(part)
    parts = m.part_names()
    rest = {p: m.solids_of(p) for p in parts}
    boxes = {p: Box.of(rest[p]) for p in parts if rest[p]}
    sweep = {}
    for p in boxes:
        if p in joint_of:
            j = joint_of[p]
            _, letter = axis_of(j)
            if letter is None:
                raise CouldNotMeasure(f"joint {_label(j)!r} has no axis letter")
            sweep[p] = _swept_box(boxes[p], letter, j["origin"])
        else:
            sweep[p] = boxes[p]
    pairs = []
    for a in range(len(parts)):
        for b in range(a + 1, len(parts)):
            p, q = parts[a], parts[b]
            if p not in sweep or q not in sweep:
                continue
            both_still = p not in joint_of and q not in joint_of
            if _boxes_meet(sweep[p], sweep[q]):
                pairs.append((p, q, both_still))
    turn, step = item["turn_deg"], item["step_deg"]
    steps = sweep_angles(turn, step)
    first = None
    worst = 0.0
    for deg in [0.0] + steps:
        posed = {}
        for p in parts:
            if p in joint_of and deg:
                j = joint_of[p]
                about = axis_vec(AXIS_INDEX[axis_of(j)[1].upper()])
                base = vec(*j["origin"])
                copies = []
                for s in rest[p]:
                    c = s.copy()
                    c.rotate(base, about, speed[p] * deg)
                    copies.append(c)
                posed[p] = copies
            else:
                posed[p] = rest[p]
        for p, q, both_still in pairs:
            if both_still and deg:
                continue
            vol = shared_volume(posed[p], posed[q])
            worst = max(worst, vol)
            if vol > limit and first is None:
                first = {"input_deg": deg, "parts": [p, q], "overlap_mm3": round(vol, 3)}
        if first:
            break
    why = ""
    if first:
        why = (f"with the input turned {first['input_deg']:g} deg, {first['parts'][0]} and "
               f"{first['parts'][1]} overlap by {first['overlap_mm3']} mm3"
               + (" (the exported pose)" if first["input_deg"] == 0 else ""))
    return _result(first is None, {
        "input": t["input"], "speeds": {p: round(v, 4) for p, v in speed.items()},
        "held_still": held,
        "turned_input_deg": first["input_deg"] if first else steps[-1], "step_deg": step,
        "pairs_tested": len(pairs), "worst_overlap_mm3": round(worst, 3),
        "first_collision": first,
        "how": "the input is turned, each other shaft by its tooth ratio the "
               "opposite way about its joint, and every pair of parts whose "
               "swept boxes meet is intersected at each step; only the input's "
               "positive direction is turned"}, why)


MEASURES = {
    "size/extent": m_size_extent,
    "size/profile": m_size_profile,
    "size/angle": m_size_angle,
    "size/hole": m_size_hole,
    "count/bodies": m_count_bodies,
    "count/holes": m_count_holes,
    "count/openings": m_count_openings,
    "count/ribs": m_count_ribs,
    "position/hole": m_position_hole,
    "position/opening": m_position_opening,
    "position/opening_or_bump": m_position_opening_or_bump,
    "position/open_area": m_position_open_area,
    "position/axis": m_position_axis,
    "clearance/ref": m_clearance_ref,
    "clearance/edge_distance": m_clearance_edge_distance,
    "wall/min": m_wall_min,
    "wall/faces": m_wall_faces,
    "interference/overlap": m_interference_overlap,
    "interference/fit": m_interference_fit,
    "motion/turn": m_motion_turn,
    "present/vessel": m_present_vessel,
    "present/countersink": m_present_countersink,
    "present/corner_web": m_present_corner_web,
    "present/region": m_present_region,
    "count/hole_patterns": m_count_hole_patterns,
    "interference/pairwise": m_interference_pairwise,
    "size/volume": m_size_volume,
    "clearance/props_apart": m_clearance_props_apart,
    "clearance/props_frame": m_clearance_props_frame,
    "edit/unchanged": m_edit_unchanged,
    "interference/held": m_held_parts,
    "interference/apart": m_apart,
    "count/joints": m_count_joints,
    "position/joint_axis": m_position_joint_axis,
    "position/joint_axes_alike": m_position_joint_axes_alike,
    "size/reach": m_size_reach,
    "count/servos": m_count_servos,
    "position/servo_axes": m_position_servo_axes,
    "motion/sweep": m_motion_sweep,
    "size/envelope": m_size_envelope,
    "size/footprint": m_size_footprint,
    "size/outside": m_size_outside,
    "position/joint_orientation": m_position_joint_orientation,
    "position/joint_at_edge": m_position_joint_at_edge,
    "interference/hinge_fit": m_interference_hinge_fit,
    "interference/joint_closed": m_interference_joint_closed,
    "size/reach_distance": m_size_reach_distance,
    "position/arm_level": m_position_arm_level,
    "position/servo_on_axis": m_position_servo_on_axis,
    "motion/static_torque": m_motion_static_torque,
    "position/balance": m_position_balance,

    "size/cantilever": m_size_cantilever,
    "size/wall_contact": m_size_wall_contact,
    "size/depth": m_size_depth,
    "count/gears": m_count_gears,
    "position/gear_joints": m_position_gear_joints,
    "position/gear_mesh": m_position_gear_mesh,
    "size/gear_ratio": m_size_gear_ratio,
    "size/shaft_ends": m_size_shaft_ends,
    "motion/gear_turn": m_motion_gear_turn,
}

#: The kinds that read a placed reference, so its orientation is chosen by them.
REF_KINDS = {"position/hole", "position/opening", "position/opening_or_bump",
             "position/open_area", "clearance/ref", "size/hole"}


# ── a job ───────────────────────────────────────────────────────────────────

class Context:
    def __init__(self, sheet, model, before, joints=None, state=None):
        self.sheet, self.model, self.before = sheet, model, before
        #: A machine's `joints.json` and `state.json` as dicts, or None.
        self.joints, self.state, self.machine = joints, state, None
        self.placed = {}
        self.ref_notes = {}

    def ref(self, name, required=True):
        p = self.placed.get(name)
        if p is None and required:
            raise CouldNotMeasure(f"the reference {name!r} could not be "
                                  f"placed: " + "; ".join(
                                      self.ref_notes.get(name, ["no reason"])))
        return p


def _run(item, ctx):
    key = f"{item['kind']}/{item['of']}"
    base = {"id": item["id"], "kind": item["kind"], "of": item["of"],
            "says": item["says"]}
    try:
        out = MEASURES[key](item, ctx)
    except CouldNotMeasure as exc:
        out = {"result": "could_not_measure", "measured": {}, "why": str(exc)}
    except Exception as exc:   # noqa: BLE001 — one item's error is not the sheet's
        traceback.print_exc(file=sys.stderr)
        out = {"result": "could_not_measure", "measured": {},
               "why": f"measurement error: {type(exc).__name__}: {exc}"}
    base.update(out)
    return base


def _uses(item, name):
    return item.get("ref") == name and (
        f"{item['kind']}/{item['of']}" in REF_KINDS)


def run_job(job):
    sheet = job["sheet"]
    items = sheet["items"]
    try:
        solids = load_solids(job["step"])
        before = load_solids(job["before"]) if job.get("before") else None
        matrix = frame_matrix(before or solids, sheet.get("frame"))
        solids = framed(solids, matrix)
        before = framed(before, matrix) if before else None
    except CouldNotMeasure as exc:
        return [{"id": i["id"], "kind": i["kind"], "of": i.get("of"),
                 "says": i["says"], "result": "could_not_measure",
                 "measured": {}, "why": str(exc)} for i in items]
    ctx = Context(sheet, Model(solids, sheet), before, job.get("joints"),
                  job.get("state"))
    results = {}
    for name, ref in (sheet.get("refs") or {}).items():
        users = [i for i in items if _uses(i, name)]
        try:
            candidates, notes = place_candidates(ref, ctx.model)
        except CouldNotMeasure as exc:
            candidates, notes = [], [str(exc)]
        ctx.ref_notes[name] = notes
        best = None
        for placed in candidates:
            ctx.placed[name] = placed
            scored = [_run(i, ctx) for i in users]
            passes = sum(r["result"] == "pass" for r in scored)
            if best is None or passes > best[0]:
                best = (passes, placed, scored)
        if best is None:
            ctx.placed.pop(name, None)
            for i in users:
                results[i["id"]] = _run(i, ctx)
        else:
            ctx.placed[name] = best[1]
            for r in best[2]:
                r["measured"]["reference"] = dict(best[1].describe(), name=name)
                results[r["id"]] = r
    return [results.get(i["id"]) or _run(i, ctx) for i in items]


def main():
    job_path = os.environ.get("ATHENA_MEASURE_JOB")
    with open(job_path, encoding="utf-8") as fh:
        job = json.load(fh)
    out = {"results": [], "error": None}
    try:
        out["results"] = [run_job(j) for j in job["jobs"]]
    except Exception as exc:   # noqa: BLE001
        traceback.print_exc(file=sys.stderr)
        out["error"] = f"{type(exc).__name__}: {exc}"
    with open(job["out"], "w", encoding="utf-8") as fh:
        json.dump(out, fh)


if __name__ == "__main__" or os.environ.get("ATHENA_MEASURE_JOB"):
    if App is not None:
        main()
