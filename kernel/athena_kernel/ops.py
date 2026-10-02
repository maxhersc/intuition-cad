"""The catalog's operations.

One function per catalog action, with the action's own slot names as its
keyword arguments. `fusion_actions.render` turns a validated action into a
single call here, so nothing the builder writes becomes code.

EVERY OPERATION CHECKS ITS OWN OUTCOME AND RAISES. The harness stops a batch
at the first operation that did not do what it said, and that is worth
exactly as much as these guards. Three are mandatory on this kernel, each for
a failure it was measured to make silently (CAD_BACKEND.md, section 9):

  * a shell must remove material: an impossible wall returns the solid
    unchanged and raises nothing;
  * a fillet or chamfer must return a VALID solid no bigger than the one it
    was given: an oversize radius returns an invalid shape and raises nothing;
  * every size is read from the exact bounding box.

A raise leaves the document exactly as it was: the server runs each script in
a transaction and aborts it.
"""
import math

import Part

from . import helpers, model
from .helpers import V
from .model import KernelError

MAX_DELETE_BODIES = 64


# ── shared ──────────────────────────────────────────────────────────────────

def _split(value):
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value).split(",") if p.strip()]


def _need_solid(shape, what):
    if shape is None or shape.isNull() or not shape.isValid():
        raise KernelError(f"{what} produced an invalid solid")
    if len(shape.Solids) < 1:
        raise KernelError(f"{what} produced no solid")
    return shape


def _exts(shape):
    b = model.bbox(shape)
    return (b.XLength, b.YLength, b.ZLength)


def _zr(shape):
    b = model.bbox(shape)
    return b.ZMin, b.ZMax


# ── setup ───────────────────────────────────────────────────────────────────

def user_parameters(names, values_mm):
    """Create or update named parameters (mm)."""
    wanted, values = _split(names), _split(values_mm)
    if len(wanted) != len(values):
        raise KernelError(f"{len(wanted)} names but {len(values)} values")
    m = model.meta()
    for name, value in zip(wanted, values):
        m["params"][name] = {"value_mm": float(value),
                             "expression": f"{float(value):g} mm",
                             "unit": "mm", "comment": ""}
    model.set_meta(m)
    back = model.meta()["params"]
    for name, value in zip(wanted, values):
        got = back.get(name, {}).get("value_mm")
        print(f"{name} = {value} mm (reads back {got:.4g})")
        if got is None or abs(got - float(value)) > 1e-9:
            raise KernelError(
                f"parameter {name} was set to {value} mm and reads back "
                f"{got!r}")


# ── body makers ─────────────────────────────────────────────────────────────

def revolve_profile(body_name, rim_dia_mm, foot_dia_mm, height_mm,
                    base_z_mm=0.0):
    """A tapered solid of revolution: foot at base_z, rim above it."""
    lo, hi = float(base_z_mm), float(base_z_mm) + height_mm
    r_foot, r_rim = foot_dia_mm / 2.0, rim_dia_mm / 2.0
    face = helpers.face_xz([(0.0, lo), (r_foot, lo), (r_rim, hi), (0.0, hi)],
                           "revolve_profile")
    solid = _need_solid(face.revolve(V(0, 0, 0), V(0, 0, 1), 360),
                        "the revolve")
    want = math.pi / 3.0 * height_mm * (
        r_foot * r_foot + r_foot * r_rim + r_rim * r_rim)
    if abs(solid.Volume - want) > 1e-3 * want:
        raise KernelError(
            f"{body_name} weighs {solid.Volume:.1f} mm3 where a frustum "
            f"Ø{foot_dia_mm:g} to Ø{rim_dia_mm:g} over {height_mm:g} mm weighs "
            f"{want:.1f}: the revolve did not build the profile it was given")
    z_lo, z_hi = _zr(solid)
    if abs(z_lo - lo) > 0.05 or abs(z_hi - hi) > 0.05:
        raise KernelError(
            f"{body_name} was asked to stand z {lo:.1f}..{hi:.1f} mm and "
            f"landed z {z_lo:.1f}..{z_hi:.1f} mm")
    model.add_body(body_name, solid)
    model.log("RevolveFeature", body=body_name)
    print(f"{body_name} volume {solid.Volume:.1f} mm3, "
          f"z {z_lo:.1f}..{z_hi:.1f} mm")


