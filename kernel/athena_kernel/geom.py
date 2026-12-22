"""A small, explicit geometry API for whole-design Python programs.

RESEARCH ARM, NOT THE PRODUCT (`OUTPUT_QUALITY.md` E9b, `CAD_RESEARCH.md`).
The agent writes ONE ordinary Python program that builds the whole design:
parameters, arithmetic, loops, functions, `assert`. Only about fifteen names
are CAD-specific, and every one of them says where it puts its result in
world millimetres (Z up), the way a three.js scene does. No operation refers
to a face or edge by a name that an earlier operation made; edges are picked
by geometry (`"vertical"`, `"top"`, or a function of the edge).

`run(code)` replaces the design: it removes every body, part and joint, runs
the program, then files what the program registered with `body()`, `part()`
and `joint()`. It runs inside the kernel's script transaction, so a program
that raises (a failed `assert`, a fillet that does not fit, a typo) leaves the
previous design exactly as it was.

The program runs with restricted builtins: no `open`, no `import` beyond
`math`, no `eval`/`exec`. That stops an agent wandering the disk (it does not
make an in-process sandbox a security boundary).
"""

from __future__ import annotations

import builtins
import math

import FreeCAD as App
import Part

from . import assembly, model

V = App.Vector
_AXES = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}
_TOL = 1e-6


class GeomError(model.KernelError):
    """A refusal with its reason in words."""


def _vec(p, what="a point"):
    try:
        x, y, z = (float(c) for c in p)
    except Exception:
        raise GeomError(f"{what} must be three numbers (x, y, z) in mm, got {p!r}")
    return V(x, y, z)


def _axis(axis):
    a = str(axis).lower().lstrip("+")
    if a not in _AXES:
        raise GeomError(f"axis must be 'x', 'y' or 'z', got {axis!r}")
    return a


# ── edges, as the program sees them ─────────────────────────────────────────

class Edge:
    """One edge of a solid, for picking: `length`, `center`, `direction`
    ('x', 'y', 'z' or None), `is_circle`, `radius`."""

    def __init__(self, edge):
        self._e = edge
        self.length = edge.Length
        c = edge.CenterOfMass if hasattr(edge, "CenterOfMass") else edge.BoundBox.Center
        self.center = (c.x, c.y, c.z)
        self.is_circle = isinstance(edge.Curve, Part.Circle)
        self.radius = edge.Curve.Radius if self.is_circle else None
        self.direction = None
        if isinstance(edge.Curve, (Part.Line, Part.LineSegment)) and len(edge.Vertexes) == 2:
            d = edge.Vertexes[1].Point - edge.Vertexes[0].Point
            if d.Length > _TOL:
                d.normalize()
                for name, a in _AXES.items():
                    if abs(abs(d.dot(a)) - 1) < 1e-6:
                        self.direction = name

    def __repr__(self):
        return (f"Edge(length={self.length:.2f}, center=({self.center[0]:.2f}, "
                f"{self.center[1]:.2f}, {self.center[2]:.2f}), direction={self.direction})")


def _pick(solid, edges):
    shape = solid._s
    bb = shape.BoundBox
    all_edges = shape.Edges
    if callable(edges):
        chosen = [e for e in all_edges if edges(Edge(e))]
    else:
        key = str(edges).lower()
        if key == "all":
            chosen = list(all_edges)
        elif key in ("vertical", "x", "y", "z"):
            want = "z" if key == "vertical" else key
            chosen = [e for e in all_edges if Edge(e).direction == want]
        elif key == "horizontal":
            chosen = [e for e in all_edges if Edge(e).direction in ("x", "y")]
        elif key in ("top", "bottom"):
            z = bb.ZMax if key == "top" else bb.ZMin
            chosen = [e for e in all_edges
                      if all(abs(v.Point.z - z) < 1e-4 for v in e.Vertexes)
                      and abs(e.BoundBox.ZMax - e.BoundBox.ZMin) < 1e-4]
        else:
            raise GeomError(
                f"edges={edges!r}: use 'all', 'vertical', 'horizontal', 'top', "
                "'bottom', 'x', 'y', 'z', or a function taking an Edge "
                "(length, center, direction, is_circle, radius) and returning True")
    if not chosen:
        raise GeomError(f"edges={edges!r} picked no edge of this solid")
    return chosen


