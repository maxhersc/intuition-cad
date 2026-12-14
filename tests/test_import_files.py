"""Another CAD's files in a project, with no kernel (`import_files.py`, the
harness half of `import_step(...)`).

  * `resolve` finds a file inside the project and refuses, in words, a path out
    of it, one under `build/`, a format this does not read and a missing file;
  * `file_sha` is the file's bytes' hash and follows a change;
  * a design that imports a file has the file's hash in its `tree_sha`, so a
    changed STEP changes the hash of the design and of every assembly above it,
    and `stale_reasons` names the file;
  * the kept read is found by hash and a half-written one is not;
  * `report_lines` says units, each body, MESH and everything NOT READ;
  * `wrapper` / `is_wrapper`: the design `import` writes, and that an edited one
    is the person's;
  * `program_recipe` reads literal `import_step` paths, resolves them through
    the installed importer (and a computed one the kernel names), says there is
    no project when none is installed, and puts the files in the script.
"""
import json
import tempfile
from pathlib import Path

from _harness import check, report, section

import assembly_files as af
import import_files as imf
import program_recipe as pr
import project_files as pf

TMP = Path(tempfile.mkdtemp(prefix="athena-imports-"))
PROJECT = TMP / "proj"
(PROJECT / "parts").mkdir(parents=True)
(PROJECT / "assemblies").mkdir()
(PROJECT / "imports").mkdir()
(PROJECT / "imports" / "motor.step").write_text("ISO-10303-21; one\n")
(PROJECT / "imports" / "pin.stl").write_text("solid pin\nendsolid pin\n")
(PROJECT / "imports" / "notes.txt").write_text("hello\n")
(TMP / "outside.step").write_text("ISO-10303-21; out\n")


def write(rel, text):
    path = PROJECT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return pf.resolve(PROJECT, rel)


section("resolve: a file in the project, or a sentence")
ref = imf.resolve(PROJECT, "imports/motor.step")
check("a file in the project resolves to its path relative to the project",
      ref.rel == "imports/motor.step" and ref.path.is_file() and not ref.is_mesh, ref)
check("  ...a mesh is known as one", imf.resolve(PROJECT, "imports/pin.stl").is_mesh)


def refused(path, words):
    try:
        imf.resolve(PROJECT, path)
    except imf.ImportFileError as exc:
        return words in str(exc), str(exc)
    return False, "not refused"


for path, words, what in (("../outside.step", "outside the project", "a path out of it"),
                          (str(TMP / "outside.step"), "outside the project", "an absolute path out"),
                          ("build/x.step", "under `build/`", "a file under build/"),
                          ("imports/notes.txt", "not a file this reads", "a .txt"),
                          ("imports/gone.step", "does not exist", "a missing file"),
                          ("", "empty", "an empty path")):
    ok, said = refused(path, words)
    check(f"refused in words: {what}", ok, said)
try:
    imf.resolve(None, "imports/motor.step")
    said = "not refused"
except imf.ImportFileError as exc:
    said = str(exc)
check("no project folder: said so", "no project folder" in said, said)

section("file_sha follows the bytes")
first = imf.file_sha(ref.path)
check("the hash is the bytes' SHA-256", len(first) == 64, first)
(PROJECT / "imports" / "motor.step").write_text("ISO-10303-21; two, longer\n")
check("  ...and changes when the file does", imf.file_sha(ref.path) not in ("", first))
check("a file that is not there hashes to ''", imf.file_sha(PROJECT / "nope.step") == "")

section("the file's hash is part of the design")
plain = write("parts/plain.py", 'add_body("a", Part.makeBox(1, 1, 1))\n')
uses = write("parts/bracket.py", 'm = import_step("imports/motor.step", kind="bought")\n'
                                 'add_body("plate", Part.makeBox(30, 30, 3))\n')
top = write("assemblies/rig.py", 'b = use("parts/bracket.py", name="B", grounded=True)\n')
node = af.read_node(PROJECT, uses)
check("read_node finds the import and the file's hash",
      node.imports == {"imports/motor.step": imf.file_sha(ref.path)}, node.imports)