def extrude_rectangle(body_name, length_mm, width_mm, height_mm,
                      corner_r_mm=0.0, base_z_mm=0.0, center_x_mm=0.0,
                      center_y_mm=0.0):
    """A rectangular block, optionally with its four vertical corners rounded."""
    hx, hy = length_mm / 2.0, width_mm / 2.0
    cx, cy, r = float(center_x_mm), float(center_y_mm), float(corner_r_mm)
    if r < 0:
        raise KernelError(f"corner_r_mm {corner_r_mm} cannot be negative")
    if r > 0 and r >= min(hx, hy):
        raise KernelError(
            f"corner_r_mm {corner_r_mm} does not fit a "
            f"{length_mm}x{width_mm} rectangle: the radius must be under "
            f"half the shorter side ({min(hx, hy):.1f} mm), and "
            f"EDGE_TREATMENT asks for "
            f"{0.05 * min(length_mm, width_mm):.1f}-"
            f"{0.12 * min(length_mm, width_mm):.1f} mm here")
    corners = [(cx - hx, cy - hy), (cx + hx, cy - hy),
               (cx + hx, cy + hy), (cx - hx, cy + hy)]
    outline = helpers.round_loop(corners, r, "extrude_rectangle") if r > 0 else corners
    face = helpers.face_xy(outline, float(base_z_mm), "extrude_rectangle")
    solid = _need_solid(face.extrude(V(0, 0, height_mm)), "the extrude")
    want = (length_mm * width_mm - (4.0 - math.pi) * r * r) * height_mm
    if abs(solid.Volume - want) > 1e-3 * want:
        raise KernelError(
            f"{body_name} weighs {solid.Volume:.1f} mm3 where a "
            f"{length_mm:g} x {width_mm:g} x {height_mm:g} block with corner "
            f"R{r:g} weighs {want:.1f}")
    b = model.bbox(solid)
    if (abs(b.ZMin - base_z_mm) > 0.05
            or abs(b.ZMax - (base_z_mm + height_mm)) > 0.05):
        raise KernelError(
            f"{body_name} was asked to stand z {base_z_mm}.."
            f"{base_z_mm + height_mm:.1f} mm and landed z {b.ZMin:.1f}.."
            f"{b.ZMax:.1f} mm")
    if (abs(b.XMin - (cx - hx)) > 0.05 or abs(b.XMax - (cx + hx)) > 0.05
            or abs(b.YMin - (cy - hy)) > 0.05 or abs(b.YMax - (cy + hy)) > 0.05):
        raise KernelError(
            f"{body_name} was asked for x {cx - hx:.1f}..{cx + hx:.1f}, "
            f"y {cy - hy:.1f}..{cy + hy:.1f} mm and landed x {b.XMin:.1f}.."
            f"{b.XMax:.1f}, y {b.YMin:.1f}..{b.YMax:.1f} mm")
    model.add_body(body_name, solid)
    model.log("ExtrudeFeature", body=body_name)
    print(f"{body_name} volume {solid.Volume:.1f} mm3, "
          f"{b.XLength:.1f} x {b.YLength:.1f} mm footprint, "
          f"corner R{corner_r_mm}, x {b.XMin:.1f}..{b.XMax:.1f}, "
          f"y {b.YMin:.1f}..{b.YMax:.1f}, z {b.ZMin:.1f}..{b.ZMax:.1f} mm")


# ── hollowing ───────────────────────────────────────────────────────────────

def _shell_direct(shape, face, wall, up):
    """The kernel's own shell: remove *face* and thicken inward."""
    return shape.makeThickness([face], -wall, 1e-3)


def _shell_by_offset(shape, face, wall, up):
    """Fallback hollowing: offset the whole solid inward and cut it out,
    carried through the open face so the cavity is open."""
    inner = shape.makeOffsetShape(-wall, 1e-3, fill=False)
    if inner.isNull() or not inner.Solids:
        raise KernelError("the inward offset produced nothing")
    cap = helpers.cap_face(inner, "top" if up > 0 else "bottom")
    cutter = inner
    if cap is not None:
        cutter = inner.fuse(cap.extrude(V(0, 0, up * (wall + 1.0))))
    return shape.cut(cutter)


