"""Assemblies, through the REAL MCP server and kernel (ENGINEERING_MCP.md section 4).

A client here does what Claude Code does: the server is started in the person's
project folder, designs are written with ordinary file writes, `build` reads
them, and an ASSEMBLY (`assemblies/robot.py`) places other designs with
`use("parts/arm.py", at=..., name="Arm")` and joins them with `joint`.

  * `build` of the assembly builds each part it places in the part's OWN kernel,
    brings its bodies into the assembly's kernel as one named part (`Arm`,
    bodies `Arm.link`) at the place asked, and says which designs it placed and
    which it REBUILT;
  * the bodies in the assembly are the same size and volume as in their own
    design (a rotation turns the box, never the volume), and a body's material
    comes along (so `mass` counts it);
  * `simulate` sweeps, `measure`, `render`, `state` act on the assembly as on any
    design, and the sweep finds the collision the parts were set up to have;
  * editing a part file on disk makes the assembly STALE in `project`, naming
    the part, and a `build` of the assembly rebuilds exactly that part: the
    others are REUSED from their content hash; an unchanged assembly is free;
  * assemblies nest, and a change two levels down reaches the top;
  * a cycle, a design that is not there and a part that does not build are
    refused in words, naming the files, and change nothing;
  * a SECOND server process on the same folder (an agent team's teammate) finds
    the parts another process built and rebuilds nothing.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-assembly-kernel-"))
PROJECT = TMP / "robot"
(PROJECT / "parts").mkdir(parents=True)
(PROJECT / "assemblies").mkdir()

BASE = '''P = {"w": 60, "d": 40, "h": 10}
add_body("plate", Part.makeBox(P["w"], P["d"], P["h"]))
add_body("post", Part.makeCylinder(5, 30, V(30, 20, 10)))
ops.set_material("steel", ["plate"])
'''
ARM = '''P = {"L": 80}
add_body("link", Part.makeBox(P["L"], 12, 8))
'''
STOP = '''add_body("block", Part.makeBox(10, 10, 12))
'''
ROBOT = '''base = use("parts/base.py", name="Base", grounded=True)
arm = use("parts/arm.py", at=(30, 14, 40), name="Arm")
stop = use("parts/stop.py", at=(55, 40, 38), name="Stop")
joint("shoulder", moving=arm, fixed=base, kind="revolute", origin=(30, 20, 40),
      axis="z", range=(-90, 90))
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
        self.seconds = 0.0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

    def send(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def call(self, tool, **arguments):
        started = time.monotonic()
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        self.seconds = time.monotonic() - started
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


def record(rel):
    return json.loads((PROJECT / "build" / (rel[:-3].replace("/", "__") + ".build.json")).read_text())


def bodies_of(rel):
    return {b["name"]: b for b in record(rel)["bodies"]}


write("parts/base.py", BASE)
write("parts/arm.py", ARM)
write("parts/stop.py", STOP)
write("assemblies/robot.py", ROBOT)

c = Client("ws-a")
try:
    section("the surface: use() is in the programs' names, assemblies are designs")
    bad, text = c.call("project")
    check("project lists three parts and one assembly, none built, and what the assembly places",
          "2 parts" not in text and "3 parts, 1 assemblies" in text
          and "assemblies/robot.py: never built" in text
          and "places: parts/base.py, parts/arm.py, parts/stop.py" in text
          and "placed by: assemblies/robot.py" in text, text[:300])

    section("build an assembly: each part in its own kernel, then placed as one part each")
    bad, text = c.call("build", design="assemblies/robot.py")
    first_build_seconds = c.seconds
    check("the assembly builds, with every body named <part>.<body>",
          not bad and "Built assemblies/robot.py" in text
          and all(n in text for n in ("Base.plate", "Base.post", "Arm.link", "Stop.block")), text[:300])
    check("  ...and says which designs it placed and that it rebuilt all three",
          "Placed designs: parts/arm.py (built" in text and "parts/base.py (built" in text
          and "parts/stop.py (built" in text
          and "Rebuilt: parts/arm.py, parts/base.py, parts/stop.py." in text, text[:300])
    bad, text = c.call("state", design="robot")
    check("`robot` is the assembly (no part of that name): three parts, one joint, Base grounded",
          not bad and "Parts (3)" in text and "Base: 2 bodies, GROUNDED" in text
          and "shoulder: Arm <-revolute-> Base" in text, text[-500:])
    base_in_asm, base_alone = bodies_of("assemblies/robot.py"), bodies_of("parts/base.py")
    arm_in_asm, arm_alone = bodies_of("assemblies/robot.py")["Arm.link"], bodies_of("parts/arm.py")["link"]
    check("a body in the assembly is the same size and volume as in its own design (plate)",
          base_in_asm["Base.plate"]["size_mm"] == base_alone["plate"]["size_mm"] == [60.0, 40.0, 10.0]
          and base_in_asm["Base.plate"]["volume_cm3"] == base_alone["plate"]["volume_cm3"] == 24.0,
          (base_in_asm["Base.plate"], base_alone["plate"]))
    check("  ...(a cylinder: exact volume, to the 4 places the record keeps)",
          base_in_asm["Base.post"]["volume_cm3"] == base_alone["post"]["volume_cm3"]
          and base_in_asm["Base.post"]["size_mm"] == base_alone["post"]["size_mm"],
          (base_in_asm["Base.post"], base_alone["post"]))
    check("  ...(the arm link)", arm_in_asm["size_mm"] == arm_alone["size_mm"] == [80.0, 12.0, 8.0]
          and arm_in_asm["volume_cm3"] == arm_alone["volume_cm3"])
    asm_state = json.loads(json.dumps(record("assemblies/robot.py")))
    check("the assembly's record holds each design's content hash, for staleness",
          set(asm_state["uses"]) == {"parts/base.py", "parts/arm.py", "parts/stop.py"}
          and all(len(h) == 64 for h in asm_state["uses"].values()) and asm_state["tree_sha"] != asm_state["sha256"])
    bad, text = c.call("project")
    check("project: everything fresh, the parts and the assembly",
          text.count(": fresh") == 4 and "STALE" not in text, text[:600])

    section("the place asked is the place got: a body's box, and a material that came along")
    bad, text = c.call("measure", design="robot", query="distance", args={"a": "Arm.link", "b": "Base.post"})
    check("the arm link sits on the post (placed at z 40, touching its top)",
          not bad and ("touch" in text or '"distance_mm": 0' in text), text[:300])
    bad, text = c.call("state", design="robot")
    check("the placed bodies are where `at` put them (the arm: x 30..110, z 40..48)",
          "x 30.0..110.0" in text and "z 40.0..48.0" in text, text[:900])
    bad, text = c.call("simulate", design="robot", query="mass")
    check("the steel plate's mass came along (188.4 g), the others are MISSING and said so",
          not bad and "188" in text and ("MISSING" in text.upper() or "INCOMPLETE" in text.upper()), text[:500])

    section("simulate, measure and render work on the assembly as on any design")
    bad, text = c.call("simulate", design="robot", query="sweep", args={"joints": ["shoulder"]})
    check("a sweep finds the collision the parts were set up to have: the arm meets the stop",
          not bad and "COLLISION: Arm meets Stop from about shoulder = 21" in text, text[:200])
    bad, text = c.call("simulate", design="robot", query="sweep",
                       args={"joints": [{"joint": "shoulder", "from": -80, "to": 10}]})
    check("  ...and a sweep over the free range reports no collision",
          not bad and "no collision over" in text, text[:200])
    c.call("accept", design="robot", items=[{"id": "reach", "says": "110 mm overall", "kind": "size",
                                              "axis": "longest", "mm": 110, "tol_mm": 0.5}])
    bad, text = c.call("check", design="robot")
    check("`check` runs the held test on the assembly too: it slides each part's bodies and each "
          "joint's moving side, and answers (floating parts are reported, never refused)",
          not bad and "held" in text.lower(), text[:300])
    bad, text = c.call("render", design="robot")
    check("render draws the assembly into build/", not bad and
          (PROJECT / "build" / "assemblies__robot-iso.png").stat().st_size > 1000, text[:200])

    section("an unchanged assembly is free")
    bad, text = c.call("build", design="assemblies/robot.py")
    check("a second build says nothing was rebuilt and gives the same bodies",
          not bad and "unchanged since its last build" in text and "Arm.link" in text, text[:300])
    check("  ...in well under the first (which built three parts and the assembly)",
          c.seconds < first_build_seconds / 2, (c.seconds, first_build_seconds))

    section("edit a part on disk: the assembly is STALE, and a build rebuilds exactly that part")
    write("parts/arm.py", ARM.replace('"L": 80', '"L": 95'))
    bad, text = c.call("project")
    check("project: the arm is STALE and so is the assembly, naming the part; the others are fresh",
          "parts/arm.py: STALE" in text and "assemblies/robot.py: STALE (parts/arm.py changed" in text
          and "parts/base.py: fresh" in text and "parts/stop.py: fresh" in text, text[:300])
    bad, text = c.call("state", design="robot")
    check("state of the assembly says it is stale, naming the part, and shows the OLD one",
          "assemblies/robot.py is stale: parts/arm.py changed" in text and "80.0" in text, text[:300])
    bad, text = c.call("build", design="assemblies/robot.py")
    rebuild_seconds = c.seconds
    check("build rebuilds the arm only: base and stop are reused",
          not bad and "Rebuilt: parts/arm.py." in text and "parts/base.py (reused" in text
          and "parts/stop.py (reused" in text, text[:300])
    check("  ...the arm in the assembly is now 95 mm, and the change is said",
          "~ Arm.link" in text and "80 x 12 x 8 mm -> 95 x 12 x 8 mm" in text, text[:300])
    check("  ...cheaper than the first build", rebuild_seconds < first_build_seconds,
          (rebuild_seconds, first_build_seconds))
    bad, text = c.call("project")
    check("project: fresh again", "STALE" not in text and text.count(": fresh") == 4, text[:300])

    section("edit the assembly's own text: nothing it places is rebuilt")
    write("assemblies/robot.py", ROBOT.replace("at=(55, 40, 38)", "at=(55, 40, 60)"))
    bad, text = c.call("build", design="assemblies/robot.py")
    check("only the assembly runs again; every part is reused from its hash",
          not bad and "Nothing it places was rebuilt" in text and "(reused" in text
          and "(built" not in text, text[:300])
    bad, text = c.call("simulate", design="robot", query="sweep", args={"joints": ["shoulder"]})
    check("  ...and with the stop moved up out of the arm's way the sweep is clear",
          not bad and "no collision over" in text, text[:200])

    section("a placement can be turned: rotate or axis and angle, volume unchanged")
    write("assemblies/turned.py", '''a = use("parts/arm.py", rotate=(0, 0, 90), name="A")
b = use("parts/arm.py", axis=(0, 0, 1), angle=90, at=(0, 100, 0), name="B")
''')
    bad, text = c.call("build", design="assemblies/turned.py")
    sizes = bodies_of("assemblies/turned.py")
    check("rotated 90 degrees about Z: the 95 x 12 x 8 link is 12 x 95 x 8, the same volume",
          not bad and sizes["A.link"]["size_mm"] == [12.0, 95.0, 8.0]
          and sizes["A.link"]["volume_cm3"] == bodies_of("parts/arm.py")["link"]["volume_cm3"], (text[:300], sizes))
    check("  ...axis and angle is the same turn", sizes["B.link"]["size_mm"] == [12.0, 95.0, 8.0], sizes)
    write("assemblies/both.py", 'use("parts/arm.py", rotate=(0, 0, 90), axis=(0, 0, 1), angle=5)\n')
    bad, text = c.call("build", design="assemblies/both.py")
    check("rotate and axis together is said, not guessed", bad and "not both" in text, text[:300])
    write("assemblies/dup.py", 'use("parts/arm.py", name="A")\nuse("parts/stop.py", name="A")\n')
    bad, text = c.call("build", design="assemblies/dup.py")
    check("two placements with one name are said, with how to fix it",
          bad and "already taken" in text and "name=" in text, text[:300])

    section("program, program_edit and undo work on an assembly too (the placed designs are resolved each time)")
    bad, text = c.call("program", design="assemblies/prog.py", code='a = use("parts/arm.py", name="A")\n', why="one arm")
    check("program writes the assembly's file and builds it, placing the arm",
          not bad and (PROJECT / "assemblies" / "prog.py").exists() and "Wrote assemblies/prog.py" in text, text[:200])
    bad, text = c.call("program_edit", design="assemblies/prog.py",
                       edits=[{"old": 'name="A"', "new": 'at=(0, 50, 0), name="A"'}])
    bad2, state = c.call("state", design="assemblies/prog.py")
    check("program_edit moves it: the arm is now at y 50..62", not bad and "y 50.0..62.0" in state, state[:300])
    bad, text = c.call("undo", design="assemblies/prog.py")
    bad2, state = c.call("state", design="assemblies/prog.py")
    check("undo puts the earlier program back (it places the arm again) and writes the file back",
          not bad and "y 0.0..12.0" in state and "at=(0, 50, 0)" not in (PROJECT / "assemblies" / "prog.py").read_text(),
          (text[:200], state[:200]))

    section("assemblies nest, and a change two levels down reaches the top")
    write("assemblies/station.py", '''robot = use("assemblies/robot.py", at=(200, 0, 0), name="Robot", grounded=True)
table = use("parts/base.py", name="Table")
''')
    bad, text = c.call("build", design="station")
    check("an assembly places an assembly: its bodies come in as <name>.<its own names>",
          not bad and "Robot.Base.plate" in text and "Robot.Arm.link" in text and "Table.plate" in text, text[:300])
    check("  ...the nested robot sits 200 mm along X", bodies_of("assemblies/station.py")["Robot.Base.plate"]["size_mm"] == [60.0, 40.0, 10.0])
    bad, text = c.call("state", design="station")
    check("  ...and its x range moved by the placement", "x 200.0..260.0" in text, text[:700])
    check("the station's record names the assembly it places", "assemblies/robot.py" in record("assemblies/station.py")["uses"])
    write("parts/stop.py", STOP.replace("10, 10, 12", "10, 10, 20"))
    bad, text = c.call("project")
    check("a part edited two levels down: the station, the robot and the part are all STALE",
          "assemblies/station.py: STALE (assemblies/robot.py changed (itself, or a design it places)" in text
          and "assemblies/robot.py: STALE (parts/stop.py changed" in text and "parts/stop.py: STALE" in text
          and "parts/arm.py: fresh" in text, text[:300])
    bad, text = c.call("build", design="station")
    check("a build of the station rebuilds the stop and the robot and nothing else of the parts",
          not bad and "parts/stop.py" in text.split("Rebuilt:")[1] and "assemblies/robot.py" in text.split("Rebuilt:")[1]
          and "parts/arm.py" not in text.split("Rebuilt:")[1] and "parts/base.py" not in text.split("Rebuilt:")[1], text[:300])
    check("  ...and the new stop (20 mm tall) is in the nested robot",
          bodies_of("assemblies/station.py")["Robot.Stop.block"]["size_mm"] == [10.0, 10.0, 20.0],
          bodies_of("assemblies/station.py").get("Robot.Stop.block"))
    bad, text = c.call("project")
    check("project: all fresh again", "STALE" not in text, text[:300])
    bad, text = c.call("simulate", design="station", query="mass")
    check("mass reads the nested placement too", not bad and "188" in text, text[:300])

    section("refusals are in words and change nothing")
    write("assemblies/loop_a.py", 'use("assemblies/loop_b.py")\n')
    write("assemblies/loop_b.py", 'use("assemblies/loop_a.py")\n')
    bad, text = c.call("build", design="loop_a")
    check("a cycle of two assemblies is named, with the way round",
          bad and "assemblies/loop_a.py -> assemblies/loop_b.py -> assemblies/loop_a.py" in text, text[:300])
    write("assemblies/self.py", 'use("assemblies/self.py")\n')
    bad, text = c.call("build", design="assemblies/self.py")
    check("an assembly that places itself", bad and "assemblies/self.py -> assemblies/self.py" in text, text[:300])
    write("assemblies/dyn.py", 'name = "assemblies/" + "dyn.py"\nuse(name)\n')
    bad, text = c.call("build", design="assemblies/dyn.py")
    check("a cycle through a COMPUTED path is caught when the program reaches it",
          bad and "cycle" in text and "assemblies/dyn.py" in text, text[:300])
    bad, text = c.call("project")
    check("project says the cyclic designs are never built (they could not be) and the others are untouched",
          "assemblies/loop_a.py: never built" in text and "assemblies/station.py: fresh" in text, text[:300])
    write("assemblies/ghost.py", 'use("parts/ghost.py")\n')
    bad, text = c.call("build", design="ghost")
    check("a design that is not there says so and how to make it",
          bad and "parts/ghost.py does not exist" in text and "program" in text, text[:300])
    bad, text = c.call("project")
    check("  ...and project names the missing design the assembly places",
          "places a design that is missing" in text and "ghost.py" in text, text[:300])
    write("parts/broken.py", 'add_body("x", Part.makeBoxx(1, 1, 1))\n')
    write("assemblies/needs_broken.py", 'use("parts/broken.py")\n')
    bad, text = c.call("build", design="needs_broken")
    check("a part that does not build is named, with why, and the assembly is not built",
          bad and "parts/broken.py did not build" in text and "makeBoxx" in text, text[:500])
    bad, text = c.call("state", design="station")
    check("a failed assembly build left other designs alone", not bad and "Robot.Base.plate" in text, text[:100])

    section("a built part is where another server process finds it")
finally:
    c.close()

# A second server process on the same folder: an agent team's teammate. It has
# built nothing, and finds the parts the first one kept by their content hash.
c2 = Client("ws-b")
try:
    bad, text = c2.call("project")
    check("a teammate's `project` reads the same files and records: fresh, from build/",
          not bad and "assemblies/robot.py: fresh" in text and "assemblies/station.py: fresh" in text
          and "[held in this server]" not in text, text[:300])
    write("assemblies/team.py", 'a = use("parts/base.py", name="Base", grounded=True)\n'
                                'b = use("parts/arm.py", at=(30, 14, 40), name="Arm")\n')
    bad, text = c2.call("build", design="team")
    teammate_seconds = c2.seconds
    check("a second server builds an assembly of parts the first built WITHOUT rebuilding any of them",
          not bad and "(reused" in text and "(built" not in text and "Nothing it places was rebuilt" in text
          and "Base.plate" in text and "Arm.link" in text, text[:300])
    print(f"      teammate's assembly build: {teammate_seconds:.2f} s; first build of the robot: "
          f"{first_build_seconds:.2f} s; one part rebuilt: {rebuild_seconds:.2f} s")
    write("parts/arm.py", ARM.replace('"L": 80', '"L": 60'))
    bad, text = c2.call("build", design="team")
    check("the teammate sees a part the first process has not rebuilt as changed, and rebuilds it alone",
          not bad and "Rebuilt: parts/arm.py." in text and "parts/base.py (reused" in text
          and "60 x 12 x 8" in text, text[:300])
finally:
    c2.close()

raise SystemExit(report(min_checks=53))
