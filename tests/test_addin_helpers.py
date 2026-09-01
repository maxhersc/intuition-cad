"""The add-in's poly() / profile_of() / _base_footprint_mm2(), without Fusion.

The add-in `import adsk`, so it cannot be imported outside Fusion. The helper
bodies are extracted from source and exec'd against fakes that mimic only the
API surface they touch. That is weaker than a live run but strong enough to
catch the regressions these helpers exist to prevent:

  * a half-profile drawn as disconnected segments revolving into a cone;
  * "RuntimeError: 3 : Bad index parameter" telling the agent nothing;
  * a cone-on-its-apex being indistinguishable from a mug in the state.
"""

import math
import re
import types

from _harness import ROOT, check, report, section

SRC = (ROOT / "fusion_addin" / "ai_CAD_action_runner"
       / "ai_CAD_action_runner.py").read_text()


class Pt:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z

    def __repr__(self):
        return f"({self.x:.3f},{self.y:.3f},{self.z:.3f})"

    def __eq__(self, o):
        return (self.x, self.y, self.z) == (o.x, o.y, o.z)

    def __hash__(self):
        return hash((self.x, self.y, self.z))


PLANE_TYPE = "adsk::core::Plane"


class FakePlane:
    """Stands in for adsk.core.Plane: cast() succeeds only for planar geometry."""

    @staticmethod
    def classType():
        return PLANE_TYPE

    @staticmethod
    def cast(geom):
        return geom if getattr(geom, "objectType", None) == PLANE_TYPE else None


adsk = types.SimpleNamespace(core=types.SimpleNamespace(
    Point3D=types.SimpleNamespace(create=lambda x, y, z: Pt(x, y, z)),
    Plane=FakePlane,
    SurfaceTypes=types.SimpleNamespace(PlaneSurfaceType="PlaneSurfaceType"),
))


class Lines:
    def __init__(self):
        self.drawn = []

    def addByTwoPoints(self, a, b):
        self.drawn.append((a, b))
        return object()


class Arcs:
    def __init__(self):
        self.drawn = []

    def addByThreePoints(self, a, b, c):
        self.drawn.append((a, b, c))
        return object()


class Sketch:
    def __init__(self, name="S", n_profiles=0, n_curves=0):
        self.name = name
        self.sketchCurves = types.SimpleNamespace(sketchLines=Lines(),
                                                  sketchArcs=Arcs(),
                                                  count=n_curves)
        self.profiles = types.SimpleNamespace(count=n_profiles,
                                              item=lambda i: f"profile{i}")

    @property
    def lines(self):
        return self.sketchCurves.sketchLines.drawn

    @property
    def arcs(self):
        return self.sketchCurves.sketchArcs.drawn


def extract(pattern, source=SRC, dedent=0):
    m = re.search(pattern, source, re.S)
    assert m, f"could not find {pattern!r} in the add-in source"
    return "\n".join(ln[dedent:] for ln in m.group(1).splitlines())


# The sketch helpers are one contiguous block sharing two private checkers,
# so they are exec'd together rather than one regex per function — a per-
# function extract would have to re-declare that sharing here, and would go
# quiet the moment it moved.
ns = {"adsk": adsk, "math": math}
exec(extract(r"(    def _loop_points_problem\(.*?)(?=\n    def _profile_of)",
             dedent=4), ns)
exec(extract(r"(    def _profile_of\(.*?)(?=\n    exec_globals)", dedent=4), ns)
exec(extract(r"(_CURVE_KINDS = \(.*?)(?=\ndef _sketch_info)"), ns)
exec(extract(r"(def _is_planar\(face\):.*?)(?=\ndef _base_footprint_mm2)"), ns)
exec(extract(r"(def _base_footprint_mm2\(body\):.*?)(?=\ndef _body_info)"), ns)
poly, profile_of = ns["_poly"], ns["_profile_of"]
arc_poly, round_poly = ns["_arc_poly"], ns["_round_poly"]
round_loop = ns["_round_loop"]
mirror_poly = ns["_mirror_poly"]
curve_breakdown, open_ends = ns["_curve_breakdown"], ns["_open_ends"]
profile_areas = ns["_profile_areas_mm2"]
footprint, is_planar = ns["_base_footprint_mm2"], ns["_is_planar"]

section("poly() cannot produce an open loop")
s = Sketch()
poly(s, [(0, 0), (30, 0), (30, 100), (0, 100)])
drawn = s.sketchCurves.sketchLines.drawn
check("4 points → 4 segments", len(drawn) == 4, f"{len(drawn)}")
check("mm → cm conversion", drawn[1][0] == Pt(3.0, 0.0, 0.0), repr(drawn[1][0]))
check("closes back to the first point", drawn[-1][1] == drawn[0][0])
check("each segment starts where the last ended",
      all(drawn[i + 1][0] == drawn[i][1] for i in range(len(drawn) - 1)))
s2 = Sketch()
poly(s2, [(0, 0), (10, 0), (10, 10)], close=False)
check("close=False leaves it open", len(s2.sketchCurves.sketchLines.drawn) == 2)
try:
    poly(Sketch(), [(0, 0)])
    check("rejects a single point", False)
except ValueError:
    check("rejects a single point", True)

section("poly() refuses degenerate loops that used to build silently wrong")
try:
    poly(Sketch(), [(0, 0), (30, 0)])
    check("rejects 2 points when closed (no enclosed area)", False)
except ValueError as exc:
    check("rejects 2 points when closed (no enclosed area)", True)
    check("  names why: needs at least 3", "at least 3" in str(exc), str(exc))
try:
    poly(Sketch(), [(0, 0), (30, 0), (30, 0), (0, 100)])
    check("rejects a repeated point (zero-length segment)", False)
except ValueError as exc:
    check("rejects a repeated point (zero-length segment)", True)
    check("  names the duplicated coordinate", "30" in str(exc), str(exc))
s3 = Sketch()
# Last point equals the first — a degenerate CLOSING edge, but close=False
# never draws one, so this must not be rejected on that account.
poly(s3, [(0, 0), (10, 0), (10, 10), (0, 0)], close=False)
check("an open loop is NOT checked for a degenerate closing edge "
      "(close=False never draws one)",
      len(s3.sketchCurves.sketchLines.drawn) == 3)