# ── the solid ───────────────────────────────────────────────────────────────

class Solid:
    """A solid in world millimetres. `a + b` joins, `a - b` cuts, `a & b`
    keeps what both share. Every method returns a NEW solid."""

    def __init__(self, shape, what="a solid"):
        if shape is None or not shape.Solids:
            raise GeomError(f"{what} came out with no solid")
        if not shape.isValid():
            shape = shape.copy()
            shape.fix(1e-7, 1e-7, 1e-7)
            if not shape.isValid():
                raise GeomError(f"{what} came out as an invalid solid")
        self._s = shape

    # booleans
    def __add__(self, other):
        _used("join")
        r = self._s.fuse(_shape(other))
        try:
            r = r.removeSplitter()
        except Exception:
            pass
        return Solid(r, "a join (+)")

    def __sub__(self, other):
        _used("cut")
        r = self._s.cut(_shape(other))
        try:
            r = r.removeSplitter()
        except Exception:
            pass
        return Solid(r, "a cut (-)")

    def __and__(self, other):
        _used("common")
        return Solid(self._s.common(_shape(other)), "an intersection (&)")

    # placement
    def move(self, x=0.0, y=0.0, z=0.0):
        s = self._s.copy()
        s.translate(V(float(x), float(y), float(z)))
        return Solid(s, "move")

    def rotate(self, deg, axis="z", about=(0, 0, 0)):
        s = self._s.copy()
        s.rotate(_vec(about, "about"), _AXES[_axis(axis)], float(deg))
        return Solid(s, "rotate")

    def mirror(self, plane="yz", at=0.0):
        normal = {"yz": V(1, 0, 0), "xz": V(0, 1, 0), "xy": V(0, 0, 1)}.get(str(plane))
        if normal is None:
            raise GeomError("mirror plane is 'yz', 'xz' or 'xy'")
        base = V(normal.x * float(at), normal.y * float(at), normal.z * float(at))
        return Solid(self._s.mirror(base, normal), "mirror")

    # finishing
    def fillet(self, r, edges="all"):
        chosen = _pick(self, edges)
        try:
            out = self._s.makeFillet(float(r), chosen)
        except Exception as exc:
            raise GeomError(f"fillet r={r} on {len(chosen)} edge(s) failed: {exc}. "
                            "Try a smaller radius or fewer edges")
        if not out.isValid():
            raise GeomError(f"fillet r={r} did not fit: the result is invalid. "
                            "Try a smaller radius")
        _used("fillet")
        return Solid(out, "fillet")

    def chamfer(self, d, edges="all"):
        chosen = _pick(self, edges)
        try:
            out = self._s.makeChamfer(float(d), chosen)
        except Exception as exc:
            raise GeomError(f"chamfer d={d} failed: {exc}")
        _used("chamfer")
        return Solid(out, "chamfer")

    def shell(self, thickness, open="top"):
        """Hollow the solid to `thickness`, leaving the face(s) `open`
        ('top', 'bottom', '+x', '-x', '+y', '-y') off. Material goes inward."""
        bb = self._s.BoundBox
        sides = {"top": (2, bb.ZMax, 1), "bottom": (2, bb.ZMin, -1),
                 "+x": (0, bb.XMax, 1), "-x": (0, bb.XMin, -1),
                 "+y": (1, bb.YMax, 1), "-y": (1, bb.YMin, -1)}
        names = [open] if isinstance(open, str) else list(open)
        faces = []
        for n in names:
            if n not in sides:
                raise GeomError(f"shell open={n!r}: use {sorted(sides)}")
            i, at, _ = sides[n]
            for f in self._s.Faces:
                c = f.CenterOfMass
                if abs((c.x, c.y, c.z)[i] - at) < 1e-4 and f.Surface.__class__.__name__ == "Plane":
                    faces.append(f)
        if not faces:
            raise GeomError(f"shell: no flat face on the {names} side to leave open")
        before = self._s.Volume
        out = self._s.makeThickness(faces, -float(thickness), 1e-3)
        if not out.Solids or abs(out.Volume - before) < 1e-6:
            raise GeomError("shell did not change the solid (the kernel returns it "
                            "unchanged when the wall cannot be made)")
        _used("shell")
        return Solid(out, "shell")

    # reading
    @property
    def volume(self):
        return self._s.Volume

    @property
    def bbox(self):
        bb = self._s.optimalBoundingBox() if hasattr(self._s, "optimalBoundingBox") else self._s.BoundBox
        return (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)

    @property
    def size(self):
        b = self.bbox
        return (b[3] - b[0], b[4] - b[1], b[5] - b[2])

    @property
    def edges(self):
        return [Edge(e) for e in self._s.Edges]

    def __repr__(self):
        s = self.size
        return f"Solid({s[0]:.2f} x {s[1]:.2f} x {s[2]:.2f} mm, {self.volume:.1f} mm3)"


