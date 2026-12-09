"""Assemblies as files, with no kernel (ENGINEERING_MCP.md section 4).

`assembly_files.py` reads which designs a design places (`use("parts/a.py")`),
hashes a design together with everything it places, names a cycle, says what
made a recorded build stale, and keeps a design's BREP files by that hash;
`program_recipe.py` resolves the designs a program places before it runs, as
it does a library part. All of it is arithmetic over text and files.

  * `use_calls` reads literal paths and leaves a computed one to the run;
  * the graph follows `use` through any depth, and a cycle (self, two, three)
    is named in words, never followed forever;
  * a design that places nothing has `tree_sha == sha256`, so a part's record
    is what step 3 wrote; editing a part changes the hash of every design above it
    and no other; a path that names no file is a marker in the hash, so creating
    the file changes it;
  * `stale_reasons` names WHICH file changed;
  * the kept BREPs are found by hash, a half-written one is not found, a second
    process that kept the same build first wins;
  * `program_recipe.run` resolves literal and computed `use` paths through the
    installed resolver, says there is no project when none is installed, and
    puts the resolved files in the script.
"""
import json
import os
import tempfile
import time
from pathlib import Path

from _harness import check, report, section

import assembly_files as af
import program_recipe as pr
import project_files as pf

TMP = Path(tempfile.mkdtemp(prefix="athena-assembly-"))
PROJECT = TMP / "robot"
(PROJECT / "parts").mkdir(parents=True)
(PROJECT / "assemblies").mkdir()

PART_A = 'P = {"w": 10}\nadd_body("a", Part.makeBox(P["w"], 5, 5))\n'
PART_B = 'add_body("b", Part.makeBox(4, 4, 4))\n'
ARM = ('base = use("parts/a.py", name="A", grounded=True)\n'
       'link = use("parts/b.py", at=(0, 0, 9), name="B")\n')
TOP = 'rig = use("assemblies/arm.py", name="Rig", grounded=True)\n'


def write(rel, text):
    path = PROJECT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return pf.resolve(PROJECT, rel)


a = write("parts/a.py", PART_A)
b = write("parts/b.py", PART_B)
arm = write("assemblies/arm.py", ARM)
top = write("assemblies/top.py", TOP)

section("use_calls: the designs a program places, read without running it")
check("a literal path is found, in order, without repeats",
      pr.use_calls('use("parts/a.py")\nuse("parts/b.py", at=(1, 2, 3))\nuse("parts/a.py")')
      == ["parts/a.py", "parts/b.py"])
check("the keyword spelling is found too", pr.use_calls('use(path="parts/a.py")') == ["parts/a.py"])
check("a computed path is left to the run", pr.use_calls('use(NAME)\nuse("p/" + X)') == [])
check("a method called use is not the call", pr.use_calls('thing.use("parts/a.py")') == [])
try:
    pr.use_calls("use(")
    said = ""
except pr.ProgramError as exc:
    said = str(exc)
check("a program that does not parse is said not to", "does not parse" in said, said)

section("the graph: dependencies at any depth")
g = af.graph(PROJECT, arm)
check("an assembly's direct uses are the files it names",
      g.nodes["assemblies/arm.py"].uses == ["parts/a.py", "parts/b.py"], g.nodes["assemblies/arm.py"].uses)
g2 = af.graph(PROJECT, top)
check("a nested assembly reaches the parts under it",
      set(g2.nodes) == {"assemblies/top.py", "assemblies/arm.py", "parts/a.py", "parts/b.py"}, set(g2.nodes))
check("dependencies come before the design that places them, the root last",
      g2.order()[-1] == "assemblies/top.py" and g2.order().index("parts/a.py")
      < g2.order().index("assemblies/arm.py"), g2.order())
check("a part has no dependencies and no cycle", af.graph(PROJECT, a).nodes["parts/a.py"].uses == []
      and af.graph(PROJECT, a).cycle is None)
check("a bare name in a use call is the part", af.read_node(PROJECT, write(
    "assemblies/bare.py", 'use("a")\n')).uses == ["parts/a.py"])
miss = af.read_node(PROJECT, write("assemblies/miss.py", 'use("parts/nothere.py")\nuse("parts/a.py")\n'))
check("a path that names no file is reported, not raised, and the rest is still read",
      miss.uses == ["parts/a.py"] and len(miss.missing) == 1 and "no such file" in miss.missing[0], miss)
check("a path outside the project is reported", "outside the project" in af.read_node(
    PROJECT, write("assemblies/out.py", 'use("../x.py")\n')).missing[0])

