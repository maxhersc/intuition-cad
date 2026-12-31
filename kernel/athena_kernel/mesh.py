"""Triangles and edge lines: what Intuition CAD draws the part from.

The solid in the kernel is exact. This is only its picture — every CAD
program turns its solid into triangles to show it, and here that step is
explicit because the program doing the drawing is Intuition CAD, not the kernel.
Nothing is measured from a mesh.
"""
import math

from . import helpers, model


def deflection_for(shapes):
    """A chord tolerance that suits the overall size: fine enough to read
    as smooth, coarse enough to stay a few thousand triangles."""
    boxes = [model.bbox(shape) for shape in shapes]
    return deflection_of([(b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax) for b in boxes])


def deflection_of(boxes):
    """`deflection_for` of shapes whose boxes (xmin, ymin, zmin, xmax, ymax,
    zmax) are known."""
    if not boxes:
        return 0.1
    diagonal = math.dist([min(b[i] for b in boxes) for i in range(3)],
                         [max(b[i + 3] for b in boxes) for i in range(3)])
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


#: The surface classes FreeCAD names, as the few kinds a person would say. A
#: face the kernel cannot classify is "other" and still has everything below it.
_SURFACE_KINDS = {"Plane": "plane", "Cylinder": "cylinder", "Cone": "cone",
                  "Sphere": "sphere", "Toroid": "torus", "Torus": "torus"}


def _round3(values):
    # `+ 0.0` turns -0.0 into 0.0: a descriptor is read by people and compared
    # by value, and "-0.0" is neither.
    return [round(float(v), 3) + 0.0 for v in values]


def face_info(face, first_triangle, triangle_count):
    """What a person could say about one face, in millimetres: the facts the
    pipeline needs to tell a selected face from every other one.

    The face's own number is its place in the list that holds it, and means
    something only for the mesh it came from — a change to the part renumbers
    faces, so a selection must be cleared when the mesh is replaced.

    Position is always there, because a symmetric part has faces that are
    identical in every other way (the two holes of a bracket, the two ends of a
    box): what separates them is where they are.
    """
    info = {"kind": "other", "first_triangle": first_triangle,
            "triangle_count": triangle_count}
    try:
        info["kind"] = _SURFACE_KINDS.get(type(face.Surface).__name__, "other")
        info["area_mm2"] = round(face.Area, 3)
        c = face.CenterOfMass
        info["centroid_mm"] = _round3((c.x, c.y, c.z))
        b = model.bbox(face)
        info["bbox_mm"] = _round3((b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax))
        u0, u1, v0, v1 = face.ParameterRange
        u, v = (u0 + u1) / 2.0, (v0 + v1) / 2.0
        normal = face.normalAt(u, v)
        # Only a flat face HAS a normal. A curved one has a different one at
        # every point, and the one at its middle would read as a fact.
        if info["kind"] == "plane":
            info["normal"] = _round3((normal.x, normal.y, normal.z))
        surface = face.Surface
        if info["kind"] in ("cylinder", "cone", "sphere"):
            centre = surface.Center
            at = face.valueAt(u, v)
            offset = at - centre
            if info["kind"] != "sphere":
                axis = surface.Axis
                offset = offset - axis * offset.dot(axis)
                info["axis"] = _round3((axis.x, axis.y, axis.z))
            info["axis_point_mm"] = _round3((centre.x, centre.y, centre.z))
            if info["kind"] != "cone":
                info["radius_mm"] = round(surface.Radius, 3)
            # A hole is a cylinder whose outward normal points at its axis.
            info["concave"] = normal.dot(offset) < 0
    except Exception:
        pass
    return info


def edge_info(edge):
    """What a person could say about one edge, in millimetres: its kind
    (`line`, `circle`, `arc` or `other`), its length, its two ends, and for a
    circle or an arc its centre, radius and axis.

    Read from the edge's own exact curve, never from the polyline that is
    drawn, so a circle of Ø8 says 8 however coarsely it is tessellated. A
    circle is an edge that closes on itself; `end_mm` of one is where it
    starts again.
    """
    info = {"kind": "other"}
    try:
        info["length_mm"] = round(edge.Length, 3)
        a, b = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
        info["start_mm"] = _round3((a.x, a.y, a.z))
        info["end_mm"] = _round3((b.x, b.y, b.z))
        curve = edge.Curve
        name = type(curve).__name__
        if name in ("Line", "LineSegment"):
            info["kind"] = "line"
        elif name == "Circle":
            info["kind"] = "circle" if edge.isClosed() else "arc"
            info["radius_mm"] = round(curve.Radius, 3)
            c, axis = curve.Center, curve.Axis
            info["centre_mm"] = _round3((c.x, c.y, c.z))
            info["axis"] = _round3((axis.x, axis.y, axis.z))
    except Exception:
        pass
    return info