def _shape(obj):
    if isinstance(obj, Solid):
        return obj._s
    raise GeomError(f"expected a Solid, got {type(obj).__name__}")


# ── making solids ───────────────────────────────────────────────────────────

def box(sx, sy, sz, center=(0, 0, 0)):
    """An axis-aligned box sx × sy × sz, centred on `center`."""
    sx, sy, sz = float(sx), float(sy), float(sz)
    if min(sx, sy, sz) <= 0:
        raise GeomError(f"box sizes must be positive, got {sx}, {sy}, {sz}")
    c = _vec(center, "center")
    return Solid(Part.makeBox(sx, sy, sz, V(c.x - sx / 2, c.y - sy / 2, c.z - sz / 2)), "box")


def _along(axis, h, center):
    a = _AXES[_axis(axis)]
    c = _vec(center, "center")
    return c - a * (float(h) / 2), a


def cylinder(d, h, center=(0, 0, 0), axis="z"):
    """A cylinder of diameter d and length h along `axis`, centred on `center`."""
    if float(d) <= 0 or float(h) <= 0:
        raise GeomError("cylinder d and h must be positive")
    base, a = _along(axis, h, center)
    return Solid(Part.makeCylinder(float(d) / 2, float(h), base, a), "cylinder")


def cone(d1, d2, h, center=(0, 0, 0), axis="z"):
    """A cone or frustum, diameter d1 at the low end and d2 at the high end."""
    base, a = _along(axis, h, center)
    return Solid(Part.makeCone(float(d1) / 2, float(d2) / 2, float(h), base, a), "cone")


def sphere(d, center=(0, 0, 0)):
    return Solid(Part.makeSphere(float(d) / 2, _vec(center, "center")), "sphere")


_PLANES = {"xy": ("x", "y", "z"), "xz": ("x", "z", "y"), "yz": ("y", "z", "x")}


def _to3(plane, u, v, w):
    a, b, c = _PLANES[plane]
    p = {a: u, b: v, c: w}
    return V(p["x"], p["y"], p["z"])


def extrude(points, h, plane="xy", at=0.0):
    """A closed outline of (u, v) points in `plane` ('xy', 'xz' or 'yz'),
    placed at offset `at` along the plane's normal and extruded by `h` along
    that normal (+z for 'xy', +y for 'xz', +x for 'yz'; negative h goes the
    other way). Use it for plates, brackets, any prismatic profile."""
    if plane not in _PLANES:
        raise GeomError("plane is 'xy', 'xz' or 'yz'")
    pts = [(float(u), float(v)) for u, v in points]
    if len(pts) < 3:
        raise GeomError("an outline needs at least 3 points")
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    wire = Part.makePolygon([_to3(plane, u, v, float(at)) for u, v in pts])
    face = Part.Face(wire)
    normal = _AXES[_PLANES[plane][2]]
    _used("extrude")
    return Solid(face.extrude(normal * float(h)), "extrude")