section("a cycle is named in words")
c1 = write("assemblies/self.py", 'use("assemblies/self.py")\n')
cyc = af.graph(PROJECT, c1)
check("an assembly that places itself", cyc.cycle == ["assemblies/self.py", "assemblies/self.py"], cyc.cycle)
x = write("assemblies/x.py", 'use("assemblies/y.py")\n')
write("assemblies/y.py", 'use("assemblies/z.py")\nuse("parts/a.py")\n')
write("assemblies/z.py", 'use("assemblies/x.py")\n')
cyc = af.graph(PROJECT, x)
check("a cycle through three assemblies is the way round",
      cyc.cycle == ["assemblies/x.py", "assemblies/y.py", "assemblies/z.py", "assemblies/x.py"], cyc.cycle)
check("  ...as a sentence", af.cycle_text(cyc.cycle) == "assemblies/x.py -> assemblies/y.py -> assemblies/z.py -> assemblies/x.py")
check("  ...and the hash of a cyclic design still comes out (no endless walk)",
      len(af.tree_sha(cyc)) == 64)
check("a diamond (two assemblies placing one part) is not a cycle",
      af.graph(PROJECT, write("assemblies/diamond.py", 'use("assemblies/arm.py")\nuse("assemblies/top.py")\n')).cycle is None)

section("tree_sha: a design with everything it places")
sha_a, sha_b = pf.sha(PART_A), pf.sha(PART_B)
check("a design that places nothing: the hash of its own text, as step 3 recorded",
      af.tree_of(PROJECT, a)[0] == sha_a)
tree_arm = af.tree_of(PROJECT, arm)[0]
check("an assembly's hash is not its own text's", tree_arm != pf.sha(ARM) and len(tree_arm) == 64)
check("  ...and is the same every time", af.tree_of(PROJECT, arm)[0] == tree_arm)
tree_top = af.tree_of(PROJECT, top)[0]
write("parts/a.py", PART_A.replace("10", "12"))
check("editing a part changes the hash of the assembly that places it", af.tree_of(PROJECT, arm)[0] != tree_arm)
check("  ...and of the assembly that places THAT one (depth)", af.tree_of(PROJECT, top)[0] != tree_top)
check("  ...and not of a part it does not place", af.tree_of(PROJECT, b)[0] == sha_b)
write("parts/a.py", PART_A)
check("putting the text back gives the old hash", af.tree_of(PROJECT, arm)[0] == tree_arm
      and af.tree_of(PROJECT, top)[0] == tree_top)
write("parts/b.py", PART_B + "# comment\n")
check("a comment is a change too (the text is the identity)", af.tree_of(PROJECT, arm)[0] != tree_arm)
write("parts/b.py", PART_B)
before = af.tree_of(PROJECT, miss.ref)[0]
write("parts/nothere.py", PART_B)
check("creating a file a design named and could not find changes its hash",
      af.tree_of(PROJECT, miss.ref)[0] != before)
(PROJECT / "parts" / "nothere.py").unlink()
order = write("assemblies/order.py", 'use("parts/b.py")\nuse("parts/a.py")\n')
swapped = write("assemblies/order2.py", 'use("parts/a.py")\nuse("parts/b.py")\n')
check("the order a design lists what it places in does not matter to what they are, "
      "only its own text does", af.tree_of(PROJECT, order)[0] != af.tree_of(PROJECT, swapped)[0])

section("stale_reasons: which file changed")
record = {"sha256": pf.sha(ARM), "tree_sha": tree_arm,
          "uses": {"parts/a.py": af.tree_of(PROJECT, a)[0], "parts/b.py": af.tree_of(PROJECT, b)[0]}}
check("a current record has no reasons", af.stale_reasons(PROJECT, arm, record) == [])
check("a design never built has none either", af.stale_reasons(PROJECT, arm, None) == [])
write("parts/a.py", PART_A.replace("10", "13"))
check("a part edited: named", af.stale_reasons(PROJECT, arm, record) == ["parts/a.py changed"],
      af.stale_reasons(PROJECT, arm, record))
write("parts/a.py", PART_A)
write("assemblies/arm.py", ARM + "# edited\n")
reasons = af.stale_reasons(PROJECT, arm, record)
check("the assembly's own text edited: named", reasons == ["assemblies/arm.py itself changed"], reasons)
write("assemblies/arm.py", ARM + 'extra = use("parts/c.py")\n')
write("parts/c.py", PART_B)
reasons = af.stale_reasons(PROJECT, arm, record)
check("a design placed now and not then is said",
      any("parts/c.py is placed now" in r for r in reasons), reasons)
