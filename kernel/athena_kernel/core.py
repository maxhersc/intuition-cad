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

import FreeCAD as App
import Part

from . import helpers, kinds, model, opcache, pick, surface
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
        if len(tool.Solids) != 1:
            raise KernelError(
                f"{what} is {len(tool.Solids)} separate pieces, and a body "
                f"is one. Make it one piece, or build the pieces as bodies "
                f"of their own")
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


# ── holes ───────────────────────────────────────────────────────────────────

#: Tap-drill diameters for ISO coarse threads, mm. A `tapped` hole is drilled
#: at this size and recorded with its thread; the helix itself is not modelled
#: (a printed or machined thread is cut by the process, not drawn).
TAP_DRILL = {"M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2,
             "M6": 5.0, "M8": 6.8, "M10": 8.5, "M12": 10.2}

#: A lead-in the tool starts this far outside the face, so the cut never
#: begins on the face's own plane.
LEAD_MM = 0.5


def _list(value, name):
    if value is None:
        return None
    if isinstance(value, str):
        value = [v for v in value.split(",") if v.strip()]
    try:
        return [float(v) for v in value]
    except (TypeError, ValueError):
        raise KernelError(f"{name} is a list of numbers") from None


def _hole_tool(frame, centre, profile):
    """A solid of revolution about the hole's axis. *profile* is (r, s)
    points, s measured INTO the body from the face."""
    base = frame.to3d(*centre)
    axis = frame.n * -1.0
    pts = [base + frame.u * r + axis * s for r, s in profile]
    wire = Part.makePolygon(pts + [pts[0]])
    return Part.Face(wire).revolve(base, axis, 360)


def drill(body_name, on_face, centers_u_mm, centers_v_mm, dia_mm=None,
          depth_mm=None, kind="simple", cbore_dia_mm=None,
          cbore_depth_mm=None, csk_dia_mm=None, csk_angle_deg=90.0,
          thread=None):
    """Holes into a planar face: simple, counterbored, countersunk or tapped,
    blind (`depth_mm`) or through (no depth)."""
    if kind not in ("simple", "counterbore", "countersink", "tapped"):
        raise KernelError(f"kind is simple, counterbore, countersink or "
                          f"tapped, not {kind!r}")
    us, vs = _list(centers_u_mm, "centers_u_mm"), _list(centers_v_mm,
                                                        "centers_v_mm")
    if not us or len(us) != len(vs):
        raise KernelError("give one position for each hole: centers_u_mm "
                          "and centers_v_mm, the same number of values in "
                          "each")
    if len(us) > 64:
        raise KernelError(f"{len(us)} holes in one step; at most 64")
    if kind == "tapped":
        if thread not in TAP_DRILL:
            raise KernelError(
                f"a tapped hole names its thread: one of "
                f"{', '.join(TAP_DRILL)}; got {thread!r}")
        if dia_mm is not None:
            raise KernelError("a tapped hole is drilled at the thread's tap "
                              "size: give thread, not dia_mm")
        dia = TAP_DRILL[thread]
    else:
        if thread is not None:
            raise KernelError("thread is for kind tapped")
        if dia_mm is None:
            raise KernelError("a hole needs dia_mm")
        dia = float(dia_mm)
    if dia <= 0:
        raise KernelError(f"dia_mm must be more than 0, got {dia_mm}")
    for key, want in (("cbore_dia_mm", "counterbore"),
                      ("cbore_depth_mm", "counterbore"),
                      ("csk_dia_mm", "countersink")):
        if locals()[key] is not None and kind != want:
            raise KernelError(f"{key} is for kind {want}")
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    sel = pick.resolve(shape, on_face, "faces", obj, "on_face")
    if len(sel) != 1:
        raise KernelError(
            f"on_face {on_face!r} matched {len(sel)} faces of "
            f"{body_name!r}; holes go into exactly one. {sel.describe()}")
    face = sel.items()[0]
    frame = face_frame(face, f"the face {on_face!r} of {body_name!r}")
    along = [frame.n.dot(v.Point) for v in shape.Vertexes]
    top = frame.n.dot(face.CenterOfMass)
    thickness = top - min(along)
    through = depth_mm is None
    depth = thickness + LEAD_MM if through else float(depth_mm)
    if depth <= 0:
        raise KernelError(f"depth_mm must be more than 0, got {depth_mm}")
    r = dia / 2.0
    e = LEAD_MM
    if kind == "counterbore":
        if cbore_dia_mm is None or cbore_depth_mm is None:
            raise KernelError("a counterbore needs cbore_dia_mm and "
                              "cbore_depth_mm")
        rc, cd = float(cbore_dia_mm) / 2.0, float(cbore_depth_mm)
        if rc <= r:
            raise KernelError(f"the counterbore (Ø{cbore_dia_mm}) must be "
                              f"wider than the hole (Ø{dia:g})")
        if cd <= 0 or (not through and cd >= depth):
            raise KernelError(
                f"cbore_depth_mm {cbore_depth_mm} must be over 0 and less "
                f"than the hole's depth {depth_mm}")
        profile = [(0, -e), (rc, -e), (rc, cd), (r, cd), (r, depth), (0, depth)]
        widest = rc
    elif kind == "countersink":
        if csk_dia_mm is None:
            raise KernelError("a countersink needs csk_dia_mm")
        rk = float(csk_dia_mm) / 2.0
        ang = float(csk_angle_deg)
        if rk <= r:
            raise KernelError(f"the countersink (Ø{csk_dia_mm}) must be "
                              f"wider than the hole (Ø{dia:g})")
        if not 20.0 <= ang <= 140.0:
            raise KernelError(f"csk_angle_deg {csk_angle_deg} is the full "
                              f"included angle of the cone, between 20 and "
                              f"140 (90 and 82 are the usual)")
        cs = (rk - r) / math.tan(math.radians(ang / 2.0))
        if not through and cs >= depth:
            raise KernelError(f"the countersink is {cs:.2f} mm deep and the "
                              f"hole only {depth:g}")
        profile = [(0, -e), (rk, -e), (rk, 0), (r, cs), (r, depth), (0, depth)]
        widest = rk
    else:
        profile = [(0, -e), (r, -e), (r, depth), (0, depth)]
        widest = r
    # every centre sits on the face with its widest part inside the edge, and
    # no two holes touch
    centres = list(zip(us, vs))
    for i, (cu, cv) in enumerate(centres):
        p = frame.to3d(cu, cv)
        if not face.isInside(p, 1e-6, True):
            raise KernelError(
                f"hole {i + 1} at ({cu:g}, {cv:g}) is not on the face. "
                f"Positions on a face are its world coordinates "
                f"(u = {frame.u.x:g},{frame.u.y:g},{frame.u.z:g}; v = "
                f"{frame.v.x:g},{frame.v.y:g},{frame.v.z:g})")
        gap = Part.Vertex(p).distToShape(
            Part.makeCompound(list(face.Edges)))[0]
        if gap < widest - 1e-6:
            raise KernelError(
                f"hole {i + 1} at ({cu:g}, {cv:g}) comes within "
                f"{gap:.2f} mm of the edge of the face and its widest part "
                f"is {widest:g} mm from its centre")
        for j in range(i):
            d = math.hypot(cu - centres[j][0], cv - centres[j][1])
            if d < 2.0 * widest - 1e-6:
                raise KernelError(
                    f"holes {j + 1} and {i + 1} are {d:.2f} mm apart and "
                    f"each reaches {widest:g} mm from its centre: they run "
                    f"into each other")
    before, genus_before = shape.Volume, model.genus(shape)
    result = shape
    removed_each = []
    for i, centre in enumerate(centres):
        tool = need_solid(_hole_tool(frame, centre, profile), "the hole tool")
        inside = result.common(tool).Volume
        lead = math.pi * (profile[1][0]) ** 2 * e
        solid_part = abs(tool.Volume) - lead
        if not through and inside < 0.98 * solid_part:
            raise KernelError(
                f"hole {i + 1} at ({centre[0]:g}, {centre[1]:g}) would "
                f"remove {inside:.1f} mm3 where {solid_part:.1f} mm3 of "
                f"material lies in its path: it is deeper than the body is "
                f"thick there, or meets a cavity. Make it shallower, or "
                f"leave depth_mm out for a through hole")
        cut = result.cut(tool)
        gone = result.Volume - cut.Volume
        if gone < max(0.01, 0.5 * inside) or gone < 1e-6:
            raise KernelError(
                f"hole {i + 1} at ({centre[0]:g}, {centre[1]:g}) removed "
                f"{gone:.2f} mm3: it does not cut {body_name!r}")
        removed_each.append(gone)
        result = need_solid(helpers.one_solid(cut), f"hole {i + 1}")
    if len(result.Solids) != 1:
        raise KernelError(f"the holes left {body_name!r} in "
                          f"{len(result.Solids)} pieces")
    genus_after = model.genus(result)
    if (through and isinstance(genus_before, int)
            and isinstance(genus_after, int)
            and genus_after != genus_before + len(centres)):
        raise KernelError(
            f"{len(centres)} through hole(s) should leave {body_name!r} "
            f"with {len(centres)} more holes through it ({genus_before} -> "
            f"{genus_before + len(centres)}), and it has {genus_after}: a "
            f"hole did not come out the far side. Give a depth_mm for a "
            f"blind hole instead")
    if (not through and isinstance(genus_before, int)
            and isinstance(genus_after, int)
            and genus_after != genus_before):
        raise KernelError(
            f"a blind hole broke through {body_name!r} "
            f"({genus_before} -> {genus_after} holes through it). Make the "
            f"depth less than the thickness there")
    print(f"drill {body_name}: {len(centres)} {kind} hole(s) Ø{dia:g}, "
          f"{'through' if through else f'{depth:g} mm deep'}, on "
          f"{frame.text}; volume {before:.1f} -> {result.Volume:.1f} mm3"
          + (f" (thread {thread}, tap size; the helix is not modelled)"
             if thread else ""))
    model.set_shape(obj, result)
    model.log("HoleFeature", base="Hole", body=body_name, kind=kind,
              count=len(centres), via="drill")


