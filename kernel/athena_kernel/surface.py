"""Operations that work ON A SURFACE: flutes, ribs, perforations, a slanted
face, a label.

Flutes, ribs and perforations stand on the surface the body ACTUALLY has,
read off the body at each feature's own azimuth (see "reading the surface"
below). They used to stand on a straight cone through two diameters the plan
stated, and a vase that bulges is nowhere near that cone.

On Fusion every one of these built ONE feature in the xZ plane and patterned
it about Z, because a sketch is planar and that was the only vertical plane
the catalog could name. Here each feature is drawn in the xZ plane from the
surface read at its own azimuth, then turned into place: on a round body
every copy comes out the same, and on one that is not round each still
lands on the side it stands on.

Every operation checks its own outcome and raises, the rule `ops.py` states.
"""
import math
import os
import sys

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
#: feature's feet are sunk into it, so that it shares a volume with the body
#: rather than meeting it along a face.
STANDOFF_MM = 1.0


# ── reading the surface ─────────────────────────────────────────────────────
#
# Every feature here used to be placed on a STRAIGHT CONE through the two
# diameters the plan stated at the band's ends. Run 20261012_204700 (MAX-47)
# asked for a vase with vertical ribs; the vase bulges from Ø46 to Ø82 and
# back to Ø38, so ribs drawn up the Ø46-to-Ø38 cone ran up through the
# cavity, the count of holes through the part went 0 -> 8, and the refusal
# blamed the groove depth. The builder lowered a rib height it did not need
# to lower, again and again, and the run ended `completed` with no ribs. A
# flute band on the same vase did worse: it "succeeded", cutting 16 mm3 out of
# the inside of the floor and neck.
#
# So the surface is READ off the body. The body is cut by the half-plane at
# a feature's azimuth (one boolean), and every height after that is arithmetic
# on the outline of that section: where the outer surface is, how much
# material lies behind it along any direction, and where there is none. A
# feature is drawn through those readings.
#
# THE STATED SURFACE DIAMETERS ARE IGNORED. `surface_dia_mm`,
# `surface_dia_bottom_mm` and `surface_dia_top_mm` are still accepted,
# because the plan repair, the design checks and Fusion's templates read
# them, but on the kernel the body answers the question they asked, and it
# answers it at every height rather than two. They are printed beside what
# was measured, never used and never refused. `ops.groove` is the one
# exception: a ring turned about the axis has no single side to read, so it
# reads the body all round and falls back to the stated diameter only where
# the body is not round. It says so.

#: How far apart the surface is read along a feature's height. A feature is
#: drawn through the readings as a spline, so this is not a facet size.
READ_STEP_MM = 2.0
MAX_READINGS = 200
#: Where the profile turns by more than this between two readings it has a
#: corner (a shoulder, a chamfer), and the spline is broken there: drawn
#: round a corner it would overshoot.
KINK_DEG = 15.0
#: Azimuths read round a ring, and how closely they must agree for the body
#: to count as round there. A shelled revolve measured round to 0.002 mm.
RING_AZIMUTHS = 12
ROUND_TOL_MM = 0.05
#: A ray leaving a point on the surface can meet the surface it left, at a
#: vertex or where the section is tangent, within this distance. No wall is
#: that thin.
_SELF_HIT_MM = 0.01
#: How closely a section's curved edges are followed when read.
_DEFLECTION_MM = 0.002
#: Most sections a lofted flute is drawn through, per smooth run.
_MAX_LOFT_SECTIONS = 25