# A bowtie: (0,0)->(10,10)->(10,0)->(0,10)->back to (0,0). The two diagonals
# cross in the middle, so this closes into TWO triangles, not one quad.
try:
    poly(Sketch(), [(0, 0), (10, 10), (10, 0), (0, 10)])
    check("rejects a self-intersecting (bowtie) loop", False)
except ValueError as exc:
    check("rejects a self-intersecting (bowtie) loop", True)
    check("  reads as a crossing, not an unrelated closure failure",
          "cross" in str(exc) and "closed loop" not in str(exc), str(exc))
# A vertex of one edge landing exactly on a non-adjacent edge's interior is
# the same ambiguity by a different route — three edges would meet at one
# point, and Fusion has no single answer for how that splits into profiles.
try:
    poly(Sketch(), [(0, 0), (20, 0), (20, 20), (10, 0), (0, 20)])
    check("rejects a vertex touching a non-adjacent edge", False)
except ValueError:
    check("rejects a vertex touching a non-adjacent edge", True)
# A CONCAVE but SIMPLE polygon must be accepted — an orientation-based
# crossing test can misfire on a non-convex shape if it is not careful, and a
# tapered vessel profile is routinely concave.
s4 = Sketch()
poly(s4, [(0, 0), (20, 0), (20, 20), (10, 5), (0, 20)])
check("a concave but simple (non-self-intersecting) polygon is accepted",
      len(s4.sketchCurves.sketchLines.drawn) == 5,
      f"{len(s4.sketchCurves.sketchLines.drawn)}")

# ═══════════════════════════════════════════════════════════════════════════
# arc_poly() / round_poly() / mirror_poly()
#
# poly() draws STRAIGHT LINES and nothing else, so every outline this system
# could build was a polygon: a D-section, a rounded tab, a teardrop, a cam had
# to be hand-written as a chain of addByTwoPoints/addByThreePoints calls with
# the endpoints matched by hand — which is the way a generated script most
# often fails to close, and the failure poly() exists to make impossible for
# the one curve type it knows.
# ═══════════════════════════════════════════════════════════════════════════

section("arc_poly() draws lines and arcs in one closed loop")
s = Sketch()
arc_poly(s, [(0, 0), (30, 0), (30, 100), (0, 100)])
check("plain pairs draw exactly what poly() draws — 4 lines, no arcs",
      len(s.lines) == 4 and not s.arcs, f"{len(s.lines)} lines, {len(s.arcs)} arcs")
check("  ...to the same coordinates, in cm",
      s.lines[1][0] == Pt(3.0, 0.0, 0.0), repr(s.lines[1][0]))

# A D-section: a 20 x 10 outline whose top edge bows DOWN into the shape by
# 5 mm. Travelling (20,10) -> (0,10) the direction is -x, so its left normal
# points at -y and a POSITIVE bulge dips the arc to y = 5.
s = Sketch()
arc_poly(s, [(0, 0), (20, 0), (20, 10, 5), (0, 10)])
check("a bulge on one point curves the edge LEAVING it",
      len(s.lines) == 3 and len(s.arcs) == 1,
      f"{len(s.lines)} lines, {len(s.arcs)} arcs")
check("  ...through the sagitta stated, left of the direction of travel",
      s.arcs[0][1] == Pt(1.0, 0.5, 0.0), repr(s.arcs[0][1]))
check("  ...with the arc's ends exactly the two points it joins",
      s.arcs[0][0] == Pt(2.0, 1.0, 0.0) and s.arcs[0][2] == Pt(0.0, 1.0, 0.0),
      f"{s.arcs[0][0]!r} .. {s.arcs[0][2]!r}")
s = Sketch()
arc_poly(s, [(0, 0), (20, 0), (20, 10, -5), (0, 10)])
check("a NEGATIVE bulge swings the same arc the other way",
      s.arcs[0][1] == Pt(1.0, 1.5, 0.0), repr(s.arcs[0][1]))

# Past a semicircle the arc sweeps the LONG way round, and reading it as the
# short way would sample and draw a curve on the wrong side of its own chord.
s = Sketch()
arc_poly(s, [(0, 0), (20, 0), (20, 10, 30), (0, 10)])
check("a bulge past a semicircle still passes through its own midpoint",
      s.arcs[0][1] == Pt(1.0, -2.0, 0.0), repr(s.arcs[0][1]))

s = Sketch()
arc_poly(s, [(0, 0), (20, 0, 4), (20, 10)], close=False)
check("close=False draws the chain and no closing edge",
      len(s.lines) == 1 and len(s.arcs) == 1,
      f"{len(s.lines)} lines, {len(s.arcs)} arcs")

section("arc_poly() refuses what would build silently wrong")
try:
    arc_poly(Sketch(), [(0, 0), (20, 0), (20, 10, 0.004), (0, 10)])
    check("rejects a bulge too small to be an arc", False)
except ValueError as exc:
    check("rejects a bulge too small to be an arc", True)
    check("  names the floor and says a straight edge is the alternative",
          "0.01" in str(exc) and "Omit the bulge" in str(exc), str(exc))
try:
    arc_poly(Sketch(), [(0, 0), (20, 0, 1, 2), (20, 10)])
    check("rejects a point that is neither (x, y) nor (x, y, bulge)", False)
except ValueError as exc:
    check("rejects a point that is neither (x, y) nor (x, y, bulge)", True)
    check("  names the point and both shapes it accepts",
          "point 1" in str(exc) and "(x, y, bulge)" in str(exc), str(exc))
try:
    arc_poly(Sketch(), [(0, 0), (20, 0), (20, 10, 5)], close=False)
    check("rejects a bulge on the last point of an OPEN chain", False)
except ValueError as exc:
    check("rejects a bulge on the last point of an OPEN chain", True)
    check("  says no edge leaves it", "no edge LEAVES" in str(exc), str(exc))
try:
    arc_poly(Sketch(), [(0, 0), (30, 0), (30, 0), (0, 100)])
    check("inherits poly()'s zero-length segment refusal", False)
except ValueError as exc:
    check("inherits poly()'s zero-length segment refusal",
          "zero-length" in str(exc), str(exc))
try:
    arc_poly(Sketch(), [(0, 0), (10, 10), (10, 0), (0, 10)])
    check("inherits poly()'s bowtie refusal", False)