def shell_body(body_name, wall_mm, open_face):
    """Hollow a solid, removing one flat cap so the cavity is OPEN."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    before = shape.Volume
    ext = _exts(shape)
    if wall_mm >= ext[2] - 0.01 or 2.0 * wall_mm >= min(ext[0], ext[1]) - 0.01:
        raise KernelError(
            f"a {wall_mm} mm wall leaves no cavity in {body_name!r}: it is "
            f"{ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm, and shelling "
            f"it open at the {open_face} needs more than one wall of height "
            f"and more than two walls of width. Make the body thicker than "
            f"its wall, or use a thinner wall — resending this cannot succeed")
    up = 1.0 if open_face == "top" else -1.0
    face = helpers.cap_face(shape, open_face)
    if face is None:
        raise KernelError(
            f"{body_name!r} has no flat {open_face} face to remove — it "
            f"cannot be opened that way. Give it a flat cap first, or open "
            f"the other end")

    def checked(result, how):
        """*result* if it is the hollowed body it should be, else the reason
        it is not. Every one of these is a way the kernel returns something
        without raising."""
        if result is None or result.isNull():
            return None, "the kernel returned nothing"
        if result.Volume >= before - 1e-6:
            return None, ("the shell removed no material — nothing was "
                          "hollowed, and a sealed body holds nothing and "
                          "cannot be printed")
        if not result.isValid():
            return None, f"the shell left {body_name!r} as an invalid solid"
        if len(result.Solids) != 1:
            return None, (f"the shell split {body_name!r} into "
                          f"{len(result.Solids)} pieces — the face it removed "
                          f"was a side, not a cap")
        got = _exts(result)
        if any(abs(a - b) >= 0.05 for a, b in zip(got, ext)):
            return None, (
                f"the shell changed the OUTSIDE of {body_name!r}: "
                f"{ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm became "
                f"{got[0]:.1f} x {got[1]:.1f} x {got[2]:.1f}. A shell only "
                f"removes the inside")
        return result, how

    result, why = None, ""
    for how, attempt in (("shell", _shell_direct), ("offset cut", _shell_by_offset)):
        try:
            result, why = checked(attempt(shape, face, float(wall_mm), up), how)
        except Exception as exc:
            result, why = None, str(exc)[:120]
        if result is not None:
            break
        print(f"{how} did not work: {why}")
    if result is None:
        raise KernelError(
            f"the kernel could not hollow {body_name!r} at a {wall_mm} mm "
            f"wall: {why}. Build the cavity as its own solid instead — the "
            f"same profile, one wall smaller, starting one wall above the "
            f"base — and remove it with `combine` operation cut, or "
            f"`clear_void` for a round cavity")
    print(f"shelled {body_name!r} wall {wall_mm} mm, "
          f"volume {before:.1f} -> {result.Volume:.1f} mm3 ({why})")
    model.set_shape(obj, result)
    model.log("ShellFeature", body=body_name, wall_mm=float(wall_mm))


# ── finishing ───────────────────────────────────────────────────────────────

def _finish(body_name, size, where, kind):
    """Shared body of fillet_edges and chamfer_edges."""
    word = "fillet" if kind == "fillet" else "chamfer"
    done = "filleted" if kind == "fillet" else "chamfered"
    label = "radius" if kind == "fillet" else "distance"
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    picked, desc = helpers.pick_edges(shape, where)
    if not picked:
        raise KernelError(
            f"no edges matched where={where!r} ({desc}) on {body_name!r} — "
            f"nothing was {done}. The body has "
            f"{len(helpers._real_edges(shape))} edges in total")
    faces_before = len(shape.Faces)
    ext_before = _exts(shape)
    try:
        result = (shape.makeFillet(float(size), picked) if kind == "fillet"
                  else shape.makeChamfer(float(size), picked))
    except Exception as exc:
        # Measured on FreeCAD 1.1.4: vertical corners round cleanly BEFORE the
        # base loop and fail after it, because each corner edge then ends on a
        # round the kernel cannot carry a second round across.
        order = ""
        if where in ("vertical", "outer_vertical") and any(
                kind_ in str(e.get("entity_type", "")) and e.get("body") == body_name
                for e in model.timeline() for kind_ in ("Fillet", "Chamfer")):
            order = (f" {body_name!r} already has broken edges: the vertical "
                     f"corners have to be done FIRST and the top or base "
                     f"loop after them. Rebuild the body and break its edges "
                     f"in that order.")
        raise KernelError(
            f"the kernel could not {word} {len(picked)} edges of "
            f"{body_name!r} at {size} mm ({desc}): {str(exc)[:100]}.{order} "
            f"Otherwise the {label} is too large for a face beside one of "
            f"those edges — on a thin wall the two sides meet when it reaches "
            f"half the wall. Use a smaller {label}, or narrow `where` "
            f"(outer_vertical and bottom are the safest on a shelled body). "
            f"Resending this cannot succeed") from None
    if result.isNull() or not result.isValid() or len(result.Solids) != 1:
        raise KernelError(
            f"the {word} left {body_name!r} as an invalid solid: at {size} mm "
            f"the {label} is larger than a face beside one of the "
            f"{len(picked)} edges ({desc}). Use a smaller {label}, or narrow "
            f"`where` — resending this cannot succeed")
    ext_after = _exts(result)
    for axis, b, a in zip("xyz", ext_before, ext_after):
        if a > b + 0.01:
            raise KernelError(
                f"the {word} made {body_name!r} BIGGER along {axis} "
                f"({b:.1f} -> {a:.1f} mm). Breaking an edge never grows a "
                f"part, so the result is wrong; use a smaller {label}")
        if b - a > max(4.0 * size, 0.25 * b):
            raise KernelError(
                f"the {word} CONSUMED the part: {body_name!r} went from "
                f"{b:.1f} to {a:.1f} mm along {axis}. Use a {label} under "
                f"half the thinnest wall, or narrow `where` to the outer "
                f"edges — resending this cannot succeed")
    faces_after = len(result.Faces)
    print(f"{done} {len(picked)} edges at {size} mm — {desc}; "
          f"faces {faces_before} -> {faces_after}")
    if faces_after <= faces_before:
        raise KernelError(
            f"the {word} added no faces, so nothing was changed: "
            f"{len(picked)} edges were selected at {size} mm and the count "
            f"stayed at {faces_before}")
    model.set_shape(obj, result)
    if kind == "fillet":
        model.log("FilletFeature", body=body_name, radius_mm=float(size),
                  where=where)
    else:
        model.log("ChamferFeature", body=body_name, distance_mm=float(size),
                  where=where)


def fillet_edges(body_name, radius_mm, where="all"):
    """Round edges of a body."""
    _finish(body_name, radius_mm, where, "fillet")


def chamfer_edges(body_name, distance_mm, where="bottom"):
    """Cut a 45 degree chamfer on edges of a body."""
    _finish(body_name, distance_mm, where, "chamfer")


# ── cuts ────────────────────────────────────────────────────────────────────

def hole(body_name, center_x_mm, center_y_mm, dia_mm):
    """A round hole straight down Z, all the way through."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    before, genus_before = shape.Volume, model.genus(shape)
    lo, hi = _zr(shape)
    tool = Part.makeCylinder(dia_mm / 2.0, (hi - lo) + 2.0,
                             V(center_x_mm, center_y_mm, lo - 1.0), V(0, 0, 1))
    result = _need_solid(helpers.one_solid(shape.cut(tool)), "the hole")
    after, genus_after = result.Volume, model.genus(result)
    print(f"Ø{dia_mm} hole at ({center_x_mm}, {center_y_mm}); "
          f"volume {before:.1f} -> {after:.1f} mm3")
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if after >= before - 1e-6:
        raise KernelError(
            "the hole removed no material — its centre is outside the body, "
            "or the diameter is smaller than the tolerance")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the hole cut {body_name!r} into {len(result.Solids)} pieces")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after <= genus_before):
        raise KernelError(
            f"the hole did not go THROUGH {body_name!r} — the count of holes "
            f"through the part is still {genus_after}. It removed material, "
            f"so it bit into the surface, but it clipped an edge and took a "
            f"notch out instead of a bore. Check center_x_mm and center_y_mm "
            f"land on solid material")
    model.set_shape(obj, result)
    model.log("HoleFeature", body=body_name, dia_mm=float(dia_mm))


