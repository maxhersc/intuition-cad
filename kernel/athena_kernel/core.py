"""The general core operations (FRONTIER.md 6.7, MAX-26).

A profile drawn on any plane or planar face, then extruded, revolved or
lofted; a hole of any kind on any face; mirror, move, split, pattern along a
path, offset, thicken, draft, text on a face. None of them knows what is
being made: a bracket, a mug, a bottle and a gear tooth are all a profile
and an operation.

THE SKETCH PLANE IS A FRAME. Every operation that draws takes the same three
words for where: a `plane` (xy, xz or yz), an `offset_mm` along its normal,
and optionally `on_face`, a selector that picks ONE planar face of a body
(`face_body`, default the body being changed). The profile's coordinates are
(u, v) in that frame:

    xy  u = X, v = Y, normal +Z        yz  u = Y, v = Z, normal +X
    xz  u = X, v = Z, normal -Y        (xz is seen from the front)
    a face: u is the world X axis projected onto the face (the world Y axis
    when the face is square to X), v = normal x u. The origin is the point of
    the face's plane nearest the world origin, so a coordinate on a face
    keeps reading as its world coordinate wherever that is.

EVERY OPERATION CHECKS ITS OWN OUTCOME AND RAISES (the rule of `ops.py`): the
volume it built against the arithmetic of its inputs, a join that is one
piece, a cut that removed something. A raise leaves the document unchanged.
"""
import math

import Part

from . import helpers, model, pick
from .helpers import V, need_solid
from .model import KernelError

#: (u axis, v axis) of the three named planes. Right-handed, so the normal is
#: u x v: xy +Z, yz +X, xz -Y.
_NAMED = {"xy": (V(1, 0, 0), V(0, 1, 0)),
          "xz": (V(1, 0, 0), V(0, 0, 1)),
          "yz": (V(0, 1, 0), V(0, 0, 1))}

#: A tool is never longer than this many times the part it works on, and a
#: "through" tool is this many times its diagonal.
THROUGH = 4.0


# ── the frame ───────────────────────────────────────────────────────────────

class Frame:
    """A plane with an origin and two axes; its normal is u x v."""

    def __init__(self, origin, u, v, text):
        self.origin, self.u, self.v = origin, u, v
        self.n = u.cross(v)
        self.text = text

    def to3d(self, a, b):
        return self.origin + self.u * a + self.v * b

    def to2d(self, p):
        d = p - self.origin
        return d.dot(self.u), d.dot(self.v)

    def local(self, vector):
        """A direction in 3-D as (u, v, normal) components."""
        return vector.dot(self.u), vector.dot(self.v), vector.dot(self.n)


def _unit(vec):
    out = V(vec.x, vec.y, vec.z)
    out.normalize()
    return out


def face_frame(face, text):
    """The Frame of a planar *face*: normal out of its body."""
    if not model.is_planar(face):
        raise KernelError(
            f"{text} is not flat, so nothing can be drawn on it. Pick a "
            f"planar face (faces(kind=\"plane\", ...)), or draw on a named "
            f"plane with an offset")
    n = _unit(V(*model.outward(face)))
    ref = V(1, 0, 0) if abs(n.x) < 0.9 else V(0, 1, 0)
    u = _unit(ref - n * ref.dot(n))
    v = n.cross(u)
    origin = n * n.dot(face.CenterOfMass)
    return Frame(origin, u, v, text)


def frame_of(plane="xy", offset_mm=0.0, on_face=None, face_body=None,
             default_body=None, who="the profile"):
    """The Frame a profile is drawn in: a face of a body, or a named plane."""
    offset = float(offset_mm or 0.0)
    if on_face:
        name = face_body or default_body
        if not name:
            raise KernelError(
                f"{who}: on_face picks a face of a body — say which body "
                f"with face_body")
        obj = model.get_body(name)
        shape = model.shape_of(obj)
        sel = pick.resolve(shape, on_face, "faces", obj, "on_face")
        if len(sel) != 1:
            raise KernelError(
                f"{who}: on_face {on_face!r} matched {len(sel)} faces of "
                f"{name!r}, and a profile is drawn on exactly one. "
                f"{sel.describe()} Narrow the selector (add normal=, at= or "
                f"nearest=)")
        frame = face_frame(sel.items()[0], f"the face {on_face!r} of {name!r}")
    else:
        if plane not in _NAMED:
            raise KernelError(f"plane is xy, xz or yz, not {plane!r}")
        u, v = _NAMED[plane]
        frame = Frame(V(0, 0, 0), u, v, f"the {plane} plane")
    if offset:
        frame.origin = frame.origin + frame.n * offset
        frame.text += f" moved {offset:g} mm along its normal"
    return frame


