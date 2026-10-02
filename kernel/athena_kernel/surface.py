"""Operations that work ON A SURFACE: flutes, ribs, perforations, a slanted
face, a label.

Each takes the body's outer diameter at the band's own height rather than
reading the bounding box, for the reason the Fusion catalog learned by
failing: the box gives the widest section, and on anything that tapers that
is not the section the feature lands on.

On Fusion every one of these built ONE feature in the xZ plane and patterned
it about Z, because a sketch is planar and that was the only vertical plane
the catalog could name. Here a solid can be made anywhere, so each feature is
made at azimuth 0 and COPIED BY ROTATION, an exact rigid transform with no
pattern feature whose count has to be checked.

Every operation checks its own outcome and raises, the rule `ops.py` states.
"""
import math
import os

import FreeCAD as App
import Part

from . import helpers, model
from .helpers import V
from .model import KernelError

MAX_FLUTES = 64
MAX_RING_HOLES = 64
MAX_RINGS = 12
MAX_FIELD_HOLES = 128
MAX_RIBS = 64
MAX_LABEL_CHARS = 48

#: How far a cutter starts outside the surface, and how far a raised
#: feature's feet are sunk into it. The stated band is a straight cone
#: through two diameters and the real surface may bow between them.
STANDOFF_MM = 1.0


# ── shared ──────────────────────────────────────────────────────────────────