def cut_pocket(body_name, center_x_mm, center_y_mm, length_mm, width_mm,
               depth_mm):
    """A blind rectangular pocket cut down into the TOP of a body."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    before, genus_before = shape.Volume, model.genus(shape)
    lo, hi = _zr(shape)
    if depth_mm >= (hi - lo) - 0.01:
        raise KernelError(
            f"a {depth_mm} mm pocket is as deep as {body_name!r} is tall "
            f"({hi - lo:.2f} mm), so it would cut straight through and leave "
            f"a rectangular hole rather than a recess. A pocket is blind by "
            f"definition, and resending this cannot succeed. If the opening "
            f"really does go through — a frame, a window, a rim round an "
            f"open middle — build the opening as its own `extrude_rectangle` "
            f"body standing clean through {body_name!r} and remove it with "
            f"`combine` operation cut; a round one is `hole`. Otherwise "
            f"reduce depth_mm")
    tool = Part.makeBox(length_mm, width_mm, depth_mm + 1.0,
                        V(center_x_mm - length_mm / 2.0,
                          center_y_mm - width_mm / 2.0, hi - depth_mm))
    result = _need_solid(helpers.one_solid(shape.cut(tool)), "the pocket")
    after = result.Volume
    print(f"{length_mm}x{width_mm} pocket {depth_mm} deep; "
          f"volume {before:.1f} -> {after:.1f} mm3")
    if after >= before - 1e-6:
        raise KernelError(
            "the pocket removed no material — its centre is outside the "
            "body, or the depth is below the top face")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the pocket split {body_name!r} into {len(result.Solids)} pieces")
    expected = length_mm * width_mm * depth_mm
    removed = before - after
    print(f"removed {removed:.1f} mm3 of an expected {expected:.1f} mm3 "
          f"({100.0 * removed / expected:.0f}% of the pocket)")
    genus_after = model.genus(result)
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after > genus_before):
        raise KernelError(
            f"the pocket opened {genus_after - genus_before} new hole(s) "
            f"through {body_name!r} ({genus_before} -> {genus_after}) — it "
            f"broke out of the far side instead of stopping inside. A pocket "
            f"is blind, and resending this cannot succeed: reduce depth_mm, "
            f"or — if the opening is meant to go through — build it as its "
            f"own `extrude_rectangle` body and remove it with `combine` "
            f"operation cut (`hole` if round)")
    if removed < 0.6 * expected:
        raise KernelError(
            f"the pocket removed only {removed:.1f} mm3 of the "
            f"{expected:.1f} mm3 it describes, so most of it is cutting air: "
            f"a rectangle this size does not fit on the face it landed on. "
            f"On a round top a {length_mm}x{width_mm} rectangle reaches "
            f"{math.hypot(length_mm, width_mm) / 2.0:.1f} mm from the centre "
            f"at its CORNERS. Shrink it, move it onto solid material, or use "
            f"`hole` if what you want is round")
    model.set_shape(obj, result)
    model.log("PocketFeature", body=body_name)


def clear_void(body_name, inner_dia_mm, from_z_mm, to_z_mm,
               inner_dia_bottom_mm=None):
    """Re-cut a round space that has to stay EMPTY."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    if to_z_mm <= from_z_mm:
        raise KernelError(
            f"to_z_mm {to_z_mm} must be above from_z_mm {from_z_mm}")
    bb = model.bbox(shape)
    r_top = inner_dia_mm / 2.0
    r_bot = (inner_dia_bottom_mm / 2.0) if inner_dia_bottom_mm else r_top
    r_outer = max(abs(bb.XMax), abs(bb.XMin), abs(bb.YMax), abs(bb.YMin))
    if max(r_top, r_bot) >= r_outer:
        raise KernelError(
            f"a Ø{2 * max(r_top, r_bot):.1f} void is not narrower than "
            f"{body_name!r}, which is Ø{2 * r_outer:.1f} at its widest — "
            f"that would cut the part away rather than clear a space inside "
            f"it")
    before, genus_before = shape.Volume, model.genus(shape)
    if from_z_mm <= bb.ZMin + 1e-6:
        raise KernelError(
            f"from_z_mm {from_z_mm} is at or below the bottom of "
            f"{body_name!r} (z={bb.ZMin:.2f}), so this is not a void inside "
            f"the part — it opens the underside and takes the floor with it. "
            f"A vessel's cavity starts at the TOP of its floor: one wall "
            f"thickness up from the base, not at zero. If a bore really is "
            f"meant to go all the way through, `hole` is the action that "
            f"does that")
    print(f"floor left under the void: {from_z_mm - bb.ZMin:.2f} mm")
    face = helpers.face_xz([(0.0, from_z_mm), (r_bot, from_z_mm),
                            (r_top, to_z_mm), (0.0, to_z_mm)], "clear_void")
    tool = face.revolve(V(0, 0, 0), V(0, 0, 1), 360)
    result = _need_solid(helpers.one_solid(shape.cut(tool)), "clearing the void")
    after = result.Volume
    print(f"void Ø{2 * r_bot:.1f} at z={from_z_mm} to Ø{2 * r_top:.1f} at "
          f"z={to_z_mm}: volume {before:.1f} -> {after:.1f} mm3 "
          f"({before - after:.1f} mm3 was sticking into it)")
    if len(result.Solids) != 1:
        raise KernelError(
            f"clearing the void left {body_name!r} in {len(result.Solids)} "
            f"pieces — the void is cutting through material that was holding "
            f"the part together. Check inner_dia_mm against the wall")
    genus_after = model.genus(result)
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after > genus_before):
        raise KernelError(
            f"clearing the void opened {genus_after - genus_before} new "
            f"hole(s) through {body_name!r} ({genus_before} -> "
            f"{genus_after}). A void re-cut can only take back what reached "
            f"INTO it, so the part's topology must not change; a new hole "
            f"means the cut broke out through a wall. Check from_z_mm, "
            f"to_z_mm and inner_dia_mm against the space that is actually "
            f"meant to be empty")
    if before - after <= 1e-6:
        print("nothing had intruded: the space was already empty, which is "
              "what a correctly attached feature leaves behind")
        return
    model.set_shape(obj, result)
    model.log("ClearVoidFeature", base="ClearVoid", body=body_name)


