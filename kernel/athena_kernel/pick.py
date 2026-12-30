"""Selectors: pick faces, edges and bodies by what they ARE, not by index.

An operation that takes a face or an edge takes a selector, a one-line
expression read by this module against the body as it is NOW:

    edges(parallel="z", reaches="max z")     the vertical edges that reach the top
    faces(normal="+x", area=(100, None))     flat faces looking along +X, 100 mm2 up
    edges(kind="circle", dia=3.2)            round edges of Ø3.2
    edges(between=(faces(normal="+z"), faces(kind="cylinder")))
    faces(made_by="ShellFeature")            what a shell made
    faces(adjacent_to=faces(at="max z")) - faces(normal="+z")

Nothing here knows what a part IS. A filter is geometry (direction, position,
size, surface kind), adjacency, or the operation that made the face. Filters
in a call are ANDed, applied in the order written, and the number left after
each is kept, so a selector that matches nothing says WHICH filter emptied it.
`-`, `|` and `&` combine two selections of the same kind.

THE EXPRESSION IS NEVER EVALUATED. It is parsed with `ast` and walked: a
call named `faces`, `edges` or `bodies` with keyword arguments whose values
are literals or nested selectors. Anything else is refused by name.

A SELECTOR THAT MATCHES NOTHING IS A REFUSAL, and so is one that matches a
different number than the call's own `count=` said to expect. A selection that
is allowed to be empty would make every finishing step that used it succeed
having done nothing, which is the failure the `where` words were already
guarded against.

Everything is millimetres and degrees, in WORLD coordinates.
"""
import ast
import fnmatch
import math


from . import model
from .model import KernelError

AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}

#: The words `face_pocket` already uses for a face, as the direction it looks.
WORDS = {"top": (0.0, 0.0, 1.0), "bottom": (0.0, 0.0, -1.0),
         "front": (0.0, -1.0, 0.0), "back": (0.0, 1.0, 0.0),
         "left": (-1.0, 0.0, 0.0), "right": (1.0, 0.0, 0.0),
         "up": (0.0, 0.0, 1.0), "down": (0.0, 0.0, -1.0)}

#: Default position tolerance (mm) and direction tolerance (degrees). A call
#: can set its own with `tol=` and `tol_deg=`.
TOL_MM = 0.01
TOL_DEG = 1.0
#: How near a face's sampled points must be to another surface to lie `on` it: a
#: tessellated curve sits this far inside its true surface at most.
ON_TOL_MM = 0.05

SURFACES = {"Plane": "plane", "Cylinder": "cylinder", "Cone": "cone",
            "Sphere": "sphere", "Toroid": "torus",
            "BSplineSurface": "bspline", "BezierSurface": "bspline",
            "SurfaceOfRevolution": "revolution",
            "SurfaceOfExtrusion": "extrusion"}
CURVES = {"Line": "line", "Circle": "circle", "Ellipse": "ellipse",
          "BSplineCurve": "bspline", "BezierCurve": "bspline",
          "Parabola": "parabola", "Hyperbola": "hyperbola"}

