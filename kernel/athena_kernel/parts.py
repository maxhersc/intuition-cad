"""Library parts in the design: a solid built from an entry's numbers, and a
rigid placement solved from mates (PARTS_LIBRARY.md sections 4 and 5, MAX-22).

THE KERNEL HOLDS NO LIBRARY. `parts_library.solid_spec` (Intuition CAD's side) turns
an entry at a revision into plain numbers: the steps of its solid and the
frames of its interfaces. That is all `place_part` is given, so the kernel
cannot build a part from a dimension nobody sourced, and an entry that
changes revision is caught where the entry is, before anything is built.

A PART IS BUILT IN ITS OWN FRAME and the solid keeps that frame as its
placement: the part's origin and axes are the body's `Placement`. Every later
move of the body (a `transform`) keeps composing onto it, so an interface
frame in the part's coordinates is still in the world once the body has been
moved, which is what `fit` relies on.

A MATE is `interface=Body:selector`: the interface of the part, and the one
face of another body (any selector of `pick.py`) it goes against.

    seat  (a face the part rests on)   -> a planar face
    shaft / bore (an axis)             -> a cylindrical face: its axis line

A placement is a rigid transform, solved from the frames and checked after it
is made. It needs one seat and one axis: the seat fixes the direction and the
depth, the axis fixes where in the face; what is left is a spin about the
axis, which a screw, nut or washer does not have and `spin_deg` sets anyway.
A placement that is not fixed (one mate), or that cannot be met (two seats; a
hole's axis that is not square to the face) is refused with the reason and
changes nothing, like every operation here.
"""
import json
import math
import os

import FreeCAD as App
import Part

from . import helpers, kinds, model, pick
from .helpers import V, need_solid
from .model import KernelError

#: A frame is met when points are this close (mm) and axes this close (deg).
TOL_MM = 1e-5
TOL_DEG = 0.5

ROLES = ("reference", "component")
STAMP = "placed"
MAX_MATES = 6

#: Built solids by what they are made of: the steps, not the name.
_CACHE: dict[str, "Part.Shape"] = {}


# ── the solid ───────────────────────────────────────────────────────────────

def _tool(step):
    z0, z1 = float(step["z0"]), float(step["z1"])
    if step["shape"] == "box":
        x0, x1, y0, y1 = (float(step[k]) for k in ("x0", "x1", "y0", "y1"))
        return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))
    if step["shape"] == "cylinder":
        return Part.makeCylinder(float(step["dia"]) / 2.0, z1 - z0,
                                 V(float(step.get("cx", 0)), float(step.get("cy", 0)), z0),
                                 V(0, 0, 1))
    flats = float(step["across_flats"])
    corner = flats / math.sqrt(3.0)             # circumradius of a hexagon
    pts = [V(corner * math.cos(math.radians(60 * k)),
             corner * math.sin(math.radians(60 * k)), z0) for k in range(6)]
    face = Part.Face(Part.makePolygon(pts + [pts[0]]))
    return face.extrude(V(0, 0, z1 - z0))


def _expected_box(steps):
    """The box the ADDED steps span, by arithmetic: the extremes of each step's
    own extent in x, y and z (a hexagon's corners lie on x, its flats on y)."""
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for s in steps:
        if s["op"] != "add":
            continue
        if s["shape"] == "box":
            ext = ((s["x0"], s["x1"]), (s["y0"], s["y1"]))
        elif s["shape"] == "cylinder":
            r, cx, cy = float(s["dia"]) / 2.0, float(s.get("cx", 0)), float(s.get("cy", 0))
            ext = ((cx - r, cx + r), (cy - r, cy + r))
        else:
            flats = float(s["across_flats"])
            ext = ((-flats / math.sqrt(3.0), flats / math.sqrt(3.0)), (-flats / 2.0, flats / 2.0))
        ext += ((s["z0"], s["z1"]),)
        for i, (a, b) in enumerate(ext):
            lo[i], hi[i] = min(lo[i], float(a)), max(hi[i], float(b))
    return hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], lo[2]