def _band(body_name, from_z_mm, to_z_mm, what):
    """The body, its shape, its box and its widest radius, with the band
    checked against the body's own height."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    bb = model.bbox(shape)
    lo, hi = float(from_z_mm), float(to_z_mm)
    if hi <= lo:
        raise KernelError(
            f"the {what} runs from z={lo} to z={hi}, which is no height at "
            f"all — to_z_mm must be above from_z_mm")
    if hi <= bb.ZMin or lo >= bb.ZMax:
        raise KernelError(
            f"a {what} spanning z {lo:.1f}..{hi:.1f} mm lies outside "
            f"{body_name!r}, which runs z {bb.ZMin:.1f}..{bb.ZMax:.1f} mm — "
            f"it would be built in mid-air")
    r_widest = max(abs(bb.XMax), abs(bb.XMin), abs(bb.YMax), abs(bb.YMin))
    return obj, shape, lo, hi, r_widest


def _not_wider(body_name, r_widest, ends):
    for which, r in ends:
        if r > r_widest + 0.05:
            raise KernelError(
                f"you gave {body_name!r} Ø{2 * r:.1f} at {which} where it is "
                f"never wider than Ø{2 * r_widest:.1f} — read the diameter "
                f"off the state at the height the feature actually lands")


def _around(solid, count):
    """*count* copies of *solid* evenly round Z, the original included."""
    made = [solid]
    for k in range(1, count):
        copy = solid.copy()
        copy.rotate(V(0, 0, 0), V(0, 0, 1), 360.0 * k / count)
        made.append(copy)
    return made


def _apply(shape, tools, cut):
    result = shape.cut(tools) if cut else shape.fuse(tools)
    return helpers.one_solid(result)


def _checked(result, what):
    if result is None or result.isNull() or not result.isValid():
        raise KernelError(f"{what} produced an invalid solid")
    return result


# ── flute_band ──────────────────────────────────────────────────────────────

def flute_band(body_name, count, flute_dia_mm, depth_mm, from_z_mm, to_z_mm,
               surface_dia_mm=None, surface_dia_bottom_mm=None,
               surface_dia_top_mm=None, operation="cut"):
    """A ring of evenly spaced round flutes: cut in, or raised as ribs."""
    n = int(count)
    if n < 3 or n > MAX_FLUTES:
        raise KernelError(
            f"a flute band is 3 to {MAX_FLUTES} flutes; {n} was asked for. "
            f"One or two is a pocket, not a band — use cut_pocket")
    obj, shape, lo, hi, r_widest = _band(body_name, from_z_mm, to_z_mm,
                                         "band")
    end_lo, end_hi = surface_dia_bottom_mm, surface_dia_top_mm
    if (end_lo is None) != (end_hi is None):
        raise KernelError(
            "surface_dia_bottom_mm and surface_dia_top_mm state the diameter "
            "at the band's two ends and only mean anything together — give "
            "both, or give surface_dia_mm alone for a surface that does not "
            "change across the band")
    if end_lo is not None and surface_dia_mm:
        raise KernelError(
            f"surface_dia_mm Ø{surface_dia_mm} says the surface is one "
            f"diameter across the band and the pair Ø{end_lo}/Ø{end_hi} says "
            f"it is not. State one or the other")
    if end_lo is not None:
        r_lo, r_hi = end_lo / 2.0, end_hi / 2.0
    else:
        r_lo = r_hi = (surface_dia_mm / 2.0) if surface_dia_mm else r_widest
    _not_wider(body_name, r_widest,
               (("from_z_mm", r_lo), ("to_z_mm", r_hi)))
    cut = operation == "cut"
    fr = flute_dia_mm / 2.0
    if cut:
        if min(r_lo, r_hi) - depth_mm <= 0.0:
            raise KernelError(
                f"depth {depth_mm} mm is not less than the radius of "
                f"{body_name!r} ({min(r_lo, r_hi):.1f} mm), so the flutes "
                f"would meet at the axis")
    elif flute_dia_mm <= depth_mm:
        raise KernelError(
            f"a raised flute Ø{flute_dia_mm} mm cannot stand {depth_mm} mm "
            f"proud — its inner edge would sit clear of the surface and the "
            f"ribs would be loose. Make flute_dia_mm larger than depth_mm, "
            f"or cut the band instead of raising it")

    def axis_r(r):
        return (r - depth_mm + fr) if cut else (r + depth_mm - fr)

    a_lo, a_hi = axis_r(r_lo), axis_r(r_hi)
    # Exact, not a heuristic: n equal circles centred on a circle of radius r
    # sit 2r sin(pi/n) apart along the chord and the nearest pair is always
    # adjacent, so they overlap exactly when that falls under the diameter.
    # Overlapping flutes merge, and a part asked for twelve comes out with
    # six while the volume still moves and the body is still one piece.
    r_tight = min(a_lo, a_hi)
    spacing = 2.0 * r_tight * math.sin(math.pi / n)
    if spacing <= flute_dia_mm:
        raise KernelError(
            f"{n} flutes of Ø{flute_dia_mm} mm overlap each other: at "
            f"r={r_tight:.1f} mm the centre-to-centre spacing is "
            f"{spacing:.1f} mm, so reduce flute_dia_mm below that or ask "
            f"for fewer flutes")
    if abs(a_hi - a_lo) < 1e-9:
        flute = Part.makeCylinder(fr, hi - lo, V(a_lo, 0, lo), V(0, 0, 1))
    else:
        # A cutter that follows the taper: an oblique cylinder between the
        # two ends.
        ends = [Part.Wire(Part.makeCircle(fr, V(a, 0, z), V(0, 0, 1)))
                for a, z in ((a_lo, lo), (a_hi, hi))]
        flute = Part.makeLoft(ends, True, True)
    before, genus_before = shape.Volume, model.genus(shape)
    result = _checked(_apply(shape, _around(flute, n), cut), "the band")
    pieces = len(result.Solids)
    genus_after = model.genus(result)
    print(f"{operation} {n} flutes Ø{flute_dia_mm} mm on {body_name}: "
          f"z {lo:.1f}..{hi:.1f} mm, {depth_mm} mm off r "
          f"{(r_lo + r_hi) / 2.0:.1f} mm; pieces {pieces}; volume "
          f"{before:.1f} -> {result.Volume:.1f} mm3")
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if pieces != 1:
        raise KernelError(
            f"the band left {body_name!r} in {pieces} pieces. Cut deeper "
            f"than the wall it severs the body; raised clear of the surface "
            f"it leaves the ribs loose. Reduce depth_mm below the wall "
            f"thickness, or state the surface diameter at the band's own "
            f"height")
    if cut and result.Volume >= before - 1e-6:
        raise KernelError(
            "the flutes removed no material — at that radius they sit "
            "outside the surface. State the surface diameter at the band's "
            "own height")
    if not cut and result.Volume <= before + 1e-6:
        raise KernelError(
            "the ribs added no material — at that radius they sit inside "
            "the surface, so nothing is standing proud of anything")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after > genus_before):
        raise KernelError(
            f"the flutes went THROUGH {body_name!r} — the count of holes "
            f"through the part went {genus_before} -> {genus_after}. They "
            f"are deeper than the wall, so the band has opened the cavity "
            f"to the outside. Reduce depth_mm below the wall thickness")
    model.set_shape(obj, result)
    model.log("CutFeature" if cut else "JoinFeature", base="FluteBand",
              body=body_name, count=n)


# ── perforate_surface ───────────────────────────────────────────────────────

def perforate_surface(body_name, hole_dia_mm, count, from_z_mm, to_z_mm,
                      surface_dia_bottom_mm, surface_dia_top_mm, depth_mm,
                      rings=1, through="yes"):
    """Rings of round holes drilled into a round side, along its normal."""
    n, rings = int(count), int(rings)
    wants_through = through == "yes"
    if n < 1 or n > MAX_RING_HOLES:
        raise KernelError(
            f"a ring is 1 to {MAX_RING_HOLES} holes; {n} was asked for")
    if rings < 1 or rings > MAX_RINGS:
        raise KernelError(f"rings is 1 to {MAX_RINGS}; {rings} was asked for")
    holes = n * rings
    if holes > MAX_FIELD_HOLES:
        raise KernelError(
            f"{n} holes x {rings} rings is {holes} holes. {MAX_FIELD_HOLES} "
            f"is the ceiling — ask for a coarser field, or perforate one "
            f"band at a time")
    obj, shape, lo, hi, r_widest = _band(body_name, from_z_mm, to_z_mm,
                                         "band of holes")
    r_lo, r_hi = surface_dia_bottom_mm / 2.0, surface_dia_top_mm / 2.0
    _not_wider(body_name, r_widest, (("surface_dia_bottom_mm", r_lo),
                                     ("surface_dia_top_mm", r_hi)))
    dr, dz = r_hi - r_lo, hi - lo
    slant = math.hypot(dr, dz)
    # The surface runs (dr, dz) in the meridian, so its outward normal is
    # (dz, -dr): radial on a straight side, tilted on a dome. A hole drilled
    # radially into a dome enters at a slant and can miss the wall.
    nr, nz = dz / slant, -dr / slant
    if n > 1:
        r_tight = min(r_lo, r_hi)
        spacing = 2.0 * r_tight * math.sin(math.pi / n)
        if spacing <= hole_dia_mm:
            raise KernelError(
                f"{n} holes of Ø{hole_dia_mm} mm would run into each other: "
                f"at r={r_tight:.1f} mm the centre-to-centre spacing is "
                f"{spacing:.1f} mm. Ask for fewer holes, or a smaller "
                f"diameter")
    if rings > 1:
        ring_gap = slant / (rings + 1.0)
        if ring_gap <= hole_dia_mm:
            raise KernelError(
                f"{rings} rings across a band {slant:.1f} mm long leaves "
                f"{ring_gap:.1f} mm between them, which is under "
                f"Ø{hole_dia_mm}. Ask for fewer rings, or widen the band")
    cutters, placed = [], []
    for j in range(rings):
        t = (j + 1.0) / (rings + 1.0)
        z_s, r_s = lo + t * dz, r_lo + t * dr
        if r_s - nr * depth_mm <= 0.0:
            raise KernelError(
                f"a hole {depth_mm} mm deep at r={r_s:.1f} mm reaches the "
                f"axis and comes out of the far side — depth_mm is measured "
                f"from the surface INWARD, so it is the wall thickness plus "
                f"a little, not the diameter of the part")
        start = V(r_s + nr * STANDOFF_MM, 0, z_s + nz * STANDOFF_MM)
        drill = Part.makeCylinder(hole_dia_mm / 2.0, depth_mm + STANDOFF_MM,
                                  start, V(-nr, 0, -nz))
        cutters += _around(drill, n)
        placed.append(z_s)
    before, genus_before = shape.Volume, model.genus(shape)
    shells_before = len(shape.Shells)
    result = _checked(_apply(shape, cutters, True), "the holes")
    pieces, genus_after = len(result.Solids), model.genus(result)
    shells_after = len(result.Shells)
    print(f"pierced {body_name} with {holes} hole(s) Ø{hole_dia_mm} mm: "
          f"{rings} ring(s) of {n} at z "
          + ", ".join(f"{z:.1f}" for z in placed)
          + f"; volume {before:.1f} -> {result.Volume:.1f} mm3")
    print(f"holes through the part: {genus_before} -> {genus_after}, "
          f"shells {shells_before} -> {shells_after}")
    if pieces != 1:
        raise KernelError(
            f"the holes left {body_name!r} in {pieces} pieces: they are "
            f"close enough to have cut the part apart")
    if result.Volume >= before - 1e-6:
        raise KernelError(
            "the holes removed no material — at that diameter and depth "
            "they sit outside the surface. Check the two surface diameters "
            "against the state")
    if isinstance(genus_before, int) and isinstance(genus_after, int):
        delta = genus_after - genus_before
        # A through hole adds one passage, unless it is the one that first
        # opens a SEALED cavity to the outside: that merges two shells
        # instead. Without the subtraction every vented sealed box reads one
        # hole short.
        opened = max(0, shells_before - shells_after)
        if wants_through and delta != holes - opened:
            raise KernelError(
                f"{holes} holes were drilled through {body_name!r} and the "
                f"count of holes through the part moved by {delta}, where "
                f"{holes - opened} was expected. "
                + (f"Some of them stopped inside the wall: depth_mm "
                   f"({depth_mm}) is measured from the surface inward and "
                   f"has to be MORE than the wall is thick."
                   if delta < holes - opened else
                   "More passages opened than holes were drilled, so they "
                   "are running into each other or into a feature already "
                   "there.")
                + " State through='no' if these were meant to be blind")
        if not wants_through and (delta != 0 or opened):
            raise KernelError(
                f"these holes were stated blind and they came out of the "
                f"far side of {body_name!r} (holes through the part "
                f"{genus_before} -> {genus_after}). Reduce depth_mm below "
                f"the wall thickness, or state through='yes'")
    if not wants_through:
        want = holes * math.pi / 4.0 * hole_dia_mm * hole_dia_mm * depth_mm
        got = before - result.Volume
        if got < 0.6 * want:
            raise KernelError(
                f"the field removed {got:.1f} mm3 of the {want:.1f} mm3 it "
                f"describes, so most of it is cutting air — the stated "
                f"surface diameters do not match where the material is")
    model.set_shape(obj, result)
    model.log("HoleFeature", base="Perforation", body=body_name, count=holes)


# ── radial_ribs ─────────────────────────────────────────────────────────────

def radial_ribs(body_name, count, from_z_mm, to_z_mm, surface_dia_bottom_mm,
                surface_dia_top_mm, thickness_mm, height_bottom_mm,
                height_top_mm, operation="raise"):
    """Flat ribs standing off a round side, or grooves sunk into it, whose
    height may differ at the two ends."""
    n = int(count)
    if n < 1 or n > MAX_RIBS:
        raise KernelError(
            f"a rib ring is 1 to {MAX_RIBS} ribs; {n} was asked for")
    obj, shape, lo, hi, r_widest = _band(body_name, from_z_mm, to_z_mm,
                                         "run of ribs")
    h_lo, h_hi = float(height_bottom_mm), float(height_top_mm)
    if h_lo < 0 or h_hi < 0:
        raise KernelError(
            f"height_bottom_mm {h_lo} and height_top_mm {h_hi} are how far "
            f"the rib stands off the surface, outward for a raise and inward "
            f"for a cut — neither can be negative")
    if h_lo <= 0 and h_hi <= 0:
        raise KernelError(
            "both ends stand 0 mm off the surface, so there is no rib — give "
            "at least one end a real height. Zero at ONE end is the "
            "converging rib")
    r_lo, r_hi = surface_dia_bottom_mm / 2.0, surface_dia_top_mm / 2.0
    _not_wider(body_name, r_widest, (("surface_dia_bottom_mm", r_lo),
                                     ("surface_dia_top_mm", r_hi)))
    if n > 1:
        r_tight = min(r_lo, r_hi)
        spacing = 2.0 * r_tight * math.sin(math.pi / n)
        if spacing <= thickness_mm:
            raise KernelError(
                f"{n} ribs {thickness_mm} mm thick would run into each "
                f"other: at r={r_tight:.1f} mm the centre-to-centre spacing "
                f"is {spacing:.1f} mm. Ask for fewer ribs, or a thinner one")
    cut = operation == "cut"
    dr, dz = r_hi - r_lo, hi - lo
    slant = math.hypot(dr, dz)
    nr, nz = dz / slant, -dr / slant
    if cut and min(r_lo, r_hi) - max(h_lo, h_hi) <= 0.0:
        raise KernelError(
            f"a groove {max(h_lo, h_hi)} mm deep at r="
            f"{min(r_lo, r_hi):.1f} mm reaches the axis — the two heights "
            f"are measured from the surface, so on a cut they are the "
            f"depth, not the diameter of the part")
    # The foot is sunk a millimetre past the stated surface (a raise) or
    # starts a millimetre outside it (a cut): the band is a straight cone
    # through two diameters and the real surface may bow between them.
    face = -1.0 if cut else 1.0
    half = thickness_mm / 2.0
    outline = [
        (r_lo - face * STANDOFF_MM * nr, lo - face * STANDOFF_MM * nz),
        (r_hi - face * STANDOFF_MM * nr, hi - face * STANDOFF_MM * nz),
        (r_hi + face * h_hi * nr, hi + face * h_hi * nz),
        (r_lo + face * h_lo * nr, lo + face * h_lo * nz),
    ]
    points = [V(x, -half, z) for x, z in outline]
    rib = Part.Face(Part.makePolygon(points + [points[0]])).extrude(
        V(0, thickness_mm, 0))
    if not rib.isValid() or rib.Volume <= 1e-9:
        raise KernelError("the rib's outline did not make a solid")
    before, genus_before = shape.Volume, model.genus(shape)
    result = _checked(_apply(shape, _around(rib, n), cut), "the ribs")
    pieces, genus_after = len(result.Solids), model.genus(result)
    print(f"{operation} {n} rib(s) on {body_name}: z {lo:.1f}..{hi:.1f} mm, "
          f"{thickness_mm} mm thick, standing {h_lo}..{h_hi} mm off r "
          f"{r_lo:.1f}..{r_hi:.1f} mm; pieces {pieces}; volume "
          f"{before:.1f} -> {result.Volume:.1f} mm3")
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if pieces != 1:
        raise KernelError(
            f"the ribs left {body_name!r} in {pieces} pieces. "
            + ("Some ribs do not reach the body and are loose: check the "
               "two surface diameters against the state."
               if not cut else
               "The grooves cut the part apart: they are deeper than the "
               "material behind them."))
    if not cut and result.Volume <= before + 1e-6:
        raise KernelError(
            "the ribs added no material — at that radius they sit inside "
            "the surface, so nothing is standing proud of anything")
    if cut and result.Volume >= before - 1e-6:
        raise KernelError(
            "the grooves removed no material — at that radius they sit "
            "outside the surface")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after != genus_before):
        raise KernelError(
            f"the ribs changed the count of holes through {body_name!r} "
            f"{genus_before} -> {genus_after}. A rib stands on the surface "
            f"and a groove sinks into it; neither opens a passage. A groove "
            f"deeper than the wall has gone through into the cavity — "
            f"reduce the two heights below the wall thickness")
    model.set_shape(obj, result)
    model.log("JoinFeature" if not cut else "CutFeature", base="Ribs",
              body=body_name, count=n)


# ── angled_cut ──────────────────────────────────────────────────────────────

def angled_cut(body_name, center_z_mm, angle_deg, tilt_about="y",
               keep="below"):
    """Trim a body along a tilted plane through (0, 0, center_z)."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    ang = float(angle_deg)
    if abs(ang) < 0.5:
        raise KernelError(
            f"an angled cut of {ang} deg is a flat trim, and the face it "
            f"would make cannot be told from one the body already has. Use "
            f"cut_pocket or face_pocket for a square cut")
    if abs(ang) > 80.0:
        raise KernelError(
            f"{ang} deg is nearly vertical: at that angle 'below' stops "
            f"meaning anything. Cut it as a pocket from the side instead")
    bb = model.bbox(shape)
    if not (bb.ZMin - 0.001 <= center_z_mm <= bb.ZMax + 0.001):
        raise KernelError(
            f"the cut passes through z={center_z_mm} mm on the axis, and "
            f"{body_name!r} runs z {bb.ZMin:.1f}..{bb.ZMax:.1f} mm — the "
            f"plane misses the part entirely")
    keep_below = keep == "below"
    pad = 10.0
    if tilt_about == "y":                    # rises toward +x
        u_half = max(abs(bb.XMin), abs(bb.XMax)) + pad
        v_half = max(abs(bb.YMin), abs(bb.YMax)) + pad
    else:                                    # rises toward +y
        u_half = max(abs(bb.YMin), abs(bb.YMax)) + pad
        v_half = max(abs(bb.XMin), abs(bb.XMax)) + pad
    slope = math.tan(math.radians(ang))
    z_at_lo = center_z_mm - u_half * slope
    z_at_hi = center_z_mm + u_half * slope
    far = (max(bb.ZMax, z_at_lo, z_at_hi) + pad if keep_below
           else min(bb.ZMin, z_at_lo, z_at_hi) - pad)
    outline = [(-u_half, z_at_lo), (u_half, z_at_hi), (u_half, far),
               (-u_half, far)]
    if tilt_about == "y":
        points = [V(u, -v_half, z) for u, z in outline]
        across = V(0, 2.0 * v_half, 0)
    else:
        points = [V(-v_half, u, z) for u, z in outline]
        across = V(2.0 * v_half, 0, 0)
    wedge = Part.Face(Part.makePolygon(points + [points[0]])).extrude(across)
    before = shape.Volume
    result = helpers.one_solid(shape.cut(wedge))
    if result.isNull() or not result.Solids or result.Volume <= 1e-9:
        raise KernelError(
            f"the cut removed {body_name!r} entirely — the surviving side "
            f"of the plane holds none of it. Check center_z_mm against the "
            f"body's own z range, and which side `keep` names")
    _checked(result, "the cut")
    print(f"trimmed {body_name} at {ang} deg about {tilt_about} through "
          f"z={center_z_mm} mm, keeping the side {keep}: volume "
          f"{before:.1f} -> {result.Volume:.1f} mm3")
    if result.Volume >= before - 1e-6:
        raise KernelError(
            f"the cut removed nothing — the whole of {body_name!r} is "
            f"already on the {keep} side of that plane. Move center_z_mm "
            f"into the part, or swap which side `keep` names")
    if len(result.Solids) != 1:
        raise KernelError(
            f"the plane cut {body_name!r} into {len(result.Solids)} separate "
            f"pieces. A plane through a part that is not convex can do that "
            f"— trim it somewhere else")
    # The face this exists to make: flat, facing the way the plane does, and
    # LYING ON the plane. Both halves are asked of the SAME face: a face at
    # the right angle somewhere else is a different cut, and a body may
    # already carry one.
    sin_a, cos_a = math.sin(math.radians(ang)), math.cos(math.radians(ang))
    want = ((-sin_a, 0.0, cos_a) if tilt_about == "y"
            else (0.0, -sin_a, cos_a))
    if not keep_below:
        want = tuple(-c for c in want)
    nearest = None                       # (degrees off, mm off the plane)
    for f in result.Faces:
        if not model.is_planar(f):
            continue
        nx, ny, nz = model.outward(f)
        dot = nx * want[0] + ny * want[1] + nz * want[2]
        off_by = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
        c = f.CenterOfMass
        horizontal = c.x if tilt_about == "y" else c.y
        off_plane = abs(c.z - (center_z_mm + horizontal * slope)) * cos_a
        made = off_by <= 0.5 and off_plane <= 0.01
        key = (not made, off_by, off_plane)
        if nearest is None or key < nearest[0]:
            nearest = (key, off_by, off_plane)
    if nearest is None:
        raise KernelError(
            f"{body_name!r} carries no flat face at all after the cut")
    (missing, _, _), off_by, off_plane = nearest
    print(f"the cut face is {off_by:.2f} deg off the {ang} deg asked for, "
          f"and {off_plane:.3f} mm off the plane")
    if missing:
        raise KernelError(
            f"no face of {body_name!r} lies on a plane cut at {ang} deg "
            f"about {tilt_about} through z={center_z_mm}: the nearest is "
            f"{off_by:.2f} deg and {off_plane:.2f} mm away from it. The "
            f"material came off, but not along the plane that was asked for")
    model.set_shape(obj, result)
    model.log("CutFeature", base="AngledCut", body=body_name,
              angle_deg=ang)