class _Meridian:
    """The body cut by the half-plane at one azimuth, as (r, z) segments.

    r is measured outward along the azimuth, z up. One boolean makes it;
    every reading after that is arithmetic on the segments.
    """

    def __init__(self, shape, deg):
        bb = model.bbox(shape)
        reach = math.hypot(max(abs(bb.XMin), abs(bb.XMax)),
                           max(abs(bb.YMin), abs(bb.YMax))) + 10.0
        a = math.radians(deg)
        ux, uy = math.cos(a), math.sin(a)
        lo, hi = bb.ZMin - 1.0, bb.ZMax + 1.0
        corners = [V(0, 0, lo), V(reach * ux, reach * uy, lo),
                   V(reach * ux, reach * uy, hi), V(0, 0, hi)]
        cut = shape.common(Part.Face(Part.makePolygon(corners + [corners[0]])))
        self.deg = deg
        self.segs = []
        for edge in cut.Edges:
            pts = [(q.x * ux + q.y * uy, q.z)
                   for q in edge.discretize(Deflection=_DEFLECTION_MM)]
            self.segs += zip(pts, pts[1:])
        zs = [z for seg in self.segs for _r, z in seg]
        self.z_min = min(zs) if zs else None
        self.z_max = max(zs) if zs else None

    def _crossings(self, at):
        return sorted(r1 + (at - z1) * (r2 - r1) / (z2 - z1)
                      for (r1, z1), (r2, z2) in self.segs
                      if z1 <= at < z2 or z2 <= at < z1)

    def spans(self, z):
        """The stretches of material along the ray at height *z*, as
        (r_in, r_out) from the axis outward; [] where there is none."""
        for at in (z, z + 1e-4, z - 1e-4):
            xs = self._crossings(at)
            if len(xs) % 2 == 0:
                return list(zip(xs[0::2], xs[1::2]))
        # Still odd. Measured on a shelled bulging vase (run 20261023_200458,
        # stations 20,0,2;27,20,4;40,100,4;27,180,2;20,200): the shell's
        # inner wall has a 0.14 mm sliver at the belly that a section cannot
        # trace, so for that stretch of z one crossing is missing. Bridge it:
        # read above and below the gap and, when both pair up the same way,
        # take the middle. A guess at the missing crossing is not made.
        for reach in (0.25, 0.5, 1.0):
            below, above = (self._crossings(z - reach),
                            self._crossings(z + reach))
            if len(below) == len(above) and len(below) % 2 == 0:
                xs = [(a + b) / 2.0 for a, b in zip(below, above)]
                return list(zip(xs[0::2], xs[1::2]))
        raise KernelError(
            f"the body's section at {self.deg:.0f} deg could not be read at "
            f"z={z:.2f} mm: the ray there crosses its outline an odd number "
            f"of times, here and a quarter, half and whole millimetre either "
            f"side, so which side is material cannot be told. Move the "
            f"band's ends")

    def outer(self, z):
        """The radius of the outer surface at height *z*, or None."""
        spans = self.spans(z)
        return spans[-1][1] if spans else None

    def material_along(self, r, z, dr, dz):
        """How far from (r, z), a point on the surface, the material goes
        along the unit direction (dr, dz) before it ends."""
        best = None
        for (r1, z1), (r2, z2) in self.segs:
            er, ez = r2 - r1, z2 - z1
            den = dr * ez - dz * er
            if abs(den) < 1e-12:
                continue
            qr, qz = r1 - r, z1 - z
            t = (qr * ez - qz * er) / den
            s = (qr * dz - qz * dr) / den
            if t > _SELF_HIT_MM and -1e-9 <= s <= 1.0 + 1e-9 and (
                    best is None or t < best):
                best = t
        return best if best is not None else math.inf


def _meridians(shape, count):
    """One meridian at each of *count* azimuths evenly round Z, from 0."""
    return [_Meridian(shape, 360.0 * k / count) for k in range(count)]


def _heights(lo, hi):
    n = max(4, min(MAX_READINGS, int(math.ceil((hi - lo) / READ_STEP_MM))))
    return [lo + (hi - lo) * i / n for i in range(n + 1)]


def _no_surface(body_name, what, mer, lo, hi, bare):
    """The refusal for a band that leaves the surface: where, and by how
    much."""
    def mm(v):
        return round(v, 1) + 0.0            # never "-0.0"

    head = (f"the {what} runs z {lo:.1f}..{hi:.1f} mm, and read at "
            f"{mer.deg:.0f} deg round {body_name!r} there is no surface "
            f"under it from z {min(bare):.1f} to {max(bare):.1f} mm: ")
    if mer.z_min is None:
        return head + "the body has nothing on that side of the axis at all"
    if max(bare) > mer.z_max - 1e-3:
        return head + (
            f"the body ends at z={mm(mer.z_max):.1f} mm, so the {what} "
            f"overruns its top by {mm(hi - mer.z_max):.1f} mm. Bring to_z_mm "
            f"down to "
            f"{mm(mer.z_max):.1f} mm or less")
    if min(bare) < mer.z_min + 1e-3:
        return head + (
            f"the body starts at z={mm(mer.z_min):.1f} mm, so the {what} "
            f"hangs {mm(mer.z_min - lo):.1f} mm below it. Bring from_z_mm up "
            f"to "
            f"{mm(mer.z_min):.1f} mm or more")
    return head + (
        f"that is an opening in the side, and the {what} would bridge it. "
        f"Move the band clear of z {min(bare):.1f}..{max(bare):.1f} mm, or "
        f"stop it short of the opening")


