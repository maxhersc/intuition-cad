"""The generated Fusion API surface — does it help, and can it ever hurt?

`check_script` is the one place in this system that can stop a build without
Fusion's agreement, so a new source of objections there is judged on two
things, and the second matters more:

  * it must catch what it claims to catch — a property called as a method, a
    member that this Fusion does not have;
  * it must never reject a valid script. Half of this module is false-positive
    coverage for that reason, matching `test_design_checks`.

The probe is EXECUTED against a fake `adsk` rather than asserted on as text.
That is the lesson `HELPER_PROBE` records in `fusion_selftest.py`: canned
stdout meant the shipped script never ran, and a scoping bug in it survived.
The same risk applies here and worse — this script decides what the preflight
believes about Fusion's entire API.
"""

import io
import contextlib
import json
import types
from pathlib import Path
from tempfile import TemporaryDirectory

from _harness import check, report, section

import fusion_api_surface
import llm


# ── a fake adsk, shaped like the real one where it matters ──────────────────

def _fake_adsk() -> types.ModuleType:
    """Namespaces holding SWIG-ish classes: inheritance, properties, consts.

    Modelled on the traps the real surface contains rather than on a tidy API:
    `cast` lives on a base class (so an own-dict read would lose it), `count`
    collides with a builtin, and `geometry` is a property on one class and a
    method on another.
    """

    class Base:
        def cast(self, entity):
            return entity

    class Point3D(Base):
        @property
        def x(self):
            """The X coordinate, in internal centimetres."""
            return 0.0

        def create(self, x, y, z):
            return None

    class VisualStyles:
        ShadedWithVisibleEdgesOnlyVisualStyle = 3
        WireframeVisualStyle = 1

    class ShellFeatureInput(Base):
        """Defines the faces to remove and how thick to leave the wall."""

        @property
        def insideThickness(self):
            return 0.0

        @property
        def inputEntities(self):
            return None

    class ShellFeatures(Base):
        """Collection that creates shell features, which hollow out a body.

        A second sentence that must NOT be captured.
        """

        # ANNOTATED, because the return type is what links an Input class back
        # to the collection that makes one — the question run 20260813_233134
        # asked four times and was never answered. Real Fusion members carry
        # these; `_signature` strips the quotes off a forward reference.
        def createInput(self, inputEntities, isTangentChain) -> "ShellFeatureInput":
            """Creates a ShellFeatureInput defining the faces to remove."""
            return None

    class ValueInput(Base):
        """What a FEATURE input wants, as against a sketch's plain float."""

        def createByReal(self, value):
            return None

    class SketchCircles(Base):
        """Sketch circles, whose radius is a plain number in centimetres."""

        # The two annotations the largest logged error class turns on: a
        # sketch radius is a float and a feature extent is a ValueInput, one
        # helper apart in the cheatsheet.
        def addByCenterRadius(self, centerPoint: "Base", radius: float):
            return None

    class ExtrudeFeatureInput(Base):
        def setDistanceExtent(self, isSymmetric: bool, distance: "ValueInput"):
            return True

    class RevolveFeatureInput(Base):
        """A SECOND class annotating the same member differently.

        Without one, unanimity is untestable: every member in a one-class
        fixture agrees with itself, and `param_type` returns the same answer
        with the requirement deleted.
        """

        def setDistanceExtent(self, isSymmetric: bool, distance: float):
            return True

    class VarargsHolder(Base):
        """A `*args` signature, which destroys every positional claim.

        `addByCenterRadius` is unanimous ONLY while nothing takes it varargs;
        this is what makes that exclusion checkable.
        """

        def widelyOverloaded(self, *args):
            return None

    class TypedTwin(Base):
        def widelyOverloaded(self, radius: float):
            return None

    class Curve(Base):
        @property
        def geometry(self):
            return None

        @property
        def count(self):          # collides with str.count / list.count
            return 0

        @property
        def pointOnEdge(self):
            return None

    class Evaluator(Base):
        def geometry(self):        # a METHOD of the same name, elsewhere
            return None

    core = types.ModuleType("adsk.core")
    core.Base = Base
    core.Point3D = Point3D
    core.VisualStyles = VisualStyles
    core.Curve = Curve
    core.ShellFeatures = ShellFeatures
    core.ShellFeatureInput = ShellFeatureInput
    core.ValueInput = ValueInput
    core.SketchCircles = SketchCircles
    core.ExtrudeFeatureInput = ExtrudeFeatureInput
    core.RevolveFeatureInput = RevolveFeatureInput
    core.VarargsHolder = VarargsHolder
    core.TypedTwin = TypedTwin
    core.Evaluator = Evaluator
    core.SOME_CONSTANT = 7          # not a class — must be skipped

    class Design(Base):
        @property
        def rootComponent(self):
            return None

    fusion = types.ModuleType("adsk.fusion")
    fusion.Design = Design

    adsk = types.ModuleType("adsk")
    adsk.core = core
    adsk.fusion = fusion
    adsk.doEvents = lambda: None    # not a module — must be skipped
    return adsk