except ValueError as exc:
    check("inherits poly()'s bowtie refusal", "crosses itself" in str(exc),
          str(exc))
# THE CHECK THAT NEEDED THE ARCS SAMPLING. This outline's points are in a
# perfectly good order and no two CHORDS cross — the crossing is the arc
# itself, swung 30 mm down out of a 10 mm tall shape and straight through the
# bottom edge. A chord-only test reads this as simple.
try:
    arc_poly(Sketch(), [(0, 0), (20, 0), (20, 10, 15), (0, 10)])
    check("rejects an ARC swung across the shape, not just crossing chords",
          False)
except ValueError as exc:
    check("rejects an ARC swung across the shape, not just crossing chords",
          "crosses itself" in str(exc), str(exc))
    check("  names the arc by the point it leaves, not by a sample number",
          "the arc leaving point 2" in str(exc), str(exc))
# The false-positive direction, which matters more: an outline that curves a
# long way and is perfectly simple must build. A semicircular nose on a tab is
# the ordinary case and its sagitta is half its own chord.
s = Sketch()
arc_poly(s, [(0, 0), (20, 0), (20, 40, -10), (0, 40)])
check("a semicircular nose on a tab is accepted",
      len(s.arcs) == 1 and len(s.lines) == 3,
      f"{len(s.lines)} lines, {len(s.arcs)} arcs")
check("  ...standing proud of the outline it caps",
      s.arcs[0][1] == Pt(1.0, 5.0, 0.0), repr(s.arcs[0][1]))

section("round_poly() rounds every corner into the profile")
s = Sketch()
round_poly(s, [(0, 0), (20, 0), (20, 20), (0, 20)], 5)
check("a square becomes 4 arcs and 4 lines", len(s.arcs) == 4 and len(s.lines) == 4,
      f"{len(s.lines)} lines, {len(s.arcs)} arcs")
_mids = sorted((round(a[1].x, 5), round(a[1].y, 5)) for a in s.arcs)
check("  ...each arc tangent to both edges it joins",
      _mids[0] == (0.14645, 0.14645) and _mids[-1] == (1.85355, 1.85355),
      f"{_mids}")
# THE SIGN IS THE WHOLE THING. A corner rounded the wrong way is a BITE out of
# the part where a round was asked for, and it builds and reports success.
_corner = [a for a in s.arcs if round(a[1].x, 5) == 1.85355
           and round(a[1].y, 5) == 0.14645]
check("  ...bowing toward the corner it replaces, never away from it",
      len(_corner) == 1
      and math.hypot(_corner[0][1].x - 2.0, _corner[0][1].y - 0.0) < 0.5 * 0.5,
      f"{[(a[1].x, a[1].y) for a in s.arcs]}")

s = Sketch()
round_poly(s, [(0, 0), (10, 0), (20, 0), (20, 20), (0, 20)], 5)
check("a vertex whose edges are already in line is left alone",
      len(s.arcs) == 4, f"{len(s.arcs)} arcs")
try:
    round_poly(Sketch(), [(0, 0), (20, 0), (20, 20), (0, 20)], 12)
    check("refuses a radius two corners cannot share", False)
except ValueError as exc:
    check("refuses a radius two corners cannot share", True)
    check("  names the largest radius that does fit", "R10.00" in str(exc),
          str(exc))
try:
    round_poly(Sketch(), [(0, 0), (20, 0), (20, 20), (0, 20)], 0)
    check("refuses a radius of zero", False)
except ValueError as exc:
    check("refuses a radius of zero", "use poly()" in str(exc), str(exc))
try:
    round_poly(Sketch(), [(0, 0), (20, 0, 3), (20, 20), (0, 20)], 5)
    check("refuses a per-point bulge — that is arc_poly()'s job", False)
except ValueError as exc:
    check("refuses a per-point bulge — that is arc_poly()'s job",
          "arc_poly()" in str(exc), str(exc))

# A SINGLE RADIUS CANNOT LEAVE A CORNER ALONE, and that is what a revolved
# half-profile needs: its loop closes by returning down the axis, so two of its
# corners are the return path rather than the silhouette. Rounding those draws
# a shape the plan never asked for, and at r=0 the arc can cross the axis and
# revolve into a solid that self-intersects.
s = Sketch()
round_poly(s, [(0, 0), (20, 0), (20, 20), (0, 20)], [0, 5, 5, 0])
check("a per-corner list rounds only the corners it names",
      len(s.arcs) == 2, f"{len(s.arcs)} arcs, {len(s.lines)} lines")
_sq = [(round(pt.x, 5), round(pt.y, 5))
       for seg in s.lines for pt in seg]
check("  ...and the corners given 0 stay square, on the outline's own points",
      (0.0, 0.0) in _sq and (0.0, 2.0) in _sq,
      f"{sorted(set(_sq))}")
# Radii differ per corner, so the trims differ too — one number cannot state a
# heel R3 under a shoulder R8.
s = Sketch()
round_poly(s, [(0, 0), (20, 0), (20, 20), (0, 20)], [0, 2, 8, 0])
_mids = sorted((round(a[1].x, 4), round(a[1].y, 4)) for a in s.arcs)
# R2 at (20, 0) trims 2 either side, so its arc mid lands at (19.414, 0.586)
# mm; R8 at (20, 20) trims 8 and lands at (17.657, 17.657). A shared radius
# would put both the same distance from their corner.
check("  ...each corner rounded to ITS OWN radius, not a shared one",
      len(s.arcs) == 2
      and abs(_mids[0][0] - 1.7657) < 1e-3 and abs(_mids[0][1] - 1.7657) < 1e-3
      and abs(_mids[1][0] - 1.9414) < 1e-3 and abs(_mids[1][1] - 0.0586) < 1e-3,
      f"{_mids}")
try:
    round_poly(Sketch(), [(0, 0), (20, 0), (20, 20), (0, 20)], [5, 5, 5])
    check("refuses a per-corner list of the wrong length", False)
except ValueError as exc:
    check("refuses a per-corner list of the wrong length",
          "3 radii" in str(exc) and "4 points" in str(exc), str(exc))
try:
    round_poly(Sketch(), [(0, 0), (20, 0), (20, 20), (0, 20)], [5, -1, 5, 0])
    check("refuses a negative radius in the list", False)
