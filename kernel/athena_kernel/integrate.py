"""What an assembly needs measured to be integrated (ENGINEERING_MCP.md section 5).

Four read-only questions beside `measure.py`'s, answered from the bodies' own
exact solids and changing nothing (no transaction, no log, no history):

    part_pairs(near_mm)     every pair of PARTS (a body in no part is a part of its
                            own): how far apart, how much they share, with the
                            nearest bodies; a pair farther than `near_mm` by their
                            boxes is "far" and says only that, never a gap it did
                            not measure
    cylinders(body)         the cylindrical faces of one body, merged where a seam
                            or a cut split one: radius, axis, a point on it,
                            length, and whether it is a SHAFT (material inside) or a
                            BORE (material outside)
    contact_area(a, b)      how much of two bodies' surface is shared: the area where
                            a flat face of one lies on a flat face of the other,
                            and whether either also has a curved face on the other
    box_contact(body, box_mm)   how far a BOX (a component's footprint, [x0, y0, z0, x1, y1,
                            z1]) is from a body and how much of it the body fills: the
                            seated check of `electrical.json`

They use `measure.py`'s targets, nearest points and shared volume, so a number here
is the same number `measure` gives for the same two bodies. Nothing here knows what
an interface is: `integrate_checks.py` (the harness side) reads the numbers against a
declared spec.
"""
import math

import FreeCAD as App
import Part

from . import measure, model

V = App.Vector

#: Two axes are the same line when they are this parallel (degrees) ...
AXIS_DEG = 0.1
#: ... and this close (mm).
AXIS_MM = 1e-3
#: Two radii are the same when they differ by less than this (mm).
RADIUS_MM = 1e-4


def _part_groups():
    """`[(name, [body objects])]`: each part with its bodies, then each loose
    body as a group of its own, in the document's order."""
    groups, seen = [], set()
    for part in model.parts():
        members = [o for o in model.bodies() if model.part_of(o) is part]
        if members:
            groups.append((part.Label, members))
            seen.update(o.Name for o in members)
    for obj in model.bodies():
        if obj.Name not in seen:
            groups.append((obj.Label, [obj]))
    return groups


def _joints_between(a, b):
    out = []
    for joint in (model.meta().get("joints") or []):
        if {joint.get("moving"), joint.get("fixed")} == {a, b}:
            out.append(joint.get("name"))
    return out


def _box_gap(x, y):
    """The least distance two boxes can be apart (0 when they meet), mm."""
    d = [max(0.0, getattr(x, f"{a}Min") - getattr(y, f"{a}Max"),
             getattr(y, f"{a}Min") - getattr(x, f"{a}Max")) for a in "XYZ"]
    return math.sqrt(sum(v * v for v in d))


def _union(boxes):
    box = App.BoundBox()
    for b in boxes:
        box.add(b)
    return box


def part_pairs(near_mm=25.0):
    """Every pair of parts: their gap and the volume they share.

    *near_mm*: pairs whose boxes are farther apart than this are `far` (the
    answer names the box gap, a LOWER bound on the real gap) and are not
    intersected, so a large assembly costs only what is near. For a near pair
    the nearest bodies are measured exactly: `gap_mm` is the least distance
    between any body of one and any body of the other, `overlap_mm3` the volume
    they share, and `bodies` the body pairs that touch or overlap.
    """
    near = measure._number(near_mm, "near_mm")
    groups = _part_groups()
    shapes = {o.Label: model.shape_of(o) for _, members in groups for o in members}
    boxes = {name: [model.bbox(shapes[o.Label]) for o in members] for name, members in groups}
    union = {name: _union(boxes[name]) for name, _ in groups}
    pairs = []
    for i, (an, amembers) in enumerate(groups):
        for bn, bmembers in groups[i + 1:]:
            lower = _box_gap(union[an], union[bn])
            row = {"a": an, "b": bn, "joints": _joints_between(an, bn)}
            if lower > near:
                pairs.append({**row, "verdict": "far", "gap_mm": None,
                              "at_least_mm": measure._r(lower), "overlap_mm3": 0.0})
                continue
            gap, overlap, touching, bound = None, 0.0, [], None
            for ao in amembers:
                for bo in bmembers:
                    ba, bb = boxes[an][amembers.index(ao)], boxes[bn][bmembers.index(bo)]
                    lowest = _box_gap(ba, bb)
                    bound = lowest if bound is None else min(bound, lowest)
                    if lowest > near:
                        continue
                    ta, tb = measure.target(ao.Label), measure.target(bo.Label)
                    dist, _ = measure._nearest(ta, tb)
                    relation, extra = measure._relation(ta, tb, dist)
                    gap = dist if gap is None else min(gap, dist)
                    shared = extra.get("overlap_mm3", 0.0)
                    overlap += shared
                    if relation != "apart":
                        touching.append({"a": ao.Label, "b": bo.Label, "relation": relation,
                                         **({"overlap_mm3": shared} if shared else {})})
            if gap is None:                    # no pair of bodies was near enough to measure
                pairs.append({**row, "verdict": "far", "gap_mm": None,
                              "at_least_mm": measure._r(max(lower, bound or 0.0)),
                              "overlap_mm3": 0.0})
                continue
            if overlap > measure.OVERLAP_MM3:
                verdict = "interfering"
            elif gap is not None and gap <= measure.TOUCH_MM:
                verdict = "touching"
            else:
                verdict = "clear"
            pairs.append({**row, "verdict": verdict,
                          "gap_mm": measure._r(gap) if gap is not None else None,
                          "overlap_mm3": measure._r(overlap, 3), "bodies": touching})
    interfering = [p for p in pairs if p["verdict"] == "interfering"]
    placed = model.meta().get("uses") or {}
    return {"parts": [{"name": n, "bodies": [o.Label for o in m],
                       "design": (placed.get(n) or {}).get("design"),
                       "box_mm": [measure._r(union[n].XMin), measure._r(union[n].YMin),
                                  measure._r(union[n].ZMin), measure._r(union[n].XMax),
                                  measure._r(union[n].YMax), measure._r(union[n].ZMax)]}
                      for n, m in groups],
            "pairs": pairs, "near_mm": measure._r(near),
            "summary": (f"{len(groups)} parts, {len(pairs)} pairs: "
                        f"{len(interfering)} interfering, "
                        f"{sum(1 for p in pairs if p['verdict'] == 'touching')} touching, "
                        f"{sum(1 for p in pairs if p['verdict'] == 'clear')} clear, "
                        f"{sum(1 for p in pairs if p['verdict'] == 'far')} farther than "
                        f"{measure._r(near):g} mm (by their boxes)")}