class _FakeApp:
    version = "2.0.99999"


def _run_probe(adsk_module) -> str:
    """Execute the SHIPPED probe against *adsk_module*, return its stdout."""
    buffer = io.StringIO()
    namespace = {"adsk": adsk_module, "app": _FakeApp()}
    with contextlib.redirect_stdout(buffer):
        exec(fusion_api_surface.API_SURFACE_PROBE, namespace)  # noqa: S102
    return buffer.getvalue()


def _install_table(table: dict, tmpdir: str) -> Path:
    """Point fusion_api_surface at a table on disk and clear its cache."""
    path = Path(tmpdir) / "surface.json"
    path.write_text(json.dumps(table), encoding="utf-8")
    fusion_api_surface.SURFACE_PATH = path
    fusion_api_surface.clear_cache()
    return path


_REAL_SURFACE_PATH = fusion_api_surface.SURFACE_PATH


def _uninstall_table() -> None:
    fusion_api_surface.SURFACE_PATH = _REAL_SURFACE_PATH
    fusion_api_surface.clear_cache()


# ── the probe actually runs ─────────────────────────────────────────────────

section("the shipped probe, executed against a fake adsk")

stdout = _run_probe(_fake_adsk())
check("probe emits a header", stdout.startswith(f"APISURFACE {fusion_api_surface.SCHEMA} 2.0.99999"),
      stdout.splitlines()[0] if stdout else "(no output)")
check("probe emits a terminator", "APISURFACE-END" in stdout)

table = fusion_api_surface.parse_probe_output(stdout)
#: core.{Base,Point3D,VisualStyles,Curve,Evaluator,ShellFeatures,
#: ShellFeatureInput,SketchCircles,ExtrudeFeatureInput,ValueInput,
#: RevolveFeatureInput,VarargsHolder,TypedTwin} + fusion.Design
FAKE_CLASS_COUNT = 14
table_classes = fusion_api_surface.parse_probe_output(stdout)["class_members"]
check("probe found both namespaces' classes",
      table["class_count"] == FAKE_CLASS_COUNT, f"got {table['class_count']}")
check("it found them by name",
      set(table_classes) == {"core.Base", "core.Point3D", "core.VisualStyles",
                             "core.Curve", "core.Evaluator", "fusion.Design",
                             "core.ShellFeatures", "core.ShellFeatureInput",
                             "core.SketchCircles", "core.ExtrudeFeatureInput",
                             "core.ValueInput", "core.RevolveFeatureInput",
                             "core.VarargsHolder", "core.TypedTwin"},
      ", ".join(sorted(table_classes)))
check("a non-module in adsk is skipped",
      not any(k.startswith("doEvents") for k in table["class_members"]))
check("a non-class in a namespace is skipped",
      "core.SOME_CONSTANT" not in table["class_members"])
check("the Fusion version is recorded", table["fusion_version"] == "2.0.99999")

members = {name: set(m.split()) for name, m in table["class_members"].items()}

check("a property is recorded", "x" in members["core.Point3D"])
check("a method is recorded", "create" in members["core.Point3D"])
check("an enum constant is recorded",
      "ShadedWithVisibleEdgesOnlyVisualStyle" in members["core.VisualStyles"])

# The single most dangerous thing this could get wrong: Fusion's classes are
# SWIG-generated and inherit heavily, so reading own-dicts would report `cast`
# missing on every subclass and reject `adsk.fusion.Design.cast(...)` — which
# both cheatsheets use in nearly every script.
check("INHERITED members are recorded (core.Point3D.cast)",
      "cast" in members["core.Point3D"])
check("INHERITED members are recorded (fusion.Design.cast)",
      "cast" in members["fusion.Design"])