# ── mirror and move ─────────────────────────────────────────────────────────

def _com(shape):
    """The centre of mass of a shape that may be a compound of solids (the
    result of a boolean is one even when it holds a single solid)."""
    solids = shape.Solids or [shape]
    total = sum(abs(x.Volume) for x in solids)
    acc = V(0, 0, 0)
    for x in solids:
        acc = acc + x.CenterOfMass * abs(x.Volume)
    return acc * (1.0 / total)


def _reflect(frame, point):
    d = (point - frame.origin).dot(frame.n)
    return point - frame.n * (2.0 * d)


def mirror(body_name, plane="yz", offset_mm=0.0, on_face=None,
           face_body=None, operation="copy", result_name=None):
    """Reflect a body in a plane or a planar face: a mirrored copy under a
    new name, the body joined to its own reflection, or the body flipped."""
    if operation not in ("copy", "join", "replace"):
        raise KernelError(f"operation is copy, join or replace, not "
                          f"{operation!r}")
    if operation == "copy" and not result_name:
        raise KernelError("a mirrored copy needs result_name, the name of "
                          "the new body")
    if operation != "copy" and result_name:
        raise KernelError(f"result_name is for a copy; operation "
                          f"{operation} changes {body_name!r} itself")
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    frame = frame_of(plane, offset_mm, on_face, face_body, body_name,
                     "mirror")
    image = shape.mirror(frame.origin, frame.n)
    want = shape.Volume
    if abs(image.Volume - want) > 1e-6 * want + 1e-6 or not image.isValid():
        raise KernelError("the mirror image does not weigh what the body "
                          "does: the kernel did not reflect it")
    c0, c1 = _com(shape), _com(image)
    if (c1 - _reflect(frame, c0)).Length > 1e-3:
        raise KernelError("the mirror image is not where the reflection of "
                          "the body is")
    overlap = shape.common(image).Volume
    print(f"mirror {body_name} in {frame.text}: overlap with its image "
          f"{overlap:.2f} mm3")
    if operation == "copy":
        if overlap > 1e-3 * want:
            raise KernelError(
                f"the mirrored copy would overlap {body_name!r} by "
                f"{overlap:.1f} mm3: the plane passes through it. Mirror in "
                f"a plane beside the body, or use join")
        kinds.carry(obj, model.add_body(result_name, image))
        model.log("MirrorFeature", base="Mirror", body=result_name,
                  source=body_name, operation=operation)
        return
    if operation == "replace":
        model.set_shape(obj, image)
        model.log("MirrorFeature", base="Mirror", body=body_name,
                  operation=operation)
        return
    joined = need_solid(helpers.one_solid(shape.fuse(image)), "the join")
    if len(joined.Solids) != 1:
        raise KernelError(
            f"{body_name!r} and its reflection do not touch, so joining "
            f"them leaves two pieces. Mirror in a plane the body reaches "
            f"(a face of it, for the reflection to share)")
    if joined.Volume < want + 1e-3 * want:
        raise KernelError(
            f"{body_name!r} is already symmetric about that plane: its "
            f"reflection adds nothing")
    model.set_shape(obj, joined)
    model.log("MirrorFeature", base="Mirror", body=body_name,
              operation=operation)


