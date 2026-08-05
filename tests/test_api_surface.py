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
            return 0.0

        def create(self, x, y, z):
            return None

    class VisualStyles:
        ShadedWithVisibleEdgesOnlyVisualStyle = 3
        WireframeVisualStyle = 1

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
check("probe emits a header", stdout.startswith("APISURFACE 1 2.0.99999"),
      stdout.splitlines()[0] if stdout else "(no output)")
check("probe emits a terminator", "APISURFACE-END" in stdout)

table = fusion_api_surface.parse_probe_output(stdout)
#: core.{Base,Point3D,VisualStyles,Curve,Evaluator} + fusion.Design
FAKE_CLASS_COUNT = 6
table_classes = fusion_api_surface.parse_probe_output(stdout)["class_members"]
check("probe found both namespaces' classes",
      table["class_count"] == FAKE_CLASS_COUNT, f"got {table['class_count']}")
check("it found them by name",
      set(table_classes) == {"core.Base", "core.Point3D", "core.VisualStyles",
                             "core.Curve", "core.Evaluator", "fusion.Design"},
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
_raises("a foreign schema is rejected",
        stdout.replace("APISURFACE 1 ", "APISURFACE 9 "), "schema")
_raises("a header with no classes is rejected",
        "APISURFACE 1 x\nAPISURFACE-END 0", "no classes")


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

raise SystemExit(report(min_checks=50))
