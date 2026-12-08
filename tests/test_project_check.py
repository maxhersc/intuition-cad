"""The project-level check and the bill of materials, the pure halves
(`project_check.py`, `bom.py`; ENGINEERING_MCP.md section 5, step 6).

No kernel and no model. What is pinned:

  * `project.toml`'s requirements are acceptance items that name a design; a
    malformed file is reported in words and left exactly as it was; a requirement
    stated badly is KEPT and reads NOT MEASURED with what is wrong, never dropped;
  * `scope` is `project`, `assembly:<path>` or a design path;
  * INSTRUMENT HONESTY: a kernel that could not take the measurement is NOT
    MEASURED and never FAIL or PASS; a cut-short sweep, an incomplete mass and a
    guessed number never pass; a given-up item stays given up;
  * the table and the short answer carry the counts, every non-pass with its
    number, and nothing refuses;
  * the BOM groups identical bodies and parts, names a body with no mass as
    MISSING (never 0) and makes the total INCOMPLETE, names what has no source,
    and writes a CSV a spreadsheet reads.

The real server and kernel are `test_kernel_project_check.py`.
"""
import csv
import io
import tempfile
from pathlib import Path

from _harness import check, report, section

import acceptance
import bom
import project_check as pc

TMP = Path(tempfile.mkdtemp(prefix="athena-project-check-"))

# ── project.toml ────────────────────────────────────────────────────────────

section("requirements read from project.toml")
GOOD = '''name = "arm"

[[requirement]]
id = "payload-mass"
says = "the arm weighs under 400 g"
design = "assemblies/arm.py"
kind = "mass"
max_g = 400

[[requirement]]
id = "reach"
says = "the arm reaches 250 mm or more"
design = "arm"
kind = "reach"
body = "Gripper.tip"
min_mm = 250

[[requirement]]
id = "no-dust"
says = "it looks neat"
design = "parts/base.py"
kind = "stated"
'''
(TMP / "project.toml").write_text(GOOD)
loaded = pc.load_requirements(TMP)
check("a well-formed project.toml gives its three requirements", len(loaded.requirements) == 3
      and not loaded.problems, [r.id for r in loaded.requirements])
mass = loaded.requirements[0]
check("a requirement is an acceptance item (`design` is not part of it) naming its design",
      mass.design == "assemblies/arm.py" and mass.item["kind"] == "mass"
      and mass.item["hi"] == 400.0 and "design" not in mass.item and not mass.problem,
      mass.item)
check("a project with no project.toml has no requirements and says it is absent",
      pc.load_requirements(TMP / "nowhere").present is False
      and pc.load_requirements(None).requirements == [])

BAD = GOOD + "\n[[requirement]\nid = oops\n"
(TMP / "project.toml").write_text(BAD)
loaded = pc.load_requirements(TMP)
check("a malformed project.toml is reported in words, with no requirements read",
      not loaded.requirements and len(loaded.problems) == 1
      and "not valid TOML" in loaded.problems[0] and "left exactly as it is" in loaded.problems[0],
      loaded.problems)
check("  ...and reading it never rewrites it", (TMP / "project.toml").read_text() == BAD)

(TMP / "project.toml").write_text(
    '[requirement]\nid = "a"\nkind = "mass"\n')
check("a `requirement` that is one table, not an array, is said (and not guessed at)",
      pc.load_requirements(TMP).problems and "array of tables" in pc.load_requirements(TMP).problems[0])

(TMP / "project.toml").write_text('''
[[requirement]]
id = "no-number"
says = "weighs something"
design = "parts/a.py"
kind = "mass"

[[requirement]]
id = "weird"
says = "a kind nobody has"
design = "parts/a.py"
kind = "vibes"

[[requirement]]
id = "nowhere"
says = "has no design"
kind = "size"
axis = "x"
min_mm = 1

[[requirement]]
says = "no id at all"
design = "parts/a.py"
kind = "mass"
max_g = 1

[[requirement]]
id = "dup"
says = "first"
design = "parts/a.py"
kind = "mass"
max_g = 1

[[requirement]]
id = "dup"
says = "second"
design = "parts/a.py"
kind = "mass"
max_g = 2
''')
loaded = pc.load_requirements(TMP)
by = {r.id: r for r in loaded.requirements}
check("a requirement with no limit is KEPT and cannot be measured as written (not dropped)",
      "no-number" in by and by["no-number"].problem and by["no-number"].item["kind"] == "stated",
      by.get("no-number"))
