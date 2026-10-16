"""Faces the user picked on the part, as the lead agent reads them.

The Mac app lets the user click faces of the part to show what a change is
about (CANVAS.md). What arrives is the kernel's own description of each face
(`kernel/athena_kernel/mesh.py`: kind, area, centroid, box, and a normal or an
axis), sent as data rather than as a picture because it is exact where a mark
on a render is a guess.

Two jobs, both pure — no model, no CAD:

  * `normalize` is the boundary. The descriptors cross from the app, so they are
    rebuilt field by field from a whitelist, bounded, and never raise: whatever
    the app sent, the lead's prompt gets text it can trust the shape of.
  * `describe` says one face in words and millimetres, so the lead can match it
    to a step of the build by position and size. Position is always said, because
    a symmetric part has faces that agree on everything else (the two holes of a
    bracket): where they are is the only thing that tells them apart.
"""
from __future__ import annotations

import math

#: The most faces taken from one message. A user showing what to change picks a
#: few; a hundred is a mistake or an attack on the prompt's size.
MAX_FACES = 12

_KINDS = ("plane", "cylinder", "cone", "sphere", "torus", "other")


def _number(value) -> float | None:
    """A finite float, or None. A bool is not a number here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _vector(value, length: int) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != length:
        return None
    numbers = [_number(v) for v in value]
    return None if any(n is None for n in numbers) else numbers


def normalize(raw) -> list[dict]:
    """The faces in *raw*, rebuilt from the fields this module knows.

    Anything that is not a list of dicts is no selection. A face keeps only
    well-formed fields (a wrong-shaped one is dropped, not repaired), is named by
    its body and its place in that body's list, and appears once. At most
    `MAX_FACES`, in the order given.
    """
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        body = item.get("body")
        index = item.get("index")
        if not isinstance(body, str) or isinstance(index, bool) or not isinstance(index, int) \
                or index < 0:
            continue
        body = " ".join(body.split())[:60]
        if not body or (body, index) in seen:
            continue
        seen.add((body, index))
        kind = item.get("kind")
        face: dict = {"body": body, "index": index,
                      "kind": kind if kind in _KINDS else "other"}
        area = _number(item.get("area_mm2"))
        if area is not None and area >= 0:
            face["area_mm2"] = area
        for key, size in (("centroid_mm", 3), ("bbox_mm", 6), ("normal", 3),
                          ("axis", 3), ("axis_point_mm", 3)):
            vec = _vector(item.get(key), size)
            if vec is not None:
                face[key] = vec
        radius = _number(item.get("radius_mm"))
        if radius is not None and radius >= 0:
            face["radius_mm"] = radius
        if isinstance(item.get("concave"), bool):
            face["concave"] = item["concave"]
        out.append(face)
        if len(out) == MAX_FACES:
            break
    return out


def _n(value: float) -> str:
    """25 for 25.0, 1.5 for 1.5, 0 for -0.0."""
    if abs(value) < 0.05:
        return "0"
    return f"{value:.0f}" if abs(value - round(value)) < 0.05 else f"{value:.1f}"


#: A flat face's side, by the names the review pictures use. Z is up; the front
#: is the -Y side the review's FRONT view looks at.
_SIDES = ((2, 1, "the top (+Z)"), (2, -1, "the bottom (-Z)"), (1, -1, "the front (-Y)"),
          (1, 1, "the back (+Y)"), (0, 1, "the right (+X)"), (0, -1, "the left (-X)"))


def side_of(normal: list[float] | None) -> str:
    if not normal:
        return "an unknown way"
    for axis, sign, name in _SIDES:
        if normal[axis] * sign > 0.98:
            return name
    return "an angle (" + ", ".join(_n(v) for v in normal) + ")"


def _axis_name(axis: list[float] | None) -> str:
    if not axis:
        return ""
    for i, name in enumerate("XYZ"):
        if abs(axis[i]) > 0.98:
            return f"along {name}"
    return "at an angle"


def describe(face: dict) -> str:
    """One face in words and millimetres: what it is, where, and how big.

    "hole Ø8 mm along Z, centred at x 25, y 0, z 1.5, spanning x 21 to 29,
    y -4 to 4, z 0 to 3". Every number is the kernel's, rounded; none is worked
    out here.
    """
    kind = face.get("kind", "other")
    radius = face.get("radius_mm")
    diameter = f" Ø{_n(radius * 2)} mm" if radius is not None else ""
    axis = _axis_name(face.get("axis"))
    axis = f" {axis}" if axis else ""
    if kind == "plane":
        what = f"flat face facing {side_of(face.get('normal'))}"
    elif kind == "cylinder":
        what = ("hole" if face.get("concave") else "round face") + diameter + axis
    elif kind == "cone":
        what = ("conical hole" if face.get("concave") else "conical face") + axis
    elif kind == "sphere":
        what = ("spherical pocket" if face.get("concave") else "spherical face") + diameter
    elif kind == "torus":
        what = "curved face"
    else:
        what = "face"
    parts = [what]
    if face.get("area_mm2") is not None:
        parts.append(f"{_n(face['area_mm2'])} mm²")
    c = face.get("centroid_mm")
    if c:
        parts.append(f"centred at x {_n(c[0])}, y {_n(c[1])}, z {_n(c[2])}")
    b = face.get("bbox_mm")
    if b:
        parts.append(f"spanning x {_n(b[0])} to {_n(b[3])}, y {_n(b[1])} to {_n(b[4])}, "
                     f"z {_n(b[2])} to {_n(b[5])}")
    return ", ".join(parts)