#: What each filter means, per kind of thing. This is also what a refusal for
#: an unknown filter prints, so a model that misspells one is told the list.
FILTERS = {
    "faces": {
        "normal": "flat faces looking that way: \"+z\", \"-x\", \"x\" (either "
                  "way), \"top\", or (x, y, z)",
        "axis": "round faces (cylinder, cone) whose axis runs along z, x, y",
        "at": "faces lying IN the extreme plane: \"max z\", \"min x\", "
              "or at a coordinate: \"z=12.5\"",
        "reaches": "faces that touch the extreme plane (\"max z\"), flat or not",
        "within": "centre inside the box (x0, y0, z0, x1, y1, z1)",
        "nearest": "the face whose centre is closest to (x, y, z)",
        "area": "mm2: (lo, hi), either may be None, or a number",
        "kind": "plane, cylinder, cone, sphere, torus, bspline, ...",
        "dia": "mm across, of a cylinder or sphere: a number or (lo, hi)",
        "concave": "True for the inside of a bore, False for a boss",
        "adjacent_to": "faces sharing an edge with those faces: a selector",
        "on": "faces lying on another body's surface: \"Boss\" or "
              "\"Boss:faces(at='max x')\"",
        "made_by": "the operation that made or last reshaped the face: its "
                   "1-based step in the log, a feature name such as "
                   "\"ShellFeature\", or a list",
    },
    "edges": {
        "parallel": "straight edges along z, x, y (either way)",
        "perpendicular": "straight edges square to z, x, y",
        "axis": "round edges lying in a plane square to z, x, y",
        "at": "edges lying IN the extreme plane: \"max z\", \"z=12.5\"",
        "reaches": "edges that touch the extreme plane",
        "within": "centre inside the box (x0, y0, z0, x1, y1, z1)",
        "nearest": "the edge whose centre is closest to (x, y, z)",
        "length": "mm: (lo, hi), either may be None, or a number",
        "kind": "line, circle, ellipse, bspline, ...",
        "dia": "mm across, of a circle or arc: a number or (lo, hi)",
        "closed": "True for a full circle or loop, False for an arc or line",
        "smooth": "False drops the seams where two faces already meet "
                  "tangentially (a round already there)",
        "of": "the edges of those faces: a selector",
        "between": "the edges shared by a face of A and a face of B: (A, B)",
    },
    "bodies": {
        "name": "a name, a pattern such as \"Lid*\", or a list of them",
        "volume": "mm3: (lo, hi), either may be None, or a number",
        "within": "centre inside the box (x0, y0, z0, x1, y1, z1)",
        "nearest": "the body whose centre is closest to (x, y, z)",
        "at": "bodies whose box reaches the extreme plane (\"max z\")",
        "part": "bodies filed in the part with this name",
    },
}
OPTIONS = {"count": "the number you expect: n, or (lo, hi); another "
                    "number is a refusal",
           "tol": "position tolerance in mm (default %g)" % TOL_MM,
           "tol_deg": "direction tolerance in degrees (default %g)" % TOL_DEG}


class Selection:
    """What a selector matched: indices into the body's faces or edges (or the
    names of bodies), the shape they index, and how it got there."""

    def __init__(self, kind, shape, ids, trail, text):
        self.kind = kind          # "faces" | "edges" | "bodies"
        self.shape = shape        # None for bodies
        self.ids = list(ids)
        self.trail = trail        # [(what was applied, how many were left)]
        self.text = text

    def __len__(self):
        return len(self.ids)

    def items(self):
        if self.kind == "faces":
            all_ = self.shape.Faces
        elif self.kind == "edges":
            all_ = self.shape.Edges
        else:
            return list(self.ids)
        return [all_[i] for i in self.ids]

    def describe(self):
        return describe(self)


class Context:
    """The body a selector reads, with the lookups it needs computed once."""

    def __init__(self, shape, obj=None, tol=TOL_MM, tol_deg=TOL_DEG):
        self.shape = shape
        self.obj = obj
        self.tol = tol
        self.tol_deg = tol_deg
        self._box = None
        self._cache = {}
        self.labels = []     # for a selection of bodies: their names ...
        self.objs = []       # ... and the body objects

    @property
    def box(self):
        if self._box is None:
            self._box = model.bbox(self.shape)
        return self._box

    def faces(self):
        return self._memo("faces", lambda: list(self.shape.Faces))

    def edges(self):
        return self._memo("edges", lambda: list(self.shape.Edges))

    def _memo(self, key, make):
        if key not in self._cache:
            self._cache[key] = make()
        return self._cache[key]

    def edge_faces(self):
        """edge index -> sorted face indices that own it."""
        def make():
            out = {}
            for i, face in enumerate(self.faces()):
                for edge in face.Edges:
                    j = self.shape.findSubShape(edge)[1] - 1
                    out.setdefault(j, set()).add(i)
            return out
        return self._memo("edge_faces", make)

    def face_edges(self):
        def make():
            out = {}
            for j, owners in self.edge_faces().items():
                for i in owners:
                    out.setdefault(i, set()).add(j)
            return out
        return self._memo("face_edges", make)

    def steps(self):
        def make():
            if self.obj is None:
                raise KernelError(
                    "made_by needs a body: this selection was not made "
                    "against one")
            found = model.face_steps(self.obj)
            if found is None:
                raise KernelError(
                    f"{self.obj.Label!r} has no record of which operation "
                    f"made each face (it has more faces than the "
                    f"{model.MAX_TRACKED_FACES} that are tracked, or its "
                    f"shape was changed outside an operation). Select the "
                    f"faces by geometry instead: normal=, at=, kind=")
            return found
        return self._memo("steps", make)