def transform(body_name, dx_mm=0.0, dy_mm=0.0, dz_mm=0.0, rotate_deg=0.0,
              axis="z", about_x_mm=0.0, about_y_mm=0.0, about_z_mm=0.0,
              copy_as=None):
    """Turn a body about an axis (x, y or z through a point), THEN move it;
    or do that to a copy under a new name."""
    if axis not in ("x", "y", "z"):
        raise KernelError(f"axis is x, y or z, not {axis!r}")
    move = V(float(dx_mm), float(dy_mm), float(dz_mm))
    turn = float(rotate_deg)
    if abs(turn) < 1e-12 and move.Length < 1e-12:
        raise KernelError("this moves nothing: give a move (dx_mm, dy_mm, "
                          "dz_mm) or a rotation (rotate_deg)")
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    out = shape.copy()
    about = V(float(about_x_mm), float(about_y_mm), float(about_z_mm))
    if abs(turn) > 1e-12:
        out.rotate(about, {"x": V(1, 0, 0), "y": V(0, 1, 0),
                           "z": V(0, 0, 1)}[axis], turn)
    out.translate(move)
    if abs(out.Volume - shape.Volume) > 1e-6 * shape.Volume:
        raise KernelError("the moved body does not weigh what it did")
    # where its centre must now be, by arithmetic
    com = _com(shape)
    probe = V(com.x, com.y, com.z)
    probe = (probe - about)
    if abs(turn) > 1e-12:
        t = math.radians(turn)
        c, s = math.cos(t), math.sin(t)
        x, y, z = probe.x, probe.y, probe.z
        probe = {"z": V(c * x - s * y, s * x + c * y, z),
                 "x": V(x, c * y - s * z, s * y + c * z),
                 "y": V(c * x + s * z, y, -s * x + c * z)}[axis]
    want = probe + about + move
    if (_com(out) - want).Length > 1e-3:
        raise KernelError(f"the body's centre is at "
                          f"{_com(out)} and the move puts it at "
                          f"{want}")
    print(f"transform {body_name}: rotate {turn:g} deg about {axis} through "
          f"({about.x:g}, {about.y:g}, {about.z:g}), move "
          f"({move.x:g}, {move.y:g}, {move.z:g}) mm")
    if copy_as:
        if model.find_body(copy_as) is not None:
            raise KernelError(f"a body named {copy_as!r} already exists")
        if shape.common(out).Volume > 1e-3 * shape.Volume:
            raise KernelError(
                f"the copy would sit on {body_name!r}: it overlaps it by "
                f"{shape.common(out).Volume:.1f} mm3. Move it further, or "
                f"move the body itself (leave out copy_as)")
        kinds.carry(obj, model.add_body(copy_as, out))
        model.log("MoveFeature", base="Move", body=copy_as, source=body_name,
                  via="transform")
        return
    model.set_shape(obj, out)
    model.log("MoveFeature", base="Move", body=body_name, via="transform")


# ── split ───────────────────────────────────────────────────────────────────

def _half_space(frame, around, side, size):
    """A huge box on one side of the frame's plane, centred over *around*."""
    centre = around - frame.n * (around - frame.origin).dot(frame.n)
    corner = centre - frame.u * (size / 2.0) - frame.v * (size / 2.0)
    if side < 0:
        corner = corner - frame.n * size
    box = Part.makeBox(size, size, size)
    box.Placement = App.Placement(corner, App.Rotation(frame.u, frame.v,
                                                       frame.n, "ZXY"))
    return box


def split(body_name, plane="xy", offset_mm=0.0, on_face=None,
          face_body=None, keep="both", other_name=None):
    """Cut a body by a plane or a planar face's plane and keep the side the
    normal points to (`above`), the other (`below`), or both as two bodies."""
    if keep not in ("above", "below", "both"):
        raise KernelError(f"keep is above, below or both, not {keep!r}")
    if keep == "both" and not other_name:
        raise KernelError(
            "keep=both makes two bodies: body_name keeps the side BELOW the "
            "plane and other_name takes the side above it")
    if keep != "both" and other_name:
        raise KernelError("other_name is for keep=both")
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    frame = frame_of(plane, offset_mm, on_face, face_body, body_name,
                     "split")
    box = model.bbox(shape)
    around = V((box.XMin + box.XMax) / 2, (box.YMin + box.YMax) / 2,
               (box.ZMin + box.ZMax) / 2)
    size = 4.0 * box.DiagonalLength + 4.0 * (around - frame.origin).Length + 10
    above = shape.common(_half_space(frame, around, +1, size))
    below = shape.common(_half_space(frame, around, -1, size))
    va, vb = above.Volume, below.Volume
    total = shape.Volume
    print(f"split {body_name} at {frame.text}: {vb:.1f} mm3 below, "
          f"{va:.1f} above")
    if min(va, vb) < 1e-6 * total:
        raise KernelError(
            f"the plane ({frame.text}) does not pass through "
            f"{body_name!r}: all of it lies on one side. It spans "
            f"{box.XMin:.1f}..{box.XMax:.1f} x, {box.YMin:.1f}..{box.YMax:.1f}"
            f" y, {box.ZMin:.1f}..{box.ZMax:.1f} z")
    if abs(va + vb - total) > 1e-5 * total:
        raise KernelError(f"the two sides weigh {va + vb:.2f} mm3 and the "
                          f"body {total:.2f}: the split lost material")
    # a boolean hands back a compound; a body holds the solid itself
    pieces = {"above": above.Solids[0] if len(above.Solids) == 1 else above,
              "below": below.Solids[0] if len(below.Solids) == 1 else below}
    wanted = ["above", "below"] if keep == "both" else [keep]
    for side in wanted:
        if len(pieces[side].Solids) != 1 or not pieces[side].isValid():
            raise KernelError(
                f"the {side} side of the cut is {len(pieces[side].Solids)} "
                f"separate pieces: the plane crosses the body more than "
                f"once there. Split it with a plane that cuts it once")
    if keep == "both":
        if model.find_body(other_name) is not None:
            raise KernelError(f"a body named {other_name!r} already exists")
        model.set_shape(obj, below)
        kinds.carry(obj, model.add_body(other_name, above), mass=False)
        model.log("SplitFeature", base="Split", body=body_name,
                  other=other_name)
        return
    model.set_shape(obj, pieces[keep])
    model.log("SplitFeature", base="Split", body=body_name, keep=keep)


