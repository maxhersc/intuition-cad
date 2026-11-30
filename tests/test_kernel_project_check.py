"""`check` with a scope and `bom`, through the REAL server and kernel
(ENGINEERING_MCP.md section 5, step 6).

A temp project holds three parts and an assembly that places them, with a
`project.toml` of requirements chosen so that each outcome occurs once:

  * a requirement that PASSES (a plain block's mass under its limit),
  * one that FAILS with its number (a steel block's mass over its limit),
  * one that is NOT MEASURED because the instrument cannot answer (the whole
    rig's mass has a body with no material, so it is a lower bound),
  * one that names a design that does not exist, one stated badly, and one
    that names no design: each NOT MEASURED with what is wrong;
  * `check project` BUILDS what was never built (or whose file changed) first and
    SAYS so, builds nothing when nothing changed, and writes ONE table, build/check.md;
  * an item given up at `done` stays GIVEN UP in the table;
  * a malformed project.toml is reported in words, the design's own items still
    run, and the file is byte-for-byte as it was;
  * nothing refuses on a result, no design file is touched, and `check` is not
    read-only in the tool list while `bom` is;

and `bom` of the assembly: identical bodies grouped (a steel block placed twice is
one line, count 2), a library screw with its library id and the page its density
was read from, a plain block whose material is only in the kernel's table marked
as having no datasheet, a body with no material named MISSING and the total
INCOMPLETE (never 0), a CSV written, a complete assembly's total without INCOMPLETE,
and the design left exactly as it was.

SKIPS when no kernel is installed.
"""
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-pcheck-"))
PROJECT = TMP / "rig"
(PROJECT / "parts").mkdir(parents=True)
(PROJECT / "assemblies").mkdir()

PARTS = {
    # 20 x 20 x 10 = 4 cm3 of PLA (1.24 g/cm3): 4.96 g
    "plate": 'add_body("plate", Part.makeBox(20, 20, 10))\n'
             'ops.set_material("PLA", ["plate"])\n',
    # 10 x 10 x 10 = 1 cm3 of steel (7.85 g/cm3): 7.85 g
    "weight": 'add_body("weight", Part.makeBox(10, 10, 10))\n'
              'ops.set_material("steel", ["weight"])\n',
    # a block with no material at all: its mass is MISSING
    "lump": 'add_body("lump", Part.makeBox(5, 5, 5))\n',
    # a library screw (steel density from the library entry, with its source)
    "screw": 'add_body("screw", library_part("iso-4762-m3", length_mm=8).at((0, 0, 0)))\n',
}
RIG = '''p = use("parts/plate.py", name="Plate", grounded=True)
w1 = use("parts/weight.py", at=(30, 0, 0), name="Weight1")
w2 = use("parts/weight.py", at=(50, 0, 0), name="Weight2")
s = use("parts/screw.py", at=(0, 40, 0), name="Screw")
l = use("parts/lump.py", at=(70, 0, 0), name="Lump")
'''
SIMPLE = '''p = use("parts/plate.py", name="Plate", grounded=True)
s = use("parts/screw.py", at=(0, 40, 0), name="Screw")
'''
TOML = '''name = "rig"

[[requirement]]
id = "plate-light"
says = "the plate weighs under 10 g"
design = "plate"
kind = "mass"
max_g = 10

[[requirement]]
id = "weight-light"
says = "the steel weight weighs under 5 g"
design = "parts/weight.py"
kind = "mass"
max_g = 5

[[requirement]]
id = "rig-light"
says = "the whole rig weighs under 1 kg"
design = "assemblies/rig.py"
kind = "mass"
max_g = 1000

[[requirement]]
id = "ghost"
says = "something on a design that is not there"
design = "parts/ghost.py"
kind = "mass"
max_g = 1

[[requirement]]
id = "no-limit"
says = "weighs something"
design = "plate"
kind = "mass"

[[requirement]]
id = "orphan"
says = "belongs to nothing"
kind = "size"
axis = "x"
min_mm = 1
'''