# ── booleans and teardown ───────────────────────────────────────────────────

def combine(target_body, tool_body, operation, result_name=None):
    """Join, cut or intersect two existing bodies. The tool is consumed."""
    if target_body == tool_body:
        raise KernelError(
            "target and tool are the same body name — combining a body with "
            "itself is what a build does when it mistakes a completed join "
            "for a loose body")
    target, tool = model.find_body(target_body), model.find_body(tool_body)
    if target is None or tool is None:
        raise KernelError(
            f"combine needs two EXISTING bodies; the design holds "
            f"{model.body_names()}. If there is only one, a previous step "
            f"already joined them and there is nothing left to combine.")
    a, b = model.shape_of(target), model.shape_of(tool)
    before = a.Volume
    bodies_before = len(model.bodies())
    if operation == "join":
        result = helpers.one_solid(a.fuse(b))
        if result.isNull() or not result.isValid() or len(result.Solids) != 1:
            raise KernelError(
                f"the join did not fuse anything: {target_body!r} and "
                f"{tool_body!r} came out as {len(result.Solids)} separate "
                f"pieces. They do not SHARE A VOLUME or a face. Move the tool "
                f"so it runs INTO the target (see JOINING ONE FORM TO "
                f"ANOTHER) and combine again; a boolean cannot fuse what "
                f"does not touch, so re-running this will not help")
    else:
        result = helpers.one_solid(a.cut(b) if operation == "cut" else a.common(b))
        if result.isNull() or not result.Solids or result.Volume < 1e-9:
            raise KernelError(
                f"the {operation} consumed {target_body!r} entirely — "
                f"nothing is left of the target. {tool_body!r} covered all "
                f"of it, so this removed the part rather than shaping it"
                if operation == "cut" else
                f"the intersect left nothing: {target_body!r} and "
                f"{tool_body!r} share no volume")
        if result.Volume >= before - 1e-6:
            raise KernelError(
                f"the {operation} removed nothing: {target_body!r} weighs "
                f"{result.Volume:.1f} mm3, unchanged. {tool_body!r} does not "
                f"overlap it, so there was nothing to {operation} away")
        if not result.isValid():
            raise KernelError(f"the {operation} left an invalid solid")
        if len(result.Solids) != 1:
            raise KernelError(
                f"the {operation} cut {target_body!r} into "
                f"{len(result.Solids)} separate pieces. A body in pieces "
                f"falls apart when it is made; if two parts are what you "
                f"want, build them as two bodies")
    model.set_shape(target, result)
    model.remove_body(tool)
    bodies_after = len(model.bodies())
    print(f"{operation} done: bodies {bodies_before} -> {bodies_after}; "
          f"{target_body!r} volume {before:.1f} -> {result.Volume:.1f} mm3")
    kinds = {"join": "JoinFeature", "cut": "CutFeature",
             "intersect": "IntersectFeature"}
    model.log(kinds[operation], base="Combine", body=target_body,
              tool=tool_body)
    if result_name is not None and result_name != target_body:
        model.rename_body(target, result_name)
        print(f"result named {result_name!r}")


