"""design_file.py — a design as one plain JSON file, with no kernel.

What is load-bearing:

  * A WRITE IS ATOMIC. A write that fails part way leaves the file that was
    there, byte for byte, and no temporary file behind it.
  * A FILE IS READ DEFENSIVELY. A file from a newer Intuition CAD is refused with the
    version it needs; a file that is not JSON, not an object, missing its
    version, its id or its recipe, or holding a field of the wrong type each
    has a sentence for the user and never a traceback.
  * THE FILE HOLDS THE DESIGN AND NOTHING ELSE: the brief, spec, plan, material
    plan and recipe. No conversation, no path of this Mac, no run state.
  * TWO SAVES OF ONE DESIGN ARE THE SAME DESIGN, whatever time they were made.
    That is what lets a turn that changed nothing write nothing.

Every case here was run with the guard it tests removed, and failed.
"""
import json
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import design_file as df  # noqa: E402 — _harness puts the repo on sys.path
import session as S  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-design-file-"))

SESSION = S.DesignSession(
    id="abc", brief="a mug", requirements={"part": "mug"},
    plan={"parameters": [{"name": "h", "value_mm": 95}], "steps": ["1. x"]},
    materials_plan={"material": "PLA"},
    recipe=[{"seq": 0, "action": "user_parameters", "args": {"names": "h"}}],
    reference_image="/Users/me/photo.jpg", file="/Users/me/Mug.athena",
    notes=[{"text": "keep it light", "after_run": ""}], sync="match")


def make(name="Mug.athena", **change):
    data = df.contents(SESSION.to_dict(), name="Mug")
    data.update(change)
    return df.write(TMP / name, data)


def refuses(file, text):
    try:
        df.read(file)
    except df.DesignFileError as exc:
        return text in str(exc)
    return False


# ═════════════════════════════════════════════════════════════════════════════
section("A written file reads back whole")

path = make()
back = df.read(path)
check("the file is plain JSON a person can open",
      json.loads(path.read_text())["brief"] == "a mug")
check("the brief, spec, plan, material and recipe round-trip",
      back["brief"] == "a mug" and back["requirements"] == {"part": "mug"}
      and back["plan"]["parameters"] == [{"name": "h", "value_mm": 95}]
      and back["materials_plan"] == {"material": "PLA"}
      and back["recipe"] == SESSION.recipe)
check("it names the design and the format, and holds no time (GITHUB.md §3: "
      "a time would make every design changed on two branches conflict)",
      back["id"] == "abc" and back["name"] == "Mug"
      and back["format"] == df.FORMAT_VERSION and "saved" not in back)
check("two saves of the same design are byte for byte the same file",
      json.dumps(df.contents(SESSION.to_dict(), name="Mug"))
      == json.dumps(df.contents(SESSION.to_dict(), name="Mug")))
check("it is exactly those fields and nothing else",
      sorted(back) == sorted(["format", "id", "name", *df.FIELDS]),
      sorted(back))
check("no conversation, no path of this Mac, no run state",
      not {"history", "reference_image", "file", "notes", "sync", "snapshot",
           "last_run", "updated"} & set(back), sorted(back))
check("a name is kept as given, and an empty one is Untitled",
      df.contents({"id": "x"}, name="")["name"] == "Untitled"
      and df.contents({"id": "x"}, name="M3/M4")["name"] == "M3/M4")
check("a design with no spec yet is a valid file",
      df.read(make("Bare.athena", requirements=None, plan=None,
                   materials_plan=None, brief=None))["recipe"] == SESSION.recipe)


# ═════════════════════════════════════════════════════════════════════════════
section("The same design saved twice is the same design")

a = df.contents(SESSION.to_dict(), name="Mug")
b = dict(a, saved="2030-01-01T00:00:00+00:00")
check("an old file that carries a save time is the same design as a new one",
      df.same_design(a, b))
check("a changed recipe is not", not df.same_design(a, dict(b, recipe=[])))
check("a changed plan is not",
      not df.same_design(a, dict(b, plan={"parameters": []})))
check("a changed name is not", not df.same_design(a, dict(b, name="Cup")))
check("a changed spec, brief or material is not",
      not df.same_design(a, dict(b, requirements={}))
      and not df.same_design(a, dict(b, brief="x"))
      and not df.same_design(a, dict(b, materials_plan=None)))
check("an unreadable file is never 'the same'",
      not df.same_design(None, a) and not df.same_design(a, "x"))


# ═════════════════════════════════════════════════════════════════════════════
section("A write is atomic")

target = make("Keep.athena")
before = target.read_bytes()
real_replace = os.replace