check("a design with no import is unchanged: its tree hash is its text's",
      af.tree_of(PROJECT, plain)[0] == pf.sha(pf.read(plain)))
before_part, before_top = af.tree_of(PROJECT, uses)[0], af.tree_of(PROJECT, top)[0]
check("a design that imports a file does not hash as its text alone",
      before_part != pf.sha(pf.read(uses)))
record = {"sha256": pf.sha(pf.read(uses)), "tree_sha": before_part, "uses": {},
          "imports": dict(node.imports)}
top_record = {"sha256": pf.sha(pf.read(top)), "tree_sha": before_top,
              "uses": {"parts/bracket.py": before_part}}
check("as built, nothing is stale", af.stale_reasons(PROJECT, uses, record) == []
      and af.stale_reasons(PROJECT, top, top_record) == [],
      (af.stale_reasons(PROJECT, uses, record), af.stale_reasons(PROJECT, top, top_record)))
(PROJECT / "imports" / "motor.step").write_text("ISO-10303-21; three, the motor changed\n")
check("a changed STEP changes the design's tree hash and the assembly's",
      af.tree_of(PROJECT, uses)[0] != before_part and af.tree_of(PROJECT, top)[0] != before_top)
reasons = af.stale_reasons(PROJECT, uses, record)
check("  ...and stale_reasons names the file", reasons == [
      "imports/motor.step (an imported file) changed"], reasons)
reasons = af.stale_reasons(PROJECT, top, top_record)
check("  ...and the assembly names the design, saying it may be a file it imports",
      reasons == ["parts/bracket.py changed (itself, a design it places or a file it imports)"],
      reasons)
check("a build record from before imports existed says the import is new",
      af.stale_reasons(PROJECT, uses, {**record, "imports": {}})[-1:]
      == ["imports/motor.step is imported now but was not by the last build"])
(PROJECT / "imports" / "motor.step").rename(PROJECT / "imports" / "moved.step")
reasons = af.stale_reasons(PROJECT, uses, record)
check("a file that went is said, and the import that names it",
      "imports/motor.step (imported by the last build) is gone" in reasons
      and any("cannot be read" in r and "imports/motor.step" in r for r in reasons), reasons)
(PROJECT / "imports" / "moved.step").rename(PROJECT / "imports" / "motor.step")

section("the kept read, by hash")
digest = imf.file_sha(ref.path)
check("nothing is kept before a read", imf.read_manifest(PROJECT, ref, digest) is None)
scratch = imf.new_scratch(PROJECT, ref)
(scratch / "000.brep").write_text("brep")
reply = {"units": ["millimetre"], "units_read_as": "millimetre",
         "bodies": [{"name": "Motor", "product": "Motor", "brep": str(scratch / "000.brep"),
                     "volume_mm3": 6000.0, "size_mm": [10, 20, 30], "faces": 6}],
         "not_read": [{"name": "Skin", "what": "surface", "why": "SURFACE ONLY: 5 faces"}],
         "notes": []}
kept = imf.keep(PROJECT, ref, digest, scratch, reply)
check("keep moves the read under build/imports/<slug>-<hash12>/ with a manifest",
      kept["sha256"] == digest and Path(kept["bodies"][0]["brep"]).is_file()
      and Path(kept["bodies"][0]["brep"]).parent.name == f"imports__motor.step-{digest[:12]}",
      kept)
check("  ...and it is found again by the same hash", imf.read_manifest(PROJECT, ref, digest) is not None)
Path(kept["bodies"][0]["brep"]).unlink()
check("a kept read missing a BREP is not found", imf.read_manifest(PROJECT, ref, digest) is None)
check("another hash finds nothing", imf.read_manifest(PROJECT, ref, "0" * 64) is None)

section("what an import says")
lines = imf.report_lines({**kept, "file": "imports/motor.step"}, "read now")
text = "\n".join(lines)
check("the file, its hash, how many bodies, the units, each body's size and volume",
      "Imported imports/motor.step" in text and "1 body read" in text
      and "lengths in millimetre" in text and "Motor: 10 x 20 x 30 mm, 6 cm3, 6 faces" in text, text)