# ── offset and thicken ──────────────────────────────────────────────────────

def offset_body(body_name, distance_mm):
    """Grow (positive) or shrink (negative) a body evenly on every face."""
    d = float(distance_mm)
    if abs(d) < 1e-9:
        raise KernelError("distance_mm is 0, so nothing moves; give the "
                          "amount to grow (positive) or shrink (negative)")
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    box = model.bbox(shape)
    smallest = min(box.XLength, box.YLength, box.ZLength)
    if d < 0 and -2.0 * d >= smallest - 1e-6:
        raise KernelError(
            f"shrinking {body_name!r} by {-d:g} mm a side leaves nothing: "
            f"its thinnest direction is {smallest:.1f} mm, and a shrink "
            f"takes {-2 * d:g} of it. Use a smaller distance")
    try:
        result = shape.makeOffsetShape(d, 1e-4, False, False, 0, 0)
    except Exception as exc:
        raise KernelError(f"the kernel could not offset {body_name!r} by "
                          f"{d:g} mm: {exc}") from None
    result = need_solid(helpers.one_solid(result), "the offset")
    if len(result.Solids) != 1:
        raise KernelError(f"the offset left {body_name!r} in "
                          f"{len(result.Solids)} pieces")
    if (result.Volume > shape.Volume) != (d > 0):
        raise KernelError(
            f"offsetting by {d:g} mm took the volume {shape.Volume:.1f} -> "
            f"{result.Volume:.1f} mm3, the wrong way")
    after = model.bbox(result)
    for label, was, now, sign in (
            ("x min", box.XMin, after.XMin, -1), ("x max", box.XMax, after.XMax, 1),
            ("y min", box.YMin, after.YMin, -1), ("y max", box.YMax, after.YMax, 1),
            ("z min", box.ZMin, after.ZMin, -1), ("z max", box.ZMax, after.ZMax, 1)):
        if abs((now - was) - sign * d) > 0.05 + 0.01 * abs(d):
            raise KernelError(
                f"after offsetting by {d:g} mm the {label} moved "
                f"{now - was:+.2f} mm, not {sign * d:+.2f}: the kernel did "
                f"not offset every face")
    print(f"offset {body_name} by {d:+g} mm: volume {shape.Volume:.1f} -> "
          f"{result.Volume:.1f} mm3")
    model.set_shape(obj, result)
    model.log("OffsetFeature", base="Offset", body=body_name, distance_mm=d)


def thicken(body_name, faces, thickness_mm, face_body=None,
            direction="out", operation="join"):
    """A layer of constant thickness on the picked faces of a body: joined to
    it, or as a new body."""
    if direction not in ("out", "in"):
        raise KernelError(f"direction is out or in, not {direction!r}")
    t = float(thickness_mm)
    if t <= 0:
        raise KernelError(f"thickness_mm must be more than 0, got "
                          f"{thickness_mm}")
    if operation not in ("join", "new"):
        raise KernelError(f"operation is join or new, not {operation!r}")
    src = face_body or body_name
    if operation == "new" and model.find_body(body_name) is not None \
            and src == body_name:
        raise KernelError(
            f"a new layer needs a name of its own: {body_name!r} is the "
            f"body the faces are on. Name the layer, and give face_body")
    obj = model.get_body(src)
    shape = model.shape_of(obj)
    sel = pick.resolve(shape, faces, "faces", obj, "faces")
    layers, area, flat = [], 0.0, True
    for f in sel.items():
        n = V(*model.outward(f))
        flat = flat and model.is_planar(f)
        # a face's own offset solid, towards its outward normal for "out"
        sign = 1.0 if direction == "out" else -1.0
        try:
            layer = f.makeOffsetShape(sign * t, 1e-4, False, False, 0, 0, True)
        except Exception as exc:
            raise KernelError(f"the kernel could not thicken a face: "
                              f"{exc}") from None
        solids = layer.Solids
        if not solids:
            layer = Part.makeSolid(Part.makeShell(layer.Faces)) \
                if layer.Faces else layer
            solids = layer.Solids
        if not solids:
            raise KernelError("thickening a face made no solid; the face "
                              "may be too curved for this thickness")
        layers.extend(solids)
        area += f.Area
        del n
    tool = layers[0] if len(layers) == 1 else layers[0].multiFuse(layers[1:])
    expected = area * t
    got = abs(tool.Volume)
    lo, hi = (0.99, 1.01) if flat else (0.8, 1.3)
    if not lo * expected <= got <= hi * expected:
        raise KernelError(
            f"the thickened layer weighs {got:.1f} mm3 where {len(sel)} "
            f"face(s) of {area:.1f} mm2 at {t:g} mm make {expected:.1f}: "
            f"the kernel did not build the layer that was asked for")
    print(f"thicken {src}: {len(sel)} face(s), {area:.1f} mm2, {t:g} mm "
          f"{direction}wards -> {got:.1f} mm3")
    merge(body_name, tool, "new" if operation == "new" else "join",
          "the layer", "ThickenFeature", None, via="thicken")