# ── the profile ─────────────────────────────────────────────────────────────

_SHAPES = ("outline", "circle", "rect", "slot", "ellipse", "spline")

#: which of the profile's size arguments each shape reads
_USES = {"outline": ("outline_mm", "corner_r_mm"),
         "spline": ("outline_mm",),
         "circle": ("dia_mm",),
         "rect": ("length_mm", "width_mm", "corner_r_mm"),
         "slot": ("length_mm", "width_mm"),
         "ellipse": ("length_mm", "width_mm")}


def profile_face(frame, shape, center_u_mm=0.0, center_v_mm=0.0,
                 outline_mm=None, dia_mm=None, length_mm=None,
                 width_mm=None, corner_r_mm=0.0, who="the profile"):
    """A flat face in *frame*, from one of the profile shapes."""
    if shape not in _SHAPES:
        raise KernelError(f"{who}: shape is one of {', '.join(_SHAPES)}, "
                          f"not {shape!r}")
    given = {"outline_mm": outline_mm, "dia_mm": dia_mm,
             "length_mm": length_mm, "width_mm": width_mm,
             "corner_r_mm": corner_r_mm or None}
    for key, value in given.items():
        if value is not None and key not in _USES[shape]:
            raise KernelError(
                f"{who}: a {shape} profile does not take {key}; it takes "
                f"{', '.join(_USES[shape])}. Leave {key} out or change the "
                f"shape")
    for key in _USES[shape]:
        if key != "corner_r_mm" and given[key] is None:
            raise KernelError(f"{who}: a {shape} profile needs {key}")
    cu, cv = float(center_u_mm or 0.0), float(center_v_mm or 0.0)
    if shape in ("outline", "spline") and (cu or cv):
        raise KernelError(
            f"{who}: an {shape} is drawn at its own points; leave the "
            f"centre out and put the offset in the points")
    for key in ("dia_mm", "length_mm", "width_mm"):
        if given[key] is not None and float(given[key]) <= 0:
            raise KernelError(f"{who}: {key} must be more than 0, got "
                              f"{given[key]}")
    corner = float(corner_r_mm or 0.0)
    if corner < 0:
        raise KernelError(f"{who}: corner_r_mm cannot be negative")

    def at(a, b):
        return frame.to3d(cu + a, cv + b)

    if shape == "circle":
        wire = Part.Wire([Part.makeCircle(float(dia_mm) / 2.0, at(0, 0),
                                          frame.n)])
    elif shape in ("rect", "slot"):
        hl, hw = float(length_mm) / 2.0, float(width_mm) / 2.0
        if shape == "rect":
            pts = [(-hl, -hw, 0.0), (hl, -hw, 0.0), (hl, hw, 0.0),
                   (-hl, hw, 0.0)]
            if corner:
                pts = helpers.round_loop([p[:2] for p in pts], corner, who)
        else:
            if hl < hw - 1e-9:
                raise KernelError(
                    f"{who}: a slot is longer than it is wide; length_mm "
                    f"{length_mm} is under width_mm {width_mm}. Swap them, "
                    f"or use a circle")
            if abs(hl - hw) < 1e-9:
                wire = Part.Wire([Part.makeCircle(hw, at(0, 0), frame.n)])
                pts = None
            else:
                a = hl - hw
                # the end caps bow outward: along +v on the right edge, left
                # of travel is -u, so that bulge is written negative
                pts = [(-a, -hw, 0.0), (a, -hw, -hw), (a, hw, 0.0),
                       (-a, hw, -hw)]
        if pts is not None:
            wire = helpers.outline_wire(pts, at, who)
    elif shape == "ellipse":
        a, b = float(length_mm) / 2.0, float(width_mm) / 2.0
        if abs(a - b) < 1e-9:
            wire = Part.Wire([Part.makeCircle(a, at(0, 0), frame.n)])
        elif a > b:
            wire = Part.Wire([Part.Ellipse(at(a, 0), at(0, b),
                                           at(0, 0)).toShape()])
        else:
            wire = Part.Wire([Part.Ellipse(at(0, b), at(-a, 0),
                                           at(0, 0)).toShape()])
    elif shape == "outline":
        pts = helpers.points(outline_mm, who)
        if corner:
            pts = helpers.round_loop(pts, corner, who)
        wire = helpers.outline_wire(pts, frame.to3d, who)
    else:                                                   # spline
        pts = helpers.points(outline_mm, who)
        if len(pts) < 3:
            raise KernelError(f"{who}: a spline outline needs at least 3 "
                              f"points, got {len(pts)}")
        if any(len(p) > 2 and p[2] for p in pts):
            raise KernelError(f"{who}: a spline has no bulges; the curve "
                              f"passes through the points as given")
        curve = Part.BSplineCurve()
        curve.interpolate([frame.to3d(p[0], p[1]) for p in pts],
                          PeriodicFlag=True)
        wire = Part.Wire([curve.toShape()])
    if not wire.isClosed():
        raise KernelError(f"{who}: the profile does not close")
    face = Part.Face(wire)
    if face.Area < 1e-6 or not face.isValid():
        raise KernelError(f"{who}: the profile encloses no area")
    return face