check("an unknown kind is kept the same way, with the kinds named",
      "weird" in by and "kind" in by["weird"].problem, by.get("weird"))
check("a requirement naming no design is kept and says so",
      "nowhere" in by and "no `design`" in by["nowhere"].problem, by.get("nowhere"))
check("a requirement with no usable id cannot be kept under one: it is a problem line",
      any("no usable `id`" in p for p in loaded.problems), loaded.problems)
check("a twice-stated id keeps the last and says so",
      by["dup"].item["hi"] == 2.0 and any("`dup`" in n and "twice" in n for n in loaded.notes),
      loaded.notes)

# ── scopes ──────────────────────────────────────────────────────────────────

section("scope")
check("project", pc.parse_scope("project") == ("project", "") and pc.parse_scope(" Project ") == ("project", ""))
check("assembly:<path>", pc.parse_scope("assembly:assemblies/arm.py") == ("assembly", "assemblies/arm.py"))
check("a design path or a bare name is a design",
      pc.parse_scope("parts/base.py") == ("design", "parts/base.py") and pc.parse_scope("base") == ("design", "base"))
check("an empty scope, and `assembly:` with no path, are said in words",
      pc.parse_scope("")[0] == "" and pc.parse_scope("assembly:")[0] == ""
      and "needs the assembly's path" in pc.parse_scope("assembly:")[1])

# ── instrument honesty ──────────────────────────────────────────────────────

section("instrument honesty")
R = acceptance.Result
a = pc.honest(R("m", "mass", "mass", acceptance.PASS, "100 g"), "parts/a.py", "requirement")
check("a pass is a pass", a.status == pc.PASS and a.design == "parts/a.py")
a = pc.honest(R("m", "mass", "mass", acceptance.FAIL, "512.30 g"), "parts/a.py", "requirement")
check("a measured fail is a FAIL and keeps its number", a.status == pc.FAIL and "512.30" in a.measured)
a = pc.honest(R("m", "mass", "mass", acceptance.FAIL,
                "could not be measured: no joint named 'x'"), "parts/a.py", "item")
check("a kernel that refused the question is NOT MEASURED, never a fail",
      a.status == pc.UNMEASURED and "no joint named" in a.measured, a)
a = pc.honest(R("m", "mass", "mass", acceptance.UNMEASURED, "18 g (a lower bound: no mass for x)"),
              "parts/a.py", "item")
check("an incomplete mass stays NOT MEASURED", a.status == pc.UNMEASURED)
a = pc.honest(R("m", "mass", "mass", acceptance.UNCHECKED, "measured when you call `check`"),
              "parts/a.py", "item")
check("an item that was not measured at all is NOT MEASURED, not a pass", a.status == pc.UNMEASURED)
a = pc.honest(R("m", "mass", "mass", acceptance.GIVEN_UP, "x", "too heavy by design"),
              "parts/a.py", "item")
check("a given-up item stays GIVEN UP, with its reason", a.status == pc.GIVEN_UP and a.why)

# through the REAL acceptance code, with a scripted measure: each instrument failure
item = acceptance.merge([], [{"id": "m", "says": "weighs under 100 g", "kind": "mass", "max_g": 100}])[0][0]
state = {"bodies": [{"name": "A", "volume_cm3": 1.0, "bounding_box_mm": {"min": [0, 0, 0], "max": [1, 1, 1]}}]}