# ── draft ───────────────────────────────────────────────────────────────────

_PULLS = {"+x": V(1, 0, 0), "-x": V(-1, 0, 0), "+y": V(0, 1, 0),
          "-y": V(0, -1, 0), "+z": V(0, 0, 1), "-z": V(0, 0, -1)}


def draft(body_name, faces, angle_deg, pull="+z", neutral_mm=None):
    """Tilt planar side faces so the part releases from a mould opening along
    *pull*: each face turns about its line on the neutral plane, its normal
    leaning toward the pull. Material is only removed, so the neutral plane
    must be at or below every picked face (along the pull)."""
    if pull not in _PULLS:
        raise KernelError(f"pull is one of {', '.join(_PULLS)}, not {pull!r}")
    theta = float(angle_deg)
    if not 0 < theta <= 45:
        raise KernelError(f"angle_deg is the draft, over 0 and at most 45 "
                          f"degrees; got {angle_deg}")
    p = _PULLS[pull]
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    sel = pick.resolve(shape, faces, "faces", obj, "faces")
    picked = sel.items()
    heights = [p.dot(v.Point) for f in picked for v in f.Vertexes]
    low = min(heights)
    neutral = low if neutral_mm is None else float(neutral_mm)
    if neutral > low + 1e-6:
        raise KernelError(
            f"the neutral plane at {neutral:g} mm along the pull is above "
            f"the foot of a picked face ({low:g} mm). Drafting there would "
            f"add material below it; put the neutral plane at or below the "
            f"faces ({low:g}), or leave neutral_mm out")
    tan = math.tan(math.radians(theta))
    before = shape.Volume
    n_faces = len(shape.Faces)
    result = shape
    expect_removed, targets = 0.0, []
    for f in picked:
        if not model.is_planar(f):
            raise KernelError(
                "only flat faces can be drafted here; a round wall is "
                "drafted by making it a cone with revolve_section")
        n = _unit(V(*model.outward(f)))
        perp = p - n * p.dot(n)
        if perp.Length < 0.1:
            raise KernelError(
                "a face square to the pull cannot be drafted: draft the "
                "faces that run along it")
        perp = _unit(perp)
        cos_phi = perp.dot(p)
        n2 = _unit(n * math.cos(math.radians(theta)) + perp *
                   math.sin(math.radians(theta)))
        c = f.CenterOfMass
        s_c = (p.dot(c) - neutral) / cos_phi
        expect_removed += f.Area * s_c * tan
        hinge = c + perp * (-s_c)
        u = _unit(perp.cross(n2))
        frame = Frame(hinge, u, _unit(n2.cross(u)), "")
        # the region beyond the tilted plane and above the neutral plane
        box = model.bbox(result)
        size = 4.0 * box.DiagonalLength + 10.0
        beyond = _half_space(Frame(hinge, u, _unit(n2.cross(u)), ""), hinge,
                             +1, size)
        pf = _unit(p.cross(V(0, 0, 1) if abs(p.z) < 0.9 else V(1, 0, 0)))
        above = _half_space(Frame(p * neutral, pf, _unit(p.cross(pf)), ""),
                            hinge, +1, size)
        # (the frame's normal is u x v; make it point along the pull)
        if (pf.cross(_unit(p.cross(pf)))).dot(p) < 0:
            above = _half_space(Frame(p * neutral, _unit(p.cross(pf)), pf,
                                      ""), hinge, +1, size)
        wedge = beyond.common(above)
        cut = result.cut(wedge)
        result = need_solid(helpers.one_solid(cut), "the draft")
        targets.append((n2, hinge))
        del frame
    gone = before - result.Volume
    if gone <= 1e-6:
        raise KernelError(f"the draft removed nothing from {body_name!r}: "
                          f"the faces are not where {faces!r} says")
    # neighbouring faces drafted together share a sliver at their corner, so
    # the total can be a little under the sum of the wedges, never over
    lower = 0.03 if len(picked) == 1 else 0.15
    if not ((1.0 - lower) * expect_removed - 0.05 <= gone
            <= 1.03 * expect_removed + 0.05):
        raise KernelError(
            f"the draft removed {gone:.2f} mm3 where {angle_deg:g} degrees "
            f"on {len(picked)} face(s) removes {expect_removed:.2f}: the "
            f"cut took more than the faces' wedge, or less. Pick faces "
            f"whose neighbours are not also being cut away")
    if len(result.Solids) != 1:
        raise KernelError(f"the draft left {body_name!r} in "
                          f"{len(result.Solids)} pieces")
    if len(result.Faces) != n_faces:
        raise KernelError(
            f"the draft changed the face count {n_faces} -> "
            f"{len(result.Faces)}: it cut something other than the faces "
            f"asked for")
    for n2, hinge in targets:
        found = [g for g in result.Faces if model.is_planar(g)
                 and _unit(V(*model.outward(g))).dot(n2) > 0.99999
                 and abs((g.CenterOfMass - hinge).dot(n2)) < 1e-3]
        if not found:
            raise KernelError(
                f"after the draft no face leans {angle_deg:g} degrees as "
                f"asked: the result is not the tilted face")
    print(f"draft {body_name}: {len(picked)} face(s) by {theta:g} degrees, "
          f"pull {pull}, neutral plane at {neutral:g} mm; removed "
          f"{gone:.2f} mm3")
    model.set_shape(obj, result)
    model.log("DraftFeature", base="Draft", body=body_name, angle_deg=theta)


# ── text on a face ──────────────────────────────────────────────────────────