# ── cylinders ───────────────────────────────────────────────────────────────

def _unit(v):
    v = V(v.x, v.y, v.z)
    v.normalize()
    # one sign for an axis, so two faces of one bore agree on it
    for c in (v.x, v.y, v.z):
        if abs(c) > 1e-9:
            return v if c > 0 else v * -1.0
    return v


def _cylinder_faces(shape):
    out = []
    for face in shape.Faces:
        surface = face.Surface
        if type(surface).__name__ != "Cylinder":
            continue
        axis = _unit(surface.Axis)
        centre = V(surface.Center.x, surface.Center.y, surface.Center.z)
        u0, u1, v0, v1 = face.ParameterRange
        u, v = (u0 + u1) / 2.0, (v0 + v1) / 2.0
        point = face.valueAt(u, v)
        radial = (point - centre) - axis * ((point - centre).dot(axis))
        if radial.Length < 1e-9:
            continue
        radial.normalize()
        normal = face.normalAt(u, v)
        ends = [(p - centre).dot(axis) for vert in face.Vertexes for p in [vert.Point]]
        out.append({"radius": float(surface.Radius), "axis": axis, "centre": centre,
                    "kind": "shaft" if normal.dot(radial) > 0 else "bore",
                    "area": float(face.Area),
                    "lo": min(ends) if ends else 0.0, "hi": max(ends) if ends else 0.0})
    return out


def _same_axis(a, b):
    if abs(a["axis"].dot(b["axis"])) < math.cos(math.radians(AXIS_DEG)):
        return False
    d = b["centre"] - a["centre"]
    off = d - a["axis"] * d.dot(a["axis"])
    return off.Length <= AXIS_MM


def cylinders(body):
    """The cylindrical faces of *body*, as shafts and bores.

    A cylinder cut in two by a seam or a boolean is one entry (same axis, same
    radius, same side). `kind` is `shaft` when the material is inside the
    cylinder (a pin, a boss) and `bore` when it is outside (a hole); `length_mm`
    is the extent along the axis; `point_mm` is a point on the axis (the
    face's own centre of the surface, not the middle of the hole).
    """
    obj = model.get_body(body)
    shape = model.shape_of(obj)
    merged = []
    for item in _cylinder_faces(shape):
        for kept in merged:
            if (kept["kind"] == item["kind"] and abs(kept["radius"] - item["radius"]) <= RADIUS_MM
                    and _same_axis(kept, item)):
                shift = (item["centre"] - kept["centre"]).dot(kept["axis"])
                sign = 1.0 if item["axis"].dot(kept["axis"]) > 0 else -1.0
                ends = sorted([shift + sign * item["lo"], shift + sign * item["hi"]])
                kept["lo"], kept["hi"] = min(kept["lo"], ends[0]), max(kept["hi"], ends[1])
                kept["area"] += item["area"]
                break
        else:
            merged.append(dict(item))
    rows = [{"kind": c["kind"], "radius_mm": measure._r(c["radius"]),
             "diameter_mm": measure._r(2 * c["radius"]),
             "axis": [measure._r(c["axis"].x, 6), measure._r(c["axis"].y, 6), measure._r(c["axis"].z, 6)],
             "point_mm": measure._pt(c["centre"]),
             "length_mm": measure._r(c["hi"] - c["lo"]), "area_mm2": measure._r(c["area"], 2)}
            for c in merged]
    rows.sort(key=lambda r: -r["area_mm2"])
    return {"body": obj.Label, "cylinders": rows,
            "summary": (f"{obj.Label}: {len(rows)} cylinder(s) "
                        + ", ".join(f"{r['kind']} dia {r['diameter_mm']:g}" for r in rows[:6]))}