def run(measure_answer):
    def measure(query, **args):
        if isinstance(measure_answer, Exception):
            raise measure_answer
        return measure_answer
    return [pc.honest(r, "parts/a.py", "requirement")
            for r in acceptance.evaluate([item], state, measure=measure, held=False)]


got = run({"bodies": [{"name": "A", "mass_g": 40.0}], "total_mass_g": 40.0, "complete": True,
           "missing": [], "guessed": []})
check("a complete, unguessed mass under its limit passes", got[0].status == pc.PASS, got)
got = run({"bodies": [{"name": "A", "mass_g": 140.0}], "total_mass_g": 140.0, "complete": True,
           "missing": [], "guessed": []})
check("over its limit it FAILS with the number", got[0].status == pc.FAIL and "140.00" in got[0].measured, got)
got = run({"bodies": [{"name": "A", "mass_g": 40.0}], "total_mass_g": 40.0, "complete": False,
           "missing": ["B"], "guessed": []})
check("an INCOMPLETE mass under its limit is NOT MEASURED: it is a lower bound",
      got[0].status == pc.UNMEASURED and "lower bound" in got[0].measured, got)
got = run({"bodies": [{"name": "A", "mass_g": 40.0}], "total_mass_g": 40.0, "complete": True,
           "missing": [], "guessed": ["A"]})
check("a GUESSED mass is judged on the number (PASS), the estimate named",
      got[0].status == pc.PASS and "own estimate" in got[0].measured, got)
got = run(RuntimeError("the kernel fell over"))
check("an instrument that raised is NOT MEASURED (not a fail of the design)",
      got[0].status == pc.UNMEASURED and "the kernel fell over" in got[0].measured, got)

# ── the table and the answer ────────────────────────────────────────────────

section("the table and the short answer")
rows = [pc.Row("parts/a.py", "requirement", "payload-mass", "weighs under 400 g", "mass", pc.FAIL, "512.30 g"),
        pc.Row("parts/a.py", "item", "wall", "walls 2 mm", "wall", pc.PASS, "thinnest wall 2.1 mm"),
        pc.Row("assemblies/arm.py", "requirement", "reach", "reaches 250", "reach", pc.UNMEASURED,
               "no sweep | cut short"),
        pc.Row("parts/b.py", "item", "held", "held", "held", pc.GIVEN_UP, "x", "a press fit"),
        pc.Row("parts/b.py", "item", "bodies", "two", "bodies", pc.PASS, "2 bodies")]
t = pc.tally(rows)
check("the counts are passed, failed, NOT MEASURED, given up",
      (t["items"], t["passed"], t["failed"], t["unmeasured"], t["given_up"]) == (5, 2, 1, 1, 1), t)
say = pc.answer("project", rows, ["parts/a.py (its file changed since the last build)"],
                ["a note"], [], "The whole table is in build/check.md.")
check("the answer opens with the counts",
      say.splitlines()[0] == "Checked project: 5 items: 2 passed, 1 failed, 1 NOT MEASURED, 1 given up.", say.splitlines()[0])
check("  ...says what was built first, each non-pass with its number and why, and where the table is",
      "Built first: parts/a.py (its file changed" in say and "FAIL  payload-mass on parts/a.py (requirement)" in say
      and "512.30 g" in say and "NOT MEASURED  reach" in say and "GIVEN UP  held" in say and "a press fit" in say
      and say.rstrip().endswith("build/check.md."), say)
check("  ...and a pass is not listed in the answer", "wall on parts/a.py" not in say and "bodies on parts/b.py" not in say)
md = pc.table("project", "2026-11-30 10:00:00", rows, [], [], [])
check("the table lists the failures first and escapes a pipe in a cell",
      md.index("| FAIL |") < md.index("| NOT MEASURED |") < md.index("| PASS |") and "no sweep \\| cut short" in md, md)
big = [pc.Row("parts/a.py", "item", f"i{n}", "x", "mass", pc.FAIL, "1") for n in range(40)]
check("a long list is cut with the rest said to be in the table",
      "... 15 more in the table." in pc.answer("p", big, [], [], [], "w"))