def _profile(mer, lo, hi, body_name, what):
    """(r, z, at) on the outer surface up the band: the radius, the height
    the feature is drawn at, and the height it was read at (the two ends are
    read a hair inside, where a flat end face would make a reading on the
    face's own plane ambiguous)."""
    heights = _heights(lo, hi)
    nudge = min(0.01, (hi - lo) / 100.0)
    out, bare = [], []
    for i, z in enumerate(heights):
        at = (z + nudge if i == 0 else
              z - nudge if i == len(heights) - 1 else z)
        r = mer.outer(at)
        if r is None:
            bare.append(z)
        else:
            out.append((r, z, at))
    if bare:
        raise KernelError(_no_surface(body_name, what, mer, lo, hi, bare))
    return out


def _normals_and_kinks(points):
    """At each (r, z) point of a profile read upward: the outward unit
    normal, and the MITER, the vector to the point one unit off both
    segments that meet there; and the indices where the profile turns a
    corner.

    An offset drawn along the miters keeps a straight run straight right up
    to a corner, where along the bisector the corner point would sit short
    of the run's own offset line and bend it into a spline that overshoots.
    """
    seg_normals = []
    for (r1, z1), (r2, z2) in zip(points, points[1:]):
        length = math.hypot(r2 - r1, z2 - z1)
        seg_normals.append(((z2 - z1) / length, -(r2 - r1) / length))
    kinks, normals, miters = [], [], []
    for i in range(len(points)):
        a = seg_normals[max(0, i - 1)]
        b = seg_normals[min(i, len(seg_normals) - 1)]
        dot = a[0] * b[0] + a[1] * b[1]
        if 0 < i < len(points) - 1 and math.degrees(
                math.acos(max(-1.0, min(1.0, dot)))) > KINK_DEG:
            kinks.append(i)
        sr, sz = a[0] + b[0], a[1] + b[1]
        length = math.hypot(sr, sz)
        normals.append((sr / length, sz / length))
        # |miter| = 1 / cos(half the turn); held to the length a corner of
        # about 140 degrees gives, past which a spike is not an offset.
        scale = 1.0 / max(0.35, 1.0 + dot)
        miters.append((sr * scale, sz * scale))
    return normals, miters, kinks


def _runs(points, kinks):
    """*points* split at each corner; every run shares its end points."""
    cuts = [0] + list(kinks) + [len(points) - 1]
    return [points[a:b + 1] for a, b in zip(cuts, cuts[1:])]


def _straight(run):
    (r0, z0), (r1, z1) = run[0], run[-1]
    length = math.hypot(r1 - r0, z1 - z0)
    return all(abs((r - r0) * (z1 - z0) - (z - z0) * (r1 - r0)) / length
               < 1e-4 for r, z in run)


def _chain(points, kinks, to3d):
    """Edges through (r, z) points: a line along a straight run, a spline
    along a curved one, broken at every corner."""
    edges = []
    for run in _runs(points, kinks):
        if len(run) == 2 or _straight(run):
            edges.append(Part.makeLine(to3d(*run[0]), to3d(*run[-1])))
        else:
            spline = Part.BSplineCurve()
            spline.interpolate([to3d(r, z) for r, z in run])
            edges.append(spline.toShape())
    return edges


def _turned(solid, deg):
    """*solid*, drawn at azimuth 0, turned to *deg* about Z."""
    if deg:
        solid.rotate(V(0, 0, 0), V(0, 0, 1), deg)
    return solid


def _too_deep(body_name, what, deg, offending):
    """The refusal for a cut deeper than the material behind it: where, and
    by how much. *offending* holds (z, reach, material, at_axis)."""
    z, reach, wall, at_axis = max(offending, key=lambda o: o[1] - o[2])
    zs = [o[0] for o in offending]
    stretch = (f"z {min(zs):.1f}..{max(zs):.1f} mm" if len(zs) > 1
               else f"z={zs[0]:.1f} mm")
    behind = (f"there is {wall:.1f} mm of material before the axis"
              if at_axis else f"the wall is {wall:.1f} mm thick")
    excess = reach - wall
    over = (f"{excess:.1f} mm too deep" if excess > 0.05 else
            "right up to the far side, which leaves nothing")
    return (f"the {what} would break through {body_name!r} read at "
            f"{deg:.0f} deg, over {stretch}: at z={z:.1f} mm {behind} and the "
            f"{what} go {reach:.1f} mm into it, {over}. Go in less than "
            f"{wall:.1f} mm there, or move the band off the thin stretch")


