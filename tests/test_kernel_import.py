"""Another CAD's files, through the REAL MCP server and kernel: a STEP from
Fusion, Onshape or SolidWorks, or a mesh, brought into a project and checked.

The files are WRITTEN BY THE KERNEL'S OWN FreeCAD in this test (no binary
fixture), with product names as another CAD writes them, so the reader is held
to shapes whose answers are known:

  * `import {file}` writes `parts/<stem>.py` (one `import_step(...)` line) and
    builds it: a one-solid STEP is one body of the right volume and size, and
    the answer says the units the file states;
  * a two-solid STEP comes in as two bodies named after the file's parts;
  * a STEP in METRES is converted to mm on reading, and the answer says so;
  * a design program that imports a STEP with `at=` and `kind=` and builds
    around it; `check`, `measure`, `simulate mass` and `render` act on it;
  * changing the STEP makes that design, and an assembly that places it,
    STALE in `project`, naming the file; a build reads the new file;
  * a file that is not STEP, a surface-only file and a part solid plus an open
    shell are each said in words (NOT READ, SURFACE ONLY), never a crash, and
    the server answers the next call;
  * an STL mesh comes in as a faceted body labelled MESH;
  * a SECOND server process on the folder finds the read kept by the file's hash.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

KERNEL = kernel_client.find_kernel()
if KERNEL is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-import-kernel-"))
PROJECT = TMP / "proj"
(PROJECT / "parts").mkdir(parents=True)
(PROJECT / "assemblies").mkdir()
IMPORTS = PROJECT / "imports"
IMPORTS.mkdir()


def make_files(script: str) -> None:
    """Run *script* in the kernel's own FreeCAD (`freecadcmd`), as another CAD
    would write files: with FreeCAD's STEP exporter and product names."""
    path = TMP / f"make_{time.monotonic_ns()}.py"
    path.write_text("import FreeCAD as App, Part, Import, Mesh\n"
                    f"OUT = {str(IMPORTS)!r}\n" + textwrap.dedent(script), encoding="utf-8")
    proc = subprocess.run([str(KERNEL), str(path)], capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        print(proc.stdout[-2000:], proc.stderr[-2000:])


make_files('''
doc = App.newDocument("w")
def feature(label, shape):
    o = doc.addObject("Part::Feature", "F")
    o.Label = label
    o.Shape = shape
    return o
motor = feature("Motor Housing", Part.makeBox(10, 20, 30))
Import.export([motor], OUT + "/motor.step")
housing = feature("Housing", Part.makeBox(40, 30, 20))
shaft = feature("Shaft", Part.makeCylinder(4, 50, App.Vector(100, 0, 0)))
Import.export([housing, shaft], OUT + "/pair.step")
cube = feature("Cube", Part.makeBox(10, 10, 10))
Import.export([cube], OUT + "/cube_m.step")
skin = feature("Skin", Part.Shell(Part.makeBox(10, 10, 10).Faces[:5]))
Import.export([skin], OUT + "/skin.step")
lid = feature("Lid", Part.makeBox(30, 30, 3))
Import.export([lid, skin], OUT + "/mixed.step")
Mesh.Mesh(Part.makeCylinder(5, 10).tessellate(0.01)).write(OUT + "/pin.stl")
''')
# The same cube, in METRES: a STEP states its unit, and OCCT converts on reading.
text = (IMPORTS / "cube_m.step").read_text()
(IMPORTS / "cube_m.step").write_text(text.replace("SI_UNIT(.MILLI.,.METRE.)", "SI_UNIT($,.METRE.)"))
(IMPORTS / "broken.step").write_text("ISO-10303-21;\nthis is not a STEP file at all\n")
check("the kernel wrote the STEP and STL files the test imports",
      all((IMPORTS / n).is_file() for n in ("motor.step", "pair.step", "cube_m.step",
                                            "skin.step", "mixed.step", "pin.stl")),
      sorted(p.name for p in IMPORTS.iterdir()))
check("  ...and the metre file states metres now",
      "SI_UNIT($,.METRE.)" in (IMPORTS / "cube_m.step").read_text())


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
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

    def send(self, method, params=None):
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


def record(rel):
    return json.loads((PROJECT / "build" / (rel[:-3].replace("/", "__") + ".build.json")).read_text())


def bodies_of(rel):
    return {b["name"]: b for b in record(rel)["bodies"]}


def vol(b):
    """A build record's body volume in mm3 (the record keeps cm3)."""
    return float((b or {}).get("volume_cm3") or 0) * 1000


def near(a, b, tol=2e-3):
    return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))