empty = pc.answer("project", [], [], [], [], "w")
check("nothing to measure is said, with how to add something", "Nothing was measured" in empty and "[[requirement]]" in empty)
check("a problem reading project.toml is in the answer and the table",
      "Could not read: project.toml is bad" in pc.answer("p", [], [], [], ["project.toml is bad"], "w")
      and "project.toml is bad" in pc.table("p", "t", [], [], [], ["project.toml is bad"]))
check("a row converts back to the record a design keeps",
      pc.to_result(rows[2]).status == acceptance.UNMEASURED and pc.to_result(rows[0]).status == acceptance.FAIL
      and pc.to_result(rows[3]).status == acceptance.GIVEN_UP)

# ── the bill of materials ───────────────────────────────────────────────────

section("the bill of materials")


def body(name, vol, size, component=None, library=None, material=None):
    b = {"name": name, "volume_cm3": vol, "component": component,
         "bounding_box_mm": {"min": [0, 0, 0], "max": list(size)}}
    if library:
        b["library"] = {"id": library, "category": "fastener"}
    if material:
        b["material"] = material
    return b


def mrow(name, grams, material=None, source=None, why=None, vol=1000.0):
    r = {"name": name, "kind": "body", "mass_g": grams, "volume_mm3": vol}
    if material:
        r["material"] = material
    if source:
        r["source"] = source
    if why:
        r["why_missing"] = why
    return r


ENTRY = {"id": "iso-4762-m3", "name": "ISO 4762 M3 screw", "revision": "ISO 4762 (2004)",
         "status": "active", "params": {
             "thread_dia": {"value": 3.0, "source": ["fastenit"]},
             "density": {"value": 7.85, "status": "single-source", "source": ["fastenit"]}}}
NUT = {"id": "iso-4032-m3", "name": "ISO 4032 M3 nut", "revision": "ISO 4032",
       "params": {"thread_dia": {"value": 3.0, "source": ["fastenit"]}}}
SOURCES = {"fastenit": {"publisher": "fasten.it", "url": "https://fasten.it/x", "retrieved": "2026-10-28"}}
LIB = {"iso-4762-m3": ENTRY, "iso-4032-m3": NUT}

bodies = [body("Arm.link", 5.0, (80, 12, 8), "Arm", material="PLA"),
          body("Arm2.link", 5.0, (80, 12, 8), "Arm2", material="PLA"),
          body("Screw1", 0.06, (5.5, 5.5, 11), "Arm", library="iso-4762-m3"),
          body("Screw2", 0.06, (5.5, 5.5, 11), "Arm2", library="iso-4762-m3"),
          body("Nut1", 0.03, (5.5, 5.5, 2.4), None, library="iso-4032-m3"),
          body("Lump", 2.0, (10, 10, 20), None),
          body("Brass", 1.0, (10, 10, 10), None, material="brass")]
mass = {"bodies": [
    mrow("Arm.link", 6.2, "PLA"), mrow("Arm2.link", 6.2, "PLA"),
    mrow("Screw1", 0.47, "iso-4762-m3 (library)", "parts library iso-4762-m3: fasten.it"),
    mrow("Screw2", 0.47, "iso-4762-m3 (library)", "parts library iso-4762-m3: fasten.it"),
    mrow("Nut1", None, why="it has no material"), mrow("Lump", None, why="it has no material"),
    mrow("Brass", 8.5, "brass")]}
parts = [{"name": "Arm", "bodies": ["Arm.link", "Screw1"], "design": "parts/arm.py"},
         {"name": "Arm2", "bodies": ["Arm2.link", "Screw2"], "design": "parts/arm.py"},
         {"name": "Nut1", "bodies": ["Nut1"], "design": None},
         {"name": "Lump", "bodies": ["Lump"], "design": None},
         {"name": "Brass", "bodies": ["Brass"], "design": None}]