def failing_replace(src, dst):
    raise OSError("disk full")


os.replace = failing_replace
try:
    try:
        make("Keep.athena", brief="a different mug")
        broke = False
    except df.DesignFileError as exc:
        broke = "could not be written" in str(exc)
finally:
    os.replace = real_replace
check("a rename that fails is reported", broke)
check("the old file is still the old file, byte for byte",
      target.read_bytes() == before)
check("no temporary file is left in the folder",
      not [p for p in TMP.iterdir() if p.name.endswith(".tmp")],
      [p.name for p in TMP.iterdir()])
try:
    df.write(TMP / "missing-folder" / "X.athena", {"format": 1})
    broke = False
except df.DesignFileError as exc:
    broke = "does not exist" in str(exc)
check("a folder that is not there is refused with its name", broke)
check("a second save replaces the first, whole",
      df.read(make("Keep.athena", brief="a different mug"))["brief"]
      == "a different mug")


# ═════════════════════════════════════════════════════════════════════════════
section("A file that cannot be trusted is refused with a sentence")

bad = TMP / "Garbage.athena"
bad.write_bytes(b"this is not json")
check("a file that is not JSON", refuses(bad, "not an Intuition CAD design file"))
check("a file that is not there", refuses(TMP / "Gone.athena", "is not there"))
binary = TMP / "Binary.athena"
binary.write_bytes(b"\xff\xfe\x00\x80")
check("a file that is not text", refuses(binary, "could not be read"))
listing = TMP / "List.athena"
listing.write_text("[1, 2]")
check("JSON that is not an object", refuses(listing, "not an Intuition CAD design file"))
deep = TMP / "Deep.athena"
deep.write_text("[" * 100000)
check("JSON nested too deep to parse", refuses(deep, "not an Intuition CAD design file"))

try:
    df.read(make("Newer.athena", format=df.FORMAT_VERSION + 1))
    caught = None
except df.TooNew as exc:
    caught = exc
check("a newer format is refused as TooNew, naming the version it needs",
      caught is not None and caught.needs == df.FORMAT_VERSION + 1
      and f"file format {df.FORMAT_VERSION + 1}" in str(caught), caught)
for label, version in (("zero", 0), ("a string", "1"), ("a boolean", True),
                       ("missing", None)):
    check(f"a format version that is {label} is not readable",
          refuses(make(f"V-{label}.athena", format=version),
                  "no readable format version"))
check("a file with no id does not say which design it is",
      refuses(make("NoId.athena", id=""), "does not say which design"))
check("a file with no recipe cannot be rebuilt",
      refuses(make("NoRecipe.athena", recipe=None), "no recipe"))
check("a recipe that is not a list of entries cannot be rebuilt",
      refuses(make("BadRecipe.athena", recipe=["hole"]), "no recipe"))
for key in ("requirements", "plan", "materials_plan"):
    check(f"a {key} of the wrong type is named",
          refuses(make(f"Bad-{key}.athena", **{key: [1]}), key))
check("a brief of the wrong type is named",
      refuses(make("BadBrief.athena", brief=7), "brief"))


# ═════════════════════════════════════════════════════════════════════════════
section("File names")

check("a name becomes <name>.athena", df.file_name("Mug") == "Mug.athena")
check("slashes and colons are replaced, not dropped",
      df.file_name("M3/M4: bracket") == "M3-M4- bracket.athena")
check("an empty name is Untitled", df.file_name("") == "Untitled.athena"
      and df.file_name("  ..  ") == "Untitled.athena")
long_name = "A very long part name " * 20
check("a very long name is cut so the file system accepts it",
      len(df.file_name(long_name).encode()) <= 255
      and df.file_name(long_name).endswith(".athena")
      and df.file_name(long_name).startswith("A very long part name"))
check("a long name of wide characters is cut by bytes too",
      len(df.file_name("設計" * 100).encode()) <= 255)
folder = TMP / "names"
folder.mkdir()
check("a free name is used as it is",
      df.unique_path(folder, "Mug") == folder / "Mug.athena")
(folder / "Mug.athena").write_bytes(b"x")
check("a taken name gets 2", df.unique_path(folder, "Mug") == folder / "Mug 2.athena")
(folder / "Mug 2.athena").write_bytes(b"x")
check("then 3", df.unique_path(folder, "Mug") == folder / "Mug 3.athena")
check("asking where a file would go creates nothing",
      df.default_folder() == Path.home() / "Documents" / "Athena"
      and sorted(p.name for p in folder.iterdir()) == ["Mug 2.athena", "Mug.athena"])

raise SystemExit(report(min_checks=44))