def text_on_face(body_name, text, on_face, cap_height_mm, depth_mm,
                 center_u_mm=0.0, center_v_mm=0.0, mode="engrave",
                 rotate_deg=0.0):
    """A label on any planar face: cut in, or standing proud. `u` runs along
    the text and `v` up it, then `rotate_deg` turns it on the face."""
    if mode not in ("engrave", "raise"):
        raise KernelError(f"mode is engrave or raise, not {mode!r}")
    label = str(text).strip()
    if not label:
        raise KernelError("the label is empty")
    if len(label) > surface.MAX_LABEL_CHARS:
        raise KernelError(
            f"a label is at most {surface.MAX_LABEL_CHARS} characters; this "
            f"one is {len(label)}. Every letter is its own cut")
    cap, depth = float(cap_height_mm), float(depth_mm)
    if cap <= 0 or depth <= 0:
        raise KernelError("cap_height_mm and depth_mm must be more than 0")
    font = surface.font_path()
    if font is None:
        raise KernelError(
            "no font was found to draw the label in. Leave the label off "
            "rather than building the part without it silently")
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    sel = pick.resolve(shape, on_face, "faces", obj, "on_face")
    if len(sel) != 1:
        raise KernelError(f"on_face {on_face!r} matched {len(sel)} faces; "
                          f"a label goes on exactly one. {sel.describe()}")
    frame = face_frame(sel.items()[0], f"the face {on_face!r}")
    reference = Part.makeCompound(surface._letters("H", 10.0, font))
    scale = 10.0 * cap / model.bbox(reference).YLength
    try:
        faces = surface._letters(label, scale, font)
    except Exception as exc:
        raise KernelError(f"the label {label!r} could not be drawn: "
                          f"{exc}") from None
    if not faces:
        raise KernelError(f"the label {label!r} draws nothing")
    flat = Part.makeCompound(faces)
    fb = model.bbox(flat)
    raised = mode == "raise"
    sunk = 0.2 if raised else depth
    flat.translate(V(-(fb.XMin + fb.XMax) / 2.0, -cap / 2.0, -sunk))
    letters = flat.extrude(V(0, 0, sunk + (depth if raised else 0.5)))
    letters.rotate(V(0, 0, 0), V(0, 0, 1), float(rotate_deg))
    letters.Placement = App.Placement(
        frame.to3d(float(center_u_mm), float(center_v_mm)),
        App.Rotation(frame.u, frame.v, frame.n, "ZXY"))
    want = flat.Area * depth
    before, genus_before = shape.Volume, model.genus(shape)
    result = surface._checked(
        surface._apply(shape, letters.Solids, not raised), "the label")
    moved = (result.Volume - before) if raised else (before - result.Volume)
    if len(result.Solids) != 1:
        raise KernelError(
            f"the label left {body_name!r} in {len(result.Solids)} pieces. "
            + ("Some letters stand clear of the part: they land off the "
               "face's edge." if raised else
               "The letters are as deep as the part is thick, so the "
               "middle of an O has fallen out. Reduce depth_mm."))
    if not (0.98 * want <= moved <= 1.02 * want):
        raise KernelError(
            f"{'raising' if raised else 'engraving'} {label!r} moved "
            f"{moved:.1f} mm3 where letters this size, {depth:g} mm deep, "
            f"move {want:.1f}: they land off the edge of the face or on "
            f"something other than it")
    genus_after = model.genus(result)
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after != genus_before):
        raise KernelError(
            f"the label changed the count of holes through {body_name!r} "
            f"{genus_before} -> {genus_after}: it has cut through. Reduce "
            f"depth_mm below the thickness of the part")
    print(f"{mode}d {label!r} on {frame.text} at {cap:g} mm cap, "
          f"{fb.XLength:.1f} mm wide; {moved:.1f} of the {want:.1f} mm3")
    model.set_shape(obj, result)
    model.log("JoinFeature" if raised else "CutFeature", base="Text",
              body=body_name, text=label, via="text_on_face")



def sweep_path(points, style):
    """(wire, start point, start tangent, turning, min bend radius, segments).

    *turning* is the total turn of the path in radians, counting a corner of
    a polyline as 2 tan(theta/2) (what a mitred joint adds to a centroid path).
    """
    pts = [V(*p) for p in points]
    for a, b in zip(pts, pts[1:]):
        if (a - b).Length < 1e-6:
            raise KernelError(
                f"two consecutive path points coincide at "
                f"({a.x:g}, {a.y:g}, {a.z:g}): a path moves between its points")
    if style == "polyline" or (style in ("spline", "arc") and len(pts) == 2):
        edge_list = [Part.makeLine(a, b) for a, b in zip(pts, pts[1:])]
        wire = Part.Wire(edge_list)
        turning, segments = 0.0, [(b - a).Length for a, b in zip(pts, pts[1:])]
        for e1, e2 in zip(edge_list, edge_list[1:]):
            t1, t2 = e1.tangentAt(e1.LastParameter), e2.tangentAt(e2.FirstParameter)
            theta = math.acos(max(-1.0, min(1.0, t1.dot(t2))))
            if theta > math.radians(179.0):
                raise KernelError(
                    "the path doubles back on itself at a corner; a section "
                    "cannot turn through 180 degrees")
            turning += 2.0 * math.tan(theta / 2.0)
        first = edge_list[0]
        return wire, pts[0], first.tangentAt(first.FirstParameter), turning, \
            math.inf, segments, edge_list
    if style == "arc":
        if len(pts) != 3:
            raise KernelError(
                f"an arc path is exactly three points (start, a point on the "
                f"arc, end); {len(pts)} were given. For more points use "
                f"path_style spline or polyline")
        try:
            edge = Part.Arc(pts[0], pts[1], pts[2]).toShape()
        except Exception:
            raise KernelError(
                "the three arc points lie on one straight line, so no arc "
                "passes through them. Use a polyline, or move the middle one "
                "off the line") from None
        radius = edge.Curve.Radius
        wire = Part.Wire([edge])
        return wire, pts[0], edge.tangentAt(edge.FirstParameter), \
            wire.Length / radius, radius, [wire.Length], [edge]
    if style != "spline":
        raise KernelError(f"path_style is spline, polyline or arc, not {style!r}")
    curve = Part.BSplineCurve()
    curve.interpolate(pts)
    edge = curve.toShape()
    wire = Part.Wire([edge])
    lo, hi = edge.FirstParameter, edge.LastParameter
    n = 200
    kappas = [edge.curvatureAt(lo + (hi - lo) * i / n) for i in range(n + 1)]
    turning = sum(kappas) / (n + 1) * wire.Length
    top = max(kappas)
    return wire, pts[0], edge.tangentAt(lo), turning, \
        (1.0 / top if top > 1e-9 else math.inf), [wire.Length], [edge]