def delete_bodies(body_names):
    """Delete named bodies outright."""
    names = _split(body_names)
    if not names:
        raise KernelError(
            "no body was named. Name every body to delete — this action "
            "never removes whatever it happens to find")
    if len(names) > MAX_DELETE_BODIES:
        raise KernelError(
            f"{len(names)} bodies named and {MAX_DELETE_BODIES} is the "
            f"ceiling for one call — split it across steps. A list this long "
            f"is usually a step that has lost track of what it is removing")
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise KernelError(
            f"named twice: {dupes}. Each body is deleted once, and a "
            f"repeated name means the step is not sure what it is removing")
    have = model.body_names()
    missing = [n for n in names if n not in have]
    if missing:
        raise KernelError(
            f"no body named {missing}. The design holds {have}. Nothing was "
            f"deleted")
    keep = [n for n in have if n not in names]
    for n in names:
        model.remove_body(n)
    now = model.body_names()
    if sorted(now) != sorted(keep):
        raise KernelError(
            f"the delete should have left {sorted(keep)} and left "
            f"{sorted(now)}")
    model.log("RemoveFeature", base="Remove", bodies=names)
    print(f"deleted {len(names)}: {names}; bodies {len(have)} -> {len(now)}")


# ── attachments ─────────────────────────────────────────────────────────────

def _circle_xz(p0, p1, p2):
    try:
        return helpers._circle_through(p0, p1, p2)
    except KernelError:
        raise KernelError(
            "the three arc points are collinear, so there is no arc to sweep "
            "— increase clear_depth_mm") from None