# ── signatures and docs: what makes it a SEARCH, not a lookup ───────────────

section("signatures and one-sentence docs")

check("a class doc is captured",
      "hollow out a body" in table["class_docs"]["core.ShellFeatures"],
      table["class_docs"].get("core.ShellFeatures", ""))
check("  ...only the FIRST sentence",
      "must NOT be captured" not in table["class_docs"]["core.ShellFeatures"],
      "an uncapped doc puts a paragraph per class into the prompt")

detail = table["member_detail"]["core.ShellFeatures.createInput"]
check("a method signature is captured", "inputEntities" in detail, detail)
check("  ...with `self` dropped", "self" not in detail, detail)
check("a method doc is captured", "ShellFeatureInput" in detail, detail)
prop_detail = table["member_detail"]["core.Point3D.x"]
check("a property gets a doc", "internal centimetres" in prop_detail, prop_detail)
check("  ...but no signature — there is nothing to call",
      prop_detail.startswith("|"), prop_detail)


# ── the property-only derivation ────────────────────────────────────────────

section("property-only derivation")

property_only = set(table["property_only_members"])

check("a plain property qualifies", "pointOnEdge" in property_only)
check("rootComponent qualifies", "rootComponent" in property_only)
check("a name that is a METHOD on another class does not qualify",
      "geometry" not in property_only,
      "Curve.geometry is a property but Evaluator.geometry is a method")
check("a builtin collision does not qualify", "count" not in property_only,
      "`count` is a Fusion property AND list.count — flagging it would "
      "reject \"abc\".count('a')")
check("a method never qualifies", "create" not in property_only)
check("index is subtracted even if Fusion has it",
      "index" not in property_only)


# ── truncation and malformed output ─────────────────────────────────────────

section("a partial read must not become a table")

def _raises(label: str, text: str, expect: str) -> None:
    try:
        fusion_api_surface.parse_probe_output(text)
    except ValueError as exc:
        check(label, expect in str(exc), str(exc))
    else:
        check(label, False, "no ValueError raised")


_raises("stdout with no header is rejected", "some unrelated output", "no APISURFACE")
_raises("stdout with no terminator is rejected",
        "\n".join(stdout.splitlines()[:-1]), "truncated")
_raises("a miscounted terminator is rejected",
        stdout.replace(f"APISURFACE-END {FAKE_CLASS_COUNT}", "APISURFACE-END 99"),
        "truncated")
# Losing signature/doc lines is a quieter truncation than losing classes — the
# table still answers "does this exist", so nothing looks wrong, while every
# lookup silently stops returning the signature that is the point of asking.
_raises("a dropped member-detail line is rejected",
        "\n".join(ln for ln in stdout.splitlines()
                  if not ln.startswith("M core.ShellFeatures.createInput|")),
        "truncated")
_raises("a foreign schema is rejected",
        stdout.replace(f"APISURFACE {fusion_api_surface.SCHEMA} ", "APISURFACE 9 "), "schema")
_raises("a header with no classes is rejected",
        f"APISURFACE {fusion_api_surface.SCHEMA} x\nAPISURFACE-END 0 0", "no classes")


# ── loading degrades to None on every bad path ──────────────────────────────

section("a table that cannot be trusted is treated as absent")

with TemporaryDirectory() as tmp:
    missing = Path(tmp) / "nope.json"
    fusion_api_surface.SURFACE_PATH = missing
    fusion_api_surface.clear_cache()
    check("a missing file loads as None", fusion_api_surface.load() is None)
    check("property_only_members is empty without a table",
          fusion_api_surface.property_only_members() == frozenset())
    check("describe() says how to make one",
          "fusion_api_probe.py" in fusion_api_surface.describe())

    bad = Path(tmp) / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    fusion_api_surface.SURFACE_PATH = bad
    fusion_api_surface.clear_cache()
    check("malformed JSON loads as None", fusion_api_surface.load() is None)

    wrong = Path(tmp) / "wrong.json"
    wrong.write_text(json.dumps({"schema": 99, "class_members": {"a.B": "c"}}),
                     encoding="utf-8")
    fusion_api_surface.SURFACE_PATH = wrong
    fusion_api_surface.clear_cache()
    check("a foreign schema loads as None", fusion_api_surface.load() is None)

    empty = Path(tmp) / "empty.json"
    empty.write_text(json.dumps({"schema": fusion_api_surface.SCHEMA,
                                 "class_members": {}}), encoding="utf-8")
    fusion_api_surface.SURFACE_PATH = empty
    fusion_api_surface.clear_cache()
    check("a table with no classes loads as None",
          fusion_api_surface.load() is None)