def body_mesh(obj, deflection, faces=None, edge_infos=None):
    """(vertices, normals, triangles, edge polylines) of one body, world mm.

    Tessellated FACE BY FACE: vertices are not shared across a crease, which
    is what lets each one carry a normal.

    When a list is passed as *faces*, one `face_info` is appended to it per
    face of the solid, in the order of `Shape.Faces`, with the run of
    triangles that is that face's (a face that could not be meshed has none).
    When a list is passed as *edge_infos*, one `edge_info` is appended per
    polyline of the returned edge list, in the same order.
    """
    return shape_mesh(model.shape_of(obj), deflection, faces, edge_infos)


def shape_mesh(shape, deflection, faces=None, edge_infos=None):
    """`body_mesh` of a bare shape, one that belongs to no document: a
    library part shown on its own (`part_scene`)."""
    flat = flat_faces(shape)
    return (*surface_mesh(shape, deflection, faces, flat),
            edge_lines(shape, deflection, edge_infos, flat))


def surface_mesh(shape, deflection, faces=None, flat=None):
    """(vertices, normals, triangles) of a shape, without its edges. *flat* is
    `flat_faces(shape)`."""
    vertices, normals, triangles = [], [], []
    facet = _small_flat(shape, flat)
    soft = []                       # per vertex: whether it belongs to a facet
    for face in shape.Faces:
        try:
            pts, tris = _triangulate(face, deflection)
        except Exception:
            if faces is not None:
                faces.append(face_info(face, len(triangles), 0))
            continue
        if flat is not None:
            soft.extend([facet(face)] * len(pts))
        if faces is not None:
            faces.append(face_info(face, len(triangles), len(tris)))
        base = len(vertices)
        vertices.extend(pts)
        normals.extend(_face_normals(pts, tris))
        triangles.extend((a + base, b + base, c + base) for a, b, c in tris)
    if flat is not None:
        normals = _facet_normals(vertices, normals, triangles, soft)
    return vertices, normals, triangles


def edge_lines(shape, deflection, edge_infos=None, flat=None):
    """The polylines of a shape's real edges, without a triangle. *flat* is
    `flat_faces(shape)`."""
    lines = []
    soft = _soft_facet_edge(shape, flat)
    for edge in helpers._real_edges(shape):
        if soft is not None and soft(edge):
            continue
        try:
            # Finer than the faces: a circle drawn as a line has no shading
            # to hide its corners behind.
            pts = edge.discretize(Deflection=deflection / 6.0)
        except Exception:
            continue
        if len(pts) >= 2:
            lines.append([(p.x, p.y, p.z) for p in pts])
            if edge_infos is not None:
                # `index`: its place in the shape's own edges, which selectors count
                edge_infos.append({**edge_info(edge),
                                   "index": shape.findSubShape(edge)[1] - 1})
    return lines


#: On a FACETED body (`model.is_faceted`: a mesh read as a solid, a topology result)
#: an edge between two of its flats that meet at less than FACET_CREASE_DEG is a facet
#: seam, not a feature, and is not drawn.
FACET_CREASE_DEG = 45.0


def _small_flat(shape, flat):
    """A test for the FACETS among a faceted body's faces: flat, and no larger than facets
    are. A bore, or the machined face of a pad joined to the mesh, is a face of its own."""
    if flat is None:
        return None
    held = [face for faces in flat.values() for face, _ in faces]
    areas = sorted(face.Area for face in held)
    most = 30.0 * areas[len(areas) // 2]
    codes = {face.hashCode() for face in held if face.Area <= most}
    return lambda face: face.hashCode() in codes


def _facet_normals(vertices, normals, triangles, soft):
    """Smooth shading across a faceted body: each vertex of a facet takes the mean normal
    of every facet meeting at its point, weighted by their areas (a sliver a trim left says
    nothing of the surface), unless that mean is more than FACET_CREASE_DEG from its own
    facet (a real crease stays sharp). The other faces (*soft* false) keep their own."""
    import numpy as np
    if not vertices:
        return normals
    V = np.asarray(vertices, float)
    N = np.asarray(normals, float)
    T = np.asarray(triangles, int)
    soft = np.asarray(soft, bool)
    area = np.linalg.norm(np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]), axis=1)
    weight = np.bincount(T.ravel(), np.repeat(area, 3), len(V)) * soft
    keys = np.round(V / 1e-4).astype(np.int64)
    _, inverse = np.unique(keys, axis=0, return_inverse=True)
    inverse = inverse.ravel()
    sums = np.stack([np.bincount(inverse, N[:, k] * weight) for k in range(3)], 1)
    mean = sums[inverse]
    mean /= np.maximum(np.linalg.norm(mean, axis=1), 1e-12)[:, None]
    keep = soft & (np.einsum("ij,ij->i", mean, N) > math.cos(math.radians(FACET_CREASE_DEG)))
    out = np.where(keep[:, None], mean, N)
    return [tuple(r) for r in out]


def flat_faces(shape):
    """The flat faces of a faceted body (`model.is_faceted`) by hash code, else
    None. Asked once for the whole shape: reading a face's surface copies it,
    and asking again at every edge was half of a gearbox's meshing."""
    faces = shape.Faces
    if len(faces) < model.FACETED_FACES:
        return None
    flat = [f for f in faces if model.is_planar(f)]
    if len(flat) < 0.9 * len(faces):
        return None
    by_code = {}
    for face in flat:
        by_code.setdefault(face.hashCode(), []).append([face, None])
    return by_code