def _measured(body_name, stated, readings):
    """Print what the plan stated beside what the body measures. The stated
    value is not used; this is so the log shows how far off it was."""
    if not stated:
        return
    widest = max(readings, key=lambda p: p[0])
    print(f"stated surface {stated} (not used); {body_name} measures "
          f"Ø{2 * readings[0][0]:.1f} at z={readings[0][1]:.1f}, "
          f"Ø{2 * readings[-1][0]:.1f} at z={readings[-1][1]:.1f} and is "
          f"widest, Ø{2 * widest[0]:.1f}, at z={widest[1]:.1f}")


def _stated(*pairs):
    return ", ".join(f"{name} Ø{value}" for name, value in pairs
                     if value is not None and value != 0) or None


def ring_profile(shape, lo, hi):
    """The outer surface up a ring turned about Z, as ((r, z, at) readings,
    the meridian at 0 deg) when the body is round there; else None, with the
    reason printed.

    Read at RING_AZIMUTHS azimuths. Heights past the body's own ends take
    the reading nearest them, so a ring can hang off a rim.
    """
    mers = _meridians(shape, RING_AZIMUTHS)
    heights = _heights(lo, hi)
    nudge = min(0.01, (hi - lo) / 100.0)
    table = []
    for mer in mers:
        row = []
        for i, z in enumerate(heights):
            at = (z + nudge if i == 0 else
                  z - nudge if i == len(heights) - 1 else z)
            row.append((mer.outer(at), z, at))
        table.append(row)
    for row in table[1:]:
        for (r0, z, _), (r, _, _) in zip(table[0], row):
            if (r0 is None) != (r is None) or (
                    r is not None and abs(r - r0) > ROUND_TOL_MM):
                print(f"not round at z={z:.1f}: "
                      f"{'nothing' if r0 is None else f'Ø{2 * r0:.2f}'} at 0 "
                      f"deg, {'nothing' if r is None else f'Ø{2 * r:.2f}'} "
                      f"at another azimuth")
                return None
    readable = [p for p in table[0] if p[0] is not None]
    if not readable:
        return None
    out = []
    for r, z, at in table[0]:
        if r is None:
            r = min(readable, key=lambda p: abs(p[1] - z))[0]
        out.append((r, z, at))
    return out, mers[0]


# ── shared ──────────────────────────────────────────────────────────────────

def _band(body_name, from_z_mm, to_z_mm, what):
    """The body, its shape and the band, checked against the body's own
    height."""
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
    return obj, shape, lo, hi


def _apply(shape, tools, cut):
    result = shape.cut(tools) if cut else shape.fuse(tools)
    return helpers.one_solid(result)


def _checked(result, what):
    if result is None or result.isNull() or not result.isValid():
        raise KernelError(f"{what} produced an invalid solid")
    return result


# ── flute_band ──────────────────────────────────────────────────────────────

def _flute_piece(run, fr):
    """One flute along a smooth run of (axis radius, z) points: horizontal
    circles of radius *fr* centred on them, lofted."""
    (a0, z0), (a1, z1) = run[0], run[-1]
    if len(run) == 2 or _straight(run):
        if abs(a1 - a0) < 1e-9:
            return Part.makeCylinder(fr, z1 - z0, V(a0, 0, z0), V(0, 0, 1))
        # A cutter that follows a taper: an oblique cylinder between the
        # two ends.
        ends = [Part.Wire(Part.makeCircle(fr, V(a, 0, z), V(0, 0, 1)))
                for a, z in (run[0], run[-1])]
        return Part.makeLoft(ends, True, True)
    step = max(1, math.ceil((len(run) - 1) / (_MAX_LOFT_SECTIONS - 1)))
    picks = list(range(0, len(run), step))
    if picks[-1] != len(run) - 1:
        picks.append(len(run) - 1)
    sections = [Part.Wire(Part.makeCircle(fr, V(run[i][0], 0, run[i][1]),
                                          V(0, 0, 1))) for i in picks]
    return Part.makeLoft(sections, True, False)