_uninstall_table()


# ── check_script without a table: unchanged ─────────────────────────────────

section("no table — check_script behaves exactly as it did before")

with TemporaryDirectory() as tmp:
    fusion_api_surface.SURFACE_PATH = Path(tmp) / "absent.json"
    fusion_api_surface.clear_cache()

    check("a hand-listed property is still caught",
          "PROPERTY" in (llm.check_script("p = e.pointOnEdge(0.5)") or ""))
    check("a nonexistent adsk member is NOT reported without a table",
          llm.check_script(
              "v = adsk.core.VisualStyles.ShadedWithEdgesVisualStyle") is None)
    check("a valid script still passes",
          llm.check_script(
              "s = root.sketches.add(root.xYConstructionPlane)\n"
              "poly(s, [(0, 0), (10, 0), (10, 10)])") is None)

_uninstall_table()


# ── check_script with a table: new catches ──────────────────────────────────

section("with a table — the new catches")

with TemporaryDirectory() as tmp:
    _install_table(table, tmp)

    msg = llm.check_script("v = adsk.core.VisualStyles.ShadedWithEdgesVisualStyle")
    check("a nonexistent enum member is caught", msg is not None)
    check("it names the class and member",
          msg and "core.VisualStyles" in msg and "ShadedWithEdgesVisualStyle" in msg)
    check("it suggests the real member",
          msg and "ShadedWithVisibleEdgesOnlyVisualStyle" in msg,
          "the 41 logged failures of this exact name had no way to find it")

    msg = llm.check_script("c = adsk.fusion.Design.deleteMe()")
    check("a nonexistent method is caught (deleteMe: 58 logged failures)",
          msg is not None and "deleteMe" in msg)
    # No near miss for `deleteMe` among {cast, rootComponent}, so the useful
    # reply is what the class really holds — otherwise the agent is told only
    # that it is wrong, which is what Fusion already said.
    check("  ...and with no near miss the real members are listed",
          msg and "rootComponent" in msg and "cast" in msg, (msg or "").strip())

    # rootComponent is a generated property-only name and is ALSO hand-listed;
    # geometry is hand-listed but disqualified by the generated table. The
    # union must keep both, because the table may only ever add catches.
    check("a hand-listed name the table disqualifies is still caught",
          "PROPERTY" in (llm.check_script("g = face.geometry()") or ""),
          "the union with _FUSION_PROPERTIES is what guarantees this")

_uninstall_table()


# ── with a table: it must not reject valid work ─────────────────────────────

section("with a table — false positives (the half that matters most)")

with TemporaryDirectory() as tmp:
    _install_table(table, tmp)

    VALID = {
        "an inherited member resolves":
            "d = adsk.fusion.Design.cast(app.activeProduct)",
        "a real method on a known class":
            "p = adsk.core.Point3D.create(1, 2, 3)",
        "a real enum constant":
            "v = adsk.core.VisualStyles.WireframeVisualStyle",
        "a class this table has never heard of stays silent":
            "x = adsk.fusion.ExtrudeFeatures.createInput",
        "a namespace this table has never heard of stays silent":
            "x = adsk.cam.Setup.something",
        "a builtin method sharing a Fusion property name":
            "n = 'abc'.count('a')",
        "list.index is not a Fusion property call":
            "i = [1, 2, 3].index(2)",
        "a member on a runtime value is not resolved":
            "edge = design.rootComponent.bRepBodies.item(0).edges.item(0)\n"
            "z = edge.pointOnEdge.z",
        "chained access past a call is not resolved":
            "q = adsk.core.Point3D.create(0, 0, 0).asArray()",
        "a two-deep namespace attribute is left alone":
            "c = adsk.core.SOME_CONSTANT",
    }
    for label, source in VALID.items():
        result = llm.check_script(source)
        check(f"passes: {label}", result is None, (result or "").strip())

_uninstall_table()


# ── PUSH: the answer arrives with the error, costing no agent call ──────────

section("push — Fusion's error carries the real members")

