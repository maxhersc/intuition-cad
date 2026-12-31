"""`picked`: the faces and edges a person clicked on the design page, each said
as a SELECTOR (`pick.py`) that a design program can use.

A face's number means something only for the mesh it was clicked on; a change to
the part renumbers faces. A selector says what the face IS, so it still means it
after a rebuild. Each candidate is run through `pick.select`, the reader a
program's selector goes through, and is given only when it picks that one face or
edge and no other. Reads, never writes.
"""
from . import model, pick

#: How far (mm) a clicked face's centre may be from the one the page drew before
#: the design is taken to have changed under it.
SAME_MM = 0.05


def _n(value):
    """25 for 25.0, 1.5 for 1.5, 0 for -0.0."""
    value = round(float(value), 3) + 0.0
    return str(int(value)) if value == int(value) else repr(value)


def _point(p):
    return "(" + ", ".join(_n(c) for c in p) + ")"


def _axis_word(v):
    """(axis letter, sign) when *v* runs along x, y or z, else None."""
    for i, name in enumerate("xyz"):
        if abs(v[i]) > 0.9999:
            return name, "+" if v[i] > 0 else "-"
    return None


def _extremes(item, whole):
    """Filters for the planes *item* lies in: the first as `at=`, and a second as
    `reaches=` when it is a side of the body's box (a selector takes each once)."""
    b, out = model.bbox(item), []
    for axis, lo, hi, wlo, whi in (("z", b.ZMin, b.ZMax, whole.ZMin, whole.ZMax),
                                   ("x", b.XMin, b.XMax, whole.XMin, whole.XMax),
                                   ("y", b.YMin, b.YMax, whole.YMin, whole.YMax)):
        if hi - lo <= pick.TOL_MM:
            if abs(hi - whi) <= pick.TOL_MM:
                out.append((True, f"max {axis}"))
            elif abs(lo - wlo) <= pick.TOL_MM:
                out.append((True, f"min {axis}"))
            else:
                out.append((False, f"{axis}={_n(lo)}"))
    said = [f'at="{plane}"' for _, plane in out[:1]]
    return said + [f'reaches="{plane}"' for side, plane in out[1:] if side][:1]


def _face_filters(face, whole):
    kind = pick._surface(face)
    base = []
    if kind == "plane":
        word = _axis_word(pick._unit_normal(face))
        if word:
            base.append(f'normal="{word[1]}{word[0]}"')
        at = _extremes(face, whole)
        return [base + at[:1], base + at, ['kind="plane"'] + base + at]
    base.append(f'kind="{kind}"')
    if kind in ("cylinder", "cone"):
        word = _axis_word(pick._surface_axis(face))
        if word:
            base.append(f'axis="{word[0]}"')
    if kind in ("cylinder", "sphere"):
        base.append(f"dia={_n(2 * face.Surface.Radius)}")
    out = [base]
    if kind in ("cylinder", "cone", "sphere"):
        concave = pick.select(face, "faces(concave=True)").ids == [0]
        out.append(base + [f"concave={concave}"])
    return out


def _edge_filters(edge, whole):
    kind = pick._curve(edge)
    base = []
    if kind == "line":
        word = _axis_word(pick._line_direction(edge))
        if word:
            base.append(f'parallel="{word[0]}"')
    else:
        base.append(f'kind="{kind}"')
        if kind == "circle":
            base.append(f"dia={_n(2 * edge.Curve.Radius)}")
    at = _extremes(edge, whole)
    return [base, base + at[:1], base + at, base + at + [f"length={_n(edge.Length)}"]]


def _selector(shape, obj, kind, index):
    """The shortest tried selector that picks only item *index*, else None."""
    items = shape.Faces if kind == "faces" else shape.Edges
    item = items[index]
    whole = model.bbox(shape)
    tried = (_face_filters if kind == "faces" else _edge_filters)(item, whole)
    near = f"nearest={_point(pick._centre(item))}"
    # by what it is first; by where it is only when that does not single it out
    for filters in [*tried, *[[*f, near] for f in (tried[0], tried[-1])], [near]]:
        if not filters:
            continue
        text = f"{kind}({', '.join(filters)})"
        try:
            if pick.select(shape, text, obj).ids == [index]:
                return text
        except model.KernelError:
            continue
    return None


def _one(bodies, want):
    obj = bodies.get(str(want.get("body")))
    if obj is None:
        return {"ok": False, "text": "that body is no longer in the design"}
    shape = model.shape_of(obj)
    kind = "edges" if want.get("kind") == "edge" else "faces"
    items = shape.Edges if kind == "edges" else shape.Faces
    index = want.get("index")
    if not isinstance(index, int) or not 0 <= index < len(items):
        return {"ok": False, "text": "the design has changed since it was clicked"}
    at = want.get("at")
    if at and kind == "faces":
        now = pick._centre(items[index])
        if max(abs(a - b) for a, b in zip(now, at)) > SAME_MM:
            return {"ok": False, "text": "the design has changed since it was clicked"}
    return {"ok": True, "selector": _selector(shape, obj, kind, index)}


def picked(picks=None):
    """[{body, kind: face|edge, index, at}] -> [{ok, selector | text}], in order."""
    bodies = {o.Label: o for o in model.bodies()}
    out = []
    for want in picks or []:
        try:
            out.append(_one(bodies, want))
        except Exception as exc:       # one odd face must not lose the others
            out.append({"ok": False, "text": f"{type(exc).__name__}: {exc}"})
    return {"picked": out, "summary": f"{len(out)} picked"}
