"""Details that make a part look made, for design programs (`program.py`).

The research's parts were boxes and bars: correct to the checklist and nothing
a person would mistake for a product (`research/renders/results_r1.png`). Part
of the reason is that each detail costs several lines of raw `Part` code and a
fillet that fails raises from deep in OpenCascade. These are those details, one
call each, every size stated (nothing is defaulted that decides a size), and
each refusal says which and why:

    round_edges(shape, r, which="outside")   fillet a class of edges
    chamfer_edges(shape, d, which="outside") chamfer them
    boss(at, d, h, hole_d=None, axis="+Z")    a round boss to fuse on, holed or not
    rib(start, end, h, t, base_z)             a straight web between two points
    hole(shape, at, d, depth=None, axis="-Z") a plain hole (through when no depth)
    counterbore(shape, at, d, cb_d, cb_depth, depth=None, axis="-Z")

Every function returns a new shape; nothing is put in the design (`add_body`
does that). Points are world millimetres, axes '+X'...'-Z'.
"""
from __future__ import annotations

import FreeCAD as App
import Part

from . import model, opcache

V = App.Vector
_AX = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}


class FinishError(model.KernelError):
    pass


def _dir(axis):
    s = str(axis).strip().lower()
    sign = -1.0 if s.startswith("-") else 1.0
    k = s.lstrip("+-")
    if k not in _AX:
        raise FinishError(f"axis {axis!r}: use '+X', '-Y', '+Z' and so on")
    return _AX[k] * sign


def _pos(n, what):
    try:
        v = float(n)
    except Exception:
        raise FinishError(f"{what} must be a number of mm, got {n!r}")
    if v <= 0:
        raise FinishError(f"{what} must be above 0 mm, got {v:g}")
    return v


def _pt(p, what="a point"):
    try:
        x, y, z = (float(c) for c in p)
    except Exception:
        raise FinishError(f"{what} must be three numbers (x, y, z) in mm, got {p!r}")
    return V(x, y, z)


def _solid(shape, who):
    if not isinstance(shape, Part.Shape) or not shape.Solids:
        raise FinishError(f"{who} needs a solid shape, got {type(shape).__name__}")
    return shape


#: Which edges `which` picks. "outside": every edge with a face on the part's
#: bounding box (the outer silhouette and its corners), not the edges of holes
#: and pockets inside it. "vertical", "top", "bottom": edges along Z, edges in
#: the top or bottom face plane. "all": every edge.
WHICH = ("outside", "vertical", "top", "bottom", "all")


def _edges(shape, which):
    if which not in WHICH:
        raise FinishError(f"which must be one of {', '.join(WHICH)}, got {which!r}")
    bb = shape.BoundBox
    tol = 1e-4 * max(bb.DiagonalLength, 1.0)
    out = []
    for e in shape.Edges:
        eb = e.BoundBox
        if which == "all":
            out.append(e)
        elif which == "vertical":
            if (eb.XLength < tol and eb.YLength < tol and eb.ZLength > tol):
                out.append(e)
        elif which == "top":
            if abs(eb.ZMin - bb.ZMax) < tol and abs(eb.ZMax - bb.ZMax) < tol:
                out.append(e)
        elif which == "bottom":
            if abs(eb.ZMin - bb.ZMin) < tol and abs(eb.ZMax - bb.ZMin) < tol:
                out.append(e)
        else:   # outside: the edge touches the box on two axes (a silhouette edge)
            on = sum(1 for lo, hi, elo, ehi in (
                (bb.XMin, bb.XMax, eb.XMin, eb.XMax), (bb.YMin, bb.YMax, eb.YMin, eb.YMax),
                (bb.ZMin, bb.ZMax, eb.ZMin, eb.ZMax))
                if (abs(elo - lo) < tol and abs(ehi - lo) < tol)
                or (abs(elo - hi) < tol and abs(ehi - hi) < tol))
            if on >= 2:
                out.append(e)
    if not out:
        raise FinishError(f"no edge is {which!r} on this shape")
    return out


def _check(result, shape, what):
    if result.isNull() or not result.isValid() or not result.Solids:
        raise FinishError(f"{what} did not give a valid solid: a radius or chamfer has "
                          f"to be under half the thinnest wall it touches; try a smaller size")
    if abs(result.Volume - shape.Volume) > 0.5 * shape.Volume:
        raise FinishError(f"{what} changed the volume by more than half; try a smaller size")
    return result


