"""Triangles and edge lines: what Athena draws the part from.

The solid in the kernel is exact. This is only its picture — every CAD
program turns its solid into triangles to show it, and here that step is
explicit because the program doing the drawing is Athena, not the kernel.
Nothing is measured from a mesh.
"""
import math

from . import helpers, model


def deflection_for(shapes):
    """A chord tolerance that suits the overall size: fine enough to read
    as smooth, coarse enough to stay a few thousand triangles."""
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for shape in shapes:
        b = model.bbox(shape)
        lo = [min(lo[0], b.XMin), min(lo[1], b.YMin), min(lo[2], b.ZMin)]
        hi = [max(hi[0], b.XMax), max(hi[1], b.YMax), max(hi[2], b.ZMax)]
    if lo[0] == float("inf"):
        return 0.1
    diagonal = math.dist(lo, hi)
    return max(0.02, min(0.5, diagonal * 0.0015))


#: How far a facet may turn from its neighbour, in radians. The kernel's own
#: default is much finer and puts 40,000 triangles on a mug; with per-vertex
#: normals this reads just as smooth at a fifth of that.
ANGULAR_DEFLECTION = 0.22


def _triangulate(face, deflection):
    """(points, triangles) of one face."""
    try:
        import MeshPart
        built = MeshPart.meshFromShape(Shape=face, LinearDeflection=deflection,
                                       AngularDeflection=ANGULAR_DEFLECTION,
                                       Relative=False)
        points, facets = built.Topology
        if facets:
            return ([(p.x, p.y, p.z) for p in points],
                    [tuple(f) for f in facets])
    except Exception:
        pass
    points, facets = face.tessellate(deflection)
    return [(p.x, p.y, p.z) for p in points], [tuple(f) for f in facets]


def _face_normals(vertices, triangles):
    """One unit normal per vertex, averaged over the triangles of ONE face,
    so a curved face shades smoothly and the crease between two faces stays
    sharp."""
    sums = [[0.0, 0.0, 0.0] for _ in vertices]
    for a, b, c in triangles:
        ax, ay, az = vertices[a]
        ux, uy, uz = vertices[b][0] - ax, vertices[b][1] - ay, vertices[b][2] - az
        vx, vy, vz = vertices[c][0] - ax, vertices[c][1] - ay, vertices[c][2] - az
        n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
        for i in (a, b, c):
            sums[i][0] += n[0]
            sums[i][1] += n[1]
            sums[i][2] += n[2]
    out = []
    for n in sums:
        length = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) or 1.0
        out.append((n[0] / length, n[1] / length, n[2] / length))
    return out


def body_mesh(obj, deflection):
    """(vertices, normals, triangles, edge polylines) of one body, world mm.

    Tessellated FACE BY FACE: vertices are not shared across a crease, which
    is what lets each one carry a normal.
    """
    shape = model.shape_of(obj)
    vertices, normals, triangles = [], [], []
    for face in shape.Faces:
        try:
            pts, tris = _triangulate(face, deflection)
        except Exception:
            continue
        base = len(vertices)
        vertices.extend(pts)
        normals.extend(_face_normals(pts, tris))
        triangles.extend((a + base, b + base, c + base) for a, b, c in tris)
    lines = []
    for edge in helpers._real_edges(shape):
        try:
            # Finer than the faces: a circle drawn as a line has no shading
            # to hide its corners behind.
            pts = edge.discretize(Deflection=deflection / 6.0)
        except Exception:
            continue
        if len(pts) >= 2:
            lines.append([(p.x, p.y, p.z) for p in pts])
    return vertices, normals, triangles, lines


#: One tint per body, so two parts that touch still read as two.
TINTS = ((172, 186, 204), (204, 190, 168), (176, 204, 184),
         (204, 176, 186), (186, 180, 208), (200, 202, 172))


def colours(objs):
    """The colour each body is drawn in: its material's, else a tint by its
    place in the design. The review pictures and the app's own view both
    read this, so they cannot disagree about what a part looks like."""
    out = []
    for index, obj in enumerate(objs):
        own = (model.stamp_of(obj, "material") or {}).get("colour")
        out.append(tuple(own) if own else TINTS[index % len(TINTS)])
    return out


def scene(deflection=None):
    """Every body's mesh. The payload the Mac app's own view is drawn from."""
    objs = model.bodies()
    shapes = [model.shape_of(o) for o in objs]
    deflection = deflection or deflection_for(shapes)
    out = []
    for obj, colour in zip(objs, colours(objs)):
        vertices, normals, triangles, lines = body_mesh(obj, deflection)
        part = model.part_of(obj)
        out.append({
            "name": obj.Label,
            "component": part.Label if part is not None else None,
            "material": (model.stamp_of(obj, "material") or {}).get("name"),
            "colour": [int(c) for c in colour],
            "vertices": [round(c, 4) for v in vertices for c in v],
            "normals": [round(c, 4) for n in normals for c in n],
            "triangles": [i for t in triangles for i in t],
            "edges": [[round(c, 4) for p in line for c in p] for line in lines],
        })
    return {"deflection_mm": deflection, "bodies": out}