def flute_band(body_name, count, flute_dia_mm, depth_mm, from_z_mm, to_z_mm,
               surface_dia_mm=None, surface_dia_bottom_mm=None,
               surface_dia_top_mm=None, operation="cut"):
    """A ring of evenly spaced round flutes: cut in, or raised as ribs.

    The three surface diameters are accepted and NOT USED: each flute
    follows the surface read at its own azimuth.
    """
    n = int(count)
    if n < 3 or n > MAX_FLUTES:
        raise KernelError(
            f"a flute band is 3 to {MAX_FLUTES} flutes; {n} was asked for. "
            f"One or two is a pocket, not a band — use cut_pocket")
    obj, shape, lo, hi = _band(body_name, from_z_mm, to_z_mm, "band")
    cut = operation == "cut"
    fr = flute_dia_mm / 2.0
    if not cut and flute_dia_mm <= depth_mm:
        raise KernelError(
            f"a raised flute Ø{flute_dia_mm} mm cannot stand {depth_mm} mm "
            f"proud — its inner edge would sit clear of the surface and the "
            f"ribs would be loose. Make flute_dia_mm larger than depth_mm, "
            f"or cut the band instead of raising it")
    mers = _meridians(shape, n)
    profiles = [_profile(mer, lo, hi, body_name, "band") for mer in mers]
    _measured(body_name, _stated(("surface_dia_mm", surface_dia_mm),
                                 ("surface_dia_bottom_mm",
                                  surface_dia_bottom_mm),
                                 ("surface_dia_top_mm", surface_dia_top_mm)),
              profiles[0])
    # How far into the surface a flute reaches: a cut goes depth_mm in, and a
    # raised one stands depth_mm proud with the rest of its circle sunk into
    # the body. Either must stop short of the cavity: a raised flute whose
    # foot lands tangent to the inner wall makes an invalid solid.
    reach_in = depth_mm if cut else flute_dia_mm - depth_mm
    what = "flutes" if cut else "flutes' feet"
    for mer, prof in zip(mers, profiles):
        offending = []
        for r, z, at in prof:
            wall = mer.material_along(r, at, -1.0, 0.0)
            if reach_in >= wall - 1e-6:
                offending.append((z, reach_in, wall, r - wall < 1e-3))
        if offending:
            raise KernelError(
                _too_deep(body_name, what, mer.deg, offending)
                + ("" if cut else
                   f". A raised flute Ø{flute_dia_mm} mm standing "
                   f"{depth_mm} mm proud sinks {reach_in:g} mm into the body; "
                   f"make flute_dia_mm closer to depth_mm"))

    def axis_r(r):
        return (r - depth_mm + fr) if cut else (r + depth_mm - fr)

    # Exact, not a heuristic: n equal circles centred on a circle of radius r
    # sit 2r sin(pi/n) apart along the chord and the nearest pair is always
    # adjacent, so they overlap exactly when that falls under the diameter.
    # Overlapping flutes merge, and a part asked for twelve comes out with
    # six while the volume still moves and the body is still one piece.
    r_tight = min(axis_r(r) for prof in profiles for r, _z, _at in prof)
    spacing = 2.0 * r_tight * math.sin(math.pi / n)
    if spacing <= flute_dia_mm:
        raise KernelError(
            f"{n} flutes of Ø{flute_dia_mm} mm overlap each other: at "
            f"r={r_tight:.1f} mm the centre-to-centre spacing is "
            f"{spacing:.1f} mm, so reduce flute_dia_mm below that or ask "
            f"for fewer flutes")
    tools = []
    for mer, prof in zip(mers, profiles):
        axis = [(axis_r(r), z) for r, z, _at in prof]
        _normals, _miters, kinks = _normals_and_kinks(axis)
        tools += [_turned(_flute_piece(run, fr), mer.deg)
                  for run in _runs(axis, kinks)]
    before, genus_before = shape.Volume, model.genus(shape)
    result = _checked(_apply(shape, tools, cut), "the band")
    pieces = len(result.Solids)
    genus_after = model.genus(result)
    radii = [r for prof in profiles for r, _z, _at in prof]
    print(f"{operation} {n} flutes Ø{flute_dia_mm} mm on {body_name}: "
          f"z {lo:.1f}..{hi:.1f} mm, {depth_mm} mm off the surface read at "
          f"each (r {min(radii):.1f}..{max(radii):.1f} mm); pieces {pieces}; "
          f"volume {before:.1f} -> {result.Volume:.1f} mm3")
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if pieces != 1:
        raise KernelError(
            f"the band left {body_name!r} in {pieces} pieces. Cut, it has "
            f"severed the body; raised, some flutes stand clear of the "
            f"surface and are loose")
    if cut and result.Volume >= before - 1e-6:
        raise KernelError(
            "the flutes removed no material — they never reached the "
            "surface")
    if not cut and result.Volume <= before + 1e-6:
        raise KernelError(
            "the ribs added no material — at that radius they sit inside "
            "the surface, so nothing is standing proud of anything")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after > genus_before):
        raise KernelError(
            f"the flutes went THROUGH {body_name!r} — the count of holes "
            f"through the part went {genus_before} -> {genus_after}. They "
            f"are deeper than the wall somewhere between two readings of "
            f"the surface, {READ_STEP_MM} mm apart, so the band has opened "
            f"the cavity to the outside. Reduce depth_mm")
    model.set_shape(obj, result)
    model.log("CutFeature" if cut else "JoinFeature", base="FluteBand",
              body=body_name, count=n)