except ValueError as exc:
    # ON THE MESSAGE, not merely on something being raised. Without the guard
    # a negative radius trims the corner BACKWARDS, the outline crosses itself
    # and arc_poly refuses it two steps later with a message that also happens
    # to name point 1 — so a check for "point 1" alone passes with the guard
    # deleted outright. That mutation was MISSED until this said "is negative".
    check("refuses a negative radius in the list",
          "is negative" in str(exc) and "point 1" in str(exc), str(exc))
try:
    round_poly(Sketch(), [(0, 0), (20, 0), (20, 20), (0, 20)], [0, 0, 0, 0])
    check("refuses a list that rounds nothing at all", False)
except ValueError as exc:
    check("refuses a list that rounds nothing at all",
          "use poly()" in str(exc), str(exc))
try:
    round_poly(Sketch(), [(0, 0), (20, 0), (20, 20), (0, 20)], [0, 18, 18, 0])
    check("refuses a per-corner pair two corners cannot share", False)
except ValueError as exc:
    check("refuses a per-corner pair two corners cannot share", True)
    check("  names BOTH radii and the pair that would fit",
          "R18" in str(exc) and "R10.00" in str(exc), str(exc))

section("mirror_poly() states a symmetric outline once")
s = Sketch()
mirror_poly(s, [(0, 0), (10, 0), (10, 20), (0, 20)])
check("the half is drawn, then its reflection", len(s.lines) == 6,
      f"{len(s.lines)} segments")
_xs = sorted({round(p.x, 5) for seg in s.lines for p in seg})
check("  ...so the outline reaches the same distance either side",
      _xs[0] == -1.0 and _xs[-1] == 1.0, f"{_xs}")
# A bulge survives the reflection UNCHANGED: mirroring swaps left for right
# and the return leg is travelled backwards, so the two flips cancel. If the
# sign were carried over naively the two arcs would bow opposite ways and the
# "symmetric" outline would be a comma.
s = Sketch()
mirror_poly(s, [(0, 10, 2), (5, 0), (0, -10)])
check("a bulge is mirrored too", len(s.arcs) == 2 and len(s.lines) == 2,
      f"{len(s.lines)} lines, {len(s.arcs)} arcs")
_arcmids = sorted((round(a[1].x, 4), round(a[1].y, 4)) for a in s.arcs)
check("  ...to a genuinely symmetric pair, not two arcs bowing the same way",
      _arcmids == [(-0.4289, 0.5894), (0.4289, 0.5894)], f"{_arcmids}")
try:
    mirror_poly(Sketch(), [(0, 0), (10, 0), (3, 20)])
    check("refuses a half whose end is off the mirror line", False)
except ValueError as exc:
    check("refuses a half whose end is off the mirror line", True)
    check("  names the offending end and why it matters",
          "point 2" in str(exc) and "never closes" in str(exc), str(exc))
try:
    mirror_poly(Sketch(), [(0, 0), (0, 10), (0, 20)])
    check("refuses a half lying entirely on the mirror line", False)
except ValueError as exc:
    check("refuses a half lying entirely on the mirror line",
          "encloses nothing" in str(exc), str(exc))
try:
    mirror_poly(Sketch(), [(0, 0), (10, 0), (0, 20)], axis="diagonal")
    check("refuses an axis that is neither x nor y", False)
except ValueError as exc:
    check("refuses an axis that is neither x nor y", "'y'" in str(exc), str(exc))
check("mirroring about x works the same way, one axis over",
      len(mirror_poly(Sketch(), [(0, 0), (0, 10), (20, 0)],
                      axis="x").lines) == 4)


section("profile_of() explains the real failure")
try:
    profile_of(Sketch("BaseProfile", n_profiles=0, n_curves=3))
    check("raises on 0 profiles", False)
except RuntimeError as exc:
    msg = str(exc)
    check("raises on 0 profiles", True)
    check("  names the sketch and its curve count",
          "BaseProfile" in msg and "3 curve" in msg)
    check("  says the loop is not closed", "closed loop" in msg)
    check("  warns against the corner-to-corner 'fix' that made the cone",
          "extra line across the shape" in msg)
    check("  is not the opaque original", "Bad index" not in msg)
try:
    profile_of(Sketch("S", n_profiles=1), 5)
    check("raises on an out-of-range index", False)
except RuntimeError as exc:
    check("raises on an out-of-range index", "out of range" in str(exc))
check("returns the profile when exactly one exists, no index needed",
      profile_of(Sketch("S", n_profiles=1)) == "profile0")
check("an explicit index still picks deliberately among several",
      profile_of(Sketch("S", n_profiles=2), 1) == "profile1")
try:
    profile_of(Sketch("Stadium", n_profiles=2))
    check("refuses to GUESS among several profiles with no index given", False)
except RuntimeError as exc:
    msg = str(exc)
    check("refuses to GUESS among several profiles with no index given", True)
    check("  names the sketch and how many profiles it closed into",
          "Stadium" in msg and "2 profiles" in msg, msg)
    check("  tells the caller how to proceed instead of silently picking one",
          "profile_of(sketch, INDEX)" in msg, msg)


def geometry(planar, *, expose):
    """Face geometry exposing only *expose* — one of the three planarity APIs.

    _is_planar tries surfaceType, then Plane.cast, then objectType, because the
    check only ever runs inside Fusion and cannot be exercised for real here.
    Each path has to work on its own, or a build where one reads differently
    would silently report every body as having no flat base.
    """
    geom = types.SimpleNamespace()
    if expose == "surfaceType":
        geom.surfaceType = "PlaneSurfaceType" if planar else "ConeSurfaceType"
    elif expose in ("cast", "objectType"):
        geom.objectType = PLANE_TYPE if planar else "adsk::core::Cone"
    return geom


class Face:
    def __init__(self, zmin, zmax, area, planar=True, expose="surfaceType",
                 xy=(0.0, 0.0)):
        """*xy* is the face's (min, max) horizontal extent in cm, both axes.

        _base_span_mm reads x and y off the same boundingBox _base_footprint_mm2
        reads z off, so the fake has to carry all three. It defaulted to a
        point rather than to the body's width on purpose: a fake that made
        every face full-width would report a healthy span for a cone.
        """
        self.geometry = geometry(planar, expose=expose)
        lo, hi = xy
        self.boundingBox = types.SimpleNamespace(
            minPoint=types.SimpleNamespace(z=zmin, x=lo, y=lo),
            maxPoint=types.SimpleNamespace(z=zmax, x=hi, y=hi))
        self.area = area


