"""Designs as files in a project (`project_files.py`, ENGINEERING_MCP.md 4-5).

The pure half, with no kernel and no model: how a client's `design` becomes a
file inside the project (a path, or a name that means `parts/<name>.py`), what
may NOT be a design, the layout `init` leaves and never overwrites, what a
build's record and fingerprint say, how two builds differ, and the answer too
big for a reply going to a file. The real server and kernel are
`test_kernel_project_files.py`.
"""
import json
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import project_files as pf

TMP = Path(tempfile.mkdtemp(prefix="athena-project-files-"))
PROJECT = TMP / "robot"
PROJECT.mkdir()


def error_of(project, design):
    try:
        pf.resolve(project, design)
    except pf.DesignError as exc:
        return str(exc)
    return ""


section("a design is a file in the project")
base = pf.resolve(PROJECT, "base")
check("a bare name is parts/<name>.py", base.rel == "parts/base.py"
      and base.path == (PROJECT / "parts" / "base.py").resolve(), base)
check("a path is taken as it is", pf.resolve(PROJECT, "assemblies/arm.py").rel == "assemblies/arm.py")
check("  ...and an absolute path inside the project is made relative",
      pf.resolve(PROJECT, str(PROJECT / "parts" / "x.py")).rel == "parts/x.py")
check("  ...`./parts/../parts/a.py` is the same design as `parts/a.py`",
      pf.resolve(PROJECT, "./parts/../parts/a.py").rel == "parts/a.py")
check("a name with a dot and a dash is a name", pf.resolve(PROJECT, "arm-v2.1").rel == "parts/arm-v2.1.py")
check("the identity is the same on every call",
      pf.resolve(PROJECT, "base") == pf.resolve(PROJECT, "parts/base.py"))
check("the slug is a safe single word", pf.resolve(PROJECT, "parts/sub/a b.py").slug == "parts__sub__a_b")
check("a file that is not there is not an error to NAME", not base.exists)

section("what is refused, in words")
check("no project folder says how to start the server",
      "no project folder" in error_of(None, "base") and "scratch" in error_of(None, "base"))
check("an empty design is refused", "empty" in error_of(PROJECT, "  "))
check("a path that leaves the project is refused", "outside the project" in error_of(PROJECT, "../x.py"))
check("  ...also an absolute one", "outside the project" in error_of(PROJECT, "/etc/passwd.py"))
check("a link out of the project is refused",
      (lambda: (os.symlink(TMP, PROJECT / "parts_link"), "outside the project" in error_of(
          PROJECT, "parts_link/evil.py"))[1])())
check("a file that is not Python is refused", "not a design file" in error_of(PROJECT, "parts/base.txt"))
check("the build folder is the server's, not a design's", "build/" in error_of(PROJECT, "build/a.py"))
check("a hidden file is refused", "hidden" in error_of(PROJECT, "parts/.a.py"))
check("a name with a space is refused", "not a part name" in error_of(PROJECT, "my part"))
try:
    pf.read(base)
    said = ""
except pf.DesignError as exc:
    said = str(exc)
check("reading a missing design says how to make it", "does not exist" in said and "program" in said, said)

section("init lays the project out and never overwrites")
made, kept = pf.init(PROJECT, "Robot arm")
check("it makes parts, assemblies and build", {"parts/", "assemblies/", "build/"} <= set(made), made)
check("  ...a .gitignore with build/ in it", (PROJECT / ".gitignore").read_text() == "build/\n")
check("  ...and a project.toml with the name",
      (PROJECT / "project.toml").read_text() == 'name = "Robot arm"\n')
check("  ...and keeps the empty assemblies folder in git", (PROJECT / "assemblies" / ".gitkeep").exists())
(PROJECT / "parts" / "base.py").write_text("P = {}\n")
(PROJECT / "project.toml").write_text('name = "Mine"\n')
(PROJECT / ".gitignore").write_text("*.pyc\nbuild\n")
made2, kept2 = pf.init(PROJECT, "Other")
check("a second init makes nothing", made2 == [], made2)
check("  ...leaves the person's project.toml and their parts alone",
      (PROJECT / "project.toml").read_text() == 'name = "Mine"\n'
      and (PROJECT / "parts" / "base.py").read_text() == "P = {}\n")
check("  ...and a .gitignore that already ignores build (without the slash) is left as it is",
      (PROJECT / ".gitignore").read_text() == "*.pyc\nbuild\n")
(PROJECT / ".gitignore").write_text("*.pyc")
pf.init(PROJECT)
check("a .gitignore with no trailing newline gets the line on its own line",
      (PROJECT / ".gitignore").read_text() == "*.pyc\nbuild/\n")
try:
    pf.init(None)
    said = ""
except pf.DesignError as exc:
    said = str(exc)
check("init with no project says so", "no project folder" in said, said)