check("  ...and what was NOT READ, as NOT MEASURED, with why",
      "NOT READ as a body, so NOT MEASURED by any check: Skin: SURFACE ONLY" in text, text)
inch = "\n".join(imf.report_lines({**kept, "units": ["INCH"]}))
check("a file in inches is said, and the reader told to check the sizes",
      "lengths in INCH" in inch and "check the sizes" in inch, inch)
mesh = "\n".join(imf.report_lines({"file": "imports/pin.stl", "sha256": "ab" * 32, "kind": "mesh",
                                   "bodies": [{"name": "pin", "mesh": True, "facets": 912,
                                               "size_mm": [10, 10, 10], "volume_mm3": 785.3,
                                               "faces": 912}]}))
check("a mesh is said to be a MESH, and what that limits",
      "It is a MESH" in mesh and "no exact cylinder" in mesh and "MESH of 912 triangles" in mesh, mesh)

section("the design `import` writes")
w = imf.wrapper("imports/motor.step", kind="bought")
check("one import_step line, filed as one part named after the file",
      "bodies = import_step('imports/motor.step', kind='bought', part='motor')" in w, w)
check("  ...`part: \"\"` leaves the bodies loose", "part=" not in imf.wrapper("imports/m.step", part=""))
check("is_wrapper: exactly as written", imf.is_wrapper(w))
check("  ...an edited one is the person's design",
      not imf.is_wrapper(w + 'add_body("plate", Part.makeBox(1, 1, 1))\n'))
check("  ...and a file of their own never was", not imf.is_wrapper('add_body("x", s)\n'))
check("design_rel puts it in parts/<stem>.py", imf.design_rel("imports/Motor v2.step")
      == "parts/Motor_v2.py", imf.design_rel("imports/Motor v2.step"))
check("its design reads back its import", pr.import_calls(w) == ["imports/motor.step"])

section("program_recipe: the files a program imports")
code = ('a = import_step("imports/motor.step", at=(0, 0, 5))\n'
        'b = import_step(path="imports/pin.stl")\n'
        'c = import_step("imports/motor.step")\n'
        'd = import_step(NAME)\n')
check("literal paths are found, in order, without repeats; a computed one is left",
      pr.import_calls(code) == ["imports/motor.step", "imports/pin.stl"], pr.import_calls(code))
check("text that does not parse has none (use_calls says why)", pr.import_calls("def (") == [])
try:
    pr.resolve_imports(code)
    said = "not refused"
except pr.ProgramError as exc:
    said = str(exc)
check("with no project attached, an import is said to need one", "no project" in said, said)
asked = []


def importer(path):
    asked.append(path)
    return {"file": path, "sha256": "x", "bodies": [{"name": "b", "brep": f"/k/{path}.brep"}]}


def runner_for(responses):
    sent = []

    def runner(script):
        sent.append(script)
        return responses.pop(0)
    return runner, sent


computed = json.dumps("imports/late.step")
runner, sent = runner_for([
    {"status": "failure", "error": f"ProgramError: import needed: {computed}"},
    {"status": "success"}])
with pr.using_designs(lambda p: {}, importer=importer):
    out = pr.run(code, runner)
check("run resolves the literal files first and a computed one the kernel names, then runs again",
      out.get("status") == "success" and asked == ["imports/motor.step", "imports/pin.stl",
                                                   "imports/late.step"], asked)
check("  ...the script hands the kernel the files, never the path to read",
      "imports=" in sent[-1] and "/k/imports/late.step.brep" in sent[-1], sent[-1][-300:])
check("needed_import reads the path out of a failure, and nothing out of a success",
      pr.needed_import({"status": "failure", "error": f"x import needed: {computed}"})
      == "imports/late.step" and pr.needed_import({"status": "success"}) is None)
check("a script with no import carries no `imports=`", "imports=" not in pr.script("x = 1"))

raise SystemExit(report(min_checks=40))