def round_edges(shape, r, which="outside"):
    """Fillet the `which` edges at radius `r` mm. Refused, with the reason,
    when the radius does not fit (the usual cause: r over half a wall)."""
    shape, r = _solid(shape, "round_edges"), _pos(r, "r")
    edges = _edges(shape, which)
    try:
        result = opcache.memo("fillet", opcache.keyed((shape, r, which)),
                              lambda: shape.makeFillet(r, edges))
    except Exception as exc:
        raise FinishError(f"round_edges r={r:g} on {len(edges)} {which} edges failed "
                          f"({exc}); a radius has to be under half the thinnest wall "
                          f"it rounds")
    return _check(result, shape, f"round_edges r={r:g}")


def chamfer_edges(shape, d, which="outside"):
    """Chamfer the `which` edges by `d` mm."""
    shape, d = _solid(shape, "chamfer_edges"), _pos(d, "d")
    edges = _edges(shape, which)
    try:
        result = opcache.memo("chamfer", opcache.keyed((shape, d, which)),
                              lambda: shape.makeChamfer(d, edges))
    except Exception as exc:
        raise FinishError(f"chamfer_edges d={d:g} on {len(edges)} {which} edges failed "
                          f"({exc}); a chamfer has to be under half the thinnest wall")
    return _check(result, shape, f"chamfer_edges d={d:g}")


def boss(at, d, h, hole_d=None, axis="+Z"):
    """A round boss of diameter `d` and height `h` standing from point `at`
    along `axis`, with a hole of `hole_d` through it when given. Fuse it to
    the part it stands on."""
    at, d, h = _pt(at, "at"), _pos(d, "d"), _pos(h, "h")
    a = _dir(axis)
    solid = Part.makeCylinder(d / 2, h, at, a)
    if hole_d is not None:
        hd = _pos(hole_d, "hole_d")
        if hd >= d:
            raise FinishError(f"hole_d {hd:g} must be under the boss diameter {d:g}")
        solid = solid.cut(Part.makeCylinder(hd / 2, h + 2, at - a * 1, a))
    return solid


def rib(start, end, h, t, base_z):
    """A straight web of thickness `t` and height `h`, from `start` to `end`
    (x, y) standing on z = `base_z`. Fuse it into the parts it joins."""
    try:
        x0, y0 = (float(c) for c in start)
        x1, y1 = (float(c) for c in end)
    except Exception:
        raise FinishError("start and end are (x, y) points in mm")
    h, t = _pos(h, "h"), _pos(t, "t")
    run = V(x1 - x0, y1 - y0, 0)
    if run.Length < 1e-6:
        raise FinishError("a rib needs start and end apart")
    side = V(-run.y, run.x, 0)
    side.normalize()
    side = side * (t / 2)
    z = float(base_z)
    p0, p1 = V(x0, y0, z), V(x1, y1, z)
    wire = Part.makePolygon([p0 + side, p1 + side, p1 - side, p0 - side, p0 + side])
    return Part.Face(wire).extrude(V(0, 0, h))


def hole(shape, at, d, depth=None, axis="-Z"):
    """Drill a hole of diameter `d` into `shape` from point `at` along `axis`
    (the direction the drill travels); through the part when no `depth`."""
    shape, at, d = _solid(shape, "hole"), _pt(at, "at"), _pos(d, "d")
    a = _dir(axis)
    length = (_pos(depth, "depth") if depth is not None
              else shape.BoundBox.DiagonalLength * 2 + 2)
    start = at - a * 0.01 if depth is not None else at - a * (shape.BoundBox.DiagonalLength + 1)
    if depth is not None:
        length += 0.01
    result = shape.cut(Part.makeCylinder(d / 2, length, start, a))
    if abs(result.Volume - shape.Volume) < 1e-9:
        raise FinishError(f"the hole at {tuple(at)} along {axis} misses the part")
    return result


def counterbore(shape, at, d, cb_d, cb_depth, depth=None, axis="-Z"):
    """A hole of diameter `d` with a counterbore `cb_d` wide and `cb_depth`
    deep at its mouth (`at` is the mouth, on the face it is drilled from)."""
    d, cb_d, cb_depth = _pos(d, "d"), _pos(cb_d, "cb_d"), _pos(cb_depth, "cb_depth")
    if cb_d <= d:
        raise FinishError(f"cb_d {cb_d:g} must be over the hole diameter {d:g}")
    shape = hole(shape, at, d, depth, axis)
    return hole(shape, at, cb_d, cb_depth, axis)


API = {"round_edges": round_edges, "chamfer_edges": chamfer_edges, "boss": boss,
       "rib": rib, "hole": hole, "counterbore": counterbore}