# ── applying a tool to a body ───────────────────────────────────────────────

def merge(body_name, tool, operation, what, entity, expected=None, **data):
    """Make *tool* (a solid) a new body, or join it to / cut it from
    *body_name*, and check that it did what *operation* says.

    *expected* is the tool's own volume by arithmetic; a new body that
    weighs another number is refused, because the kernel built something
    other than what was drawn."""
    if operation not in ("new", "join", "cut"):
        raise KernelError(f"operation is new, join or cut, not {operation!r}")
    tool = need_solid(tool, what)
    if tool.Volume < 0:
        tool.reverse()
    vol = abs(tool.Volume)
    if expected is not None and abs(vol - expected) > 0.01 * expected + 1e-6:
        raise KernelError(
            f"{what} came out {vol:.1f} mm3 where its profile and length "
            f"make {expected:.1f}: the kernel did not build what was drawn")
    box = model.bbox(tool)
    span = (f"x {box.XMin:.1f}..{box.XMax:.1f} y {box.YMin:.1f}..{box.YMax:.1f}"
            f" z {box.ZMin:.1f}..{box.ZMax:.1f} mm")
    existing = model.find_body(body_name)
    if operation == "new":
        if existing is not None:
            raise KernelError(
                f"a body named {body_name!r} already exists: {what} as a "
                f"new body needs a name of its own, or use operation join "
                f"or cut on that body")
        print(f"{what} {body_name}: volume {vol:.1f} mm3, {span}")
        model.add_body(body_name, tool)
        model.log(entity, body=body_name, operation="new", **data)
        return tool
    if existing is None:
        raise KernelError(
            f"no body named {body_name!r} to {operation} {what} into. The "
            f"design holds {model.body_names()}")
    base = model.shape_of(existing)
    before = base.Volume
    result = need_solid(helpers.one_solid(
        base.fuse(tool) if operation == "join" else base.cut(tool)),
        f"the {operation}")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the {operation} left {body_name!r} in {len(result.Solids)} "
            f"pieces: " + (f"{what} does not touch it. Start it on or in "
                           f"the body" if operation == "join" else
                           f"{what} cuts it in two"))
    if operation == "join":
        if result.Volume < before + 1e-6:
            raise KernelError(
                f"the join added nothing: {what} lies wholly inside "
                f"{body_name!r} already ({span})")
    else:
        removed = before - result.Volume
        if removed < max(0.01, 1e-4 * vol):
            raise KernelError(
                f"{what} removed {removed:.2f} mm3 from {body_name!r}: it "
                f"does not pass through it ({span})")
    print(f"{operation} {what}: {body_name} volume {before:.1f} -> "
          f"{result.Volume:.1f} mm3")
    model.set_shape(existing, result)
    model.log("JoinFeature" if operation == "join" else "CutFeature",
              base=entity.replace("Feature", ""), body=body_name, **data)
    return result


def _target_diagonal(body_name):
    obj = model.find_body(body_name)
    if obj is None:
        return 1000.0
    return model.bbox(model.shape_of(obj)).DiagonalLength


# ── extrude a profile ───────────────────────────────────────────────────────