def revolve(points, axis="z", angle=360.0):
    """A closed outline of (r, h) points, r the distance from `axis` and h the
    position along it, turned about the axis through the origin by `angle`
    degrees. Use it for shafts, bosses, knobs, vessels."""
    a = _axis(axis)
    pts = [(float(r), float(h)) for r, h in points]
    if len(pts) < 3:
        raise GeomError("an outline needs at least 3 points")
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    other = {"z": "x", "x": "y", "y": "z"}[a]

    def p3(r, h):
        d = {"x": 0.0, "y": 0.0, "z": 0.0}
        d[a], d[other] = h, r
        return V(d["x"], d["y"], d["z"])

    face = Part.Face(Part.makePolygon([p3(r, h) for r, h in pts]))
    _used("revolve")
    return Solid(face.revolve(V(0, 0, 0), _AXES[a], float(angle)), "revolve")


# ── measuring, inside the program ───────────────────────────────────────────

def overlap(a, b):
    """The volume a and b share, mm³ (0 when they only touch)."""
    common = _shape(a).common(_shape(b))
    return common.Volume if common.Solids else 0.0


def distance(a, b):
    """The smallest distance between a and b, mm (0 when they touch or overlap)."""
    return _shape(a).distToShape(_shape(b))[0]


# ── the design: bodies, parts, joints ───────────────────────────────────────

class _Design:
    def __init__(self):
        self.bodies = {}
        self.parts = {}
        self.joints = []


_current: _Design | None = None

#: The operations a program used, logged as the kernel logs a script's kinds
#: (`server._CALL_KINDS`): the checks read a fillet as a fillet whoever made it.
_USED: list[str] = []
_KINDS = {"fillet": "FilletFeature", "chamfer": "ChamferFeature", "shell": "ShellFeature",
          "extrude": "ExtrudeFeature", "revolve": "RevolveFeature", "join": "JoinFeature",
          "cut": "CutFeature", "common": "IntersectFeature"}


def _used(kind):
    if kind not in _USED:
        _USED.append(kind)


def _design():
    if _current is None:
        raise GeomError("body/part/joint are only available inside a program")
    return _current


def body(name, solid):
    """Put `solid` in the design as a body called `name`. Returns the solid."""
    d = _design()
    if not isinstance(name, str) or not name.strip():
        raise GeomError("a body needs a name")
    if name in d.bodies:
        raise GeomError(f"there is already a body called {name!r}")
    shape = _shape(solid)
    if len(shape.Solids) != 1:
        raise GeomError(f"body {name!r} is {len(shape.Solids)} separate pieces; a "
                        "body is one solid (make each piece its own body)")
    d.bodies[name] = shape
    return solid


def part(name, bodies, grounded=False):
    """Group bodies into a part that moves as one (a link, a lid, the base).
    Exactly one part of an assembly should be grounded (it stays put)."""
    d = _design()
    names = [bodies] if isinstance(bodies, str) else list(bodies)
    if name in d.parts:
        raise GeomError(f"there is already a part called {name!r}")
    d.parts[name] = (names, bool(grounded))
    return name


def joint(name, moving, fixed, kind="revolute", origin=(0, 0, 0), axis="z", range=None):
    """Declare that part `moving` turns (revolute) or slides (slider) relative
    to part `fixed`, about or along the world `axis` through `origin`.
    `range=(lo, hi)` in degrees or mm, measured from the pose as built. A
    positive angle turns `moving` right-handed about +axis. kind 'rigid' fixes
    two parts together."""
    if isinstance(kind, str) and kind.strip().lower() == "fixed":
        print(f"joint {name!r}: kind 'fixed' read as rigid")
        kind = "rigid"
    if kind not in ("revolute", "slider", "rigid", "cylindrical", "ball"):
        raise GeomError("kind is 'revolute', 'slider', 'rigid', 'cylindrical' or 'ball'")
    _design().joints.append(dict(name=name, moving=moving, fixed=fixed, kind=kind,
                                 origin=tuple(float(c) for c in _vec(origin, "origin")),
                                 axis=_axis(axis), range=range))
    return name