# ── perforate_surface ───────────────────────────────────────────────────────

def perforate_surface(body_name, hole_dia_mm, count, from_z_mm, to_z_mm,
                      surface_dia_bottom_mm, surface_dia_top_mm, depth_mm,
                      rings=1, through="yes"):
    """Rings of round holes drilled into a round side, along its normal.

    The two surface diameters are accepted and NOT USED: each hole is
    drilled along the normal of the surface read at its own azimuth.
    """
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
    obj, shape, lo, hi = _band(body_name, from_z_mm, to_z_mm,
                               "band of holes")
    dz = hi - lo
    placed = [lo + (j + 1.0) / (rings + 1.0) * dz for j in range(rings)]
    # The slope is read this far either side of a ring, well inside the gap
    # to the next one.
    reach = min(0.5, dz / (4.0 * (rings + 1.0)))
    mers = _meridians(shape, n)
    sites = []                       # per azimuth: (z, r, nr, nz) per ring
    for mer in mers:
        row = []
        for z in placed:
            r = mer.outer(z)
            below, above = mer.outer(z - reach), mer.outer(z + reach)
            if r is None or below is None or above is None:
                raise KernelError(_no_surface(body_name, "band of holes",
                                              mer, lo, hi, [z]))
            # The surface runs (dr, dz) in the meridian, so its outward
            # normal is (dz, -dr): radial on a straight side, tilted on a
            # dome. A hole drilled radially into a dome enters at a slant
            # and can miss the wall.
            tr, tz = above - below, 2.0 * reach
            length = math.hypot(tr, tz)
            row.append((z, r, tz / length, -tr / length))
        sites.append(row)
    _measured(body_name, _stated(("surface_dia_bottom_mm",
                                  surface_dia_bottom_mm),
                                 ("surface_dia_top_mm", surface_dia_top_mm)),
              [(r, z) for z, r, _nr, _nz in sites[0]])
    if n > 1:
        for j in range(rings):
            r_tight = min(row[j][1] for row in sites)
            spacing = 2.0 * r_tight * math.sin(math.pi / n)
            if spacing <= hole_dia_mm:
                raise KernelError(
                    f"{n} holes of Ø{hole_dia_mm} mm would run into each "
                    f"other: at r={r_tight:.1f} mm the centre-to-centre "
                    f"spacing is {spacing:.1f} mm. Ask for fewer holes, or a "
                    f"smaller diameter")
    if rings > 1:
        for mer, row in zip(mers, sites):
            gap = min(math.hypot(b[1] - a[1], b[0] - a[0])
                      for a, b in zip(row, row[1:]))
            if gap <= hole_dia_mm:
                raise KernelError(
                    f"{rings} rings across z {lo:.1f}..{hi:.1f} mm leave "
                    f"{gap:.1f} mm between them on the surface, read at "
                    f"{mer.deg:.0f} deg, which is under Ø{hole_dia_mm}. Ask "
                    f"for fewer rings, or widen the band")
    short, past, cutters = [], [], []
    for mer, row in zip(mers, sites):
        for z, r, nr, nz in row:
            if r - nr * depth_mm <= 0.0:
                raise KernelError(
                    f"a hole {depth_mm} mm deep at r={r:.1f} mm reaches the "
                    f"axis and comes out of the far side — depth_mm is "
                    f"measured from the surface INWARD, so it is the wall "
                    f"thickness plus a little, not the diameter of the part")
            wall = mer.material_along(r, z, -nr, -nz)
            if wants_through and depth_mm <= wall + 1e-6:
                short.append((wall - depth_mm, wall, z, mer.deg))
            if not wants_through and depth_mm >= wall - 1e-6:
                past.append((depth_mm - wall, wall, z, mer.deg))
            start = V(r + nr * STANDOFF_MM, 0, z + nz * STANDOFF_MM)
            drill = Part.makeCylinder(hole_dia_mm / 2.0,
                                      depth_mm + STANDOFF_MM, start,
                                      V(-nr, 0, -nz))
            cutters.append(_turned(drill, mer.deg))
    if short:
        by, wall, z, deg = max(short)
        raise KernelError(
            f"{holes} holes were to go through {body_name!r} and some of "
            f"them stopped inside the wall: read at {deg:.0f} deg, at "
            f"z={z:.1f} mm the wall along the drill is {wall:.1f} mm thick "
            f"and depth_mm {depth_mm} stops {by:.1f} mm short of the far "
            f"side. depth_mm is measured from the surface inward and has to "
            f"be MORE than {wall:.1f}. State through='no' if these were "
            f"meant to be blind")
    if past:
        by, wall, z, deg = max(past)
        raise KernelError(
            f"these holes were stated blind and they would come out of the "
            f"far side of {body_name!r}: read at {deg:.0f} deg, at "
            f"z={z:.1f} mm the wall along the drill is {wall:.1f} mm thick "
            f"and depth_mm {depth_mm} goes {by:.1f} mm past it. Reduce "
            f"depth_mm below {wall:.1f}, or state through='yes'")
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
            "the holes removed no material — they never reached the "
            "surface")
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
                   f"has to be MORE than the wall is thick, and a hole's "
                   f"edge can still be in the wall where its centre is not."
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
                f"describes, so most of it is cutting air — the surface "
                f"under the holes is not where it was read")
    model.set_shape(obj, result)
    model.log("HoleFeature", base="Perforation", body=body_name, count=holes)