class FaceCollection(list):
    """Fusion collections expose `.count` as an int property, not list.count.

    Using a bare list here made `body.faces.count > 4` compare a bound method
    to an int, which raised and was swallowed by the helper's except — so the
    fake, not the code, was producing None. Fakes have to match the API shape
    they stand in for or they test the wrong thing.
    """

    @property
    def count(self):
        return len(self)


class Body:
    def __init__(self, faces, zmin):
        self.faces = FaceCollection(faces)
        self.boundingBox = types.SimpleNamespace(minPoint=types.SimpleNamespace(z=zmin))


section("_is_planar works through any one of the three APIs")
for api in ("surfaceType", "cast", "objectType"):
    check(f"planar face detected via {api}",
          is_planar(Face(0, 0, 1.0, planar=True, expose=api)))
    check(f"curved face rejected via {api}",
          not is_planar(Face(0, 0, 1.0, planar=False, expose=api)))
check("geometry exposing none of them is not treated as planar",
      not is_planar(Face(0, 0, 1.0, expose="nothing")))

section("base_footprint_mm2 — can it stand up?")
cone = Body([Face(0, 10, 50, planar=False), Face(10, 10, 12.0)], zmin=0)
check("a cone on its apex reports no footprint", footprint(cone) == 0.0,
      f"{footprint(cone)} mm²")
mug = Body([Face(0, 0, 28.274), Face(0, 10, 188.0, planar=False)], zmin=0)
check("a mug reports its base disc", footprint(mug) == 2827.4, f"{footprint(mug)} mm²")
check("curved faces at the bottom do not count",
      footprint(Body([Face(0, 0, 9.0, planar=False)], zmin=0)) == 0.0)
check("a face above the base does not count",
      footprint(Body([Face(5, 5, 9.0)], zmin=0)) == 0.0)
check("returns None rather than raising on an unexpected body",
      footprint(types.SimpleNamespace()) is None)

section("'could not tell' must never be reported as 'no base'")
# If planarity detection silently fails inside some Fusion build, every body
# looks like it has a 0 mm² base and the inspector fails every part for D6 —
# a false alarm on exactly the parts this check protects.
undetectable = Body([Face(0, 0, 9.0, expose="nothing") for _ in range(8)], zmin=0)
check("many faces, none detected planar → None, not 0",
      footprint(undetectable) is None, repr(footprint(undetectable)))
# A genuinely planar-free solid is a different thing: few faces, and 0 is right.
sphere = Body([Face(0, 10, 50.0, planar=False)], zmin=0)
check("a real planar-free solid (few faces) still reports 0",
      footprint(sphere) == 0.0, repr(footprint(sphere)))
mixed = Body([Face(0, 0, 28.274)] + [Face(0, 10, 5.0, planar=False)] * 8, zmin=0)
check("a body with some planar faces reports a real number",
      footprint(mixed) == 2827.4, repr(footprint(mixed)))
no_base = Body([Face(10, 10, 28.274)] + [Face(0, 10, 5.0, planar=False)] * 8, zmin=0)
check("planar faces present but none at the bottom → a true 0",
      footprint(no_base) == 0.0, repr(footprint(no_base)))

section("base_span_mm — a foot ring is not a spike")
# The reported defect: a mug with a recessed base rests on a RING. Its contact
# AREA is a fraction of a flat disc's (1018 mm² against 5675 on Ø85, 18%) while
# being the more stable base, since a rim cannot rock. Judged on area alone it
# is indistinguishable from a cone on its apex — and design_knowledge asks for
# the ring by name, so the system was penalising a feature it requested.
span = ns["_base_span_mm"]
RING = Body([Face(0, 0, 10.179, xy=(-4.25, 4.25)),          # the rim, Ø85
             Face(0.2, 0.2, 46.57, xy=(-3.85, 3.85)),       # recess, 2mm up
             Face(0, 9.5, 188.0, planar=False)], zmin=0)
check("a foot ring's area really is a small fraction of a flat base",
      footprint(RING) == 1017.9, f"{footprint(RING)} mm²")
check("...but it spans the FULL width of the part",
      span(RING) == 85.0, f"{span(RING)} mm")
FLAT = Body([Face(0, 0, 56.745, xy=(-4.25, 4.25)),
             Face(0, 9.5, 188.0, planar=False)], zmin=0)
check("a flat disc base spans the same width", span(FLAT) == 85.0,
      f"{span(FLAT)} mm")
check("  ...so span alone does not separate them — the pair does",
      footprint(FLAT) > 5 * footprint(RING),
      f"{footprint(FLAT)} vs {footprint(RING)}")
CONE = Body([Face(0, 10, 50, planar=False), Face(10, 10, 12.0, xy=(-2, 2))],
            zmin=0)
check("a cone on its apex spans nothing", span(CONE) == 0.0, f"{span(CONE)}")
check("  ...which is what a foot ring is NOT", span(RING) > span(CONE))
# A narrow pedestal is the real D6 the span exists to keep catching: a genuine
# stance defect reads small in span, where the ring reads full width.
PEDESTAL = Body([Face(0, 0, 3.14, xy=(-1.0, 1.0)),
                 Face(0, 9.5, 188.0, planar=False)], zmin=0)
check("a narrow pedestal under a wide body still reads as a small span",
      span(PEDESTAL) == 20.0, f"{span(PEDESTAL)} mm")

section("base_span_mm degrades exactly like base_footprint_mm2")
# The two must agree on which faces count, or the state contradicts itself.
check("undetectable planarity → None from both, never 0",
      span(undetectable) is None and footprint(undetectable) is None,
      f"span={span(undetectable)} foot={footprint(undetectable)}")
check("a real planar-free solid (few faces) → 0.0 from both",
      span(sphere) == 0.0 and footprint(sphere) == 0.0)
check("planar faces present but none at the bottom → 0.0 from both",
      span(no_base) == 0.0 and footprint(no_base) == 0.0)