# ── running a program ───────────────────────────────────────────────────────

_ALLOWED_IMPORTS = {"math"}


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name.split(".")[0] not in _ALLOWED_IMPORTS:
        raise ImportError(f"import {name!r} is not allowed in a design program "
                          f"(only {sorted(_ALLOWED_IMPORTS)})")
    return __import__(name, globals, locals, fromlist, level)


_BLOCKED = ("open", "exec", "eval", "compile", "input", "breakpoint", "globals",
            "locals", "vars", "help", "exit", "quit", "memoryview", "__import__")


def safe_builtins():
    b = {k: v for k, v in vars(builtins).items() if k not in _BLOCKED}
    b["__import__"] = _guarded_import
    return b


API = {
    "box": box, "cylinder": cylinder, "cone": cone, "sphere": sphere,
    "extrude": extrude, "revolve": revolve,
    "body": body, "part": part, "joint": joint,
    "overlap": overlap, "distance": distance,
    "math": math, "pi": math.pi, "Solid": Solid,
}


def _clear():
    """Remove every body, part, joint and link: a program builds it all."""
    doc = model.doc()
    for p in list(model.parts()):
        for o in list(assembly.members(p)):
            try:
                p.removeObject(o)
            except Exception:
                pass
    for o in list(model.bodies()):
        doc.removeObject(o.Name)
    for p in list(model.parts()):
        doc.removeObject(p.Name)
    m = model.meta()
    m["joints"], m["links"], m["grounded"] = [], [], []
    m["mounts"] = []
    m.pop("rest", None)
    model.set_meta(m)


def _layout_problems(layout):
    """What the filed design does that its declared layout does not allow."""
    bad = []
    for j in model.meta()["joints"]:
        letter = j["axis"].lstrip("+-")
        k = "xyz".index(letter)
        on = False
        for a in layout.get("axes") or []:
            if str(a.get("axis", "")).lower().lstrip("+-") != letter:
                continue
            d = [float(j["origin"][i]) - float(a["origin"][i]) for i in range(3)]
            d[k] = 0.0
            if math.sqrt(sum(c * c for c in d)) <= 0.5:
                on = True
        if not on:
            bad.append(f"joint {j['name']!r} (axis {j['axis']} through {j['origin']}) "
                       "is on no declared axis (within 0.5 mm)")
    boxes = {e.get("part"): [float(c) for c in e.get("box")]
             for e in layout.get("envelopes") or []}
    for p in model.parts():
        box = boxes.get(p.Label)
        if box is None:
            bad.append(f"part {p.Label!r} has no envelope in the layout")
            continue
        for o in assembly.members(p):
            b = model.bbox(model.shape_of(o))
            lo, hi = (b.XMin, b.YMin, b.ZMin), (b.XMax, b.YMax, b.ZMax)
            for i in range(3):
                if lo[i] < box[i] - 0.5 or hi[i] > box[i + 3] + 0.5:
                    bad.append(f"body {o.Label!r} of part {p.Label!r} spans "
                               f"{lo[i]:.1f}..{hi[i]:.1f} mm in {'xyz'[i]}, outside "
                               f"its envelope {box[i]:.1f}..{box[i + 3]:.1f}")
                    break
    return bad


def run(code, layout=None):
    """Run a whole-design program and file what it registered. Raises (and
    so rolls the transaction back) on any error or failed assert, and, with a
    `layout`, when the filed design leaves it."""
    global _current
    _current = _Design()
    _USED.clear()
    try:
        namespace = dict(API)
        namespace["__builtins__"] = safe_builtins()
        exec(compile(code, "<design program>", "exec"), namespace)
        d = _current
    finally:
        _current = None
    _file(d, layout)