# ── emboss_text ─────────────────────────────────────────────────────────────

_FONT_NAMES = ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf")


def font_path():
    """The font labels are drawn in, or None when there is none.

    Athena's own `fonts/` folder beside the kernel wins, then the fonts the
    CAD kernel ships with.
    """
    folders = [os.path.join(os.environ.get("ATHENA_KERNEL_HOME", ""), "fonts"),
               os.path.join(App.getHomePath(), "fonts"),
               os.path.join(App.getResourceDir(), "fonts")]
    for folder in folders:
        for name in _FONT_NAMES:
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return path
    return None


def _letters(label, size, font):
    faces = []
    for wires in Part.makeWireString(label, font, size, 0.0):
        if wires:                                # a space draws nothing
            faces.append(Part.makeFace(wires, "Part::FaceMakerBullseye"))
    return faces


def emboss_text(body_name, text, center_x_mm, center_y_mm, base_z_mm,
                cap_height_mm, depth_mm, mode="engrave"):
    """A label on a flat, upward-facing surface: cut in, or standing proud."""
    obj = model.get_body(body_name)
    shape = model.shape_of(obj)
    label = str(text).strip()
    if not label:
        raise KernelError("the label is empty")
    if len(label) > MAX_LABEL_CHARS:
        raise KernelError(
            f"a label is at most {MAX_LABEL_CHARS} characters; this one is "
            f"{len(label)}. Every letter is its own cut")
    font = font_path()
    if font is None:
        raise KernelError(
            "no font was found to draw the label in. Leave the label off "
            "rather than building the part without it silently")
    # The size the font takes is not the height of a capital, so measure one.
    reference = Part.makeCompound(_letters("H", 10.0, font))
    cap = model.bbox(reference).YLength
    try:
        faces = _letters(label, 10.0 * cap_height_mm / cap, font)
    except Exception as exc:
        raise KernelError(
            f"the label {label!r} could not be drawn: {exc}") from None
    if not faces:
        raise KernelError(f"the label {label!r} draws nothing")
    flat = Part.makeCompound(faces)
    fb = model.bbox(flat)
    raised = mode == "raise"
    # Engraved: from the floor of the letters up through the surface.
    # Raised: from a little under the surface, so the letters share a volume
    # with the part, to their tops.
    sunk = 0.2 if raised else depth_mm
    flat.translate(V(center_x_mm - (fb.XMin + fb.XMax) / 2.0,
                     center_y_mm - cap_height_mm / 2.0,
                     base_z_mm - sunk))
    letters = flat.extrude(V(0, 0, sunk + (depth_mm if raised else 0.5)))
    want = flat.Area * depth_mm
    before, genus_before = shape.Volume, model.genus(shape)
    result = _checked(_apply(shape, letters.Solids, not raised), "the label")
    moved = (result.Volume - before) if raised else (before - result.Volume)
    pieces, genus_after = len(result.Solids), model.genus(result)
    print(f"{mode}d {label!r} on {body_name} at {cap_height_mm} mm cap, "
          f"{fb.XLength:.1f} mm wide; "
          f"volume {before:.1f} -> {result.Volume:.1f} mm3 "
          f"({moved:.1f} of the {want:.1f} mm3 the letters describe)")
    if pieces != 1:
        raise KernelError(
            f"the label left {body_name!r} in {pieces} pieces. "
            + ("Some letters stand clear of the part: base_z_mm "
               f"{base_z_mm} is above the surface, or they land off its "
               "edge." if raised else
               "The letters are as deep as the part is thick, so the middle "
               "of an O has fallen out. Reduce depth_mm."))
    # The letters' own area times the depth is what a label on a flat
    # surface must move. Less: they land off the edge, or base_z_mm is not
    # the surface. More (engraving): base_z_mm is below the surface and the
    # cut has taken what was above it.
    if not (0.98 * want <= moved <= 1.02 * want):
        raise KernelError(
            f"{'raising' if raised else 'engraving'} {label!r} moved "
            f"{moved:.1f} mm3 where letters this size, {depth_mm} mm deep, "
            f"move {want:.1f}. base_z_mm {base_z_mm} is not the flat surface "
            f"the letters sit on, or they land off the edge of {body_name!r}")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after != genus_before):
        raise KernelError(
            f"the label changed the count of holes through {body_name!r} "
            f"{genus_before} -> {genus_after}: it has cut through. Reduce "
            f"depth_mm below the thickness of the part")
    model.set_shape(obj, result)
    model.log("JoinFeature" if raised else "CutFeature", base="Text",
              body=body_name, text=label)