def _from_brep(spec):
    """A project component's solid (`components.py`): the exact BREP the
    chat that designed it published, read from the project folder, with every
    seat and axis it can be placed by checked against it. A frame that is not
    on the solid is refused here, so a placement never lines up with an
    interface the part does not have."""
    path = str(spec.get("brep") or "")
    try:
        stamp = f"{path}:{os.path.getmtime(path)}:{os.path.getsize(path)}"
    except OSError:
        raise KernelError(f"the solid of {spec.get('name') or spec.get('id')} is not in the "
                          f"project folder any more ({os.path.basename(path)})") from None
    if stamp in _CACHE:
        return _CACHE[stamp].copy()
    shape = Part.Shape()
    shape.read(path)
    solids = shape.Solids
    if not solids or not shape.isValid():
        raise KernelError(f"the solid of {spec.get('name')} is not a valid solid")
    shape = solids[0] if len(solids) == 1 else Part.Compound(solids)
    for item in spec.get("interfaces") or []:
        _check_frame(shape, item, spec.get("name") or spec.get("id"))
    _CACHE[stamp] = shape
    return shape.copy()


def _check_frame(shape, item, who):
    """Raise unless *item* (a seat or an axis) is a frame of *shape*."""
    origin, axis = V(*item["origin"]), _unit(item["axis"])
    if item["kind"] == "seat":
        for face in shape.Faces:
            if not model.is_planar(face):
                continue
            normal = _unit(V(*model.outward(face)))
            if _angle(normal, axis) > TOL_DEG:
                continue
            if face.distToShape(Part.Vertex(origin))[0] < 1e-3:
                return
        raise KernelError(f"{who}: the seat {item['name']!r} is not on a flat face of the "
                          f"part facing {list(item['axis'])}; it cannot be placed by it")
    for face in shape.Faces:
        surface = face.Surface
        if not isinstance(surface, Part.Cylinder):
            continue
        along = _unit(surface.Axis)
        if min(_angle(along, axis), _angle(along, axis * -1.0)) > TOL_DEG:
            continue
        if (origin - surface.Center).cross(along).Length < 1e-3:
            return
    raise KernelError(f"{who}: the axis {item['name']!r} is not the axis of a cylindrical "
                      f"face of the part; it cannot be placed by it")


def build(spec):
    """The solid of *spec* in the part's own frame, cached by its steps."""
    if isinstance(spec, dict) and spec.get("brep"):
        return _from_brep(spec)
    steps = spec.get("steps") if isinstance(spec, dict) else None
    if not steps:
        raise KernelError("place_part was given no solid to build: the "
                          "library resolves an entry into `spec` before the "
                          "kernel is called")
    key = json.dumps(steps, sort_keys=True)
    if key in _CACHE:
        return _CACHE[key].copy()
    shape = None
    for step in steps:
        tool = _tool(step)
        if shape is None:
            shape = tool
        else:
            shape = shape.fuse(tool) if step["op"] == "add" else shape.cut(tool)
    shape = need_solid(helpers.one_solid(shape), f"the solid of {spec.get('id')}")
    if len(shape.Solids) != 1 or not shape.isValid() or shape.Volume <= 0:
        raise KernelError(f"the solid built for {spec.get('id')} is not one "
                          f"valid solid")
    box, (ex, ey, ez, z0) = model.bbox(shape), _expected_box(steps)
    got = (box.XLength, box.YLength, box.ZLength, box.ZMin)
    if any(abs(a - b) > 1e-4 for a, b in zip(got, (ex, ey, ez, z0))):
        raise KernelError(
            f"the solid built for {spec.get('id')} spans "
            f"{got[0]:.4f} x {got[1]:.4f} x {got[2]:.4f} mm from z {got[3]:.4f}"
            f" where its steps make {ex:.4f} x {ey:.4f} x {ez:.4f} from z "
            f"{z0:.4f}: the kernel did not build what the entry says")
    _CACHE[key] = shape
    return shape.copy()