c = Client("ws-a")
try:
    section("the tool is offered, and says what it reads")
    tools = {t["name"]: t for t in c.send("tools/list")["result"]["tools"]}
    check("`import` is a product tool that requires `file` and is not read-only",
          "import" in tools and tools["import"]["inputSchema"]["required"] == ["file"]
          and tools["import"]["annotations"]["readOnlyHint"] is False, sorted(tools)[:8])

    section("one call: a one-solid STEP becomes a checkable design")
    bad, text = c.call("import", file="imports/motor.step")
    check("`import` writes parts/motor.py and builds it", not bad
          and "parts/motor.py imports imports/motor.step (written now)" in text
          and (PROJECT / "parts" / "motor.py").is_file(), text[:600])
    check("  ...the file holds one `import_step(...)` line, filed as one part",
          "bodies = import_step('imports/motor.step', part='motor')"
          in (PROJECT / "parts" / "motor.py").read_text(), (PROJECT / "parts" / "motor.py").read_text())
    check("  ...the answer says the units the STEP states and that they were read as mm",
          "the file states lengths in millimetre" in text, text[:900])
    check("  ...and names the body after the file's part, with its size and volume",
          "Motor Housing: 10 x 20 x 30 mm, 6 cm3, 6 faces" in text
          and "6 cm3" in text, text[:900])
    body = bodies_of("parts/motor.py").get("motor")
    check("the build record holds the body at its exact volume (6000 mm3)",
          body is not None and near(vol(body), 6000.0), record("parts/motor.py")["bodies"])
    check("  ...and the file's hash in `imports`",
          list(record("parts/motor.py").get("imports") or {}) == ["imports/motor.step"],
          record("parts/motor.py").get("imports"))
    kept = list((PROJECT / "build" / "imports").glob("imports__motor.step-*/manifest.json"))
    check("the read is kept under build/imports/ by the file's hash, one BREP per solid",
          len(kept) == 1 and len(list(kept[0].parent.glob("*.brep"))) == 1, kept)

    bad, text = c.call("state", design="parts/motor.py")
    check("`state` says where the body came from", not bad
          and "imported from imports/motor.step" in text, text[:800])
    bad, text = c.call("measure", design="parts/motor.py", query="distance",
                       args={"a": "motor", "b": [0, 0, 50]})
    check("`measure` acts on the imported body (20 mm from its top face to z=50)",
          not bad and "20" in text, text[:400])
    bad, text = c.call("render", design="parts/motor.py")
    check("`render` draws it", not bad and list((PROJECT / "build").glob("*.png")), text[:300])
    bad, text = c.call("import", file="imports/motor.step")
    check("importing the same file again rebuilds nothing and still says what it holds",
          not bad and "unchanged since its last build" in text
          and "kept read, by its hash" in text, text[:600])

    section("a two-solid STEP: two bodies, named after the file's parts")
    bad, text = c.call("import", file="imports/pair.step", kind="bought")
    names = bodies_of("parts/pair.py") if not bad else {}
    check("two bodies, `pair.Housing` and `pair.Shaft`", not bad
          and set(names) == {"pair.Housing", "pair.Shaft"}, (text[:500], list(names)))
    check("  ...each at its own volume (24000 mm3; pi * 4^2 * 50 = 2513.27 mm3)",
          names and near(vol(names["pair.Housing"]), 24000.0)
          and near(vol(names["pair.Shaft"]), 2513.2741), names)
    bad, text = c.call("state", design="parts/pair.py")
    check("  ...stated BOUGHT, filed as one part `pair`", not bad
          and text.count("BOUGHT") >= 2 and "pair" in text, text[:900])
    bad, text = c.call("check", design="parts/pair.py")
    check("`check` runs on an imported design and says what it measured unasked",
          not bad and "MEASURED WITHOUT BEING ASKED" in text and "pair.Shaft (bought)" in text,
          text[:900])
    bad, text = c.call("measure", design="parts/pair.py", query="held", args={})
    check("`held` reads the shaft, which touches nothing in its part, as loose",
          not bad and "pair.Shaft" in text and "loose" in text.lower(), text[:900])
    bad, text = c.call("simulate", design="parts/pair.py", query="mass", args={})
    check("`simulate mass` on bought bodies with no mass says it is INCOMPLETE, never 0",
          not bad and "INCOMPLETE" in text, text[:600])

    section("units: a STEP in metres comes in in mm, and says so")
    bad, text = c.call("import", file="imports/cube_m.step")
    cube = bodies_of("parts/cube_m.py").get("cube_m") if not bad else None
    check("a 10 m cube is 10000 mm on a side (1e12 mm3)", cube is not None
          and near(vol(cube), 1e12), (text[:600], cube))
    check("  ...and the answer says the file stated metres", "lengths in metre" in text
          and "check the sizes below" in text, text[:600])

    section("designing around an imported part: import_step in a program")
    (PROJECT / "parts" / "bracket.py").write_text(textwrap.dedent('''\
        P = {"t": 5}
        m = import_step("imports/motor.step", name="motor", kind="bought", at=(0, 0, P["t"]),
                        mass_g=120, mass_source="datasheet: test")
        box = body(m[0]).BoundBox
        add_body("plate", Part.makeBox(box.XLength + 20, box.YLength + 20, P["t"], V(-10, -10, 0)))
        make_part("bracket", ["plate", "motor"])
        '''))
    bad, text = c.call("build", design="parts/bracket.py")
    got = bodies_of("parts/bracket.py") if not bad else {}
    check("the program builds a plate sized from the imported body", not bad
          and near(vol(got.get("plate")), 30 * 40 * 5), (text[:700], got))
    check("  ...with the motor moved to `at`",
          got and near(vol(got["motor"]), 6000.0), got)
    bad, text = c.call("simulate", design="parts/bracket.py", query="mass", args={})
    check("  ...its stated mass counts (120 g) and the plate's is missing (no material)",
          not bad and "120" in text, text[:700])

    (PROJECT / "assemblies" / "rig.py").write_text(
        'b = use("parts/bracket.py", name="Bracket", grounded=True)\n')
    bad, text = c.call("build", design="assemblies/rig.py")
    check("an assembly places the design that imports, its bodies included",
          not bad and "Bracket.motor" in text, text[:600])

    section("staleness: the imported file's hash is part of the design")
    bad, text = c.call("project")
    check("before any change, the bracket and the rig are fresh",
          "parts/bracket.py: fresh" in text and "assemblies/rig.py: fresh" in text, text[:1500])
    make_files('''
doc = App.newDocument("w")
o = doc.addObject("Part::Feature", "F")
o.Label = "Motor Housing"
o.Shape = Part.makeBox(10, 20, 40)
Import.export([o], OUT + "/motor.step")
''')
    bad, text = c.call("project")
    check("a changed STEP makes the design that imports it STALE, naming the file",
          "parts/bracket.py: STALE (imports/motor.step (an imported file) changed" in text,
          text[:1800])
    check("  ...and the assembly that places it, saying a file it imports changed",
          "assemblies/rig.py: STALE (parts/bracket.py changed (itself, a design it places or "
          "a file it imports)" in text, text[:1800])
    bad, text = c.call("build", design="parts/bracket.py")
    got = bodies_of("parts/bracket.py") if not bad else {}
    check("a build reads the new file (8000 mm3) and says it read it now",
          not bad and near(vol(got.get("motor")), 8000.0)
          and "read now" in text, (text[:600], got))

    section("what is not a body is said in words, never a crash")
    bad, text = c.call("import", file="imports/broken.step")
    check("a file that is not STEP: refused in words, nothing written",
          bad and "could not be read" in text and "Nothing was written" in text
          and not (PROJECT / "parts" / "broken.py").exists(), text[:600])
    bad, text = c.call("project")
    check("  ...and the server answers the next call", not bad and "Project" in text, text[:200])
    bad, text = c.call("import", file="imports/skin.step")
    check("a surface-only STEP: no body, and why (SURFACE ONLY, no volume)",
          bad and "SURFACE ONLY" in text and "no volume" in text, text[:700])
    bad, text = c.call("import", file="imports/mixed.step")
    got = bodies_of("parts/mixed.py") if not bad else {}
    check("a solid with an open shell beside it: the solid is a body (2700 mm3)",
          not bad and any(near(vol(b), 2700.0) for b in got.values()), (text[:700], got))
    check("  ...and the shell is NOT READ, NOT MEASURED, said with why",
          "NOT READ as a body, so NOT MEASURED" in text and "SURFACE ONLY" in text, text[:900])
    bad, text = c.call("import", file="imports/nothere.step")
    check("a file that is not in the project is said so", bad and "does not exist" in text, text)
    bad, text = c.call("import", file="../outside.step")
    check("a path out of the project is said so", bad and "outside the project" in text, text)
    (PROJECT / "parts" / "mine.py").write_text('add_body("x", Part.makeBox(1, 1, 1))\n')
    bad, text = c.call("import", file="imports/motor.step", design="parts/mine.py")
    check("a design of the person's own is never written over",
          bad and "not written over" in text
          and (PROJECT / "parts" / "mine.py").read_text().startswith("add_body"), text)

    section("a mesh: a faceted body, labelled MESH")
    bad, text = c.call("import", file="imports/pin.stl")
    got = bodies_of("parts/pin.py") if not bad else {}
    check("an STL cylinder comes in near its volume (785.4 mm3, faceted)",
          not bad and got and abs(vol(next(iter(got.values()))) - 785.398) < 5,
          (text[:600], got))
    check("  ...and the answer says it is a MESH and what that limits",
          "It is a MESH" in text and "no exact cylinder" in text and "MESH of" in text, text[:800])
    bad, text = c.call("state", design="parts/pin.py")
    check("  ...and `state` says MESH too", "a MESH, faceted" in text, text[:600])

    section("a wing's section from a .dat file of the project")
    (PROJECT / "sections").mkdir()

    def diamond(thick):
        """A section of six points, *thick* chords thick."""
        (PROJECT / "sections" / "mine.dat").write_text(
            f"MINE\n1 0\n0.7 {thick / 2}\n0.3 {thick / 2}\n0 0\n0.3 {-thick / 2}\n0.7 {-thick / 2}\n1 0\n")

    diamond(0.10)
    (PROJECT / "parts" / "fin.py").write_text(
        'where = "sections/" + "mine" + ".dat"\n'
        'wing("Fin", span_mm=200, root_mm=100, te_mm=0.5, section={"file": "sections/mine.dat"})\n'
        'wing("Aft", span_mm=100, root_mm=50, te_mm=0.5, section={"file": where}, at=(300, 0, 0))\n')
    bad, text = c.call("build", design="parts/fin.py")
    got = bodies_of("parts/fin.py") if not bad else {}
    thin = vol(got.get("Fin"))
    check("it builds, by a path written out and by one computed, and the answer names the file",
          not bad and thin > 0 and vol(got.get("Aft")) > 0 and "Section read from sections/mine.dat" in text, text[:900])
    check("  ...and the record keeps the file's hash", "sections/mine.dat" in (record("parts/fin.py").get("imports") or {}))
    bad, text = c.call("state", design="parts/fin.py")
    check("  ...and `state` says what it is", "lifting surface, span 200 mm" in text and "MINE" in text, text[:900])
    diamond(0.14)
    bad, text = c.call("project")
    check("a changed file makes the design stale, naming it",
          "parts/fin.py: STALE" in text and "sections/mine.dat (an imported file) changed" in text, text[:2500])
    bad, text = c.call("build", design="parts/fin.py")
    thick = vol(bodies_of("parts/fin.py").get("Fin")) if not bad else 0
    check("  ...and a build reads the new one: 1.4 times the volume", not bad and abs(thick / thin - 1.4) < 0.03, thick / max(thin, 1))
    bad, text = c.call("simulate", design="parts/fin.py", query="airfoil",
                       args={"section": {"file": "sections/gone.dat"}, "reynolds": 1e5})
    check("a query's section from a file that is not there says so", bad and "gone.dat" in text and "not a file" in text, text[:300])
    (PROJECT / "parts" / "bad.py").write_text('wing("F", span_mm=9, root_mm=9, section={"file": "../x.dat"})\n')
    bad, text = c.call("build", design="parts/bad.py")
    check("a section outside the project is refused in words", bad and "outside the project" in text, text[:400])
finally:
    c.close()

section("a second server process finds the read kept by the file's hash")
d = Client("ws-b")
try:
    (PROJECT / "parts" / "pair2.py").write_text('import_step("imports/pair.step", name="p")\n')
    bad, text = d.call("build", design="parts/pair2.py")
    check("another process builds a new design on the same file without reading it again",
          not bad and "kept read, by its hash" in text and "p.Housing" in text, text[:700])
finally:
    d.close()

raise SystemExit(report(min_checks=47))
