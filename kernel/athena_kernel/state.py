"""The design state: what the checks, `state` and the MCP answers read.

The CONTRACT is the dict the Fusion add-in exported, key for key, because
`design_checks.py`, `llm.format_state_for_prompt` and the two front ends (gone
since 2026-12-08) were all written against it. What changes is how each number is obtained.

Two rules carried over unchanged, because both were paid for:

  * None means "could not tell" and is never 0. A measurement that silently
    failed must not read as a part with no base, no opening or no blends.
  * Every size is read from the exact bounding box (`model.bbox`).
"""
import contextlib
import math
import threading

import Part

from . import kinds, lifting_shape, model, opcache, parts, solid_props

#: Coplanarity slack in mm, the same 0.1 mm the Fusion export used.
_TOL = 0.1


_BOXES = threading.local()


@contextlib.contextmanager
def _one_box(shape, box):
    """Inside the block `_bbox(shape)` is *box*, already read: the exact box
    of a body was read six times per body, 0.2 s each on a 149-face phone."""
    before = getattr(_BOXES, "known", None)
    _BOXES.known = (shape, box)
    try:
        yield
    finally:
        _BOXES.known = before


def _bbox(shape):
    known = getattr(_BOXES, "known", None)
    if known is not None and known[0] is shape:
        return known[1]
    return model.bbox(shape)


def _planar_faces(shape):
    return [f for f in shape.Faces if model.is_planar(f)]


def _flat_at(face, z):
    fb = model.bbox(face)
    return abs(fb.ZMax - z) <= _TOL and abs(fb.ZMin - z) <= _TOL


def _undetectable(shape, planar):
    # Many faces and not one planar: detection is not working, not an exotic
    # part. A sphere or a torus has few faces.
    return not planar and len(shape.Faces) > 4


def base_footprint_mm2(shape, planar=None):
    """Area of the planar faces at the body's lowest Z."""
    try:
        planar = _planar_faces(shape) if planar is None else planar
        if _undetectable(shape, planar):
            return None
        bottom = _bbox(shape).ZMin
        return round(sum(f.Area for f in planar if _flat_at(f, bottom)), 2)
    except Exception:
        return None


def base_span_mm(shape, planar=None):
    """How far apart the feet are: the widest extent of the base faces."""
    try:
        planar = _planar_faces(shape) if planar is None else planar
        if _undetectable(shape, planar):
            return None
        bottom = _bbox(shape).ZMin
        boxes = [model.bbox(f) for f in planar if _flat_at(f, bottom)]
        if not boxes:
            return 0.0
        return round(max(max(b.XMax for b in boxes) - min(b.XMin for b in boxes),
                         max(b.YMax for b in boxes) - min(b.YMin for b in boxes)),
                     2)
    except Exception:
        return None


def top_opening_mm2(shape, planar=None):
    """Area of the hole in the body's top face. 0.0 is measured-and-sealed.

    The exact area the inner loops enclose, where the Fusion export had to
    estimate it from an ellipse in the outer loop's box.
    """
    try:
        top = _bbox(shape).ZMax
        best = None
        for face in (_planar_faces(shape) if planar is None else planar):
            if not _flat_at(face, top):
                continue
            if best is None or face.Area > best.Area:
                best = face
        if best is None:
            return None                  # no flat top at all: a dome, a cone
        outer = best.OuterWire
        inner = [w for w in best.Wires if not w.isSame(outer)]
        if not inner:
            return 0.0
        return round(sum(abs(Part.Face(w).Area) for w in inner), 2)
    except Exception:
        return None