# ── mates ───────────────────────────────────────────────────────────────────

def parse_mates(text):
    """`interface=Body:selector; ...` as [(interface, body, selector)]."""
    if isinstance(text, (list, tuple)):
        text = "; ".join(str(t) for t in text)
    pieces, depth, quote, cur = [], 0, "", ""
    for ch in str(text or ""):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == ";" and depth == 0 and not quote:
            pieces.append(cur)
            cur = ""
        else:
            cur += ch
    pieces.append(cur)
    out = []
    for piece in (p.strip() for p in pieces):
        if not piece:
            continue
        if "=" not in piece or ":" not in piece.split("=", 1)[1]:
            raise KernelError(
                f"a mate is `interface=Body:selector`, e.g. `head_seat=Plate:"
                f"faces(normal=\"+z\", at=\"max z\"); shank=Plate:faces("
                f"kind=\"cylinder\", dia=3.4)`; got {piece!r}")
        interface, rest = piece.split("=", 1)
        body, selector = rest.split(":", 1)
        out.append((interface.strip(), body.strip(), selector.strip()))
    if not out:
        raise KernelError("place_part needs mates: at least a seat (a face "
                          "the part rests on) and an axis (a hole or a "
                          "cylinder it lines up with)")
    if len(out) > MAX_MATES:
        raise KernelError(f"{len(out)} mates; at most {MAX_MATES}")
    return out


def _unit(v):
    out = V(v[0], v[1], v[2]) if not isinstance(v, App.Vector) else V(v.x, v.y, v.z)
    if out.Length < 1e-12:
        raise KernelError("a direction of length 0")
    out.normalize()
    return out


def _target(body, selector, interface, kind):
    """The frame a mate goes against, in the world: (point, direction)."""
    obj = model.get_body(body)
    shape = model.shape_of(obj)
    who = f"the mate for {interface!r} ({body}:{selector})"
    sel = pick.resolve(shape, selector, "faces", obj, who)
    if len(sel) != 1:
        raise KernelError(
            f"{who} matched {len(sel)} faces of {body!r}, and a mate goes "
            f"against exactly one. {sel.describe()} Narrow the selector")
    face = sel.items()[0]
    if kind == "seat":
        if not model.is_planar(face):
            raise KernelError(f"{who}: a seat rests on a flat face, and this "
                              f"is not flat")
        return face.CenterOfMass, _unit(V(*model.outward(face)))
    surface = face.Surface
    if not isinstance(surface, Part.Cylinder):
        raise KernelError(f"{who}: an axis lines up with a cylindrical face "
                          f"(a hole, a pin), and this is a "
                          f"{type(surface).__name__.lower()}")
    return surface.Center, _unit(surface.Axis)


def _angle(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, a.dot(b)))))