# ── values ──────────────────────────────────────────────────────────────────

def _number(value, who):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise KernelError(f"{who}: expected a number, got {value!r}")
    return float(value)


def _range(value, who):
    """(lo, hi) from a number, a pair, or a pair with None for open."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        v = float(value)
        slack = max(0.01, 0.005 * abs(v))
        return v - slack, v + slack
    if isinstance(value, (tuple, list)) and len(value) == 2:
        lo, hi = value
        return (None if lo is None else _number(lo, who),
                None if hi is None else _number(hi, who))
    raise KernelError(
        f"{who}: give a number, or (lo, hi) with None for an open end, "
        f"got {value!r}")


def _in(x, bounds):
    lo, hi = bounds
    return (lo is None or x >= lo) and (hi is None or x <= hi)


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-12:
        raise KernelError("a direction cannot be (0, 0, 0)")
    return tuple(c / n for c in v)


def _direction(value, who):
    """((x, y, z), signed). "+z" and "top" are signed; "z" is either way."""
    if isinstance(value, (tuple, list)) and len(value) == 3:
        return _unit([_number(c, who) for c in value]), True
    if not isinstance(value, str):
        raise KernelError(f"{who}: give a direction as \"+z\", \"x\", "
                          f"\"top\" or (x, y, z), got {value!r}")
    word = value.strip().lower()
    if word in WORDS:
        return WORDS[word], True
    sign = 1.0
    if word[:1] in "+-":
        sign = -1.0 if word[0] == "-" else 1.0
        axis, signed = word[1:], True
    else:
        axis, signed = word, False
    if axis not in AXES:
        raise KernelError(
            f"{who}: {value!r} is not a direction. Use \"+z\", \"-x\", "
            f"\"x\" (either way), \"top\", \"front\" ... or (x, y, z)")
    return tuple(sign * c for c in AXES[axis]), signed


def _along(a, b, tol_deg, signed):
    """Whether unit vectors *a* and *b* agree to *tol_deg* (any sign unless
    *signed*)."""
    cos = sum(x * y for x, y in zip(a, b))
    cos = cos if signed else abs(cos)
    return cos >= math.cos(math.radians(tol_deg))


def _plane_spec(value, who):
    """("max"|"min"|"at", axis index, coordinate or None)."""
    if not isinstance(value, str):
        raise KernelError(
            f"{who}: give a plane as \"max z\", \"min x\" or \"z=12.5\", got "
            f"{value!r}")
    text = value.strip().lower().replace(" ", "")
    for word in ("max", "min"):
        if text.startswith(word) and text[len(word):] in AXES:
            return word, "xyz".index(text[len(word):]), None
    if "=" in text:
        axis, _, number = text.partition("=")
        if axis in AXES:
            try:
                return "at", "xyz".index(axis), float(number)
            except ValueError:
                pass
    raise KernelError(
        f"{who}: {value!r} is not a plane. Use \"max z\", \"min x\" or "
        f"\"z=12.5\"")


def _box_spec(value, who):
    if (not isinstance(value, (tuple, list)) or len(value) != 6
            or any(isinstance(c, bool) or not isinstance(c, (int, float))
                   for c in value)):
        raise KernelError(f"{who}: give a box as (x0, y0, z0, x1, y1, z1) "
                          f"in mm, got {value!r}")
    v = [float(c) for c in value]
    return ([min(v[i], v[i + 3]) for i in range(3)],
            [max(v[i], v[i + 3]) for i in range(3)])


def _point(value, who):
    if (not isinstance(value, (tuple, list)) or len(value) != 3
            or any(isinstance(c, bool) or not isinstance(c, (int, float))
                   for c in value)):
        raise KernelError(f"{who}: give a point as (x, y, z) in mm, "
                          f"got {value!r}")
    return tuple(float(c) for c in value)


# ── what each item is ───────────────────────────────────────────────────────

def _centre(item):
    try:
        c = item.CenterOfMass
    except Exception:
        c = item.BoundBox.Center
    return (c.x, c.y, c.z)


def _bounds(item):
    b = model.bbox(item)
    return ((b.XMin, b.YMin, b.ZMin), (b.XMax, b.YMax, b.ZMax))


def _surface(face):
    return SURFACES.get(type(face.Surface).__name__,
                        type(face.Surface).__name__.lower())


def _curve(edge):
    try:
        return CURVES.get(type(edge.Curve).__name__,
                          type(edge.Curve).__name__.lower())
    except Exception:
        return "other"


def _unit_normal(face):
    n = model.outward(face)
    return _unit(n)


def _line_direction(edge):
    d = edge.Curve.Direction
    return _unit((d.x, d.y, d.z))


def _circle_axis(edge):
    a = edge.Curve.Axis
    return _unit((a.x, a.y, a.z))


def _surface_axis(face):
    a = face.Surface.Axis
    return _unit((a.x, a.y, a.z))


def _round_dia(item, kind):
    try:
        if kind == "face":
            return 2.0 * float(item.Surface.Radius)
        return 2.0 * float(item.Curve.Radius)
    except Exception:
        return None


def _is_seam(ctx, j):
    owners = ctx.edge_faces().get(j, set())
    return len(owners) < 2


# ── filters ─────────────────────────────────────────────────────────────────
#
# Each takes (ctx, ids, value) and returns the ids that pass. `ids` index
# ctx.faces() / ctx.edges() / the list of body objects.

def _plane_test(ctx, spec, items, bounds, strict):
    mode, axis, coord = spec
    lo_box = (ctx.box.XMin, ctx.box.YMin, ctx.box.ZMin)
    hi_box = (ctx.box.XMax, ctx.box.YMax, ctx.box.ZMax)
    target = coord if mode == "at" else (hi_box[axis] if mode == "max"
                                         else lo_box[axis])
    tol = ctx.tol
    out = []
    for i, (lo, hi) in zip(items, bounds):
        if strict:
            if hi[axis] - lo[axis] <= tol and abs(lo[axis] - target) <= tol:
                out.append(i)
        else:
            near = hi[axis] if mode == "max" else lo[axis]
            if mode == "at":
                if lo[axis] - tol <= target <= hi[axis] + tol:
                    out.append(i)
            elif abs(near - target) <= tol:
                out.append(i)
    return out


def _f_at(ctx, ids, value, pool):
    spec = _plane_spec(value, "at")
    return _plane_test(ctx, spec, ids, [_bounds(pool[i]) for i in ids], True)


def _f_reaches(ctx, ids, value, pool):
    spec = _plane_spec(value, "reaches")
    return _plane_test(ctx, spec, ids, [_bounds(pool[i]) for i in ids], False)


def _f_within(ctx, ids, value, pool):
    lo, hi = _box_spec(value, "within")
    t = ctx.tol
    return [i for i in ids
            if all(lo[k] - t <= _centre(pool[i])[k] <= hi[k] + t
                   for k in range(3))]


def _f_nearest(ctx, ids, value, pool):
    p = _point(value, "nearest")
    if not ids:
        return []
    d = {i: math.dist(_centre(pool[i]), p) for i in ids}
    best = min(d.values())
    return [i for i in ids if d[i] <= best + ctx.tol]


def _lies_on(face, skin, box, tol):
    """Whether every sampled point of *face* (its tessellation's corners and
    triangle middles) is within *tol* of *skin*."""
    import Part
    own = face.BoundBox
    if not (box.XMin <= own.XMin + tol and box.XMax >= own.XMax - tol
            and box.YMin <= own.YMin + tol and box.YMax >= own.YMax - tol
            and box.ZMin <= own.ZMin + tol and box.ZMax >= own.ZMax - tol):
        return False
    points, triangles = face.tessellate(0.01)
    if not triangles:
        return False
    step = max(1, len(triangles) // 8)
    samples = [(points[a] + points[b] + points[c]) * (1.0 / 3.0)
               for a, b, c in triangles[::step]]
    samples += points[::max(1, len(points) // 8)]
    return all(skin.distToShape(Part.Vertex(p))[0] <= tol for p in samples)


def _face_filters():
    def normal(ctx, ids, value, pool):
        want, signed = _direction(value, "normal")
        out = []
        for i in ids:
            f = pool[i]
            if model.is_planar(f) and _along(_unit_normal(f), want,
                                             ctx.tol_deg, signed):
                out.append(i)
        return out

    def axis(ctx, ids, value, pool):
        want, _ = _direction(value, "axis")
        out = []
        for i in ids:
            if _surface(pool[i]) in ("cylinder", "cone") and _along(
                    _surface_axis(pool[i]), want, ctx.tol_deg, False):
                out.append(i)
        return out

    def area(ctx, ids, value, pool):
        r = _range(value, "area")
        return [i for i in ids if _in(pool[i].Area, r)]

    def kind(ctx, ids, value, pool):
        wanted = [str(v).lower() for v in (value if isinstance(
            value, (list, tuple)) else [value])]
        return [i for i in ids if _surface(pool[i]) in wanted]

    def dia(ctx, ids, value, pool):
        r = _range(value, "dia")
        out = []
        for i in ids:
            d = _round_dia(pool[i], "face")
            if d is not None and _surface(pool[i]) in ("cylinder", "sphere") \
                    and _in(d, r):
                out.append(i)
        return out

    def concave(ctx, ids, value, pool):
        want = bool(value)
        out = []
        for i in ids:
            f = pool[i]
            if _surface(f) not in ("cylinder", "cone", "sphere"):
                continue
            u0, u1, v0, v1 = f.ParameterRange
            p = f.valueAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
            n = model.outward(f)
            c = f.Surface.Center
            rel = (p.x - c.x, p.y - c.y, p.z - c.z)
            if _surface(f) == "sphere":
                radial = rel
            else:
                a = _surface_axis(f)
                t = sum(x * y for x, y in zip(rel, a))
                radial = tuple(r - t * k for r, k in zip(rel, a))
            if (sum(x * y for x, y in zip(n, radial)) < 0) == want:
                out.append(i)
        return out

    def adjacent_to(ctx, ids, value, pool):
        other = _as_selection(ctx, value, "faces", "adjacent_to")
        mine = set(other.ids)
        edge_faces = ctx.edge_faces()
        near = set()
        for owners in edge_faces.values():
            if owners & mine:
                near |= owners
        near -= mine
        return [i for i in ids if i in near]

    def made_by(ctx, ids, value, pool):
        steps = ctx.steps()
        log = model.timeline()
        wanted = value if isinstance(value, (list, tuple)) else [value]
        ok_steps = set()
        for w in wanted:
            if isinstance(w, bool) or not isinstance(w, (int, str)):
                raise KernelError(
                    f"made_by: give a step number or a feature name, got "
                    f"{w!r}")
            if isinstance(w, int):
                ok_steps.add(w)
            else:
                names = {e.get("entity_type") for e in log} | {
                    e.get("name") for e in log}
                if w not in names:
                    raise KernelError(
                        f"made_by: nothing in the log is called {w!r}. "
                        f"The log holds "
                        f"{sorted({e.get('entity_type') for e in log})}")
                for n, e in enumerate(log, start=1):
                    if w in (e.get("entity_type"), e.get("name")):
                        ok_steps.add(n)
        return [i for i in ids if steps[i] in ok_steps]

    def on(ctx, ids, value, pool):
        import Part

        from . import topology          # its reader of "Body" and "Body:selector"
        try:
            region = topology._region(value, "on")
        except topology.TopologyError as exc:
            raise KernelError(str(exc)) from None
        skin = Part.Compound(region.Faces) if region.Faces else region
        tol = max(ctx.tol, ON_TOL_MM)
        box = model.bbox(skin)
        box.enlarge(tol)
        return [i for i in ids if _lies_on(pool[i], skin, box, tol)]

    return {"normal": normal, "axis": axis, "at": _f_at, "reaches": _f_reaches,
            "within": _f_within, "nearest": _f_nearest, "area": area,
            "kind": kind, "dia": dia, "concave": concave,
            "adjacent_to": adjacent_to, "made_by": made_by, "on": on}


def _edge_filters():
    def parallel(ctx, ids, value, pool):
        want, _ = _direction(value, "parallel")
        return [i for i in ids if _curve(pool[i]) == "line"
                and _along(_line_direction(pool[i]), want, ctx.tol_deg, False)]

    def perpendicular(ctx, ids, value, pool):
        want, _ = _direction(value, "perpendicular")
        lim = math.sin(math.radians(ctx.tol_deg))
        return [i for i in ids if _curve(pool[i]) == "line"
                and abs(sum(x * y for x, y in zip(
                    _line_direction(pool[i]), want))) <= lim]

    def axis(ctx, ids, value, pool):
        want, _ = _direction(value, "axis")
        return [i for i in ids if _curve(pool[i]) in ("circle",)
                and _along(_circle_axis(pool[i]), want, ctx.tol_deg, False)]

    def length(ctx, ids, value, pool):
        r = _range(value, "length")
        return [i for i in ids if _in(pool[i].Length, r)]

    def kind(ctx, ids, value, pool):
        wanted = [str(v).lower() for v in (value if isinstance(
            value, (list, tuple)) else [value])]
        return [i for i in ids if _curve(pool[i]) in wanted]

    def dia(ctx, ids, value, pool):
        r = _range(value, "dia")
        out = []
        for i in ids:
            d = _round_dia(pool[i], "edge")
            if d is not None and _curve(pool[i]) == "circle" and _in(d, r):
                out.append(i)
        return out

    def closed(ctx, ids, value, pool):
        want = bool(value)
        return [i for i in ids if bool(pool[i].isClosed()) == want]

    def smooth(ctx, ids, value, pool):
        from . import helpers
        want = bool(value)
        out = []
        for i in ids:
            faces = [ctx.faces()[k] for k in sorted(ctx.edge_faces().get(i, ()))]
            is_smooth = len(faces) == 2 and helpers._smooth(pool[i], faces)
            if is_smooth == want:
                out.append(i)
        return out

    def of(ctx, ids, value, pool):
        faces = _as_selection(ctx, value, "faces", "of")
        edges = ctx.face_edges()
        mine = set()
        for f in faces.ids:
            mine |= edges.get(f, set())
        return [i for i in ids if i in mine]

    def between(ctx, ids, value, pool):
        if not isinstance(value, (tuple, list)) or len(value) != 2:
            raise KernelError(
                "between: give two face selectors, (faces(...), faces(...))")
        a = set(_as_selection(ctx, value[0], "faces", "between").ids)
        b = set(_as_selection(ctx, value[1], "faces", "between").ids)
        owners = ctx.edge_faces()
        return [i for i in ids if owners.get(i, set()) & a
                and owners.get(i, set()) & b
                and len(owners.get(i, set())) >= 2]

    return {"parallel": parallel, "perpendicular": perpendicular,
            "axis": axis, "at": _f_at, "reaches": _f_reaches,
            "within": _f_within, "nearest": _f_nearest, "length": length,
            "kind": kind, "dia": dia, "closed": closed, "smooth": smooth,
            "of": of, "between": between}


def _body_filters():
    def name(ctx, ids, value, pool):
        pats = value if isinstance(value, (list, tuple)) else [value]
        return [i for i in ids
                if any(fnmatch.fnmatchcase(ctx.labels[i], str(p)) for p in pats)]

    def volume(ctx, ids, value, pool):
        r = _range(value, "volume")
        return [i for i in ids if _in(pool[i].Volume, r)]

    def part(ctx, ids, value, pool):
        out = []
        for i in ids:
            parent = model.part_of(ctx.objs[i])
            if parent is not None and parent.Label == value:
                out.append(i)
        return out

    return {"name": name, "volume": volume, "within": _f_within,
            "nearest": _f_nearest, "at": _f_reaches, "part": part}


_FACE, _EDGE, _BODY = _face_filters(), _edge_filters(), _body_filters()
_TABLES = {"faces": _FACE, "edges": _EDGE, "bodies": _BODY}


# ── reading the expression ──────────────────────────────────────────────────

def _as_selection(ctx, value, kind, who):
    if not isinstance(value, Selection):
        raise KernelError(
            f"{who}: give a selector such as {kind}(...), got {value!r}")
    if value.kind != kind:
        raise KernelError(
            f"{who}: needs {kind}(...), but this is a selection of "
            f"{value.kind}")
    return value


class _Reader:
    def __init__(self, ctx, bodies, text):
        self.ctx = ctx
        self.bodies = bodies
        self.text = text

    def value(self, node, who):
        if isinstance(node, (ast.Call, ast.BinOp, ast.Name)):
            return self.select(node)
        if isinstance(node, (ast.Tuple, ast.List)):
            return tuple(self.value(e, who) for e in node.elts)
        try:
            return ast.literal_eval(node)
        except Exception:
            raise KernelError(
                f"{who}: only numbers, words, True/False/None, lists and "
                f"selectors can be written here") from None

    def select(self, node):
        if isinstance(node, ast.BinOp):
            op = {ast.BitOr: "|", ast.BitAnd: "&", ast.Sub: "-"}.get(type(node.op))
            if op is None:
                raise KernelError(
                    "combine selections with `-` (without), `|` (or) or "
                    "`&` (and) only")
            a, b = self.select(node.left), self.select(node.right)
            if a.kind != b.kind:
                raise KernelError(
                    f"cannot combine {a.kind} with {b.kind}: both sides of "
                    f"`{op}` select the same kind of thing")
            ids = ({"|": lambda: sorted(set(a.ids) | set(b.ids)),
                    "&": lambda: [i for i in a.ids if i in set(b.ids)],
                    "-": lambda: [i for i in a.ids if i not in set(b.ids)]}[op])()
            trail = a.trail + [(f"{op} {b.text}", len(ids))]
            return Selection(a.kind, a.shape, ids, trail,
                             f"{a.text} {op} {b.text}")
        if isinstance(node, ast.Name):
            call_name, keywords = node.id, []
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.args:
                raise KernelError(
                    "write a selector as faces(name=value, ...), "
                    "edges(...) or bodies(...) with named arguments only")
            call_name, keywords = node.func.id, node.keywords
        else:
            raise KernelError("write a selector as faces(...), edges(...) "
                              "or bodies(...)")
        if call_name not in _TABLES:
            raise KernelError(
                f"{call_name!r} is not a selector. Use faces(...), "
                f"edges(...) or bodies(...)")
        return self.call(call_name, keywords)

    def call(self, kind, keywords):
        table = _TABLES[kind]
        ctx = self.ctx
        opts, steps, seen = {}, [], set()
        for kw in keywords:
            if kw.arg is None:
                raise KernelError("`**` cannot be used in a selector")
            if kw.arg in seen:
                raise KernelError(f"{kind}(...) gives {kw.arg!r} twice")
            seen.add(kw.arg)
            if kw.arg in OPTIONS:
                opts[kw.arg] = self.value(kw.value, kw.arg)
            elif kw.arg in table:
                steps.append((kw.arg, self.value(kw.value, kw.arg)))
            else:
                legal = ", ".join(table)
                raise KernelError(
                    f"{kind}(...) has no filter {kw.arg!r}. Its filters "
                    f"are — {legal}. Options: "
                    + ", ".join(sorted(OPTIONS)))
        if "tol" in opts or "tol_deg" in opts:
            ctx = Context(ctx.shape, ctx.obj,
                          _number(opts.get("tol", ctx.tol), "tol"),
                          _number(opts.get("tol_deg", ctx.tol_deg), "tol_deg"))
            ctx._cache = self.ctx._cache
        if kind == "faces":
            pool = ctx.faces()
            ids = list(range(len(pool)))
        elif kind == "edges":
            pool = ctx.edges()
            ids = [j for j, e in enumerate(pool)
                   if not e.Degenerated and not _is_seam(ctx, j)]
        else:
            pool = [model.shape_of(o) for o in self.bodies]
            ctx.labels = [o.Label for o in self.bodies]
            ctx.objs = list(self.bodies)
            ids = list(range(len(pool)))
        trail = [(f"all {kind}", len(ids))]
        for name, value in steps:
            ids = table[name](ctx, ids, value, pool)
            trail.append((f"{name}={_show(value)}", len(ids)))
        if kind == "bodies":
            ids = [ctx.labels[i] for i in ids]
        text = f"{kind}(" + ", ".join(
            f"{k}={_show(v)}" for k, v in steps) + ")"
        sel = Selection(kind, None if kind == "bodies" else ctx.shape, ids,
                        trail, text)
        if "count" in opts:
            _check_count(sel, opts["count"])
        return sel


def _show(value):
    if isinstance(value, Selection):
        return value.text
    if isinstance(value, tuple):
        return "(" + ", ".join(_show(v) for v in value) + ")"
    return repr(value)


def _check_count(sel, count):
    lo, hi = (count, count) if isinstance(count, int) and not isinstance(
        count, bool) else (None, None)
    if lo is None:
        if isinstance(count, (tuple, list)) and len(count) == 2:
            lo, hi = count
        else:
            raise KernelError(
                f"count: give the number you expect, or (lo, hi); got "
                f"{count!r}")
    n = len(sel.ids)
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        want = f"{lo}" if lo == hi else f"{lo}..{hi}"
        raise KernelError(
            f"{sel.text} matched {n} {sel.kind}, not the {want} you "
            f"expected. {_trail_text(sel)}{_what(sel)}")


def _trail_text(sel):
    return "Matches left after each filter: " + " → ".join(
        f"{what} {n}" for what, n in sel.trail) + ". "


def _what(sel):
    if not sel.ids:
        return ""
    return "It matched: " + describe(sel) + "."


def _pool_text(sel):
    return {"faces": f"{len(sel.shape.Faces)} faces" if sel.shape else "",
            "edges": f"{len(sel.shape.Edges)} edges" if sel.shape else "",
            "bodies": ""}[sel.kind]


# ── describing a result ─────────────────────────────────────────────────────

def _size(item, kind):
    if kind == "faces":
        return "%.1f mm2" % item.Area
    return "%.1f mm" % item.Length


def describe(sel):
    """`4 edges: 4 lines of 47.0 mm, within x 0..10, y 0..20, z 30..30`."""
    n = len(sel.ids)
    if sel.kind == "bodies":
        return f"{n} bod{'y' if n == 1 else 'ies'}: " + ", ".join(sel.ids)
    items = sel.items()
    word = sel.kind[:-1] + ("" if n == 1 else "s")
    groups = {}
    for it in items:
        label = _surface(it) if sel.kind == "faces" else _curve(it)
        key = (label, _size(it, sel.kind))
        groups[key] = groups.get(key, 0) + 1
    parts = []
    for (label, size), count in list(groups.items())[:5]:
        parts.append(f"{count} {label}{'s' if count > 1 else ''} of {size}"
                     if count > 1 else f"1 {label} of {size}")
    if len(groups) > 5:
        parts.append(f"{len(groups) - 5} more kinds")
    if n > 300:
        return f"{n} {word}: {', '.join(parts)}"
    boxes = [_bounds(i) for i in items]
    lo = [min(b[0][k] for b in boxes) for k in range(3)]
    hi = [max(b[1][k] for b in boxes) for k in range(3)]
    where = ", ".join("%s %.1f..%.1f" % ("xyz"[k], lo[k], hi[k])
                      for k in range(3))
    return f"{n} {word}: {', '.join(parts)}, within {where}"


# ── the entry points ────────────────────────────────────────────────────────

def parse(expression):
    if not isinstance(expression, str) or not expression.strip():
        raise KernelError(
            "a selector is empty. Write one such as "
            "edges(parallel=\"z\", at=\"max z\")")
    if len(expression) > 600:
        raise KernelError("a selector is one short line; this one is "
                          f"{len(expression)} characters")
    try:
        return ast.parse(expression.strip(), mode="eval").body
    except SyntaxError as exc:
        raise KernelError(
            f"cannot read the selector {expression!r}: {exc.msg} (column "
            f"{(exc.offset or 0)}). Write it like edges(parallel=\"z\", "
            f"at=\"max z\")") from None


def select(shape, expression, obj=None):
    """The Selection *expression* makes on *shape* (a body's world solid).
    An empty result is returned, not refused: the entry points below decide."""
    ctx = Context(shape, obj)
    return _Reader(ctx, [], expression).select(parse(expression))


def resolve(shape, expression, kind, obj=None, who="the selector"):
    """The Selection of *kind* ("faces" | "edges") that *expression* makes on
    *shape*, or a refusal that says why there is none."""
    sel = select(shape, expression, obj)
    if sel.kind != kind:
        raise KernelError(
            f"{who} must pick {kind}, but {expression!r} picks {sel.kind}."
            + (" To use the edges of those faces, write "
               "edges(of=" + expression + ")." if sel.kind == "faces"
               and kind == "edges" else ""))
    if not sel.ids:
        raise KernelError(
            f"{who} {expression!r} matched no {kind}. {_trail_text(sel)}"
            f"The body has {_pool_text(sel)}. Loosen the filter that "
            f"emptied it, or look at the part first")
    return sel


def bodies(expression):
    """The names of the bodies *expression* selects, in creation order."""
    pool = model.bodies()
    ctx = Context(None)
    shapes = [model.shape_of(o) for o in pool]
    if shapes:
        box = model.bbox(shapes[0])
        for sh in shapes[1:]:
            box.add(model.bbox(sh))
        ctx._box = box
    sel = _Reader(ctx, pool, expression).select(parse(expression))
    if sel.kind != "bodies":
        raise KernelError(f"bodies() needs bodies(...), got {sel.kind}")
    if not sel.ids:
        raise KernelError(
            f"{expression!r} matched no bodies. {_trail_text(sel)}The "
            f"design holds {[o.Label for o in pool]}")
    return sel