def _soft_facet_edge(shape, flat):
    """A test for the edges of a faceted body not to draw, else None."""
    if flat is None:
        return None
    faces_of = helpers.edge_faces(shape)

    def normal(face):
        """The outward normal of a flat face, None of any other."""
        for held in flat.get(face.hashCode(), ()):
            if held[0].isSame(face):
                if held[1] is None:
                    held[1] = model.outward(face)
                return held[1]
        return None
    limit = math.cos(math.radians(FACET_CREASE_DEG))

    def soft(edge):
        pair = faces_of(edge)
        if len(pair) != 2:
            return False
        a, b = normal(pair[0]), normal(pair[1])
        if a is None or b is None:
            return False
        return (a[0] * b[0] + a[1] * b[1] + a[2] * b[2]) > limit
    return soft


#: One tint per body, so two parts that touch still read as two.
TINTS = ((172, 186, 204), (204, 190, 168), (176, 204, 184),
         (204, 176, 186), (186, 180, 208), (200, 202, 172))


def colours(objs):
    """The colour each body is drawn in (`looks.of`), the same in the agent's
    pictures, the design page and what `show` draws."""
    from . import looks
    everything = model.bodies()
    got = {o.Name: look[0] for o, look in zip(everything, looks.of(everything))}
    return [got.get(o.Name) or TINTS[i % len(TINTS)] for i, o in enumerate(objs)]


def scene(deflection=None):
    """Every body's mesh (`latest_mesh.json`; the Mac app drew its view from it)."""
    objs = model.bodies()
    shapes = [model.shape_of(o) for o in objs]
    deflection = deflection or deflection_for(shapes)
    out = []
    from . import looks
    for obj, (colour, finish) in zip(objs, looks.of(objs)):
        faces, edge_infos = [], []
        vertices, normals, triangles, lines = body_mesh(obj, deflection, faces, edge_infos)
        part = model.part_of(obj)
        out.append({
            "name": obj.Label,
            "component": part.Label if part is not None else None,
            "material": (model.stamp_of(obj, "material") or {}).get("name"),
            "colour": [int(c) for c in colour],
            "finish": finish,
            "vertices": [round(c, 4) for v in vertices for c in v],
            "normals": [round(c, 4) for n in normals for c in n],
            "triangles": [i for t in triangles for i in t],
            "edges": [[round(c, 4) for p in line for c in p] for line in lines],
            "edge_info": edge_infos,
            "faces": faces,
        })
    return {"deflection_mm": deflection, "bodies": out}


def part_scene(spec, deflection=None):
    """One library part's mesh, built from its numbers (`parts.build`) in no
    document at all, so no design open in the kernel is touched, activated or
    saved. The same payload as `scene`, with one body, in the part's own frame.
    """
    from . import parts
    shape = parts.build(spec)
    deflection = deflection or deflection_for([shape])
    faces, edge_infos = [], []
    vertices, normals, triangles, lines = shape_mesh(shape, deflection, faces, edge_infos)
    return {"deflection_mm": deflection, "bodies": [{
        "name": str(spec.get("name") or spec.get("id") or "part"),
        "component": None,
        "material": None,
        "colour": [int(c) for c in TINTS[0]],
        "vertices": [round(c, 4) for v in vertices for c in v],
        "normals": [round(c, 4) for n in normals for c in n],
        "triangles": [i for t in triangles for i in t],
        "edges": [[round(c, 4) for p in line for c in p] for line in lines],
        "edge_info": edge_infos,
        "faces": faces,
    }]}


# ── the triangles a printer's file is made of ───────────────────────────────

#: How far a print file's triangles may leave the exact surface, and turn, per facet.
PRINT_DEFLECTION_MM = 0.02
PRINT_ANGLE_RAD = 0.2
#: Flat faces tried as the side a piece rests on, largest first.
PRINT_FLATS = 12


def for_print(shape):
    """(points, triangles, [(area, outward normal)] of its flat faces, whether the mesh is
    closed) of a copy of *shape*: what `print_plate` chooses a side from and writes."""
    import MeshPart
    built = MeshPart.meshFromShape(Shape=shape.copy(), Relative=False,
                                   LinearDeflection=PRINT_DEFLECTION_MM,
                                   AngularDeflection=PRINT_ANGLE_RAD)
    points, triangles = built.Topology
    flats = []
    for face in shape.Faces:
        if type(face.Surface).__name__ == "Plane":
            low, high, near, far = face.ParameterRange
            normal = face.normalAt((low + high) / 2, (near + far) / 2)
            flats.append((face.Area, (normal.x, normal.y, normal.z)))
    return ([(p.x, p.y, p.z) for p in points], [tuple(f) for f in triangles], flats,
            built.isSolid())


def largest(flats):
    """The normals of the `PRINT_FLATS` largest of *flats* [(area, normal)]."""
    return [normal for _, normal in sorted(flats, key=lambda f: -f[0])[:PRINT_FLATS]]