def solve(spec, mates, spin_deg=0.0):
    """The placement (an `App.Placement`: part frame -> world) the mates fix.

    Raises with the reason when they fix it too little or too much."""
    by_name = {i["name"]: i for i in spec.get("interfaces") or []}
    if not by_name:
        raise KernelError(f"{spec.get('id')} has no interfaces to mate")
    seats, axes = [], []
    for interface, body, selector in mates:
        item = by_name.get(interface)
        if item is None:
            raise KernelError(
                f"{spec.get('id')} has no interface {interface!r}. Its "
                f"interfaces are {', '.join(sorted(by_name))}")
        if item["kind"] == "seat":
            seats.append((item, body, selector))
        elif item["kind"] in ("shaft", "bore"):
            axes.append((item, body, selector))
        else:
            raise KernelError(f"{interface!r} is a {item['kind']}, which a "
                              f"mate cannot place yet (seat, shaft and bore "
                              f"can)")
    if len(seats) > 1:
        raise KernelError(
            f"over-constrained: {len(seats)} seat mates "
            f"({', '.join(s[0]['name'] for s in seats)}). A part rests on one "
            f"face; give one seat")
    if len(axes) > 1:
        raise KernelError(
            f"over-constrained: {len(axes)} axis mates "
            f"({', '.join(a[0]['name'] for a in axes)}). A part has one axis "
            f"to line up; give one")
    if not seats:
        raise KernelError(
            "under-constrained: the axis is lined up but nothing says how far "
            "along it the part goes, or which way round. Add a seat mate: "
            "the face the part rests on")
    if not axes:
        raise KernelError(
            "under-constrained: the seat fixes the direction and the depth "
            "but not where on the face the part is. Add an axis mate: the "
            "hole or cylinder it lines up with")
    (seat, sbody, ssel), (axis, abody, asel) = seats[0], axes[0]
    a_s, a_x = _unit(seat["axis"]), _unit(axis["axis"])
    if abs(a_s.dot(a_x)) < math.cos(math.radians(TOL_DEG)):
        raise KernelError(
            f"{seat['name']!r} and {axis['name']!r} are not parallel in the "
            f"part ({_angle(a_s, a_x):.1f} deg between them), which this "
            f"placement cannot solve yet")
    p_seat, n_t = _target(sbody, ssel, seat["name"], "seat")
    q_axis, e_t = _target(abody, asel, axis["name"], "axis")
    # the seat looks out of the part and the face looks out of its body, so
    # the two normals are opposite once the part rests on it
    turn = App.Rotation(a_s, n_t * -1.0)
    off = _angle(e_t if e_t.dot(n_t) >= 0 else e_t * -1.0, n_t)
    if off > TOL_DEG:
        raise KernelError(
            f"over-constrained: the axis of {abody}:{asel} is {off:.1f} deg "
            f"off the normal of the face {sbody}:{ssel}. The part's axis is "
            f"square to its seat, so it cannot rest flat on that face and "
            f"also line up with that axis")
    if abs(float(spin_deg)) > 1e-12:
        turn = App.Rotation(n_t, float(spin_deg)).multiply(turn)
    o_s, o_x = V(*seat["origin"]), V(*axis["origin"])
    on_axis = turn.multVec(o_x)
    on_seat = turn.multVec(o_s)
    along = e_t.dot(n_t)
    # where on the axis the seat's plane cuts it
    t = n_t.dot(p_seat - q_axis - on_seat + on_axis) / along
    shift = (q_axis + e_t * t) - on_axis
    return App.Placement(shift, turn)


# ── place_part ──────────────────────────────────────────────────────────────

def stamp_library(obj, spec):
    """Mark *obj* as built from the library entry *spec*. When the entry
    states the density its source computes masses at, the body takes it as
    its material with that source, so its mass counts (a library screw had
    none, and every mass, balance and torque item of an exp5 arm with
    screws read INCOMPLETE). A body that already has a material keeps it.

    The stamp carries the entry's KIND (PART_KINDS.md: a fastener is
    `hardware`; a servo, board, bearing, cell or connector is `bought`; the
    entry may say otherwise), and the body gets the same kind as a stamp of
    its own, with the library part's size so a later change to it can be told
    (`kinds.drift`) and the maker's mass when the entry states one."""
    kind = spec.get("kind") or kinds.for_category(spec.get("category"))
    model.stamp(obj, "library", {"id": spec.get("id"), "category": spec.get("category"),
                                 "kind": kind})
    density = spec.get("density") or {}
    if density.get("g_cm3") and not model.stamp_of(obj, "material"):
        model.stamp(obj, "material", {"name": f"{spec.get('id')} (library)",
                                      "key": "library",
                                      "density_g_cm3": float(density["g_cm3"]),
                                      "source": density.get("source")})
    kinds.set_kind(obj, kind, stands_for=spec.get("id"), revision=spec.get("revision"),
                   ref=reference_of(spec),
                   mass_g=(spec.get("mass") or {}).get("g"),
                   mass_source=(spec.get("mass") or {}).get("source"))