def tangent_edges(shape):
    """How many edges the two faces beside them meet TANGENTIALLY across."""
    try:
        # Which faces lie beside each edge, found in ONE pass over the faces.
        # Asking the shape for each edge's neighbours instead walks the whole
        # solid per edge: 3.3 s for one 40-tooth gear, on every request.
        beside = {}
        for face in shape.Faces:
            flat = model.is_planar(face)
            for edge in face.Edges:
                if edge.Degenerated:
                    continue
                bucket = beside.setdefault(edge.hashCode(), [])
                for known, faces, flats in bucket:
                    if known.isSame(edge):
                        faces.append(face)
                        flats.append(flat)
                        break
                else:
                    bucket.append((edge, [face], [flat]))
        if not beside:
            return None
        seen = 0
        for edge, faces, flats in (entry for bucket in beside.values()
                                   for entry in bucket):
            if len(faces) != 2:
                continue                 # a seam (listed once), or a free edge
            if all(flats):
                continue                 # two planes meeting flat is one face
            a, b = edge.FirstParameter, edge.LastParameter
            smooth = True
            for t in (0.25, 0.5, 0.75):
                p = edge.valueAt(a + (b - a) * t)
                n1 = faces[0].normalAt(*faces[0].Surface.parameter(p))
                n2 = faces[1].normalAt(*faces[1].Surface.parameter(p))
                if n1.cross(n2).Length > 2e-3:
                    smooth = False
                    break
            if smooth:
                seen += 1
        return seen
    except Exception:
        return None


def max_overhang_deg(shape, planar=None):
    """Steepest down-facing PLANAR face, in degrees from vertical."""
    try:
        bottom = _bbox(shape).ZMin
        worst = None
        for face in (_planar_faces(shape) if planar is None else planar):
            if abs(model.bbox(face).ZMax - bottom) <= _TOL:
                continue                 # sits on the plate: supported
            nz = model.outward(face)[2]
            if nz >= 0:
                continue
            angle = math.degrees(math.asin(min(1.0, -nz)))
            if worst is None or angle > worst:
                worst = angle
        return None if worst is None else round(worst, 1)
    except Exception:
        return None


def lump_count(shape):
    try:
        n = len(shape.Solids)
        return n if n > 0 else None
    except Exception:
        return None


#: Bodies with at least this many faces have their measurements remembered by
#: the exact BREP (`_geometry`); below it, reading them is cheaper than the hash.
GEOMETRY_MEMO_FACES = 40


def _measure_geometry(shape, valid=None):
    """Everything `body_info` reads off the solid alone: a pure function of
    the world-placed shape, so `_geometry` may remember it by its exact BREP.
    *valid* computes `isValid` (a remembered one, see `_geometry`)."""
    bb = model.bbox(shape)
    dims = (bb.XLength, bb.YLength, bb.ZLength)
    box_volume = dims[0] * dims[1] * dims[2]
    volume = solid_props.volume(shape)
    try:
        planar = _planar_faces(shape)        # read once, used four times
    except Exception:
        planar = None
    with _one_box(shape, bb):
        return {
            "volume": volume,
            "dims": dims,
            "is_solid": bool(shape.Solids) and (valid or shape.isValid)(),
            "face_count": len(shape.Faces),
            "edge_count": len([e for e in shape.Edges if not e.Degenerated]),
            "bbox_fill": (round(volume / box_volume, 3)
                          if box_volume > 1e-6 else None),
            "base_footprint_mm2": base_footprint_mm2(shape, planar),
            "base_span_mm": base_span_mm(shape, planar),
            "tangent_edges": tangent_edges(shape),
            "top_opening_mm2": top_opening_mm2(shape, planar),
            "through_holes": model.genus(shape),
            "disjoint_lumps": lump_count(shape),
            "max_overhang_deg": max_overhang_deg(shape, planar),
            "bounding_box_mm": {
                "min": [round(bb.XMin, 3), round(bb.YMin, 3), round(bb.ZMin, 3)],
                "max": [round(bb.XMax, 3), round(bb.YMax, 3), round(bb.ZMax, 3)],
            },
        }


def _same_matrix(a, b):
    try:
        return tuple(a.toMatrix().A) == tuple(b.toMatrix().A)
    except Exception:
        return False


