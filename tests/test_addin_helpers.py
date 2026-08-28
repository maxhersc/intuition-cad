"""The add-in's poly() / profile_of() / _base_footprint_mm2(), without Fusion.

The add-in `import adsk`, so it cannot be imported outside Fusion. The helper
bodies are extracted from source and exec'd against fakes that mimic only the
API surface they touch. That is weaker than a live run but strong enough to
catch the regressions these helpers exist to prevent:

  * a half-profile drawn as disconnected segments revolving into a cone;
  * "RuntimeError: 3 : Bad index parameter" telling the agent nothing;
  * a cone-on-its-apex being indistinguishable from a mug in the state.
"""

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


class Sketch:
    def __init__(self, name="S", n_profiles=0, n_curves=0):
        self.name = name
        self.sketchCurves = types.SimpleNamespace(sketchLines=Lines(), count=n_curves)
        self.profiles = types.SimpleNamespace(count=n_profiles,
                                              item=lambda i: f"profile{i}")


def extract(pattern, source=SRC, dedent=0):
    m = re.search(pattern, source, re.S)
    assert m, f"could not find {pattern!r} in the add-in source"
    return "\n".join(ln[dedent:] for ln in m.group(1).splitlines())


ns = {"adsk": adsk}
exec(extract(r"(    def _poly\(.*?)(?=\n    def )", dedent=4), ns)
exec(extract(r"(    def _profile_of\(.*?)(?=\n    exec_globals)", dedent=4), ns)
exec(extract(r"(def _is_planar\(face\):.*?)(?=\ndef _base_footprint_mm2)"), ns)
exec(extract(r"(def _base_footprint_mm2\(body\):.*?)(?=\ndef _body_info)"), ns)
poly, profile_of = ns["_poly"], ns["_profile_of"]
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

raise SystemExit(report(min_checks=75))