with TemporaryDirectory() as tmp:
    _install_table(table, tmp)

    # The three shapes this arrives in: Fusion/SWIG's bare class name, and
    # CPython's two. All were seen as `has no attribute` in the add-in log.
    for label, error in [
        ("SWIG bare class",
         "AttributeError: VisualStyles has no attribute "
         "'ShadedWithEdgesVisualStyle'"),
        ("type object form",
         "AttributeError: type object 'VisualStyles' has no attribute "
         "'ShadedWithEdgesVisualStyle'"),
        ("instance form",
         "AttributeError: 'VisualStyles' object has no attribute "
         "'ShadedWithEdgesVisualStyle'"),
    ]:
        note = llm.explain_fusion_error(error)
        check(f"{label}: the real member is named",
              "ShadedWithVisibleEdgesOnlyVisualStyle" in note, note.strip())

    # No near miss — then the useful reply is what the class actually holds.
    note = llm.explain_fusion_error(
        "AttributeError: Point3D has no attribute 'wibble'")
    check("with no near miss, the members are listed",
          "create" in note and "x" in note, note.strip())

    # A class the table does not carry must not produce a confident answer.
    note = llm.explain_fusion_error(
        "AttributeError: SurfaceEvaluator has no attribute 'wibble'")
    check("an unknown class stays silent", "SurfaceEvaluator" not in note,
          note.strip())

_uninstall_table()

with TemporaryDirectory() as tmp:
    fusion_api_surface.SURFACE_PATH = Path(tmp) / "absent.json"
    fusion_api_surface.clear_cache()
    note = llm.explain_fusion_error(
        "AttributeError: VisualStyles has no attribute 'Nope'")
    check("without a table the error explanation is unchanged",
          "VisualStyles" not in note, note.strip())
_uninstall_table()


# ── PULL: the lookup tool ───────────────────────────────────────────────────

section("pull — lookup_api")