# ── solids, scale and the helix (2026-11-11) ────────────────────────────────
#
# Three general operations the catalog lacked. A sphere, a cone and a torus
# could only be reached through a revolve the agent had to draw itself; a part
# could not be made bigger or smaller at all; and a thread, a spring or a coil
# was something the knowledge told the planner it CANNOT BUILD. None of them
# knows what is being made.

_AXIS = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}


def _axis_vector(axis):
    if axis not in _AXIS:
        raise KernelError(f"axis is x, y or z, not {axis!r}")
    return V(_AXIS[axis].x, _AXIS[axis].y, _AXIS[axis].z)


def primitive(body_name, shape, dia_mm, center_x_mm=0.0, center_y_mm=0.0,
              center_z_mm=0.0, axis="z", height_mm=None, top_dia_mm=0.0,
              tube_dia_mm=None, operation="new"):
    """A sphere, a cone (or frustum) or a torus: a new body, or joined to or
    cut from one.

    sphere  centred on the point, of diameter dia_mm.
    cone    its base circle (dia_mm) centred on the point, rising height_mm
            along the axis to a top circle of top_dia_mm (0 is a point).
    torus   centred on the point, round the axis: dia_mm across the ring's
            centre line, tube_dia_mm across the tube.
    """
    centre = V(float(center_x_mm), float(center_y_mm), float(center_z_mm))
    d = float(dia_mm)
    if d <= 0:
        raise KernelError(f"dia_mm must be positive, got {d}")
    if shape == "sphere":
        r = d / 2.0
        tool = Part.makeSphere(r, centre)
        expected = 4.0 / 3.0 * math.pi * r ** 3
        what = f"a sphere Ø{d:g}"
    elif shape == "cone":
        if height_mm is None or float(height_mm) <= 0:
            raise KernelError("a cone needs height_mm, the distance from its "
                              "base to its top along the axis")
        h, r1, r2 = float(height_mm), d / 2.0, float(top_dia_mm or 0.0) / 2.0
        if r2 < 0:
            raise KernelError("top_dia_mm cannot be negative; 0 is a point")
        if abs(r1 - r2) < 1e-9:
            raise KernelError("a cone with the same diameter at both ends is "
                              "a cylinder: use rod (or extrude_profile)")
        tool = Part.makeCone(r1, r2, h, centre, _axis_vector(axis))
        expected = math.pi * h / 3.0 * (r1 * r1 + r1 * r2 + r2 * r2)
        what = f"a cone Ø{d:g} to Ø{2 * r2:g} over {h:g}"
    elif shape == "torus":
        if tube_dia_mm is None or float(tube_dia_mm) <= 0:
            raise KernelError("a torus needs tube_dia_mm, the diameter of the "
                              "tube that goes round")
        big, small = d / 2.0, float(tube_dia_mm) / 2.0
        if small >= big:
            raise KernelError(
                f"the tube (Ø{2 * small:g}) is as wide as the ring it goes "
                f"round (Ø{d:g} across its centre line), so the ring has no "
                f"hole and the solid folds into itself. Make tube_dia_mm "
                f"smaller than dia_mm")
        tool = Part.makeTorus(big, small, centre, _axis_vector(axis))
        expected = 2.0 * math.pi ** 2 * big * small ** 2
        what = f"a torus Ø{d:g} with a Ø{2 * small:g} tube"
    else:
        raise KernelError(f"shape is sphere, cone or torus, not {shape!r}")
    return merge(body_name, tool, operation, what, "PrimitiveFeature",
                 expected=expected, shape=shape)


def scale_body(body_name, factor=None, factor_x=None, factor_y=None,
               factor_z=None, about_x_mm=None, about_y_mm=None,
               about_z_mm=None, copy_as=None):
    """Make a body bigger or smaller: by one factor, or by a factor per axis,
    about a point (the middle of its box unless one is given). In place, or
    as a scaled copy under a new name."""
    each = (factor_x, factor_y, factor_z)
    if factor is not None and any(f is not None for f in each):
        raise KernelError("give `factor` for the same scale on every axis, "
                          "OR factor_x / factor_y / factor_z, not both")
    if factor is None and all(f is None for f in each):
        raise KernelError("give a scale: `factor`, or factor_x / factor_y / "
                          "factor_z (an axis left out keeps its size)")
    fx, fy, fz = ((float(factor),) * 3 if factor is not None
                  else tuple(1.0 if f is None else float(f) for f in each))
    for label, f in zip("xyz", (fx, fy, fz)):
        if f <= 0:
            raise KernelError(f"the {label} factor must be positive, got {f:g}"
                              f" (to flip a body use mirror)")
    if max(abs(fx - 1), abs(fy - 1), abs(fz - 1)) < 1e-9:
        raise KernelError("every factor is 1, so this changes nothing")
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    box = model.bbox(shape)
    about = V(box.Center.x if about_x_mm is None else float(about_x_mm),
              box.Center.y if about_y_mm is None else float(about_y_mm),
              box.Center.z if about_z_mm is None else float(about_z_mm))
    out = shape.copy()
    if abs(fx - fy) < 1e-12 and abs(fy - fz) < 1e-12:
        out.scale(fx, about)
    else:
        out.translate(-about)
        m = App.Matrix()
        m.scale(fx, fy, fz)
        out = out.transformGeometry(m)
        out.translate(about)
    out = need_solid(out, "the scale")
    want = shape.Volume * fx * fy * fz
    # Exact for one factor. A factor per axis goes through B-spline geometry
    # (a circle stretched is no longer a circle), measured 0.8 % off on a
    # cone squashed to half its height: 2 % is the bound for that, not slack.
    uniform = abs(fx - fy) < 1e-12 and abs(fy - fz) < 1e-12
    if abs(out.Volume - want) > (0.005 if uniform else 0.02) * want + 1e-6:
        raise KernelError(f"the scaled body weighs {out.Volume:.1f} mm3 where "
                          f"{fx:g} x {fy:g} x {fz:g} of {shape.Volume:.1f} is "
                          f"{want:.1f}")
    b = model.bbox(out)
    print(f"scale {body_name} by {fx:g}, {fy:g}, {fz:g} about ({about.x:g}, "
          f"{about.y:g}, {about.z:g}): {box.XLength:.2f} x {box.YLength:.2f} "
          f"x {box.ZLength:.2f} -> {b.XLength:.2f} x {b.YLength:.2f} x "
          f"{b.ZLength:.2f} mm, volume {shape.Volume:.1f} -> "
          f"{out.Volume:.1f} mm3")
    if copy_as:
        if model.find_body(copy_as) is not None:
            raise KernelError(f"a body named {copy_as!r} already exists")
        kinds.carry(obj, model.add_body(copy_as, out), mass=False)
        model.log("ScaleFeature", base="Scale", body=copy_as, source=body_name)
        return out
    model.set_shape(obj, out)
    model.log("ScaleFeature", base="Scale", body=body_name)
    return out