def sweep_handle(body_name, attach_dia_mm, wall_mm, top_z_mm, bottom_z_mm,
                 clear_depth_mm, section_dia_mm, attach_dia_bottom_mm=None,
                 attach_mode="land"):
    """Sweep a round bar along an arc and fuse it to the body as a handle.

    The arithmetic is the Fusion action's, unchanged: the ends are sunk into
    the wall by an embed solved against the lean of the swept end cap, so the
    cap cannot reach the cavity (see "The handle went INTO the mug" and "A
    warning is not a mechanism" in CLAUDE.md).
    """
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    span = top_z_mm - bottom_z_mm
    if span <= 0:
        raise KernelError(
            f"top_z_mm {top_z_mm} must be above bottom_z_mm {bottom_z_mm}")
    r_top = attach_dia_mm / 2.0
    r_bot = (attach_dia_bottom_mm / 2.0) if attach_dia_bottom_mm else r_top
    rs = section_dia_mm / 2.0
    bb0 = model.bbox(shape)
    r_actual = max(abs(bb0.XMax), abs(bb0.XMin), abs(bb0.YMax), abs(bb0.YMin))
    if max(r_top, r_bot) > r_actual + 0.05:
        raise KernelError(
            f"you gave the body Ø{2 * max(r_top, r_bot):.1f} where "
            f"{body_name!r} is never wider than Ø{2 * r_actual:.1f}, so the "
            f"handle's ends would start outside it and the join would fuse "
            f"nothing. Read the diameter off the state, at each attachment "
            f"height")
    r_mid = (r_top + r_bot) / 2.0
    z_mid = (top_z_mm + bottom_z_mm) / 2.0
    x_mid = r_mid + clear_depth_mm + rs
    slope = (r_top - r_bot) / span
    sec = math.sqrt(1.0 + slope * slope)
    n_x, n_z = 1.0 / sec, -slope / sec

    def tilts(embed_bot, embed_top):
        pb = (r_bot - embed_bot * sec, bottom_z_mm)
        pt = (r_top - embed_top * sec, top_z_mm)
        ccx, ccz, radius = _circle_xz(pb, (x_mid, z_mid), pt)
        out = []
        for px, pz in (pb, pt):
            t_x, t_z = -(pz - ccz) / radius, (px - ccx) / radius
            dot = abs(n_x * t_x + n_z * t_z)
            out.append(rs * math.sqrt(max(0.0, 1.0 - dot * dot)))
        return out, (pb, pt), (ccx, ccz, radius)

    allow = 0.75 * wall_mm
    floor = max(0.3, 0.15 * wall_mm)
    start = min(rs, wall_mm / 2.0)
    tilt, _, _ = tilts(start, start)
    embed_bot = min(start, max(floor, allow - tilt[0]))
    embed_top = min(start, max(floor, allow - tilt[1]))
    tilt, (p_bot, p_top), (cx, cz, big_r) = tilts(embed_bot, embed_top)
    want = 0.4 * wall_mm
    if attach_mode == "overlap_trim":
        embed_bot = embed_top = float(wall_mm)
        tilt, (p_bot, p_top), (cx, cz, big_r) = tilts(embed_bot, embed_top)
        print(f"OVERLAP-AND-TRIM: both ends driven {wall_mm} mm through the "
              f"wall, so the join cannot miss whatever the arc looks like. "
              f"THE INTERIOR IS BREACHED BY DESIGN — call `clear_void` on "
              f"{body_name} next, or the part keeps two lumps inside it that "
              f"no measurement of the outside can see.")
    else:
        for label, embed, extra in (("lower", embed_bot, tilt[0]),
                                    ("upper", embed_top, tilt[1])):
            print(f"{label} end: centreline buried {embed:.2f} mm, cap edge "
                  f"{embed + extra:.2f} mm into a {wall_mm} mm wall")
            square = 2.0 * (clear_depth_mm + rs + want)
            if embed < want:
                raise KernelError(
                    f"the handle's {label} end can only bury {embed:.2f} mm "
                    f"of centreline, where {want:.2f} mm (0.4 x wall, which "
                    f"is what design_knowledge.ATTACHMENT asks of any "
                    f"attachment) makes a joint. Its end cap leans "
                    f"{extra:.2f} mm past the centreline and that comes out "
                    f"of the same {wall_mm} mm of wall, so the handle would "
                    f"meet the body along a CREASE rather than growing out "
                    f"of it. THE ARC'S SHAPE decides this, not where the "
                    f"ends are put, so moving them does not help. Three ways "
                    f"out, and the last always works: widen the span to "
                    f"about {square:.0f} mm (top_z_mm - bottom_z_mm), which "
                    f"squares the caps up and makes the opening BIGGER, not "
                    f"smaller; or reduce clear_depth_mm, which shortens the "
                    f"span a semicircle needs; or pass "
                    f"attach_mode='overlap_trim' to drive the ends through "
                    f"the wall on purpose and call `clear_void` after it")
    x_bot, x_top = p_bot[0], p_top[0]

    start_pt = V(x_bot, 0.0, bottom_z_mm)
    arc = Part.Arc(start_pt, V(x_mid, 0.0, z_mid),
                   V(x_top, 0.0, top_z_mm)).toShape()
    tangent = arc.tangentAt(arc.FirstParameter)
    section = Part.Wire([Part.makeCircle(rs, start_pt, tangent)])
    try:
        tube = Part.Wire([arc]).makePipeShell([section], True, True)
    except Exception as exc:
        raise KernelError(
            f"the kernel could not sweep the handle ({str(exc)[:100]}). The "
            f"arc is probably tighter than the bar is thick: its radius is "
            f"{big_r:.1f} mm for a Ø{section_dia_mm:g} bar") from None
    _need_solid(tube, "the handle sweep")

    before = shape.Volume
    result = helpers.one_solid(shape.fuse(tube))
    pieces = len(result.Solids)
    print(f"connected pieces: {pieces} (1 means the handle is really attached)")
    if result.isNull() or not result.isValid() or pieces != 1:
        raise KernelError(
            f"the handle did not fuse with {body_name!r}: the result is "
            f"{pieces} separate pieces. Its ends are not inside the wall at "
            f"the heights they land: check the diameter you gave for each "
            f"attachment against the state")
    a0 = math.atan2(p_bot[1] - cz, p_bot[0] - cx)
    a1 = math.atan2(p_top[1] - cz, p_top[0] - cx)
    am = math.atan2(z_mid - cz, x_mid - cx)
    ccw = (a1 - a0) % (2.0 * math.pi)
    theta = ccw if ((am - a0) % (2.0 * math.pi)) <= ccw else 2.0 * math.pi - ccw
    tube_volume = math.pi * rs * rs * big_r * theta
    gained = result.Volume - before
    print(f"handle added {gained:.1f} mm3 against a free-standing tube of "
          f"{tube_volume:.1f} mm3 (less means it is embedded in the wall)")
    if gained >= 0.99 * tube_volume:
        raise KernelError(
            f"the handle added {gained:.1f} mm3, essentially the whole "
            f"{tube_volume:.1f} mm3 of the tube, so it shares no volume with "
            f"{body_name!r} — it is touching the wall, not joined to it")
    print(f"opening {clear_depth_mm:.1f} deep x {span - section_dia_mm:.1f} "
          f"tall; ends at r={x_bot:.2f} (z={bottom_z_mm}) and r={x_top:.2f} "
          f"(z={top_z_mm}), against a wall at r={r_bot:.2f} and r={r_top:.2f}")
    print(f"handle tops out at {model.bbox(result).ZMax:.1f} mm "
          f"(the arc's upper end plus half the section is "
          f"{top_z_mm + rs:.1f})")
    genus = model.genus(result)
    print(f"holes through the part: {genus} (a handle is a loop: at least 1)")
    model.set_shape(obj, result)
    model.log("SweepFeature", body=body_name)


