"""A constrained sketch for design programs: draw roughly, say what must hold, and the
solver finds the exact profile. FreeCAD's own sketch solver (`Sketcher.Sketch`), which
needs no window and no document.

    s = sketch("xy")                       # or "xz", "yz", offset_mm=, or on=a flat face
    a, b, c, d = s.outline([(0, 0), (38, 2), (41, 19), (1, 21)])
    s.horizontal(a, c); s.vertical(b, d)
    s.length(a, P["w"]); s.length(b, P["h"])
    s.at(a.start, 0, 0)
    hole = s.circle((20, 10), 3)
    s.diameter(hole, 6); s.distance(hole.center, a, 8); s.distance(hole.center, d, 12)
    add_body("Plate", s.extrude(5))

The points drawn are the starting guess: the solver moves them as little as it needs to,
so a drawing roughly in shape settles on the solution meant. Constraints that contradict
each other are an error that names them. One that says what others say already is passed
over and said; a sketch whose points can still move is built as it stands, and says which.
Every solved sketch is measured again here, constraint by constraint, before it is used.

Millimetres and degrees; u and v are the plane's own axes (`core.Frame`).
"""
import math

import FreeCAD as App
import Part

from . import core, model

V = App.Vector
#: How far a solved constraint may be from what was asked (mm, or radians x 1 mm).
TOL = 1e-5
#: A point that moves this far when pulled was free.
FREE_MM = 1e-3


class SketchError(model.KernelError):
    pass