def _helix_profile(profile, size, radius):
    """The section, in the plane through the axis (XZ), centred at x=radius;
    with its area and the radius its centroid sits at."""
    s = float(size)
    if profile == "circle":
        edge = Part.Circle(V(radius, 0, 0), V(0, 1, 0), s / 2.0).toShape()
        return Part.Wire([edge]), math.pi * s * s / 4.0, radius
    if profile == "square":
        h = s / 2.0
        pts = [V(radius - h, 0, -h), V(radius + h, 0, -h),
               V(radius + h, 0, h), V(radius - h, 0, h)]
        return Part.makePolygon(pts + [pts[0]]), s * s, radius
    if profile == "triangle":
        # A 60-degree thread form: its base along the axis, its tip pointing
        # away from it. size is the base; the height is size x sqrt(3)/2.
        h = s * math.sqrt(3.0) / 2.0
        pts = [V(radius - h / 2.0, 0, -s / 2.0), V(radius + h / 2.0, 0, 0),
               V(radius - h / 2.0, 0, s / 2.0)]
        return (Part.makePolygon(pts + [pts[0]]), s * h / 2.0,
                radius - h / 2.0 + h / 3.0)
    raise KernelError(f"profile is circle, square or triangle, not {profile!r}")


def helix(body_name, radius_mm, pitch_mm, turns, profile_size_mm,
          profile="circle", start_x_mm=0.0, start_y_mm=0.0,
          start_z_mm=0.0, axis="z", hand="right", operation="new"):
    """A section carried round a helix: a spring, a coil, a thread, an auger
    flight. A new body, or joined to or cut from one.

    The helix starts at the point and climbs the axis by pitch_mm per turn
    for `turns` turns; the section's centre runs radius_mm from the axis. The
    section lies in the plane through the axis: a circle or square of
    profile_size_mm, or a 60-degree triangle whose base (profile_size_mm,
    along the axis) faces the axis and whose tip points away — an external
    thread joined onto a rod, or, cut, the groove of one.
    """
    r, p, n = float(radius_mm), float(pitch_mm), float(turns)
    if r <= 0 or p <= 0 or n <= 0:
        raise KernelError("radius_mm, pitch_mm and turns must all be positive")
    if profile_size_mm is None or float(profile_size_mm) <= 0:
        raise KernelError("give profile_size_mm: the circle's diameter, the "
                          "square's side, or the triangle's base along the "
                          "axis")
    size = float(profile_size_mm)
    if size >= p:
        raise KernelError(
            f"the section is {size:g} mm along the axis and the pitch is "
            f"{p:g} mm, so each turn would run into the next. Make the pitch "
            f"larger than profile_size_mm")
    reach = size / 2.0 if profile != "triangle" else size * math.sqrt(3.0) / 4.0
    if reach >= r:
        raise KernelError(
            f"the section reaches {reach:g} mm from its centre, past the axis "
            f"{r:g} mm away: make radius_mm larger or the section smaller")
    if hand not in ("right", "left"):
        raise KernelError(f"hand is right or left, not {hand!r}")
    def sweep():
        wire, area, centroid_r = _helix_profile(profile, size, r)
        path = Part.makeHelix(p, p * n, r, 0.0, hand == "left")
        try:
            tool = Part.Wire(path).makePipeShell([wire], True, True)
        except Exception as exc:  # noqa: BLE001 — OCC's own words are not a sentence
            raise KernelError(f"the kernel could not sweep the section round the "
                              f"helix ({type(exc).__name__}): try fewer turns or a "
                              f"smaller section") from None
        tool = need_solid(tool, "the helix")
        if tool.Volume < 0:
            tool.reverse()
        expected = area * 2.0 * math.pi * centroid_r * n
        if abs(abs(tool.Volume) - expected) > 0.03 * expected:
            raise KernelError(
                f"the coil came out {abs(tool.Volume):.1f} mm3 where its section "
                f"carried round {n:g} turns makes {expected:.1f}: the sweep "
                f"twisted. Try fewer turns or a larger pitch")
        return tool, expected

    # The sweep is the slow part and a pure function of these numbers: one the
    # program has made before (a thread under an edit of something else) is
    # remembered (`opcache`), as a copy.
    tool, expected = opcache.memo("helix_tool", (profile, repr((size, r, p, n, hand))),
                                  sweep)
    if axis == "x":
        tool.rotate(V(0, 0, 0), V(0, 1, 0), 90)
    elif axis == "y":
        tool.rotate(V(0, 0, 0), V(1, 0, 0), -90)
    elif axis != "z":
        raise KernelError(f"axis is x, y or z, not {axis!r}")
    tool.translate(V(float(start_x_mm), float(start_y_mm), float(start_z_mm)))
    return merge(body_name, tool, operation,
                 f"a {profile} coil of {n:g} turns", "HelixFeature",
                 expected=None, turns=n, pitch_mm=p)