check("an unexpected body returns None rather than raising",
      span(types.SimpleNamespace()) is None)
check("a curved-only bottom counts for neither",
      span(Body([Face(0, 0, 9.0, planar=False, xy=(-4, 4))], zmin=0)) == 0.0)

section("_enum survives an adsk build that renames a member")
# Not defensive theory: this add-in's own log has 41 failures of
# "VisualStyles has no attribute 'ShadedWithEdgesVisualStyle'" and 58 of
# "has no attribute 'deleteMe'". Enum member names are not stable across Fusion
# builds, so a hardcoded one is a liability.
exec(extract(r"(def _enum\(holder, \*candidate_names\):.*?)(?=\ndef _fit_viewport)"), ns)
_enum = ns["_enum"]

holder = types.SimpleNamespace(Second="second-value", Third="third-value")
check("returns the first name that exists",
      _enum(holder, "Second", "Third") == "second-value")
check("falls through a missing first choice",
      _enum(holder, "Missing", "Third") == "third-value")
check("returns None when no candidate exists — caller skips the step",
      _enum(holder, "Nope", "AlsoNope") is None)
check("the real historical failure would now fall through",
      _enum(types.SimpleNamespace(ShadedWithEdgesVisualStyle="ok"),
            "ShadedWithVisibleEdgesOnlyVisualStyle",
            "ShadedWithEdgesVisualStyle") == "ok")
check("a holder with nothing at all does not raise",
      _enum(types.SimpleNamespace()) is None)

exec(extract(r"(def _fit_viewport\(viewport\):.*?)(?=\ndef _save_view)"), ns)
_fit_viewport = ns["_fit_viewport"]

exec(extract(r"(def _save_view\(viewport, orientation, path\):.*?)(?=\ndef save_render)"), ns)
_save_view = ns["_save_view"]
ns["log"] = lambda *a, **k: None
ns["RENDER_WIDTH"] = int(re.search(r"RENDER_WIDTH\s*=\s*(\d+)", SRC).group(1))
ns["RENDER_HEIGHT"] = int(re.search(r"RENDER_HEIGHT\s*=\s*(\d+)", SRC).group(1))
check("_save_view refuses a None orientation instead of raising",
      _save_view(None, None, "/tmp/x") is False)

section("_save_view forces the fit synchronously, not just a scheduled one")
# isFitView=True + reassigning the camera only SCHEDULES Fusion's next redraw
# to fit — saveAsImageFile does not wait for that redraw, so a capture taken
# right after can still carry whatever framing the previous step left behind.
# viewport.fit() (and doEvents(), where this Fusion build has it) force the
# redraw to actually happen before the image is written.


class FakeCamera:
    def __init__(self):
        self.viewOrientation = None
        self.isFitView = False


class FakeViewport:
    def __init__(self):
        self.camera = FakeCamera()
        self.fit_calls = 0
        self.saved = []

    def fit(self):
        self.fit_calls += 1

    def saveAsImageFile(self, path, w, h):
        self.saved.append((path, w, h))
        return True


vp = FakeViewport()
doevents_calls = []
adsk.doEvents = lambda: doevents_calls.append(1)
ok = _save_view(vp, "ISO_ORIENTATION", "/tmp/out.png")
check("reports success", ok is True)
check("sets the requested orientation on the camera",
      vp.camera.viewOrientation == "ISO_ORIENTATION")
check("requests a fit on the camera object",
      vp.camera.isFitView is True)
check("forces the redraw synchronously via viewport.fit()",
      vp.fit_calls == 1, f"fit() called {vp.fit_calls} times")
check("calls doEvents() when this Fusion build has it",
      doevents_calls == [1])
check("saves to the requested path at the configured render size",
      vp.saved == [("/tmp/out.png", ns["RENDER_WIDTH"], ns["RENDER_HEIGHT"])],
      repr(vp.saved))
del adsk.doEvents

vp2 = FakeViewport()
ok2 = _save_view(vp2, "ISO_ORIENTATION", "/tmp/out2.png")
check("still fits and saves when this Fusion build has no doEvents",
      ok2 is True and vp2.fit_calls == 1)

section("revert refuses a document it was not recorded in")
# The timeline_marker is only an index. Run a build, switch documents, then edit
# that earlier message, and without this guard the revert deletes whatever sits
# past that index in the NEWLY active design — work this system never created.
exec(extract(r"(def _revert_document_mismatch\(request, design\):.*?)(?=\ndef handle_revert)"), ns)
mismatch = ns["_revert_document_mismatch"]


def design_named(name):
    if name is None:                       # identity unavailable
        class Broken:
            @property
            def rootComponent(self):
                raise RuntimeError("no active design")
        return Broken()
    return types.SimpleNamespace(rootComponent=types.SimpleNamespace(name=name))


refused = mismatch({"design_name": "MugProject"}, design_named("SomeoneElsesWork"))
if check("a different document is refused", refused is not None):
    check("  ...naming both documents", "MugProject" in refused
          and "SomeoneElsesWork" in refused)
    check("  ...stating nothing was changed", "Nothing was changed" in refused)
    check("  ...and telling the user how to proceed", "Open 'MugProject'" in refused)

check("the same document is allowed",
      mismatch({"design_name": "MugProject"}, design_named("MugProject")) is None)
check("whitespace differences do not block a real match",
      mismatch({"design_name": " MugProject "}, design_named("MugProject")) is None)
check("an older client with no design_name is allowed through",
      mismatch({}, design_named("Anything")) is None)
check("an empty design_name is treated as absent",
      mismatch({"design_name": "   "}, design_named("Anything")) is None)
check("an unidentifiable design does not block on that alone",
      mismatch({"design_name": "MugProject"}, design_named(None)) is None)
check("a blank active name does not block either",
      mismatch({"design_name": "MugProject"}, design_named("")) is None)


# ═══════════════════════════════════════════════════════════════════════════
# The sketch state was five fields, and none of them said whether it CLOSED
#
# name / plane / profile_count / curve_count / is_visible. A profile count is
# downstream of closure and answers a different question: a sketch with a gap
# AND a stray circle still reports a profile, and a deliberately open sweep
# path reports none while being perfectly correct. "8 curves" is the same
# number for a closed octagon and for eight loose lines.
# ═══════════════════════════════════════════════════════════════════════════