def file_breps(manifest, layout=None, used=()):
    """File a design built OUTSIDE the kernel (the `b123d-python` arm: a
    build123d program run in its own process, `benchmark/research/b123d_runner.py`):
    each body a BREP file, plus the parts and joints, exactly as `run` files
    a program's. The kernel reads only the files the manifest names."""
    d = _Design()
    for name, path in manifest["bodies"].items():
        shape = Part.Shape()
        shape.read(str(path))
        if not shape.Solids:
            raise GeomError(f"body {name!r}: the BREP file held no solid")
        d.bodies[name] = shape.Solids[0] if len(shape.Solids) == 1 else shape
    for name, p in (manifest.get("parts") or {}).items():
        d.parts[name] = (list(p["bodies"]), bool(p.get("grounded")))
    for j in manifest.get("joints") or []:
        d.joints.append(dict(name=j["name"], moving=j["moving"], fixed=j["fixed"],
                             kind=j.get("kind", "revolute"),
                             origin=tuple(float(c) for c in j["origin"]),
                             axis=_axis(j.get("axis", "z")),
                             range=tuple(j["range"]) if j.get("range") else None))
    # The operations the program's text names (as the kernel reads a script's,
    # `server._script_kind`): the checks read a fillet as a fillet.
    _USED.clear()
    for kind in used:
        if kind in _KINDS:
            _used(kind)
    _file(d, layout)


def _file(d, layout):
    """Check a registered design and put it in the document."""
    if not d.bodies:
        raise GeomError("the program registered no body: call body(name, solid)")
    in_part = {}
    for pname, (names, _) in d.parts.items():
        for n in names:
            if n not in d.bodies:
                raise GeomError(f"part {pname!r} names a body {n!r} that was never registered")
            if n in in_part:
                raise GeomError(f"body {n!r} is in two parts ({in_part[n]!r} and {pname!r})")
            in_part[n] = pname
    for j in d.joints:
        for end in ("moving", "fixed"):
            if j[end] not in d.parts:
                raise GeomError(f"joint {j['name']!r}: {end} part {j[end]!r} was never declared with part()")
    grounded = [p for p, (_, g) in d.parts.items() if g]
    if d.joints and len(grounded) != 1:
        raise GeomError(f"an assembly with joints needs exactly one grounded part; "
                        f"{len(grounded)} are grounded ({grounded})")
    _clear()
    for name, shape in d.bodies.items():
        model.add_body(name, shape)
    for pname, (names, g) in d.parts.items():
        assembly.make_component(pname, ",".join(names), grounded="yes" if g else "no")
    for j in d.joints:
        o = j["origin"]
        assembly.joint(j["name"], j["moving"], j["fixed"], j["kind"],
                       origin_x_mm=o[0], origin_y_mm=o[1], origin_z_mm=o[2], axis=j["axis"])
        if j["range"] is not None:
            lo, hi = j["range"]
            if j["kind"] == "revolute":
                assembly.joint_limit(j["name"], min_angle_deg=lo, max_angle_deg=hi)
            elif j["kind"] == "slider":
                assembly.joint_limit(j["name"], min_travel_mm=lo, max_travel_mm=hi)
    if layout is not None:
        bad = _layout_problems(layout)
        if bad:
            raise GeomError("the program does not keep to the declared layout:\n- "
                            + "\n- ".join(bad))
    for kind in _USED:
        model.log(_KINDS[kind], base=_KINDS[kind].replace("Feature", ""), by="program")
    model.log("ProgramFeature", base="Program", bodies=list(d.bodies),
              parts=list(d.parts), joints=[j["name"] for j in d.joints])
    print(f"program built {len(d.bodies)} bod{'y' if len(d.bodies) == 1 else 'ies'}, "
          f"{len(d.parts)} part(s), {len(d.joints)} joint(s)")