# ── radial_ribs ─────────────────────────────────────────────────────────────

def radial_ribs(body_name, count, from_z_mm, to_z_mm, surface_dia_bottom_mm,
                surface_dia_top_mm, thickness_mm, height_bottom_mm,
                height_top_mm, operation="raise"):
    """Flat ribs standing off a round side, or grooves sunk into it, whose
    height may differ at the two ends.

    The two surface diameters are accepted and NOT USED: each rib stands on
    the surface read at its own azimuth, all the way up.
    """
    n = int(count)
    if n < 1 or n > MAX_RIBS:
        raise KernelError(
            f"a rib ring is 1 to {MAX_RIBS} ribs; {n} was asked for")
    obj, shape, lo, hi = _band(body_name, from_z_mm, to_z_mm, "run of ribs")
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
    cut = operation == "cut"
    what = "grooves" if cut else "ribs"
    mers = _meridians(shape, n)
    profiles = [_profile(mer, lo, hi, body_name, "run of ribs")
                for mer in mers]
    _measured(body_name, _stated(("surface_dia_bottom_mm",
                                  surface_dia_bottom_mm),
                                 ("surface_dia_top_mm", surface_dia_top_mm)),
              profiles[0])
    radii = [r for prof in profiles for r, _z, _at in prof]
    if n > 1:
        r_tight = min(radii)
        spacing = 2.0 * r_tight * math.sin(math.pi / n)
        if spacing <= thickness_mm:
            raise KernelError(
                f"{n} ribs {thickness_mm} mm thick would run into each "
                f"other: at r={r_tight:.1f} mm the centre-to-centre spacing "
                f"is {spacing:.1f} mm. Ask for fewer ribs, or a thinner one")

    def height(z):
        return h_lo + (h_hi - h_lo) * (z - lo) / (hi - lo)

    # The foot is sunk a millimetre into the surface (a raise) or starts a
    # millimetre outside it (a cut), along the surface's own normal there.
    face = -1.0 if cut else 1.0
    half = thickness_mm / 2.0

    def to3d(r, z):
        return V(r, -half, z)

    tools = []
    for mer, prof in zip(mers, profiles):
        pts = [(r, z) for r, z, _at in prof]
        normals, miters, kinks = _normals_and_kinks(pts)
        # A groove goes height(z) in; a raised rib has its foot STANDOFF_MM
        # in. Either must stop short of the cavity.
        offending = []
        for (r, z, at), (nr, nz) in zip(prof, normals):
            reach = height(z) if cut else STANDOFF_MM
            wall = mer.material_along(r, at, -nr, -nz)
            if reach > 0 and reach >= wall - 1e-6:
                offending.append((z, reach, wall, r - wall * nr < 1e-3))
        if offending:
            raise KernelError(
                _too_deep(body_name, what if cut else "ribs' feet", mer.deg,
                          offending))
        foot = [(r - face * STANDOFF_MM * mr, z - face * STANDOFF_MM * mz)
                for (r, z), (mr, mz) in zip(pts, miters)]
        top = [(r + face * height(z) * mr, z + face * height(z) * mz)
               for (r, z), (mr, mz) in zip(pts, miters)]
        last = len(pts) - 1
        edges = (_chain(foot, kinks, to3d)
                 + [Part.makeLine(to3d(*foot[-1]), to3d(*top[-1]))]
                 + _chain(top[::-1], [last - k for k in reversed(kinks)],
                          to3d)
                 + [Part.makeLine(to3d(*top[0]), to3d(*foot[0]))])
        try:
            rib = Part.Face(Part.Wire(edges)).extrude(V(0, thickness_mm, 0))
            # A rib stands off along the surface's normal, which on a sloped
            # side is not horizontal, so its ends would dip below from_z_mm
            # and rise above to_z_mm. At the foot that puts the rib's corner
            # under the base and the part no longer stands on its flat
            # (measured: a vase's base footprint 1963 -> 0 mm2). The band is
            # the band: each end is cut square at the height it was stated.
            reach = max(r for r, _z in pts) + max(h_lo, h_hi) + 5.0
            rib = rib.common(Part.makeBox(reach, thickness_mm + 2.0,
                                          hi - lo, V(0, -half - 1.0, lo)))
        except Exception:
            rib = None
        if rib is None or not rib.isValid() or rib.Volume <= 1e-9:
            raise KernelError(
                f"the rib's outline at {mer.deg:.0f} deg did not make a "
                f"solid. Standing {max(h_lo, h_hi)} mm off a surface that "
                f"curves more tightly than that, its outer edge crosses "
                f"itself: lower the heights, or shorten the run")
        tools.append(_turned(rib, mer.deg))
    before, genus_before = shape.Volume, model.genus(shape)
    result = _checked(_apply(shape, tools, cut), "the ribs")
    pieces, genus_after = len(result.Solids), model.genus(result)
    print(f"{operation} {n} rib(s) on {body_name}: z {lo:.1f}..{hi:.1f} mm, "
          f"{thickness_mm} mm thick, standing {h_lo}..{h_hi} mm off the "
          f"surface read at each (r {min(radii):.1f}..{max(radii):.1f} mm); "
          f"pieces {pieces}; volume {before:.1f} -> {result.Volume:.1f} mm3")
    print(f"holes through the part: {genus_before} -> {genus_after}")
    if pieces != 1:
        raise KernelError(
            f"the {what} left {body_name!r} in {pieces} pieces. "
            + ("Some ribs stand clear of the body and are loose."
               if not cut else
               "The grooves cut the part apart: they are deeper than the "
               "material behind them."))
    if not cut and result.Volume <= before + 1e-6:
        raise KernelError(
            "the ribs added no material — they sit inside the surface, so "
            "nothing is standing proud of anything")
    if cut and result.Volume >= before - 1e-6:
        raise KernelError(
            "the grooves removed no material — they never reached the "
            "surface")
    if (isinstance(genus_before, int) and isinstance(genus_after, int)
            and genus_after != genus_before):
        raise KernelError(
            f"the {what} changed the count of holes through {body_name!r} "
            f"{genus_before} -> {genus_after}. "
            + (f"A groove has gone through into the cavity somewhere "
               f"between two readings of the surface, {READ_STEP_MM} mm "
               f"apart: reduce the two heights"
               if cut else
               f"A rib bridges an opening in the surface it stands on, "
               f"narrower than the {READ_STEP_MM} mm the surface was read "
               f"at: move the run off it"))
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

    Intuition CAD's own `fonts/` folder beside the kernel wins, then the fonts the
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
    # FreeCAD's Windows release has no fonts folder; the same DejaVu comes with matplotlib
    more = [os.path.join(p, "matplotlib", "mpl-data", "fonts", "ttf", "DejaVuSans.ttf")
            for p in sys.path if p]
    more.append(os.path.join(os.environ.get("WINDIR", ""), "Fonts", "arial.ttf"))
    return next((p for p in more if os.path.isfile(p)), None)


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