def _num(value, what, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SketchError(f"{what} is a number, not {value!r}")
    if positive and value <= 0:
        raise SketchError(f"{what} must be above 0, got {value:g}")
    return float(value)


class Point:
    """A point of a sketch: a curve's end or centre, or `sketch.origin`."""

    def __init__(self, curve, pos, word):
        self.curve, self.pos, self.word = curve, pos, word

    @property
    def uv(self):
        """Where it is now, (u, v)."""
        g = self.curve.sketch._geo[self.curve.index]
        p = {1: "StartPoint", 2: "EndPoint", 3: "Center"}[self.pos]
        if isinstance(g, Part.Point):
            return g.X, g.Y
        return getattr(g, p).x, getattr(g, p).y

    def __repr__(self):
        return self.curve.name + (f".{self.word}" if self.word else "")


class Curve:
    """A line, arc or circle of a sketch."""

    def __init__(self, sketch, index, kind, name, construction):
        self.sketch, self.index, self.kind = sketch, index, kind
        self.name, self.construction = name, construction

    def _point(self, pos, word):
        has = {"line": (1, 2), "arc": (1, 2, 3), "circle": (3,), "point": (1,)}[self.kind]
        if pos not in has:
            raise SketchError(f"{self.name} is a {self.kind}, which has no {word}")
        return Point(self, pos, word)

    start = property(lambda self: self._point(1, "start"))
    end = property(lambda self: self._point(2, "end"))
    center = property(lambda self: self._point(3, "center"))

    def __repr__(self):
        return self.name


def _uv(point, what="a point"):
    if isinstance(point, Point):
        return point.uv
    try:
        u, v = point
    except (TypeError, ValueError):
        raise SketchError(f"{what} is (u, v) in mm or a point of the sketch, "
                          f"not {point!r}") from None
    return _num(u, what), _num(v, what)


class Sketch:
    def __init__(self, frame):
        self.frame = frame
        self._geo, self._curves, self._rules = [], [], []
        self._solved, self.said, self.free = False, [], []
        self.origin = Point(self._add("point", Part.Point(V(0, 0, 0)), True, "origin"), 1, "")
        self._fixed(self.origin, 0.0, 0.0)
        self.u_axis = self._line((0, 0), (100, 0), True, "u_axis")
        self.v_axis = self._line((0, 0), (0, 100), True, "v_axis")
        for axis, end in ((self.u_axis, (100, 0)), (self.v_axis, (0, 100))):
            self._fixed(axis.start, 0.0, 0.0)
            self._fixed(axis.end, *map(float, end))
        self._own = len(self._curves)

    # ── drawing ─────────────────────────────────────────────────────────────

    def _add(self, kind, geometry, construction, name=None):
        count = sum(c.kind == kind for c in self._curves[getattr(self, "_own", 0):])
        curve = Curve(self, len(self._geo), kind, name or f"{kind}{count + 1}", bool(construction))
        self._geo.append(geometry)
        self._curves.append(curve)
        self._solved = False
        return curve

    def _line(self, a, b, construction, name=None):
        (x0, y0), (x1, y1) = _uv(a, "a line's start"), _uv(b, "a line's end")
        if math.hypot(x1 - x0, y1 - y0) < 1e-6:
            raise SketchError("a line's two ends are the same point")
        return self._add("line", Part.LineSegment(V(x0, y0, 0), V(x1, y1, 0)), construction, name)

    def _join(self, curve, given):
        """A curve drawn from another's point stays joined to it."""
        for mine, theirs in given:
            if isinstance(theirs, Point):
                self.coincident(mine, theirs)
        return curve

    def line(self, start, end, construction=False):
        """A line between two points, each (u, v) or a point it joins."""
        c = self._line(start, end, construction)
        return self._join(c, ((c.start, start), (c.end, end)))

    def outline(self, points, closed=True):
        """Lines through *points* [(u, v), ...], each joined to the next; returns them."""
        points = list(points)
        if len(points) < (3 if closed else 2):
            raise SketchError("an outline needs at least 3 points (2 when it is open)")
        lines = [self._line(a, b, False) for a, b in
                 zip(points, points[1:] + (points[:1] if closed else []))]
        for a, b in zip(lines, lines[1:] + (lines[:1] if closed else [])):
            self.coincident(a.end, b.start)
        return lines

    def circle(self, center, radius, construction=False):
        u, v = _uv(center, "a circle's centre")
        c = self._add("circle", Part.Circle(V(u, v, 0), V(0, 0, 1),
                                            _num(radius, "a radius", True)), construction)
        return self._join(c, ((c.center, center),))

    def arc(self, start, through, end, construction=False):
        """The arc from *start* past *through* to *end*. Its `.start` and `.end` are the
        points given, whichever way round it runs."""
        a, m, b = (V(*_uv(p, "an arc's point"), 0) for p in (start, through, end))
        way = (m - a).cross(b - m).z
        if abs(way) < 1e-9 * max(1.0, (b - a).Length ** 2):
            raise SketchError("an arc's three points are in one line or the same")
        round_ = Part.Arc(a, m, b).toShape().Curve
        circle = Part.Circle(round_.Center, V(0, 0, 1), round_.Radius)
        # the solver's arcs run anticlockwise, so one drawn the other way is kept end to start
        first, last = (a, b) if way > 0 else (b, a)
        curve = Part.ArcOfCircle(circle, circle.parameter(first), circle.parameter(last))
        c = self._add("arc", curve, construction)
        if way < 0:
            c.__class__ = _Backwards
        return self._join(c, ((c.start, start), (c.end, end)))

    # ── saying what must hold ───────────────────────────────────────────────

    def _rule(self, says, args, miss):
        self._rules.append((says, args, miss))
        self._solved = False

    def _mine(self, *items):
        for item in items:
            curve = item.curve if isinstance(item, Point) else item
            if not isinstance(curve, Curve):
                raise SketchError(f"a constraint is about curves and points of the sketch, "
                                  f"not {item!r}")
            if curve.sketch is not self:
                raise SketchError(f"{item!r} belongs to another sketch")

    def _kinds(self, items, *kinds):
        self._mine(*items)
        for item in items:
            if isinstance(item, Point) or item.kind not in kinds:
                raise SketchError(f"this constraint takes a {' or '.join(kinds)}, not {item!r}")

    def _along(self, line):
        g = self._geo[line.index]
        return g.EndPoint.x - g.StartPoint.x, g.EndPoint.y - g.StartPoint.y

    def _size(self, curve):
        return math.hypot(*self._along(curve)) if curve.kind == "line" \
            else self._geo[curve.index].Radius

    def _fixed(self, p, u, v):
        for word, k, want in (("DistanceX", 0, u), ("DistanceY", 1, v)):
            self._rule(f"at({p}, {u:g}, {v:g})", (word, p.curve.index, p.pos, want),
                       lambda k=k, want=want: p.uv[k] - want)

    def at(self, point, u, v):
        """Hold a point at (u, v)."""
        self._points(point)
        self._fixed(point, _num(u, "u"), _num(v, "v"))

    def _points(self, *points):
        self._mine(*points)
        for p in points:
            if not isinstance(p, Point):
                raise SketchError(f"this constraint takes points (`line.start`, "
                                  f"`circle.center`), not {p!r}")

    def coincident(self, p, q):
        """Two points are one."""
        self._points(p, q)
        self._rule(f"coincident({p}, {q})",
                   ("Coincident", p.curve.index, p.pos, q.curve.index, q.pos),
                   lambda: math.dist(p.uv, q.uv))

    def concentric(self, a, b):
        self.coincident(a.center, b.center)

    def on(self, point, curve):
        """A point lies on a line (or its extension), an arc's circle or a circle."""
        self._points(point)
        self._kinds((curve,), "line", "arc", "circle")
        self._rule(f"on({point}, {curve})", ("PointOnObject", point.curve.index, point.pos,
                                            curve.index), lambda: self._off(point, curve))

    def _off(self, point, curve):
        u, v = point.uv
        g = self._geo[curve.index]
        if curve.kind != "line":
            return math.hypot(u - g.Center.x, v - g.Center.y) - g.Radius
        dx, dy = self._along(curve)
        return ((u - g.StartPoint.x) * dy - (v - g.StartPoint.y) * dx) / math.hypot(dx, dy)

    def horizontal(self, *lines):
        """Lines run along u."""
        self._level(lines, "Horizontal", 1)

    def vertical(self, *lines):
        """Lines run along v."""
        self._level(lines, "Vertical", 0)

    def _level(self, lines, word, k):
        self._kinds(lines, "line")
        for one in lines:
            self._rule(f"{word.lower()}({one})", (word, one.index),
                       lambda one=one: self._along(one)[k])

    def parallel(self, a, b):
        self._kinds((a, b), "line")
        self._rule(f"parallel({a}, {b})", ("Parallel", a.index, b.index),
                   lambda: math.sin(self._turn(a, b)))

    def perpendicular(self, a, b):
        self._kinds((a, b), "line")
        self._rule(f"perpendicular({a}, {b})", ("Perpendicular", a.index, b.index),
                   lambda: math.cos(self._turn(a, b)))

    def _turn(self, a, b):
        (ax, ay), (bx, by) = self._along(a), self._along(b)
        return math.atan2(ax * by - ay * bx, ax * bx + ay * by)

    def angle(self, a, b, deg):
        """Line *b* points *deg* anticlockwise of line *a* (each from start to end)."""
        self._kinds((a, b), "line")
        want = math.radians(_num(deg, "an angle"))
        want = math.atan2(math.sin(want), math.cos(want))
        self._rule(f"angle({a}, {b}, {deg:g})", ("Angle", a.index, 1, b.index, 1, want),
                   lambda: math.remainder(self._turn(a, b) - want, 2 * math.pi))

    def equal(self, a, b):
        """Two lines are as long, or two arcs or circles as big."""
        self._kinds((a, b), "line", "arc", "circle")
        if (a.kind == "line") != (b.kind == "line"):
            raise SketchError(f"equal: {a} and {b} are a line and a round curve")
        self._rule(f"equal({a}, {b})", ("Equal", a.index, b.index),
                   lambda: self._size(a) - self._size(b))

    def tangent(self, a, b):
        """Two curves touch without crossing: a line and a round curve, or two round
        ones. Where they already share an end, they run on smoothly through it."""
        self._kinds((a, b), "line", "arc", "circle")
        if a.kind == b.kind == "line":
            raise SketchError("tangent: two lines cannot be tangent (`parallel`, or `on`)")
        if a.kind == "line":
            a, b = b, a
        joined = self._shared(a, b)
        args = ("Tangent", a.index, joined[0], b.index, joined[1]) if joined \
            else ("Tangent", a.index, b.index)

        def miss():
            if b.kind == "line":
                return abs(self._off(a.center if a.kind == "circle" else Point(a, 3, "center"),
                                     b)) - self._size(a)
            ga, gb = self._geo[a.index], self._geo[b.index]
            gap = math.hypot(ga.Center.x - gb.Center.x, ga.Center.y - gb.Center.y)
            return min(abs(gap - ga.Radius - gb.Radius), abs(gap - abs(ga.Radius - gb.Radius)))
        self._rule(f"tangent({a}, {b})", args, miss)

    def _shared(self, a, b):
        """(a's end, b's end) that a coincident rule has made one point."""
        for _, args, _ in self._rules:
            if args[0] == "Coincident":
                for g1, p1, g2, p2 in ((args[1:]), (args[3], args[4], args[1], args[2])):
                    if (g1, g2) == (a.index, b.index) and p1 < 3 and p2 < 3:
                        return p1, p2
        return None

    def symmetric(self, p, q, about):
        """Two points mirror each other in a line, or about a point (its midpoint)."""
        self._points(p, q)
        self._mine(about)
        base = ("Symmetric", p.curve.index, p.pos, q.curve.index, q.pos)
        if isinstance(about, Point):
            def miss():
                (a, b), (c, d), (u, v) = p.uv, q.uv, about.uv
                return math.hypot((a + c) / 2 - u, (b + d) / 2 - v)
            args = base + (about.curve.index, about.pos)
        else:
            self._kinds((about,), "line")

            def miss():
                (a, b), (c, d) = p.uv, q.uv
                g, (dx, dy) = self._geo[about.index].StartPoint, self._along(about)
                size = math.hypot(dx, dy)
                off = (((a + c) / 2 - g.x) * dy - ((b + d) / 2 - g.y) * dx) / size
                return math.hypot(off, ((c - a) * dx + (d - b) * dy) / size)
            args = base + (about.index,)
        self._rule(f"symmetric({p}, {q}, {about})", args, miss)

    def midpoint(self, point, line):
        """A point is the middle of a line."""
        self._kinds((line,), "line")
        self.symmetric(line.start, line.end, point)

    def length(self, line, mm):
        self._kinds((line,), "line")
        mm = _num(mm, "a length", True)
        self._rule(f"length({line}, {mm:g})", ("Distance", line.index, mm),
                   lambda: self._size(line) - mm)

    def radius(self, curve, mm):
        self._kinds((curve,), "arc", "circle")
        mm = _num(mm, "a radius", True)
        self._rule(f"radius({curve}, {mm:g})", ("Radius", curve.index, mm),
                   lambda: self._size(curve) - mm)

    def diameter(self, curve, mm):
        self._kinds((curve,), "arc", "circle")
        mm = _num(mm, "a diameter", True)
        self._rule(f"diameter({curve}, {mm:g})", ("Diameter", curve.index, mm),
                   lambda: 2 * self._size(curve) - mm)

    def distance(self, point, to, mm):
        """From a point to a point, or square to a line."""
        self._points(point)
        self._mine(to)
        mm = _num(mm, "a distance", True)
        if isinstance(to, Point):
            args = ("Distance", point.curve.index, point.pos, to.curve.index, to.pos, mm)

            def miss():
                return math.dist(point.uv, to.uv) - mm
        else:
            self._kinds((to,), "line")
            args = ("Distance", point.curve.index, point.pos, to.index, mm)

            def miss():
                return abs(self._off(point, to)) - mm
        self._rule(f"distance({point}, {to}, {mm:g})", args, miss)

    def along_u(self, p, q, mm):
        """*q* is *mm* further along u than *p* (negative: before it)."""
        self._step(p, q, mm, "DistanceX", 0, "along_u")

    def along_v(self, p, q, mm):
        """*q* is *mm* further along v than *p*."""
        self._step(p, q, mm, "DistanceY", 1, "along_v")

    def _step(self, p, q, mm, word, k, name):
        self._points(p, q)
        mm = _num(mm, "a distance")
        self._rule(f"{name}({p}, {q}, {mm:g})",
                   (word, p.curve.index, p.pos, q.curve.index, q.pos, mm),
                   lambda: q.uv[k] - p.uv[k] - mm)

    # ── solving ─────────────────────────────────────────────────────────────

    def _solver(self, rules):
        import Sketcher
        solver = Sketcher.Sketch()
        for g in self._geo:
            solver.addGeometry(g)
        for _, args, _ in rules:
            solver.addConstraint(Sketcher.Constraint(*args))
        return solver, solver.solve()

    def solve(self):
        """Solve it (`face`, `extrude` and `revolve` do); returns the sketch."""
        if self._solved:
            return self
        rules, over = list(self._rules), []
        solver, status = self._solver(rules)
        while solver.Redundancies and not solver.Conflicts:
            # numbered from 1; the last one said is the one passed over
            last = max(i for i in solver.Redundancies if i <= len(rules))
            over.append(rules.pop(last - 1)[0])
            solver, status = self._solver(rules)
        if solver.Conflicts:
            names = list(dict.fromkeys(rules[i - 1][0] for i in solver.Conflicts
                                       if 0 < i <= len(rules)))
            # the joins an outline makes are rarely the mistake
            names = [n for n in names if not n.startswith("coincident(")] or names
            raise SketchError("these constraints cannot all hold: " + "; ".join(names)
                              + ". Take one out or change its number")
        drawn, self._geo = self._geo, [
            Part.Point(g) if isinstance(g, V) else g for g in solver.Geometries]
        missed = [(says, miss()) for says, _, miss in self._rules]
        missed = [(says, off) for says, off in missed if abs(off) > TOL]
        if status != 0 or missed:
            self._geo = drawn
            raise SketchError(
                "the solver found no shape that keeps every constraint from the points drawn"
                + (": " + "; ".join(f"{s} missed by {abs(o):.3g}" for s, o in missed[:4])
                   if missed else "")
                + ". Draw the points nearer the shape meant, or check the numbers")
        self.free = self._loose(rules)
        self.said = [f"already implied, passed over: {s}" for s in dict.fromkeys(over)]
        if self.free:
            self.said.append("not fully constrained, built as drawn: "
                             + ", ".join(self.free) + " can still move")
        for line in self.said:
            print(f"sketch on {self.frame.text}: {line}")
        self._solved = True
        return self

    def _loose(self, rules):
        """The points and radii that can still move: each is pulled a little and asked
        to settle again."""
        out = []
        for c in self._curves[self._own:]:
            spots = {"line": (1, 2), "arc": (1, 2, 3), "circle": (3,), "point": (1,)}[c.kind]
            for pos in spots:
                word = {1: "start", 2: "end", 3: "center"}[pos]
                here = Point(c, pos, word)
                if isinstance(c, _Backwards) and pos < 3:
                    word = "end" if pos == 1 else "start"
                for du, dv in ((0.37, 0.0), (0.0, 0.41)):
                    solver, _ = self._solver(rules)
                    u, v = here.uv
                    solver.moveGeometry(c.index, pos, V(u + du, v + dv, 0))
                    g = solver.Geometries[c.index]
                    p = getattr(g, {1: "StartPoint", 2: "EndPoint", 3: "Center"}[pos])
                    if math.hypot(p.x - u, p.y - v) > FREE_MM:
                        out.append(f"{c.name}.{word}")
                        break
            if c.kind == "circle":
                import Sketcher
                solver, _ = self._solver(rules)
                solver.addConstraint(Sketcher.Constraint("Radius", c.index,
                                                         self._size(c) * 1.01 + 0.01))
                if solver.solve() == 0 and not solver.Conflicts:
                    out.append(f"{c.name}'s size")
        return out

    # ── what it makes ───────────────────────────────────────────────────────

    def _wires(self):
        self.solve()
        edges = []
        for c in self._curves:
            if c.construction or c.kind == "point":
                continue
            g, to = self._geo[c.index], self.frame.to3d
            if c.kind == "line":
                edges.append(Part.LineSegment(to(g.StartPoint.x, g.StartPoint.y),
                                              to(g.EndPoint.x, g.EndPoint.y)).toShape())
            elif c.kind == "circle":
                edges.append(Part.makeCircle(g.Radius, to(g.Center.x, g.Center.y), self.frame.n))
            else:
                m = g.value((g.FirstParameter + g.LastParameter) / 2)
                edges.append(Part.Arc(*(to(p.x, p.y) for p in
                                        (g.StartPoint, m, g.EndPoint))).toShape())
        if not edges:
            raise SketchError("the sketch has no curves (construction ones make nothing)")
        wires = [Part.Wire(run) for run in Part.sortEdges(edges)]
        for w in wires:
            if not w.isClosed():
                ends = [v.Point for v in w.OrderedVertexes]
                raise SketchError(
                    "the sketch does not close: a run of curves starts at "
                    f"({', '.join(f'{x:.3f}' for x in self.frame.to2d(ends[0]))}) and ends at "
                    f"({', '.join(f'{x:.3f}' for x in self.frame.to2d(ends[-1]))})")
        return wires

    def face(self):
        """The flat face it encloses; a loop inside another is a hole."""
        try:
            made = Part.makeFace(self._wires(), "Part::FaceMakerBullseye")
        except SketchError:
            raise
        except Exception as exc:
            raise SketchError(f"the sketch encloses no face: {exc}") from None
        if made.Area < 1e-6 or not made.isValid():
            raise SketchError("the sketch encloses no area, or its curves cross")
        return made

    def extrude(self, mm, symmetric=False):
        """A solid *mm* along the plane's normal (negative: the other way);
        *symmetric* puts half on each side."""
        mm = _num(mm, "an extrusion")
        if not mm:
            raise SketchError("an extrusion needs a length")
        face = self.face()
        if symmetric:
            face.translate(self.frame.n * (-mm / 2))
        return self._solid(face.extrude(self.frame.n * mm))

    def revolve(self, axis, deg=360):
        """A solid turned about one of the sketch's lines (`s.v_axis`, or your own)."""
        self._kinds((axis,), "line")
        deg = _num(deg, "an angle")
        if not 0 < abs(deg) <= 360:
            raise SketchError("a revolve turns more than 0 and at most 360 degrees")
        face = self.face()
        g = self._geo[axis.index]
        a = self.frame.to3d(g.StartPoint.x, g.StartPoint.y)
        b = self.frame.to3d(g.EndPoint.x, g.EndPoint.y)
        dx, dy = self._along(axis)
        sides = set()
        for edge in face.Edges:
            for p in edge.discretize(24):
                u, v = self.frame.to2d(p)
                off = (dx * (v - g.StartPoint.y) - dy * (u - g.StartPoint.x)) / math.hypot(dx, dy)
                if abs(off) > 1e-6:
                    sides.add(off > 0)
        if len(sides) > 1:
            raise SketchError(f"the profile crosses {axis}, the axis it is turned about")
        return self._solid(face.revolve(a, b - a, deg))

    @staticmethod
    def _solid(made):
        solids = made.Solids
        if not solids or not all(s.isValid() for s in solids):
            raise SketchError("the sketch made no valid solid")
        for s in solids:
            if s.Volume < 0:
                s.reverse()
        return solids[0] if len(solids) == 1 else Part.makeCompound(solids)


class _Backwards(Curve):
    """An arc drawn clockwise, which the solver holds end to start."""
    start = property(lambda self: Point(self, 2, "start"))
    end = property(lambda self: Point(self, 1, "end"))


def sketch(plane="xy", offset_mm=0.0, on=None):
    """A sketch on a named plane, or on a flat face (`on=`, a face of a shape), where
    u, v and the normal are `core`'s (xy: +Z up; yz: +X; xz: -Y)."""
    if on is None:
        try:
            return Sketch(core.frame_of(plane, offset_mm))
        except SketchError:
            raise
        except model.KernelError as exc:
            raise SketchError(str(exc)) from None
    if not isinstance(on, Part.Face):
        raise SketchError(f"`on` is a face of a shape (`shape.Faces[i]`), not "
                          f"{type(on).__name__}")
    frame = core.face_frame(on, "the face given")
    frame.origin = frame.origin + frame.n * _num(offset_mm, "offset_mm")
    return Sketch(frame)


API = {"sketch": sketch}