def extrude_profile(body_name, shape="rect", plane="xy", offset_mm=0.0,
                    on_face=None, face_body=None, center_u_mm=0.0,
                    center_v_mm=0.0, outline_mm=None, dia_mm=None,
                    length_mm=None, width_mm=None, corner_r_mm=0.0,
                    distance_mm=None, through="no", direction=None,
                    operation="new"):
    """Draw a profile on any plane or planar face and push it along the
    normal: a new body, a join or a cut."""
    if through not in ("no", "yes"):
        raise KernelError(f"through is yes or no, not {through!r}")
    if direction not in (None, "normal", "reverse", "symmetric"):
        raise KernelError(f"direction is normal, reverse or symmetric, not "
                          f"{direction!r}")
    if through == "yes" and distance_mm is not None:
        raise KernelError("give distance_mm or through=yes, not both")
    if through == "no" and distance_mm is None:
        raise KernelError("give distance_mm, or through=yes for a cut all "
                          "the way through")
    if through == "yes" and operation != "cut":
        raise KernelError("through=yes is for a cut; a join or a new body "
                          "needs a distance_mm")
    if distance_mm is not None and float(distance_mm) <= 0:
        raise KernelError(f"distance_mm must be more than 0, got "
                          f"{distance_mm}; use direction=reverse to go the "
                          f"other way")
    frame = frame_of(plane, offset_mm, on_face, face_body,
                     None if operation == "new" else body_name, "extrude_profile")
    face = profile_face(frame, shape, center_u_mm, center_v_mm, outline_mm,
                        dia_mm, length_mm, width_mm, corner_r_mm,
                        "extrude_profile")
    if direction is None:
        # a cut on a face goes into the body; everything else goes out
        direction = "reverse" if (on_face and operation == "cut") else "normal"
    dist = (THROUGH * max(_target_diagonal(body_name), 1.0)
            if through == "yes" else float(distance_mm))
    lead = {"normal": 0.0, "reverse": -dist, "symmetric": -dist / 2.0}[direction]
    moved = face.copy()
    moved.translate(frame.n * lead)
    solid = moved.extrude(frame.n * dist)
    expected = None if through == "yes" else face.Area * dist
    print(f"extrude_profile: a {shape} of {face.Area:.1f} mm2 on "
          f"{frame.text}, {'through' if through == 'yes' else f'{dist:g} mm'}"
          f" {direction}")
    merge(body_name, solid, operation, "the extrusion", "ExtrudeFeature",
          expected, via="extrude_profile")


# ── revolve a profile ───────────────────────────────────────────────────────

def _axis_points(value):
    """The axis as two (u, v) points: `u1,v1,u2,v2`, or `u,v; u,v`."""
    if isinstance(value, str) and ";" in value:
        pts = helpers.points(value, "revolve_section axis_mm")
    else:
        try:
            nums = [float(n) for n in (value.split(",") if isinstance(value, str)
                                       else value)]
        except (TypeError, ValueError):
            raise KernelError("axis_mm is four numbers, u1,v1,u2,v2") from None
        pts = [tuple(nums[0:2]), tuple(nums[2:4])] if len(nums) == 4 else nums
    if len(pts) != 2 or any(not isinstance(p, tuple) or len(p) != 2
                            for p in pts):
        raise KernelError(
            "axis_mm is the two points of the axis in the plane, u1,v1,u2,v2"
            f" (four numbers); {len(pts)} values were given")
    return pts


def revolve_section(body_name, axis_mm, shape="outline", plane="xz",
                    offset_mm=0.0, on_face=None, face_body=None,
                    center_u_mm=0.0, center_v_mm=0.0, outline_mm=None,
                    dia_mm=None, length_mm=None, width_mm=None,
                    corner_r_mm=0.0, angle_deg=360.0, operation="new"):
    """Draw a profile on any plane or face and turn it about a line in that
    plane (`axis_mm`: two (u, v) points)."""
    pts = _axis_points(axis_mm)
    angle = float(angle_deg)
    if not 0 < angle <= 360:
        raise KernelError(f"angle_deg {angle_deg} must be over 0 and at "
                          f"most 360")
    if math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]) < 1e-9:
        raise KernelError("the two axis points are the same point")
    frame = frame_of(plane, offset_mm, on_face, face_body,
                     None if operation == "new" else body_name, "revolve_section")
    face = profile_face(frame, shape, center_u_mm, center_v_mm, outline_mm,
                        dia_mm, length_mm, width_mm, corner_r_mm,
                        "revolve_section")
    p0, p1 = frame.to3d(*pts[0]), frame.to3d(*pts[1])
    axis = _unit(p1 - p0)
    # the distance of a point from the axis, signed by the side it is on
    def side(p):
        d = p - p0
        return frame.n.dot(axis.cross(d))
    samples = [side(p) for w in face.Wires for p in w.discretize(64)]
    lo, hi = min(samples), max(samples)
    if lo < -1e-6 and hi > 1e-6:
        raise KernelError(
            f"the profile crosses the axis (it reaches {lo:.2f} mm on one "
            f"side and {hi:.2f} on the other), so the solid would pass "
            f"through itself. Keep the whole profile on one side of the "
            f"axis, or draw only the half")
    centroid = face.CenterOfMass
    radius = abs(side(centroid))
    if radius < 1e-9:
        raise KernelError("the profile's centre lies on the axis")
    expected = face.Area * radius * math.radians(angle)
    solid = face.revolve(p0, axis, angle)
    print(f"revolve_section: a {shape} of {face.Area:.1f} mm2 on "
          f"{frame.text}, {radius:.1f} mm from the axis, {angle:g} deg")
    merge(body_name, solid, operation, "the revolve", "RevolveFeature",
          expected, via="revolve_section")