b = bom.build(bodies, mass, parts, LIB.get, SOURCES)
lines = {ln.name: ln for ln in b.lines}
check("two placements of one design are one line each for its bodies, counted twice",
      lines["Arm.link"].count == 2 and lines["Arm.link"].members == ["Arm.link", "Arm2.link"]
      and lines["Screw1"].count == 2 and "Arm2" in lines["Arm.link"].part, [(ln.name, ln.count) for ln in b.lines])
check("  ...so the mass total counts each (2 x 6.2 + 2 x 0.47 + 8.5)",
      abs(b.total_mass_g - (12.4 + 0.94 + 8.5)) < 1e-6, b.total_mass_g)
check("a library part names its library id, its revision and the page its density came from",
      lines["Screw1"].library_id == "iso-4762-m3" and "ISO 4762 (2004)" in lines["Screw1"].library_note
      and "fasten.it" in lines["Screw1"].mass_source and not lines["Screw1"].gaps, lines["Screw1"])
check("a body with a named material but only the kernel's table is marked as having no cited source",
      lines["Arm.link"].mass_source == bom.KERNEL_TABLE and any("no named source" in g for g in lines["Arm.link"].gaps)
      and "Arm.link" in b.unsourced and "Brass" in b.unsourced)
check("a body with no material has its mass MISSING (not 0), and so does a library nut with no density",
      lines["Lump"].mass_g is None and lines["Nut1"].mass_g is None
      and any("states no density" in g for g in lines["Nut1"].gaps)
      and lines["Lump"].mass_total_g is None, lines["Nut1"].gaps)
check("the total is INCOMPLETE when any mass is missing, and names them",
      not b.complete and b.missing == ["Lump", "Nut1"] and "INCOMPLETE" in bom.totals_line(b)
      and "Lump, Nut1" in bom.totals_line(b), bom.totals_line(b))
check("what has no material is named as a gap", any("No material named: Lump, Nut1" in g for g in bom.gaps_lines(b)),
      bom.gaps_lines(b))
text = bom.md(b, "assemblies/arm.py", "t")
check("the markdown has the gaps first, every line, the library part's sources and the electrical section",
      text.index("## Gaps") < text.index("## Lines") and "iso-4762-m3" in text and "fasten.it https://fasten.it/x" in text
      and "MISSING" in text and "Electrical components" in text and "None recorded" in text, text[:400])
rows_csv = list(csv.reader(io.StringIO(bom.csv_text(b))))
check("the CSV has a header, a line per group and a TOTAL row that says INCOMPLETE",
      tuple(rows_csv[0]) == bom.CSV_COLUMNS and len(rows_csv) == len(b.lines) + 2
      and rows_csv[-1][0] == "TOTAL" and "INCOMPLETE" in rows_csv[-1][12], rows_csv[-1])
check("  ...and a missing mass is the word MISSING in it, not 0",
      any(r[1] == "Lump" and r[10] == "MISSING" and r[11] == "MISSING" for r in rows_csv[1:]), rows_csv[1:])

complete = bom.build([bodies[0], bodies[2]], {"bodies": [mass["bodies"][0], mass["bodies"][2]]},
                     [{"name": "Arm", "bodies": ["Arm.link", "Screw1"], "design": "parts/arm.py"}],
                     LIB.get, SOURCES)
check("with every mass present the total is complete and says no INCOMPLETE",
      complete.complete and "INCOMPLETE" not in bom.totals_line(complete) and complete.missing == [])
unknown = bom.build([body("S", 0.06, (5, 5, 10), None, library="iso-9999")],
                    {"bodies": [mrow("S", None, why="it has no material")]}, [], lambda i: None, {})
check("a library id the library does not have is a named gap",
      any("was not found" in g for g in unknown.lines[0].gaps), unknown.lines[0].gaps)
none = bom.build([], {"bodies": []}, [], LIB.get, SOURCES)
check("an empty assembly says so", none.notes == ["the assembly has no body"] and none.complete)

raise SystemExit(report(min_checks=48))