with TemporaryDirectory() as tmp:
    _install_table(table, tmp)

    answer = llm.api_lookup("VisualStyles")
    check("a class query lists its members",
          "ShadedWithVisibleEdgesOnlyVisualStyle" in answer, answer)

    answer = llm.api_lookup("adsk.fusion.Design.cast")
    check("a member query confirms one that exists", "EXISTS" in answer
          and "DOES NOT EXIST" not in answer, answer)

    answer = llm.api_lookup("adsk.core.VisualStyles.ShadedWithEdgesVisualStyle")
    check("a member query denies one that does not",
          "DOES NOT EXIST" in answer, answer)

    answer = llm.api_lookup("pointOnEdge")
    check("a member-name query finds the class carrying it",
          "core.Curve" in answer, answer)

    answer = llm.api_lookup("Ext")
    check("a partial class name matches nothing here but does not crash",
          isinstance(answer, str) and answer.strip() != "", answer)

    # The three things that make this a SEARCH. Each finds nothing without the
    # tier it exercises, and each is a question a builder actually has.
    answer = llm.api_lookup("hollow")
    check("a query by INTENT finds the class (no name match exists)",
          "ShellFeatures" in answer,
          "`hollow` matches no class name — only the doc says it")
    answer = llm.api_lookup("createInp")
    check("a PARTIAL member name matches",
          "ShellFeatures" in answer, answer)
    answer = llm.api_lookup("ShellFeatures.createInput")
    check("a member query returns the SIGNATURE, not just existence",
          "inputEntities" in answer,
          "knowing createInput exists is what let `createInput([body], False)` "
          "be sent first-try in BOTH logged mug builds")
    check("  ...resolved from a bare class name, no namespace needed",
          "core.ShellFeatures" in answer, answer)
    answer = llm.api_lookup("ShellFeatures.wibble")
    check("a member query denies one that does not exist",
          "DOES NOT EXIST" in answer, answer)

    answer = llm.api_lookup("definitelyNotAFusionThing")
    check("an unmatched query says so plainly",
          "Nothing" in answer, answer)

    check("an empty query is refused", "Empty query" in llm.api_lookup(""))

    # Exact class name must outrank a class that merely carries the member.
    hits = fusion_api_surface.load().search("Curve")
    check("search ranks the exact class first",
          hits and hits[0][0] == "core.Curve", str(hits))

    check("resolve finds a bare class name",
          fusion_api_surface.load().resolve("Design") == ["fusion.Design"])
    check("resolve accepts an already-qualified name",
          fusion_api_surface.load().resolve("core.Point3D") == ["core.Point3D"])
    check("resolve returns nothing for an unknown class",
          fusion_api_surface.load().resolve("Nonesuch") == [])

    # ── the class answer says how each member is USED ───────────────────────
    # Run 20260813_233134 asked `ShellFeatureInput` four consecutive times and
    # got twelve names in one alphabetical list, no signatures, and no mention
    # of `createInput` — which lives on the collection class. Four agent calls,
    # ~88,000 tokens, then eleven steps guessing at an arity. All of it was
    # already in this table.
    surf = fusion_api_surface.load()
    answer = llm.api_lookup("ShellFeatureInput")
    check("a method is shown as something you CALL, with its signature",
          "call  cast(" in answer or "call  classType(" in answer, answer)
    check("  ...and a property as something you READ",
          "read " in answer and "insideThickness" in answer, answer)
    # The distinction check_script REJECTS scripts over: `e.pointOnEdge(0.5)`
    # answers with a TypeError naming the Point3D the property already
    # returned, never the property. The tool for "how do I use this" could not
    # tell the agent which of the two a name was.
    check("  ...so a property is never offered as callable",
          "call  insideThickness" not in answer, answer)
    styles = llm.api_lookup("VisualStyles")
    check("an enum constant is separated from both", "const " in styles, styles)
    check("  ...and is not offered as a property to read",
          "read  ShadedWithVisibleEdgesOnly" not in styles, styles)

    # THE line the run needed. `ShellFeatureInput` cannot say how it is built;
    # its maker's recorded return type can, and carries the arity in the same
    # breath.
    check("the answer names what MAKES this class",
          "made by" in answer and "ShellFeatures.createInput" in answer, answer)
    check("  ...with the signature, which is the arity that beat that run",
          "inputEntities" in answer.split("made by")[1], answer)
    check("makers() is derived from the recorded return type",
          surf.makers("ShellFeatureInput") == ("core.ShellFeatures.createInput",),
          str(surf.makers("ShellFeatureInput")))
    check("  ...and is silent for a class nothing returns",
          surf.makers("VisualStyles") == (), str(surf.makers("VisualStyles")))

    check("member_kind: a signature means a method",
          surf.member_kind("core.ShellFeatures", "createInput") == "call")
    check("member_kind: a leading capital means a constant",
          surf.member_kind("core.VisualStyles",
                           "ShadedWithVisibleEdgesOnlyVisualStyle") == "const")
    check("member_kind: everything else reads as a property",
          surf.member_kind("core.Curve", "pointOnEdge") == "read")
    # `count` is a Fusion property AND a builtin method, so the probe leaves it
    # out of property_only_members — the capital rule is what still files it
    # correctly, and getting this wrong tells the agent to CALL it.
    check("  ...including one the probe had to leave out of property_only",
          "count" not in surf.property_only_members
          and surf.member_kind("core.Curve", "count") == "read")

    # ── the receiver, which is the mistake nothing was answering ────────────
    # Both Fusion's own "Did you mean" and a difflib near-miss search WITHIN
    # the class that failed. `'Component' object has no attribute
    # 'userParameters'` happened four times in one logged run and Fusion's own
    # suggestion, `modelParameters`, is a different collection that cannot add
    # a parameter at all.
    note = fusion_api_surface.holders_note("createInput", "core.Curve")
    check("a misplaced member names the class that HAS it",
          "ShellFeatures" in note and "wrong receiver" in note, note)
    check("  ...and stays silent when the receiver was already right",
          fusion_api_surface.holders_note("createInput",
                                          "core.ShellFeatures") == "")
    check("  ...and when nothing in the API has the name at all",
          fusion_api_surface.holders_note("noSuchMemberAnywhere") == "")
    check("holders() finds every class carrying a name",
          set(surf.holders("cast")) >= {"core.Point3D", "fusion.Design"},
          str(surf.holders("cast")))

    # ── positional types, the claim the receiver need not be known for ──────
    check("a unanimous positional type is reported",
          surf.param_type("addByCenterRadius", 1) == "float",
          str(surf.param_type("addByCenterRadius", 1)))
    # Two classes annotate `setDistanceExtent` slot 1 differently, so nothing
    # can be claimed about it without knowing the receiver — which is the whole
    # objection this quantifier answers, and the mutation that deletes it
    # passes any fixture where every member lives on one class.
    check("  ...and a DISAGREEING slot says nothing at all",
          surf.param_type("setDistanceExtent", 1) is None,
          str(surf.param_type("setDistanceExtent", 1)))
    # One `*args` signature anywhere destroys every positional claim about the
    # name, even where another class annotates it perfectly.
    check("  ...nor does a name that is varargs on ANY class",
          surf.param_type("widelyOverloaded", 0) is None,
          str(surf.param_type("widelyOverloaded", 0)))
    check("  ...and an unannotated slot says nothing",
          surf.param_type("createInput", 0) is None,
          str(surf.param_type("createInput", 0)))
    check("  ...nor does a slot nobody has",
          surf.param_type("addByCenterRadius", 9) is None)
    # A `*args` signature has no fixed positions, so no claim about slot N
    # survives one — this is the quantifier that makes the whole check sound.
    check("a varargs signature is refused outright",
          fusion_api_surface._positional_types("(*args) -> None") is None)
    check("  ...while a plain one parses",
          fusion_api_surface._positional_types("(a: float, b: int = 2)")
          == ["float", "int"])