section("the file's hash keys a build")
text_a = 'P = {"w": 10}\nadd_body("A", Part.makeBox(P["w"], 10, 10))\n'
text_b = text_a.replace("10}", "12}")
check("the same text has the same hash", pf.sha(text_a) == pf.sha(text_a) and len(pf.sha(text_a)) == 64)
check("any change to the text changes it", pf.sha(text_a) != pf.sha(text_b))
check("even a trailing space does", pf.sha(text_a) != pf.sha(text_a + " "))

section("what a build leaves, and how two builds differ")
state1 = {"bodies": [
    {"name": "Base", "volume_cm3": 12.3, "component": "BasePart",
     "bounding_box_mm": {"min": [0, 0, 0], "max": [80, 60, 30]}},
    {"name": "Lid", "volume_cm3": 4.0, "component": None,
     "bounding_box_mm": {"min": [0, 0, 30], "max": [80, 60, 36]}}]}
table1 = pf.body_table(state1)
check("the table has name, size and volume", table1[0] == {
    "name": "Base", "size_mm": [80.0, 60.0, 30.0], "volume_cm3": 12.3, "part": "BasePart"}, table1[0])
check("the total volume is the sum", pf.total_volume(table1) == 16.3)
check("the fingerprint ignores the order bodies are listed in",
      pf.fingerprint(state1) == pf.fingerprint({"bodies": list(reversed(state1["bodies"]))}))
state2 = json.loads(json.dumps(state1))
state2["bodies"][0]["bounding_box_mm"]["max"][2] = 32
state2["bodies"][0]["volume_cm3"] = 13.1
state2["bodies"].append({"name": "Pin", "volume_cm3": 0.1, "component": None,
                         "bounding_box_mm": {"min": [0, 0, 0], "max": [3, 3, 10]}})
del state2["bodies"][1]
check("a changed body changes the fingerprint", pf.fingerprint(state1) != pf.fingerprint(state2))
lines = pf.diff(table1, pf.body_table(state2))
check("the diff says what was added", any(l.startswith("+ Pin") for l in lines), lines)
check("  ...what was removed", "- Lid" in lines, lines)
check("  ...and what changed in size and volume",
      any(l.startswith("~ Base") and "80 x 60 x 30 mm -> 80 x 60 x 32 mm" in l
          and "12.3 -> 13.1 cm3" in l for l in lines), lines)
check("an unchanged part is silent", pf.diff(table1, pf.body_table(state1)) == [])
check("a first build has no diff to give", pf.diff(None, table1) == [])
check("a state with no bodies is an empty table", pf.body_table({}) == [] and pf.body_table(None) == [])

section("the record on disk")
ref = pf.resolve(PROJECT, "base")
record = {"sha256": pf.sha(text_a), "built_at": pf.now_text(), "bodies": table1}
check("a record is written under build/", pf.write_record(ref, record)
      and pf.record_path(ref) == (PROJECT.resolve() / "build" / "parts__base.build.json"))
check("  ...and read back whole", pf.read_record(ref) == record)
(PROJECT / "build" / "parts__base.build.json").write_text("not json")
check("a damaged record reads as none", pf.read_record(ref) is None)
check("a check record round-trips", pf.write_check(ref, {"failing": ["size"]})
      and pf.read_check(ref) == {"failing": ["size"]})
pf.write_atomic(PROJECT / "parts" / "new" / "deep.py", "x = 1\n")
check("an atomic write makes the folders and leaves no temp file",
      (PROJECT / "parts" / "new" / "deep.py").read_text() == "x = 1\n"
      and [p.name for p in (PROJECT / "parts" / "new").iterdir()] == ["deep.py"])

section("the parts a project lists")
(PROJECT / "parts" / "arm.py").write_text("")
(PROJECT / "parts" / "__pycache__").mkdir(exist_ok=True)
(PROJECT / "parts" / "__pycache__" / "junk.py").write_text("")
(PROJECT / "assemblies" / "whole.py").write_text("")
listed = [r.rel for r in pf.parts_listing(PROJECT)]
check("every .py under parts/ and assemblies/, sorted, and no cache",
      listed == ["parts/arm.py", "parts/base.py", "parts/new/deep.py", "assemblies/whole.py"], listed)

section("an answer too big for a reply goes to a file")
short = "x" * 100
check("a short answer is returned as it is", pf.big_answer(PROJECT, "a.txt", short) == short)
huge = "line\n" * 8000
out = pf.big_answer(PROJECT, "big.txt", huge)
check("a huge one is cut and names its file",
      len(out) < 3000 and "build/big.txt" in out and "40,000 characters" in out, out[-200:])
check("  ...and the file holds all of it", (PROJECT / "build" / "big.txt").read_text() == huge)
check("with no project it can only cut-nothing: it is returned whole", pf.big_answer(None, "x", huge) == huge)

raise SystemExit(report(min_checks=45))