class Curve:
    """A sketch curve with two ends, as a line, an arc or a spline has."""

    def __init__(self, a, b):
        self.startSketchPoint = types.SimpleNamespace(
            geometry=types.SimpleNamespace(x=a[0], y=a[1]))
        self.endSketchPoint = types.SimpleNamespace(
            geometry=types.SimpleNamespace(x=b[0], y=b[1]))


class Closed:
    """A circle or an ellipse: a real curve, and it has no ends at all."""

    startSketchPoint = None
    endSketchPoint = None


class Curves(list):
    def __init__(self, items=(), **kinds):
        super().__init__(items)
        for name, count in kinds.items():
            setattr(self, name, types.SimpleNamespace(count=count))

    @property
    def count(self):
        return len(self)


def sketch_with(curves, profiles=(), **kinds):
    sk = types.SimpleNamespace()
    sk.sketchCurves = Curves(curves, **kinds)
    sk.profiles = list(profiles)
    return sk


section("the curve breakdown says which shapes a sketch can make")
_sk = sketch_with([], sketchLines=3, sketchArcs=1, sketchCircles=0)
check("only the kinds actually present are reported",
      curve_breakdown(_sk) == {"lines": 3, "arcs": 1}, str(curve_breakdown(_sk)))
_sk = sketch_with([])
check("a Fusion missing a curve collection costs that line, not the state",
      curve_breakdown(_sk) == {}, str(curve_breakdown(_sk)))
check("a sketch that cannot be read at all answers None, never {}",
      curve_breakdown(types.SimpleNamespace()) is None)

section("open_ends is the closure witness profile_count could not be")
_closed = sketch_with([Curve((0, 0), (30, 0)), Curve((30, 0), (30, 40)),
                       Curve((30, 40), (0, 0))])
check("a loop that meets end to end has no loose ends",
      open_ends(_closed) == 0, str(open_ends(_closed)))
_open = sketch_with([Curve((0, 0), (30, 0)), Curve((30, 0), (30, 40)),
                     Curve((30, 41), (0, 0))])
check("one endpoint a millimetre out leaves two loose ends",
      open_ends(_open) == 2, str(open_ends(_open)))
# A circle has no endpoints at all, and reading that as a failure would report
# every sketch containing one as broken.
_ring = sketch_with([Closed(), Closed()])
check("a sketch of circles has no loose ends — they have no ends",
      open_ends(_ring) == 0, str(open_ends(_ring)))
_mixed = sketch_with([Closed(), Curve((0, 0), (10, 0)), Curve((10, 0), (0, 0))])
check("a circle beside a closed chain is still zero",
      open_ends(_mixed) == 0, str(open_ends(_mixed)))


class Raises:
    """A closed curve whose end-point members RAISE rather than return None.

    Fusion is not consistent about which of the two a circle does, and the
    difference is the whole reason that access sits in a try. Reading a raise
    as "this sketch cannot be measured" would answer None for every sketch
    with a circle in it — the mutation that does exactly that was MISSED until
    this class existed, because a fixture returning None takes a different
    branch entirely.
    """

    @property
    def startSketchPoint(self):
        raise RuntimeError("3 : Bad index parameter")

    @property
    def endSketchPoint(self):
        raise RuntimeError("3 : Bad index parameter")


_raising = sketch_with([Raises(), Curve((0, 0), (10, 0)),
                        Curve((10, 0), (0, 0))])
check("  ...and so is one whose ends RAISE rather than answer None",
      open_ends(_raising) == 0, str(open_ends(_raising)))
# TWO CLOSED LOOPS MEETING AT A VERTEX put four curve-ends on one point, and
# both loops are closed. A test written as "every point is the end of exactly
# two" reports that as broken — a fault in correct work, and the mutation that
# writes it was MISSED until this case existed.
_touching = sketch_with([
    Curve((0, 0), (10, 0)), Curve((10, 0), (10, 10)), Curve((10, 10), (0, 0)),
    Curve((10, 10), (20, 10)), Curve((20, 10), (20, 20)),
    Curve((20, 20), (10, 10))])
check("two closed loops meeting at one vertex have no loose ends",
      open_ends(_touching) == 0, str(open_ends(_touching)))
# NONE IS NOT ZERO, the rule base_footprint_mm2 already follows: a read that
# silently failed must not report a broken sketch as a closed one.
check("a sketch whose curves cannot be read answers None, not 0",
      open_ends(types.SimpleNamespace()) is None)


class Unreadable:
    startSketchPoint = types.SimpleNamespace(geometry=None)
    endSketchPoint = types.SimpleNamespace(geometry=None)


check("  ...and so does one whose geometry cannot be read",
      open_ends(sketch_with([Unreadable()])) is None)

section("a profile COUNT says a region exists, and nothing about which one")


def profile(area_cm2):
    return types.SimpleNamespace(
        areaProperties=lambda: types.SimpleNamespace(area=area_cm2))


_sk = sketch_with([], profiles=[profile(16.8644)])
check("the area comes back in mm2, not Fusion's cm2",
      profile_areas(_sk) == [1686.44], str(profile_areas(_sk)))
# A text sketch has one region per closed letter loop, so an uncapped list is
# dozens of numbers in a prompt whose growth is a measured cause of runs
# failing to finish.
_many = sketch_with([], profiles=[profile(float(i)) for i in range(1, 20)])
check("the list is bounded even when the sketch is not",
      len(profile_areas(_many)) == 6, str(len(profile_areas(_many))))
check("a sketch with no profiles reports an empty list, not None",
      profile_areas(sketch_with([])) == [])
check("a Fusion that cannot measure an area answers None, never a zero area",
      profile_areas(sketch_with([], profiles=[types.SimpleNamespace()]))
      is None)


section("the bridge's own file I/O — the one mechanism every run depends on")

# `write_json_atomic` and `read_json_safe` are the whole bridge. Every request
# and every response crosses between two processes through them, and neither
# was named by any test or by fusion_selftest — the least-covered code in the
# system, at the point where a failure looks like the gateway outage the top of
# CLAUDE.md says not to treat as a bug.
#
# What is asserted is the PROPERTY, not the implementation: a reader polling
# the path while it is being rewritten sees the old document or the new one and
# never half of either. `os.replace` is what delivers that, and a future edit
# to "just write the file" would keep every unit check about content green
# while breaking exactly this.
import json as _json                                              # noqa: E402
import os as _os                                                  # noqa: E402
import tempfile as _tempfile                                      # noqa: E402
import threading as _threading                                    # noqa: E402
from pathlib import Path as _Path                                 # noqa: E402