# ── contact ─────────────────────────────────────────────────────────────────

def _lies_on(face, other, tol, grid=5, share=0.2):
    """Does a good share of the curved *face* lie within *tol* of *other*?
    Sampled at a grid of points inside the face (not on its edges), so a
    cylinder that only meets a plane along one rim is not read as touching it."""
    u0, u1, v0, v1 = face.ParameterRange
    near = total = 0
    for i in range(grid):
        for j in range(grid):
            u = u0 + (u1 - u0) * (i + 0.5) / grid
            v = v0 + (v1 - v0) * (j + 0.5) / grid
            point = face.valueAt(u, v)
            try:
                if not face.isInside(point, 1e-6, True):
                    continue
                total += 1
                if other.distToShape(Part.Vertex(point))[0] <= tol:
                    near += 1
            except Exception:
                continue
    return total > 0 and near / total >= share


def contact_area(a, b, tol_mm=0.01):
    """How much surface two bodies share.

    `area_mm2` is the sum, over every flat face of *a* that lies within
    *tol_mm* of a flat face of *b* with the normals opposed, of the area the
    two faces have in common. `curved_contact` is true when a curved face of
    either lies within *tol_mm* of the other body as well: the area of that
    contact is NOT in `area_mm2` (a shaft in a bore, a ball on a plate), and the
    answer says so.
    """
    tol = measure._number(tol_mm, "tol_mm")
    sa, sb = model.shape_of(model.get_body(a)), model.shape_of(model.get_body(b))
    total, pairs = 0.0, 0
    for fa in sa.Faces:
        if not model.is_planar(fa):
            continue
        na = V(*model.outward(fa))
        ba = fa.BoundBox
        for fb in sb.Faces:
            if not model.is_planar(fb):
                continue
            nb = V(*model.outward(fb))
            if na.dot(nb) > -0.999:
                continue
            bb = fb.BoundBox
            if _box_gap(ba, bb) > tol:
                continue
            offset = abs((fb.CenterOfMass - fa.CenterOfMass).dot(na))
            if offset > tol:
                continue
            try:
                common = fa.common(fb)
                shared = abs(common.Area)
            except Exception:
                continue
            if shared > 1e-9:
                total += shared
                pairs += 1
    curved = False
    for shape, other in ((sa, sb), (sb, sa)):
        for face in shape.Faces:
            if model.is_planar(face):
                continue
            if _box_gap(face.BoundBox, other.BoundBox) > tol:
                continue
            if _lies_on(face, other, tol):
                curved = True
                break
        if curved:
            break
    return {"a": a, "b": b, "area_mm2": measure._r(total, 3), "flat_pairs": pairs,
            "curved_contact": curved, "tol_mm": measure._r(tol),
            "summary": (f"{a} and {b}: {total:.2f} mm2 of flat contact"
                        + ("; a curved face of one also touches the other, and that area is "
                           "not counted" if curved else ""))}


def box_contact(body, box_mm):
    """How a box sits against one body: the least distance from the box to the
    body (0 when they touch or share material), the volume they share and the
    fraction of the BOX that lies inside the body.

    *box_mm* is `[x0, y0, z0, x1, y1, z1]` in the assembly's frame, mm. A box
    resting on a face has distance 0 and nothing shared; a box sunk into the
    body shares volume; one floating above it has a distance."""
    if not isinstance(box_mm, (list, tuple)) or len(box_mm) != 6:
        raise model.KernelError(f"box_mm must be six numbers [x0, y0, z0, x1, y1, z1], "
                                f"not {box_mm!r}")
    lo = [measure._number(box_mm[i], "box_mm") for i in range(3)]
    hi = [measure._number(box_mm[i], "box_mm") for i in range(3, 6)]
    size = [h - l for l, h in zip(lo, hi)]
    if min(size) <= 0:
        raise model.KernelError("box_mm has a side of no length: each max must be above its min")
    shape = model.shape_of(body)
    box = Part.makeBox(size[0], size[1], size[2], V(*lo))
    try:
        dist = shape.distToShape(box)[0]
        shared = abs(shape.common(box).Volume) if dist <= measure.TOUCH_MM else 0.0
    except Exception as exc:
        raise model.KernelError(f"the kernel could not measure the box against {body} ({exc})")
    volume = size[0] * size[1] * size[2]
    return {"body": body, "distance_mm": measure._r(dist), "overlap_mm3": measure._r(shared, 3),
            "box_mm3": measure._r(volume, 3), "inside_fraction": measure._r(shared / volume, 4),
            "summary": (f"the box is {dist:.3f} mm from {body}" if dist > measure.TOUCH_MM else
                        f"the box touches {body}" if shared <= measure.OVERLAP_MM3 else
                        f"{shared / volume * 100:.1f}% of the box is inside {body}")}


QUERIES = {"part_pairs": part_pairs, "cylinders": cylinders, "contact_area": contact_area,
           "box_contact": box_contact}