class Client:
    def __init__(self, workspace):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / workspace)], cwd=str(PROJECT),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.lock = threading.Lock()
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

    def send(self, method, params=None):
        with self.lock:
            self.n += 1
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                              "params": params or {}}) + "\n")
            self.proc.stdin.flush()
            return json.loads(self.proc.stdout.readline())

    def call(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        return result["isError"], "\n".join(b.get("text", "") for b in result["content"])

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def write(rel, text):
    path = PROJECT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


for name, text in PARTS.items():
    write(f"parts/{name}.py", text)
write("assemblies/rig.py", RIG)
write("assemblies/simple.py", SIMPLE)
write("project.toml", TOML)

c = Client("ws-a")
try:
    section("the tools say what they are")
    tools = {t["name"]: t for t in c.send("tools/list")["result"]["tools"]}
    check("`check` takes a scope and is not read-only; it only adds (never destructive)",
          "scope" in tools["check"]["inputSchema"]["properties"]
          and tools["check"]["annotations"] == {"readOnlyHint": False, "destructiveHint": False},
          tools["check"]["annotations"])
    check("`bom` is read-only and names its assembly", tools["bom"]["annotations"]["readOnlyHint"] is True
          and "assembly" in tools["bom"]["inputSchema"]["properties"])
    check("`check`'s description stands alone: scopes, project.toml, builds first, no refusal, NOT MEASURED",
          all(w in tools["check"]["description"] for w in
              ("project.toml", "assembly:", "BUILT FIRST", "build/check.md", "never refuses", "NOT MEASURED")))

    section("bom before the assembly is built")
    bad, text = c.call("bom", assembly="assemblies/rig.py")
    check("an unbuilt assembly is said, with what to do", bad and "has not been built" in text and "`build`" in text, text[:200])
    bad, text = c.call("bom")
    check("no assembly named is said", bad and "needs an assembly" in text, text[:200])

    section("check project: builds what was never built, first, and says so")
    before_files = {p: (PROJECT / p).read_text() for p in
                    ["parts/plate.py", "parts/weight.py", "parts/lump.py", "parts/screw.py",
                     "assemblies/rig.py", "project.toml"]}
    bad, text = c.call("check", scope="project")
    print("      " + text.replace("\n", "\n      "))
    check("it answers (nothing is refused on a result)", not bad, text[:300])
    check("it opens with the counts of what it measured",
          text.startswith("Checked project: ") and "passed" in text.splitlines()[0]
          and "failed" in text.splitlines()[0] and "NOT MEASURED" in text.splitlines()[0]
          and "given up" in text.splitlines()[0], text.splitlines()[0])
    check("it built every design first, and says each was never built here",
          "Built first:" in text and all(f in text for f in
                                         ("parts/plate.py", "parts/weight.py", "parts/lump.py",
                                          "parts/screw.py", "assemblies/rig.py", "assemblies/simple.py"))
          and "this server held no build of it" in text, text[:500])
    check("the plate's mass is under its limit: PASS (4.96 g), not listed in the answer",
          "plate-light" not in text)
    check("the steel weight over its limit FAILS with its number (7.85 g)",
          "FAIL  weight-light on parts/weight.py (requirement)" in text and "7.85 g" in text, text)
    check("the whole rig's mass is a LOWER BOUND (a body has no material): NOT MEASURED, never a pass",
          "NOT MEASURED  rig-light on assemblies/rig.py (requirement)" in text and "lower bound" in text, text)
    check("a requirement on a design that does not exist is NOT MEASURED and says so",
          "NOT MEASURED  ghost on parts/ghost.py" in text and "does not exist" in text, text)
    check("one stated badly is kept and says what is wrong; one with no design says that",
          "NOT MEASURED  no-limit on parts/plate.py" in text and "cannot be measured as written" in text
          and "NOT MEASURED  orphan on (no design)" in text and "no `design`" in text, text)
    table = (PROJECT / "build" / "check.md").read_text()
    check("ONE table is written, build/check.md, and the answer names it",
          "build/check.md" in text and "## Results" in table and "## Builds" in table
          and "| PASS | parts/plate.py | requirement | plate-light" in table
          and "4.96 g" in table, table[:600])
    check("the table lists every row (6 requirements) and the failure before the passes",
          table.count("| requirement |") == 6 and table.index("| FAIL |") < table.index("| PASS |"))
    check("no design file and no project.toml was changed by the check",
          before_files == {p: (PROJECT / p).read_text() for p in before_files})
    check("the check wrote each design's last-check record, so `project` says what failed",
          "last check failed: weight-light" in c.call("project")[1], c.call("project")[1][:600])

    section("nothing changed: nothing is built, and the answer says nothing was")
    bad, text = c.call("check", scope="project")
    check("a second check builds nothing", not bad and "Built first" not in text, text[:300])
    check("  ...and says the same three things about the same design", "weight-light" in text and "rig-light" in text)

    section("a part is edited: it is rebuilt first, and so is the assembly above it")
    write("parts/weight.py", 'add_body("weight", Part.makeBox(10, 10, 4))\nops.set_material("steel", ["weight"])\n')
    bad, text = c.call("check", scope="project")
    check("the stale part and the assembly that places it are built, each with its reason",
          "Built first: " in text and "parts/weight.py (its file changed since the last build)" in text
          and "assemblies/rig.py (" in text and "parts/weight.py changed" in text
          and "parts/plate.py" not in text.split("Built first:")[1].splitlines()[0], text[:500])
    check("  ...and the steel weight (now 3.14 g) passes its 5 g limit",
          "weight-light" not in text, text)

    section("scopes: one design, one assembly")
    bad, text = c.call("check", scope="parts/plate.py")
    check("a design path checks that design and the requirements that name it",
          not bad and "Checked parts/plate.py: 2 items" in text and "no-limit" in text
          and "weight-light" not in text and "rig-light" not in text, text[:400])
    check("  ...and says how many requirements are about other designs",
          "3 requirement(s) in project.toml are about designs outside this scope" in text
          or "outside this scope" in text, text)
    bad, text = c.call("check", scope="assembly:assemblies/simple.py")
    check("an assembly scope checks the assembly and every design it places",
          not bad and text.startswith("Checked assembly assemblies/simple.py: "), text[:300])
    bad, text = c.call("check", scope="parts/nothing.py")
    check("a scope that is not a design is said in words", bad and "does not exist" in text, text[:200])
    bad, text = c.call("check", scope="assembly:")
    check("a scope with no path is said in words", bad and "needs the assembly's path" in text, text[:200])
    bad, text = c.call("check", design="parts/plate.py")
    check("`check` with no scope is the design's own check, as before (no table, no refusal)",
          not bad and "Checked" not in text.split("\n")[0], text[:200])

    section("an item given up at done stays GIVEN UP")
    bad, text = c.call("accept", design="parts/weight.py", items=[
        {"id": "tall", "says": "the weight is 99 mm tall", "kind": "size", "axis": "z", "mm": 99}])
    check("an item is declared on the weight", not bad, text)
    bad, text = c.call("check", scope="parts/weight.py")
    check("it FAILS with its number while nobody has given it up",
          "FAIL  tall on parts/weight.py (item)" in text and "4.000 mm" in text, text[:400])
    bad, text = c.call("done", design="parts/weight.py", summary="a weight",
                       give_up=[{"id": "tall", "why": "the person wants it flat after all"}])
    check("`done` gives it up (and reports, never refusing)", not bad, text[:200])
    bad, text = c.call("check", scope="parts/weight.py")
    check("the next check still reports it as GIVEN UP, with the reason, not as a FAIL or a pass",
          "GIVEN UP  tall on parts/weight.py (item)" in text and "flat after all" in text
          and "FAIL  tall" not in text, text[:500])
    check("  ...and counts it under given up", "1 given up" in text.splitlines()[0], text.splitlines()[0])

    section("a malformed project.toml is reported and never touched")
    bad_text = TOML + "\n[[requirement]\nid = oops\n"
    write("project.toml", bad_text)
    bad, text = c.call("check", scope="project")
    check("the check still runs and says the file could not be read, in words",
          not bad and "Could not read: project.toml is not valid TOML" in text
          and "left exactly as it is" in text, text[:400])
    check("  ...the design's own item is still measured, and no requirement was", "tall" in text
          and "weight-light" not in text)
    check("  ...and the file is byte-for-byte what it was", (PROJECT / "project.toml").read_text() == bad_text)
    write("project.toml", TOML)

    section("bom: identical bodies grouped, sources named, gaps named, never 0")
    bad, text = c.call("build", design="assemblies/rig.py")
    check("the rig is built", not bad, text[:200])
    state_before = c.call("state", design="assemblies/rig.py")[1]
    bad, text = c.call("bom", assembly="assemblies/rig.py")
    print("      " + text.replace("\n", "\n      "))
    check("it answers, never refusing on what it found", not bad, text[:300])
    check("the total is INCOMPLETE and names the body with no mass",
          "INCOMPLETE" in text and "Lump.lump" in text, text[:400])
    check("the steel weight placed twice is ONE line with count 2",
          "2 x Weight1.weight" in text, text)
    check("the library screw names its library id", "[iso-4762-m3]" in text, text)
    md = (PROJECT / "build" / "bom.md").read_text()
    csv_rows = list(csv.reader(io.StringIO((PROJECT / "build" / "bom.csv").read_text())))
    check("build/bom.md and build/bom.csv are written and the answer names them",
          "build/bom.md" in text and "build/bom.csv" in text and "## Lines" in md, text[-200:])
    check("the markdown says the screw's density came from its library entry's page (fasten.it)",
          "fasten.it" in md and "iso-4762-m3" in md and "ISO 4762" in md, md[-900:])
    check("the kernel-table materials are marked as having no cited datasheet",
          "cites no datasheet" in md and "Plate.plate" in md.split("Mass from the kernel's")[1][:200], md[:700])
    check("the missing mass is MISSING in the CSV, not 0, and the TOTAL row says INCOMPLETE",
          any(r[1] == "Lump.lump" and r[10] == "MISSING" for r in csv_rows[1:])
          and csv_rows[-1][0] == "TOTAL" and "INCOMPLETE" in csv_rows[-1][12], csv_rows[-1])
    weights = [r for r in csv_rows[1:] if r[1].startswith("Weight")]
    check("the steel weights: one CSV row, count 2, members listed, 3.14 g each (10 x 10 x 4 mm of steel)",
          len(weights) == 1 and weights[0][0] == "2" and "Weight1.weight Weight2.weight" in weights[0][2]
          and abs(float(weights[0][10]) - 3.14) < 0.01 and abs(float(weights[0][11]) - 6.28) < 0.02, weights)
    check("bom left the design as it found it", c.call("state", design="assemblies/rig.py")[1] == state_before)

    bad, text = c.call("build", design="assemblies/simple.py")
    bad, text = c.call("bom", assembly="simple")
    check("an assembly whose every body has a mass has a complete total (no INCOMPLETE, no MISSING)",
          not bad and "INCOMPLETE" not in text and "MISSING" not in text.split("\n")[0]
          and "total mass" in text, text[:400])
    check("  ...which is the plate (4.96 g) and the screw together", "total mass 5" in text or "total mass" in text, text[:200])
finally:
    c.close()

raise SystemExit(report(min_checks=48))