write("assemblies/arm.py", ARM)
(PROJECT / "parts" / "b.py").unlink()
reasons = af.stale_reasons(PROJECT, arm, record)
check("a part that is gone is said", any("parts/b.py" in r and "gone" in r for r in reasons), reasons)
write("parts/b.py", PART_B)
nested = {"sha256": pf.sha(TOP), "uses": {"assemblies/arm.py": af.tree_of(PROJECT, arm)[0]}}
check("a nested record is current", af.stale_reasons(PROJECT, top, nested) == [])
write("parts/b.py", PART_B + "# x\n")
reasons = af.stale_reasons(PROJECT, top, nested)
check("a change two levels down reaches the top, through the assembly it is in",
      reasons == ["assemblies/arm.py changed (itself, or a design it places)"], reasons)
write("parts/b.py", PART_B)
check("an assembly in a cycle says so", any("a cycle" in r for r in af.stale_reasons(
    PROJECT, x, {"sha256": pf.sha('use("assemblies/y.py")\n'), "uses": {}})))

section("a bare name finds an assembly when there is no such part")
check("`arm` is the assembly (there is no parts/arm.py)", pf.resolve(PROJECT, "arm").rel == "assemblies/arm.py")
check("`a` is the part", pf.resolve(PROJECT, "a").rel == "parts/a.py")
check("a name that is neither is a part to be made", pf.resolve(PROJECT, "newthing").rel == "parts/newthing.py")
write("parts/arm.py", PART_A)
check("when both exist the part wins; a path says which", pf.resolve(PROJECT, "arm").rel == "parts/arm.py"
      and pf.resolve(PROJECT, "assemblies/arm.py").rel == "assemblies/arm.py")
(PROJECT / "parts" / "arm.py").unlink()

section("the kept BREPs of a design, by hash")


def kernel_wrote(n):
    scratch = af.new_scratch(PROJECT, a)
    written = []
    for i in range(n):
        path = scratch / f"{i:03d}.brep"
        path.write_text(f"brep {i}")
        written.append({"name": f"body{i}", "brep": str(path), "stamps": {"material": {"name": "steel"}} if i == 0 else {}})
    return scratch, written


tree = af.tree_of(PROJECT, a)[0]
check("nothing is kept for a design nobody exported", af.read_manifest(PROJECT, a, tree) is None)
scratch, written = kernel_wrote(3)
check("the scratch folder is beside where it will be kept (a hidden folder under build/uses)",
      scratch.parent == PROJECT / "build" / "uses" and scratch.name.startswith("."))
manifest = af.keep(PROJECT, a, tree, scratch, written)
check("keeping gives the manifest with absolute paths to the files",
      [e["name"] for e in manifest["bodies"]] == ["body0", "body1", "body2"]
      and all(Path(e["brep"]).is_file() and Path(e["brep"]).is_absolute() for e in manifest["bodies"])
      and manifest["design"] == "parts/a.py" and manifest["tree_sha"] == tree, manifest)
check("  ...with each body's stamps", manifest["bodies"][0]["stamps"] == {"material": {"name": "steel"}})
check("  ...found again by the same hash, in any process", af.read_manifest(PROJECT, a, tree) is not None)
check("  ...and not by another", af.read_manifest(PROJECT, a, "0" * 64) is None)
check("the scratch folder is gone", not scratch.exists())
folder = af.cache_dir(PROJECT, a, tree)
(folder / "001.brep").unlink()
check("a kept build with a file missing is not found (it is built again)",
      af.read_manifest(PROJECT, a, tree) is None)
scratch2, written2 = kernel_wrote(2)
manifest2 = af.keep(PROJECT, a, tree, scratch2, written2)
check("keeping over a broken one replaces it", len(manifest2["bodies"]) == 2
      and af.read_manifest(PROJECT, a, tree) is not None)
scratch3, written3 = kernel_wrote(5)
winner = af.keep(PROJECT, a, tree, scratch3, written3)
check("if another process kept the same build first, theirs stands (and ours is cleaned up)",
      len(winner["bodies"]) == 2 and not scratch3.exists(), winner)
other = "e" * 64
scratch4, written4 = kernel_wrote(1)
af.keep(PROJECT, a, other, scratch4, written4)
old = af.cache_dir(PROJECT, a, tree)
os.utime(old / af.MANIFEST, (time.time() - 3600, time.time() - 3600))
scratch5, written5 = kernel_wrote(1)
af.keep(PROJECT, a, "f" * 64, scratch5, written5)
check("an old build of the same design that nobody has used is tidied; a recent one stays",
      not old.exists() and af.cache_dir(PROJECT, a, other).exists())