_ipc = {"json": _json, "os": _os}
exec(extract(r"(def write_json_atomic\(.*?)(?=\ndef read_json_safe)"), _ipc)
exec(extract(r"(def read_json_safe\(.*?)(?=\ndef )"), _ipc)
_write, _read = _ipc["write_json_atomic"], _ipc["read_json_safe"]

_dir = _tempfile.TemporaryDirectory()
_path = _Path(_dir.name) / "fusion_response.json"
_tmp = _Path(_dir.name) / "fusion_response.json.tmp"
try:
    _write(_path, _tmp, {"status": "success", "stdout": "ok"})
    check("a written payload reads back",
          _read(_path) == {"status": "success", "stdout": "ok"},
          str(_read(_path)))
    check("  ...and the temporary file does not survive the write",
          not _tmp.exists(),
          "a leftover .tmp is what a non-atomic write leaves behind")

    # A response carrying a whole Fusion state is tens of kilobytes, which is
    # several write() calls under the hood — so a reader CAN catch a plain
    # write mid-flight. Big enough here that the window is real.
    _big = {"status": "success", "state": {"bodies": [
        {"name": f"Body{i}", "volume_cm3": i * 1.5} for i in range(4000)]}}
    _torn: list[str] = []
    _stop = _threading.Event()

    def _poller():
        while not _stop.is_set():
            got = _read(_path)
            if got is None:
                _torn.append("unparseable")
            elif got.get("status") not in ("success", "failure"):
                _torn.append(f"partial: {sorted(got)[:3]}")

    _watch = _threading.Thread(target=_poller, daemon=True)
    _watch.start()
    for _ in range(30):
        _write(_path, _tmp, {"status": "failure", "error": "small"})
        _write(_path, _tmp, _big)
    _stop.set()
    _watch.join(timeout=5)

    check("a concurrent reader never sees a half-written response",
          not _torn, f"{len(_torn)} torn read(s): {_torn[:3]}")

    # The other half, and the reason `read_json_safe` swallows everything: the
    # add-in polls a path the client may not have created yet, and a bridge
    # that raised there would die on its first tick.
    check("a missing file reads as None, not an exception",
          _read(_Path(_dir.name) / "nothing.json") is None)
    (_Path(_dir.name) / "junk.json").write_text("{not json", encoding="utf-8")
    check("  ...and so does a file that is not JSON at all",
          _read(_Path(_dir.name) / "junk.json") is None)
finally:
    _dir.cleanup()



section("_tangent_edges — the one number that tells a blend from a crease")
# A shoulder that flows into a neck and one that meets it in a hard ring have
# the same face count, the same edge count, the same bounding box, the same
# bbox_fill and the same genus. Fusion states tangency outright per edge, so
# this is a fact rather than an inference from surface normals.
tangent_edges = ns["_tangent_edges"]


class _Edge:
    def __init__(self, flag, spelling="isTangentiallyConnected"):
        if flag is not None:
            setattr(self, spelling, flag)


class _Edges(list):
    @property
    def count(self):
        return len(self)


class _EdgeBody:
    def __init__(self, edges):
        self.edges = _Edges(edges)


check("it counts the edges whose faces meet tangentially",
      tangent_edges(_EdgeBody([_Edge(True), _Edge(False), _Edge(True),
                               _Edge(True)])) == 3,
      str(tangent_edges(_EdgeBody([_Edge(True), _Edge(False), _Edge(True),
                                   _Edge(True)]))))
check("  ...and a part where nothing blends reads 0, not None",
      tangent_edges(_EdgeBody([_Edge(False), _Edge(False)])) == 0,
      str(tangent_edges(_EdgeBody([_Edge(False), _Edge(False)]))))
# Both spellings, read with getattr rather than assumed: this add-in's own log
# carries 99 failures of `adsk` members that were also documented.
check("it reads the other spelling of the flag too",
      tangent_edges(_EdgeBody([_Edge(True, "isTangentToAdjacentFaces"),
                               _Edge(False, "isTangentToAdjacentFaces")])) == 1,
      str(tangent_edges(_EdgeBody([_Edge(True, "isTangentToAdjacentFaces")]))))
# NONE IS NOT ZERO. A Fusion that exposes neither spelling must report that it
# could not tell — reading it as 0 says every part built through that build has
# no blend anywhere on it, which is the false-alarm direction this file has
# already been burned by over document identity.
check("a Fusion exposing neither spelling answers None, never 0",
      tangent_edges(_EdgeBody([_Edge(None), _Edge(None)])) is None,
      str(tangent_edges(_EdgeBody([_Edge(None)]))))
check("  ...and so does one where only SOME edges answer",
      tangent_edges(_EdgeBody([_Edge(True), _Edge(None)])) is None,
      str(tangent_edges(_EdgeBody([_Edge(True), _Edge(None)]))))


class _Raises:
    @property
    def isTangentiallyConnected(self):
        raise RuntimeError("3 : not available on this build")


check("  ...and so does one whose property RAISES rather than being absent",
      tangent_edges(_EdgeBody([_Raises()])) is None,
      str(tangent_edges(_EdgeBody([_Raises()]))))
check("a body with no edges at all answers None",
      tangent_edges(_EdgeBody([])) is None,
      str(tangent_edges(_EdgeBody([]))))
check("a body whose edges cannot be read answers None",
      tangent_edges(object()) is None, str(tangent_edges(object())))
# A non-bool must not be read as an answer either — the trap `_timeline_info`
# and `_joint_info` disagreed over: every reader here tests identity against
# True/False, so a truthy SWIG value that is not a bool has to fall through to
# the other spelling rather than being counted.
check("a truthy value that is not a bool is not read as tangency",
      tangent_edges(_EdgeBody([type("E", (), {
          "isTangentiallyConnected": 1})()])) is None,
      "only a real bool is an answer")


raise SystemExit(report(min_checks=148))