def reference_of(spec):
    """The library part's own size and volume (`kinds.reference`), or None when
    its solid cannot be built from *spec*."""
    try:
        shape = build(spec)
        box = model.bbox(shape)
        return kinds.reference((box.XLength, box.YLength, box.ZLength), shape.Volume)
    except Exception:
        return None


def place_part(part_id, revision, result_name, mates, role="reference",
               length_mm=None, spin_deg=0.0, spec=None):
    """Put a library part in the design, positioned by its mates.

    *spec* is the entry resolved into numbers by the library (Intuition CAD's side,
    where the id and the revision are checked). The part is a `reference`
    (for fit; not exported) or a `component` (a part of the product, exported
    and counted). Refused, and nothing changes, when the mates do not fix the
    placement."""
    if role not in ROLES:
        raise KernelError(f"role is reference or component, not {role!r}")
    if not isinstance(spec, dict) or spec.get("id") != part_id:
        raise KernelError(f"place_part has no numbers for {part_id!r}: they "
                          f"come from the parts library")
    if not isinstance(result_name, str) or not result_name.strip():
        raise KernelError("place_part needs result_name: the placed body's name")
    if model.find_body(result_name) is not None:
        raise KernelError(f"a body named {result_name!r} already exists. "
                          f"Pick a name of its own for the placed part")
    parsed = parse_mates(mates)
    placement = solve(spec, parsed, spin_deg)
    shape = build(spec)
    volume = shape.Volume
    # A component is published in the design's coordinates, so its own frame
    # is carried by its geometry, not its placement: compose onto that.
    shape.Placement = placement.multiply(shape.Placement)
    if abs(shape.Volume - volume) > 1e-9 * volume:
        raise KernelError("the placed part does not weigh what it did")
    # the outcome, measured: every mated frame lies where its mate says
    by_name = {i["name"]: i for i in spec["interfaces"]}
    for interface, body, selector in parsed:
        item = by_name[interface]
        origin = placement.multVec(V(*item["origin"]))
        axis = placement.Rotation.multVec(_unit(item["axis"]))
        if item["kind"] == "seat":
            point, n_t = _target(body, selector, interface, "seat")
            if abs(n_t.dot(origin - point)) > TOL_MM or _angle(axis, n_t * -1.0) > TOL_DEG:
                raise KernelError(f"the placed {interface!r} does not lie on "
                                  f"{body}:{selector}: the mates were not met")
        else:
            point, e_t = _target(body, selector, interface, "axis")
            miss = (origin - point).cross(e_t).Length
            if miss > TOL_MM or min(_angle(axis, e_t), _angle(axis, e_t * -1.0)) > TOL_DEG:
                raise KernelError(f"the placed {interface!r} is not on the "
                                  f"axis of {body}:{selector}: the mates "
                                  f"were not met")
    box = model.bbox(shape)
    print(f"place_part {result_name}: {spec['name']} ({role}), "
          f"x {box.XMin:.2f}..{box.XMax:.2f} y {box.YMin:.2f}..{box.YMax:.2f}"
          f" z {box.ZMin:.2f}..{box.ZMax:.2f} mm")
    obj = model.add_body(result_name, shape)
    model.stamp(obj, STAMP, {
        "id": spec["id"], "revision": spec["revision"], "role": role,
        "length_mm": spec.get("length_mm"), "interfaces": spec["interfaces"],
        "mates": [{"interface": i, "body": b, "selector": s}
                  for i, b, s in parsed]})
    stamp_library(obj, spec)
    model.log("PlaceFeature", base="Place", body=result_name,
              part=spec["id"], role=role)
    return obj


def placed(obj):
    """The record a placed part carries, or None for any other body."""
    record = model.stamp_of(obj, STAMP)
    return record if isinstance(record, dict) else None


def is_reference(obj):
    record = placed(obj)
    return bool(record and record.get("role") == "reference")