def _geometry(obj):
    """`_measure_geometry` of the body's world-placed solid, remembered for a
    body with many faces (`opcache`) by the exact BREP of its solid and where
    it sits: a rebuild that makes the same solid again, or a state read of a
    design that did not change, reads it once and copies no solid. A body that
    sits where its own solid says (in no part, or a part that was not moved)
    is keyed by that solid's BREP, the very key the program's `add_body`
    remembered its validity under (`program._note_invalid`), so a body new in
    this build is checked for validity once, not twice. A copy is returned, so
    a caller cannot change what is kept. Returns (geometry, world shape or
    None when it was not needed)."""
    try:
        local = obj.Shape
        many = len(local.Faces) >= GEOMETRY_MEMO_FACES
    except Exception:
        many = False
    if not many:
        shape = model.shape_of(obj)
        return _measure_geometry(shape), shape
    world = obj.getGlobalPlacement()
    if _same_matrix(local.Placement, world):
        brep = opcache.shape_key(local)
        key = ("as built", brep)
    else:
        brep = None
        key = ("moved", opcache.shape_key(local), tuple(world.toMatrix().A))
    made = []

    def compute():
        shape = model.shape_of(obj)
        made.append(shape)
        valid = None
        if brep is not None:
            valid = lambda: opcache.memo("is_valid", (brep,), shape.isValid)  # noqa: E731
        return _measure_geometry(shape, valid)

    got = opcache.memo("state_geometry", key, compute, weight=lambda _r: 1)
    return ({**got, "dims": tuple(got["dims"]),
             "bounding_box_mm": {"min": list(got["bounding_box_mm"]["min"]),
                                 "max": list(got["bounding_box_mm"]["max"])}},
            made[0] if made else None)


def body_info(obj):
    geo, shape = _geometry(obj)
    part = model.part_of(obj)
    material = model.stamp_of(obj, "material") or {}
    placed = parts.placed(obj)
    return {
        "name": obj.Label,
        "material": material.get("name"),
        "mass_g": _mass_g(obj, geo["volume"], material),
        "volume_cm3": round(geo["volume"] / 1000.0, 4),
        "is_solid": geo["is_solid"],
        "face_count": geo["face_count"],
        "edge_count": geo["edge_count"],
        "bbox_fill": geo["bbox_fill"],
        "base_footprint_mm2": geo["base_footprint_mm2"],
        "base_span_mm": geo["base_span_mm"],
        "tangent_edges": geo["tangent_edges"],
        "top_opening_mm2": geo["top_opening_mm2"],
        "through_holes": geo["through_holes"],
        "disjoint_lumps": geo["disjoint_lumps"],
        "max_overhang_deg": geo["max_overhang_deg"],
        "bounding_box_mm": geo["bounding_box_mm"],
        "component": part.Label if part is not None else None,
        **({"placed": {k: placed[k] for k in ("id", "revision", "role")}}
           if placed else {}),
        **({"library": library} if (library := model.stamp_of(obj, "library"))
           else {}),
        # a body read from another CAD's file (`import_step`, `imports.py`): the
        # file, its hash and the solid; `mesh` when it is a faceted mesh body
        **({"imported": imported} if (imported := model.stamp_of(obj, "imported"))
           else {}),
        # a wing, blade or control surface: its figures; the sections stay on the body
        **({"lifting": lifting} if (lifting := lifting_shape.summary(obj)) else {}),
        **kind_fields(obj, shape, geo["dims"], geo["volume"]),
    }


def _mass_g(obj, volume, material):
    """The body's mass by its kind (`kinds.mass_of`): a made body's is its
    material's density times its *volume* (mm3); a bought body's is the one
    stated for it or its library entry's, else None (never the density table)."""
    kind, _ = kinds.kind_of(obj)
    grams = kinds.mass_of(kind, kinds.record_of(obj), material, volume)[0]
    return None if grams is None else round(grams, 2)