# ── materials ───────────────────────────────────────────────────────────────

#: name -> (density g/cm3, colour). What a material IS to this kernel: what a
#: part weighs and what it looks like. Matched loosely, because the planner
#: writes "PLA", "PLA plastic" and "pla (matte white)" for one thing.
MATERIALS = {
    "pla": (1.24, (226, 226, 220)), "petg": (1.27, (206, 222, 232)),
    "abs": (1.04, (232, 228, 214)), "asa": (1.07, (224, 224, 216)),
    "nylon": (1.14, (236, 234, 224)), "tpu": (1.21, (72, 76, 84)),
    "resin": (1.18, (198, 206, 214)), "polycarbonate": (1.20, (214, 226, 234)),
    "polypropylene": (0.90, (236, 238, 236)), "acrylic": (1.18, (212, 230, 238)),
    "aluminium": (2.70, (196, 200, 206)), "aluminum": (2.70, (196, 200, 206)),
    "stainless": (7.93, (188, 192, 198)), "steel": (7.85, (150, 156, 164)),
    "brass": (8.50, (204, 174, 104)), "copper": (8.96, (196, 124, 88)),
    "titanium": (4.51, (168, 172, 178)), "bronze": (8.80, (176, 132, 84)),
    "oak": (0.75, (196, 160, 112)), "walnut": (0.65, (120, 88, 64)),
    "wood": (0.70, (198, 166, 122)), "plywood": (0.68, (208, 180, 136)),
    "glass": (2.50, (206, 228, 232)), "ceramic": (2.40, (236, 232, 222)),
    "stoneware": (2.30, (214, 204, 188)), "porcelain": (2.40, (242, 240, 234)),
    "silicone": (1.10, (220, 96, 88)), "rubber": (1.20, (58, 60, 64)),
}


def material_of(name):
    """(key, density, colour) for a material name, or None when unknown."""
    text = str(name).lower()
    for key in sorted(MATERIALS, key=len, reverse=True):
        if key in text:
            return (key,) + MATERIALS[key]
    return None


def set_material(material, body_names=None):
    """Assign a material to the named bodies, or to every body."""
    known = material_of(material)
    if known is None:
        raise KernelError(
            f"no material matches {material!r}. Known: "
            f"{', '.join(sorted(MATERIALS))}. Name the closest one.")
    key, density, colour = known
    names = _split(body_names) if body_names else model.body_names()
    if not names:
        raise KernelError("there is no body to give a material to")
    for name in names:
        obj = model.get_body(name)
        model.stamp(obj, "material", {"name": str(material), "key": key,
                                      "density_g_cm3": density,
                                      "colour": list(colour)})
        got = model.stamp_of(obj, "material") or {}
        if got.get("key") != key:
            raise KernelError(f"the material did not take on {name!r}")
        grams = model.shape_of(obj).Volume / 1000.0 * density
        print(f"{name}: {material} ({key}, {density} g/cm3) — {grams:.1f} g")
    model.log("MaterialFeature", base="Material", material=str(material),
              bodies=names)