# ── loft between sections ───────────────────────────────────────────────────

def _each(values, n, name, default):
    if values is None:
        return [default] * n
    out = [float(v) for v in (values if not isinstance(values, str)
                              else values.split(",") if values.strip() else [])]
    if len(out) != n:
        raise KernelError(f"loft_sections: {name} has {len(out)} values and "
                          f"there are {n} sections; give one for each")
    return out


def loft_sections(body_name, distances_mm, sizes_mm, section="circle",
                  widths_mm=None, centers_u_mm=None,
                  centers_v_mm=None, ruled="no", plane="xy", offset_mm=0.0,
                  on_face=None, face_body=None, operation="new"):
    """A solid through sections at distances along the normal of a plane or
    face: circles (`sizes_mm` = diameters) or rectangles (`sizes_mm` =
    lengths along u, `widths_mm` = along v), each centred on (u, v)."""
    if isinstance(distances_mm, str):
        distances_mm = [d for d in distances_mm.split(",") if d.strip()]
    if distances_mm is None or len(distances_mm) < 2:
        raise KernelError("a loft needs at least two sections: give "
                          "distances_mm with a value for each, e.g. 0,40")
    dist = [float(d) for d in distances_mm]
    n = len(dist)
    if any(b <= a for a, b in zip(dist, dist[1:])):
        raise KernelError(f"distances_mm must increase from one section to "
                          f"the next, got {dist}")
    if section not in ("circle", "rect"):
        raise KernelError(f"section is circle or rect, not {section!r}")
    if ruled not in ("no", "yes"):
        raise KernelError(f"ruled is yes or no, not {ruled!r}")
    sizes = _each(sizes_mm, n, "sizes_mm", None) if sizes_mm is not None else None
    if sizes is None:
        raise KernelError("loft_sections needs sizes_mm: a diameter (circle) "
                          "or a length (rect) for each section")
    if section == "circle" and widths_mm is not None:
        raise KernelError("a circle section is one diameter: leave out "
                          "widths_mm")
    if section == "rect" and widths_mm is None:
        raise KernelError("a rect section needs widths_mm as well as "
                          "sizes_mm")
    widths = _each(widths_mm, n, "widths_mm", None) if section == "rect" else None
    cus = _each(centers_u_mm, n, "centers_u_mm", 0.0)
    cvs = _each(centers_v_mm, n, "centers_v_mm", 0.0)
    frame = frame_of(plane, offset_mm, on_face, face_body,
                     None if operation == "new" else body_name, "loft_sections")
    wires, areas = [], []
    for i in range(n):
        f = Frame(frame.origin + frame.n * dist[i], frame.u, frame.v, "")
        face = profile_face(
            f, section, cus[i], cvs[i], None,
            sizes[i] if section == "circle" else None,
            sizes[i] if section == "rect" else None,
            widths[i] if section == "rect" else None, 0.0,
            f"loft_sections section {i + 1}")
        wires.append(face.OuterWire)
        areas.append(face.Area)
    try:
        solid = Part.makeLoft(wires, True, ruled == "yes")
    except Exception as exc:
        raise KernelError(f"the kernel could not loft these sections: "
                          f"{exc}") from None
    rise = dist[-1] - dist[0]
    # whatever the blend, the solid lies between the thinnest and the widest
    # section carried the whole way, with a little for a smooth blend
    lo, hi = min(areas) * rise, max(areas) * rise
    vol = abs(solid.Volume)
    if not (0.97 * lo <= vol <= 1.03 * hi):
        raise KernelError(
            f"the loft weighs {vol:.1f} mm3, outside {lo:.1f}..{hi:.1f}, the "
            f"most any blend of these sections {rise:g} mm apart can weigh: "
            f"the kernel twisted or flipped it. Check the sections run the "
            f"same way round")
    zs = [frame.local(v.Point)[2] for v in solid.Vertexes]
    if abs((max(zs) - min(zs)) - rise) > 0.05:
        raise KernelError(
            f"the loft is {max(zs) - min(zs):.2f} mm long along the normal "
            f"and the sections are {rise:g} mm apart")
    print(f"loft_sections: {n} {section} sections over {rise:g} mm on "
          f"{frame.text}")
    merge(body_name, solid, operation, "the loft", "LoftFeature", None,
          via="loft_sections")