def kind_fields(obj, shape, dims=None, volume=None):
    """What a body IS (`kinds.py`): `kind` (made, bought, hardware, stock or
    reference; `made` when nothing says), `kind_stated` (false for the
    default, so a person can see what was assumed) and, when a kind was
    stated, `kind_info`: the library part it is or stands for, the mass stated
    for it with its source, and `shape_drift`."""
    kind, stated = kinds.kind_of(obj)
    out = {"kind": kind, "kind_stated": stated}
    process = model.stamp_of(obj, "process")
    if process:
        out["process"] = process
    record = kinds.record_of(obj)
    if record:
        info = {k: record[k] for k in ("stands_for", "unresolved",
                                       "mass_g", "mass_tag", "mass_source")
                if record.get(k) is not None}
        if record.get("reference"):
            if dims is None:
                box = model.bbox(shape)
                dims = (box.XLength, box.YLength, box.ZLength)
            name = obj.Label
            drift = kinds.drift(record["reference"], tuple(dims),
                                shape.Volume if volume is None else volume,
                                name=name, entry=f"the library part {record.get('stands_for')}")
            if drift is not None:
                info["shape_drift"] = drift
        out["kind_info"] = info
    return out


def _part_info(part, grounded):
    members = [o for o in model.bodies() if model.part_of(o) is part]
    base = part.Placement.Base
    return {
        "name": part.Label,
        "component_name": part.Label,
        "body_count": len(members),
        "origin_mm": [round(base.x, 3), round(base.y, 3), round(base.z, 3)],
        "is_grounded": part.Label in grounded,
        "kind": _part_kind(members),
        "bodies": [o.Label for o in members],
    }


def _part_kind(members):
    """What a part is: the kind its bodies share (a bought servo's part is
    `bought`), `made` for none, `mixed` for several."""
    found = {kinds.kind_of(o)[0] for o in members}
    return found.pop() if len(found) == 1 else ("mixed" if found else "made")


def _fillet_radii(timeline):
    """Every fillet radius, sorted. None when a fillet exists and none read."""
    radii, seen = [], False
    for entry in timeline:
        if "Fillet" not in str(entry.get("entity_type", "")):
            continue
        seen = True
        value = entry.get("radius_mm")
        if isinstance(value, (int, float)) and value > 0:
            radii.append(round(float(value), 3))
    if seen and not radii:
        return None
    return sorted(radii)


def export():
    """The whole state. Never raises: a body that cannot be measured is
    reported as `{"name", "error"}`, the shape the Fusion export used."""
    document = model.doc()
    meta = model.meta(document)
    state = {"design_name": document.Label}

    loose, filed = [], []
    for obj in model.bodies(document):
        try:
            info = body_info(obj)
        except Exception as exc:
            info = {"name": obj.Label, "error": str(exc), "component": None}
        (filed if info.get("component") else loose).append(info)
    state["bodies"] = loose + filed

    state["components"] = [_part_info(p, meta["grounded"])
                           for p in model.parts(document)]
    state["joints"] = [
        {"name": j.get("name"), "motion": j.get("motion"),
         "occurrence_one": j.get("part_one"),
         "occurrence_two": j.get("part_two"),
         "is_suppressed": bool(j.get("is_suppressed", False)),
         **({"mount": {"body": j.get("body"), "by": j.get("by") or [],
                       "why": j.get("why") or ""}} if j.get("mount") else {})}
        for j in meta["joints"]]
    state["motion_links"] = [
        {"name": k.get("name"), "joint_one": k.get("joint_one"),
         "joint_two": k.get("joint_two"), "value_one": k.get("value_one"),
         "value_two": k.get("value_two"),
         "is_reversed": bool(k.get("is_reversed", False)),
         "is_suppressed": bool(k.get("is_suppressed", False)),
         **{key: k[key] for key in ("efficiency", "efficiency_source") if key in k}}
        for k in meta["links"]]
    # Direct modelling draws no sketches: an outline becomes a face and then a
    # solid inside one operation, so there is nothing left behind to report.
    state["sketches"] = []
    state["parameters"] = [
        {"name": name, "value_mm": round(float(p.get("value_mm", 0.0)), 4),
         "expression": p.get("expression", ""), "unit": p.get("unit", "mm"),
         "comment": p.get("comment", "")}
        for name, p in meta["params"].items()]
    state["timeline"] = [
        {"index": i, "name": e.get("name", "?"),
         "entity_type": e.get("entity_type", "?"), "is_rolled_back": False}
        for i, e in enumerate(meta["timeline"])]
    state["fillet_radii_mm"] = _fillet_radii(meta["timeline"])
    return state