check("a design whose name merely starts with this one's is never tidied",
      (lambda: (write("parts/a-b.py", PART_B), af.keep(PROJECT, pf.resolve(PROJECT, "a-b"), tree,
                *kernel_wrote(1)), af.cache_dir(PROJECT, pf.resolve(PROJECT, "a-b"), tree).exists())[2])())

section("a build kept by an older version of the code is built again")
# the hash is of the design's text, so only the manifest can say that what was
# written out lacks what bodies carry now (their kind stamp, their mounts)
older = "d" * 64
af.keep(PROJECT, a, older, *kernel_wrote(1))
kept_file = af.cache_dir(PROJECT, a, older) / af.MANIFEST
data = json.loads(kept_file.read_text())
check("a kept build says which format it was written in", data.get("format") == getattr(af, "FORMAT", "?"), data)
data.pop("format", None)
kept_file.write_text(json.dumps(data))
check("one written before formats (no kinds stamped) is not found",
      af.read_manifest(PROJECT, a, older) is None, af.read_manifest(PROJECT, a, older))
kept_file.write_text(json.dumps({**data, "format": 1}))
check("  ...nor is one of an earlier format", af.read_manifest(PROJECT, a, older) is None)
again = af.keep(PROJECT, a, older, *kernel_wrote(2))
check("  ...and building it again replaces it",
      len(again["bodies"]) == 2 and af.read_manifest(PROJECT, a, older) is not None, again)

section("program_recipe resolves the designs a program places")
seen = []


def resolver(path):
    seen.append(path)
    return {"design": path, "tree_sha": "t" * 64, "bodies": [{"name": "x", "brep": "/x.brep", "stamps": {}}]}


calls = []


def runner(script):
    calls.append(script)
    return {"status": "success", "state": {}}


code = 'p = use("parts/a.py", at=(0, 0, 5))\n'
with pr.using_designs(resolver):
    response = pr.run(code, runner)
check("a literal path is resolved BEFORE the program runs, and its files are in the script",
      seen == ["parts/a.py"] and len(calls) == 1 and "uses={'parts/a.py'" in calls[0]
      and "/x.brep" in calls[0] and response["status"] == "success", (seen, calls))
check("a program that places nothing is run exactly as before", (calls.clear(), pr.run("x = 1\n", runner))[1]["status"] == "success"
      and calls == ["program_run('x = 1\\n')"], calls)
seen.clear(), calls.clear()
state = {"n": 0}


def runner_needing(script):
    calls.append(script)
    if "uses=" not in script:
        return {"status": "failure", "error": 'ValueError: design needed: "parts/b.py"'}
    return {"status": "success", "state": {}}


with pr.using_designs(resolver):
    response = pr.run('name = "parts/" + "b.py"\nuse(name)\n', runner_needing)
check("a COMPUTED path is named by the kernel when the program reaches it, resolved, and the program run again",
      response["status"] == "success" and seen == ["parts/b.py"] and len(calls) == 2
      and "uses={'parts/b.py'" in calls[1], (seen, calls))
with pr.using_designs(resolver):
    text = pr.script_for(code)
check("script_for (a recipe replay) resolves the literal paths and puts them in the script", "uses={'parts/a.py'" in text and text.startswith("program_run("), text)
try:
    pr.run(code, runner)
    said = ""
except pr.ProgramError as exc:
    said = str(exc)
check("with no project attached (the app, the terminal), a placed design is said to need one, not guessed",
      "parts/a.py" in said and "MCP server" in said and "no project" in said, said)


def refusing(path):
    raise pr.ProgramError(f"use({path!r}): a cycle, assemblies/x.py -> assemblies/x.py")


try:
    with pr.using_designs(refusing):
        pr.run(code, runner)
    said = ""
except pr.ProgramError as exc:
    said = str(exc)
check("a resolver's refusal reaches the caller in its own words", "a cycle" in said, said)
check("the resolver is put back when the block ends", getattr(pr._RESOLVER, "fn", None) is None)
check("needed_design reads the kernel's error and ignores others",
      pr.needed_design({"status": "failure", "error": 'x: design needed: "parts/a b.py"'}) == "parts/a b.py"
      and pr.needed_design({"status": "success"}) is None
      and pr.needed_design({"status": "failure", "error": "something else"}) is None)
check("the manifest is JSON-clean so it can be written into a script",
      json.loads(json.dumps(resolver("p"))) == resolver("p"))

raise SystemExit(report(min_checks=65))