_uninstall_table()

with TemporaryDirectory() as tmp:
    fusion_api_surface.SURFACE_PATH = Path(tmp) / "absent.json"
    fusion_api_surface.clear_cache()
    answer = llm.api_lookup("VisualStyles")
    check("without a table the tool says so", "No API surface table" in answer)
    check("...and tells the agent not to spend another step",
          "do not spend another step" in answer.lower(), answer)
_uninstall_table()


# ── the pull tool is bounded ────────────────────────────────────────────────

section("pull — the budget, because a lookup costs a build step")

import pipeline  # noqa: E402  (imported here: it is only needed for the caps)
from _harness import install_script_builder  # noqa: E402
install_script_builder()  # a test-only builder that writes run_script

# geometryAgent builds only with catalog actions, so it writes no API code
# and has nothing to look up; the materials builder still does.
check("lookup_api is NOT a geometryAgent tool (it builds with actions only)",
      "lookup_api" not in pipeline.AGENT_TOOL_SPECS["geometryAgent"])
check("lookup_api is a declared script-builder tool",
      "lookup_api" in pipeline.AGENT_TOOL_SPECS["scriptBuilderAgent"])
check("it requires a query field, typed as a string",
      pipeline.AGENT_TOOL_SPECS["scriptBuilderAgent"]["lookup_api"] == {"query": str},
      str(pipeline.AGENT_TOOL_SPECS["scriptBuilderAgent"]["lookup_api"]))
check("there is a lookup cap", pipeline.MAX_API_LOOKUPS > 0)
check("the cap leaves most of the phase for building",
      pipeline.MAX_API_LOOKUPS < pipeline.MAX_PHASE_BUILDER_STEPS // 4,
      f"{pipeline.MAX_API_LOOKUPS} of {pipeline.MAX_PHASE_BUILDER_STEPS}")

# A lookup runs no script, so the EXISTING idle guard must already count it —
# that is what stops a builder that only ever looks things up, and it is the
# reason no separate mechanism was added for that case.
idle_run = [{"tool": "lookup_api", "status": "success"} for _ in range(3)]
check("a lookup counts as an idle step",
      pipeline._idle_steps(idle_run) == 3,
      "if this stops counting, a builder can look things up forever")
check("a script resets the idle count",
      pipeline._idle_steps([*idle_run, {"tool": "run_script",
                                        "status": "success"}]) == 0)


# ── the probe is read-only ──────────────────────────────────────────────────

section("the probe creates nothing")

probe = fusion_api_surface.API_SURFACE_PROBE
for banned in ("documents.add", "deleteMe", "userParameters.add", ".add(",
               "sketches", "extrude"):
    check(f"probe does not call {banned}", banned not in probe)

check("probe only reads app.version off app", probe.count("app.") == 1)

# The probe runs through the same bridge as any agent script, so it may only
# use names the add-in injects. check_script is the harness's own answer to
# that question, which makes this a contract test rather than a re-reading of
# FUSION_SCRIPT_GLOBALS: if the probe reaches for something the bridge does not
# provide, it dies inside Fusion with a NameError and the table never lands.
with TemporaryDirectory() as tmp:
    fusion_api_surface.SURFACE_PATH = Path(tmp) / "absent.json"
    fusion_api_surface.clear_cache()
    verdict = llm.check_script(probe)
    check("the probe passes check_script", verdict is None, (verdict or "").strip())
_uninstall_table()

raise SystemExit(report(min_checks=110))
