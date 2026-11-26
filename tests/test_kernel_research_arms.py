"""The experiment's arms (`research_arms.py`) through the REAL MCP server and
the REAL kernel, over stdio, the way `claude -p` drives them.

What the comparison relies on, pinned:
  * each arm offers exactly the harness tools plus its own build tools, and a
    call to anything else is refused;
  * the prompts differ only in their build paragraphs;
  * geom-python builds an assembly with joints, `done` is gated the same way,
    and the run folder gets the STEP and joints the scorer reads;
  * geom-layout refuses a program before a layout and one that leaves it;
  * geom-feedback answers a program with measured overlaps and joint sweeps,
    and finds a collision that is there;
  * freecad-python builds with FreeCAD's API and declares joints;
  * kernel-python builds with `ops` calls;
  * with the benchmark's sandbox on, a script cannot read the disk.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

sys.path.insert(0, str(ROOT))
import research_arms  # noqa: E402
import one_agent  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-arms-test-"))


class Client:
    def __init__(self, arm, name):
        env = {**os.environ, "ATHENA_ARM": arm, "ATHENA_SCRIPT_SANDBOX": "1",
               "AI_CAD_CONDITION": "B-mcp"}
        self.run_dir = TMP / name
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / f"ws-{name}"), "--run-dir", str(self.run_dir)],
            cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        init = self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "t", "version": "0"}})
        self.instructions = init.get("result", {}).get("instructions", "")

    def send(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def tools(self):
        return [t["name"] for t in self.send("tools/list")["result"]["tools"]]

    def call(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        return result["isError"], "\n".join(c.get("text", "") for c in result["content"])

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            self.proc.kill()


ARM_PROGRAM = """
L1, L2 = 100, 80
body("base", cylinder(60, 10, center=(0, 0, 5)).fillet(1, edges="top"))
body("link1", box(L1, 20, 10, center=(L1/2, 0, 25)))
body("link2", box(L2, 20, 10, center=(L1 + L2/2, 0, 45)))
part("Base", ["base"], grounded=True)
part("Upper", ["link1"])
part("Fore", ["link2"])
joint("yaw", moving="Upper", fixed="Base", origin=(0, 0, 10), axis="z")
joint("elbow", moving="Fore", fixed="Upper", origin=(L1, 0, 40), axis="y", range=(0, 60))
"""

ITEMS = [{"id": "three", "says": "three bodies", "kind": "bodies", "count": 3}]

# ── tool lists and prompts ──────────────────────────────────────────────────
section("each arm offers the harness tools and its own build tools only")
harness = set(research_arms.HARNESS)
expected = {"kernel-python": harness | {"script"}, "geom-python": harness | {"program"},
            "freecad-python": harness | {"script"},
            "geom-layout": harness | {"program", "layout"},
            "geom-feedback": harness | {"program"},
            "b123d-python": harness | {"program"}}
for arm, want in expected.items():
    c = Client(arm, f"list-{arm}")
    try:
        got = set(c.tools())
        check(f"{arm}: {sorted(want - harness)} beside the harness", got == want, sorted(got ^ want))
        bad, text = c.call("extrude_rectangle", body_name="x", length_mm=1, width_mm=1, height_mm=1)
        check(f"{arm}: a typed action is refused", bad and ("no tool" in text or "unknown tool" in text), text[:120])
        check(f"{arm}: the prompt keeps the acceptance and done paragraphs",
              "ACCEPTANCE LIST" in c.instructions and "`done` is REFUSED" in c.instructions)
        check(f"{arm}: the prompt has no action-tool paragraph",
              "Build with the action tools" not in c.instructions)
    finally:
        c.close()
c = Client("typed", "list-typed")
try:
    got = c.tools()
    check("typed: the product's tools (actions, script, rewind)",
          {"extrude_rectangle", "script", "rewind", "joint"} <= set(got) and "program" not in got,
          len(got))
    check("typed: the product's prompt", "Build with the action tools" in c.instructions)
finally:
    c.close()

for arm in expected:
    a = research_arms.instructions(arm)
    rest = a
    for piece in (research_arms._PROGRAM, research_arms._KERNEL_SCRIPT, research_arms._FREECAD,
                  research_arms._LAYOUT, research_arms._FEEDBACK, research_arms._B123D):
        rest = rest.replace(piece, "")
    rest = rest.split("THE GEOMETRY API")[0].split("THE KERNEL OPERATIONS")[0].rstrip() + "\n"
    base = one_agent.SYSTEM
    for piece in (research_arms._BUILD, research_arms._SCRIPT, research_arms._REWIND):
        base = base.replace(piece, "")
    base = base.replace(research_arms._CHECK_STEP, "Every build reports how many items pass.")
    check(f"{arm}: apart from the build paragraphs the prompt is the product's word for word",
          rest == base)

# ── geom-python end to end ──────────────────────────────────────────────────
section("geom-python: an arm with joints, gated done, the run folder")
c = Client("geom-python", "geom")
try:
    bad, text = c.call("begin", brief="a two-link arm", new_design=True)
    bad, text = c.call("program", code=ARM_PROGRAM, why="the arm")
    check("the program builds", not bad, text[:300])
    bad, text = c.call("done", summary="built")
    check("done is refused with no acceptance list", bad and "acceptance list" in text, text[:200])
    bad, text = c.call("accept", items=ITEMS)
    check("the acceptance list is accepted", not bad, text[:200])
    bad, text = c.call("program", code="body('oops', box(1,1,1))\nassert False, 'nope'")
    check("a failing program is refused and says so", bad and "nope" in text, text[-200:])
    bad, text = c.call("done", summary="built")
    check("done is accepted once the list holds", not bad, text[:300])
finally:
    c.close()
run = c.run_dir
joints = json.loads((run / "joints.json").read_text()) if (run / "joints.json").exists() else {}
names = [j["name"] for j in joints.get("joints", [])]
check("joints.json holds both joints", names == ["yaw", "elbow"], names)
check("part.step was written", (run / "part.step").exists())
arm_rec = json.loads((run / "arm.json").read_text()) if (run / "arm.json").exists() else {}
check("arm.json counts the programs and refusals",
      arm_rec.get("arm") == "geom-python" and arm_rec.get("programs") == 2
      and arm_rec.get("refused") == 1, arm_rec)
out = json.loads((run / "run_output.json").read_text()) if (run / "run_output.json").exists() else {}
check("the run ended done", out.get("ended", "").startswith("done"), out.get("ended"))

# ── geom-layout ─────────────────────────────────────────────────────────────
section("geom-layout: a program is held to the declared layout")
c = Client("geom-layout", "layout")
try:
    bad, text = c.call("program", code=ARM_PROGRAM)
    check("a program before any layout is refused", bad and "layout" in text, text[:200])
    layout = {"axes": [{"name": "yaw", "origin": [0, 0, 10], "axis": "z"},
                       {"name": "elbow", "origin": [100, 0, 40], "axis": "y"}],
              "envelopes": [{"part": "Base", "box": [-40, -40, 0, 40, 40, 12]},
                            {"part": "Upper", "box": [0, -15, 15, 105, 15, 35]},
                            {"part": "Fore", "box": [95, -15, 35, 185, 15, 55]}]}
    bad, text = c.call("layout", **layout)
    check("a layout is accepted", not bad, text)
    bad, text = c.call("program", code=ARM_PROGRAM)
    check("a program that keeps to it builds", not bad, text[:300])
    moved = ARM_PROGRAM.replace("origin=(L1, 0, 40)", "origin=(L1 + 3, 0, 40)")
    bad, text = c.call("program", code=moved)
    check("a joint off its declared axis is refused", bad and "no declared axis" in text, text[-300:])
    longer = ARM_PROGRAM.replace("L1, L2 = 100, 80", "L1, L2 = 100, 95").replace(
        "origin=(L1, 0, 40)", "origin=(100, 0, 40)")
    bad, text = c.call("program", code=longer)
    check("a part that leaves its envelope is refused", bad and "outside its envelope" in text,
          text[-300:])
    bad, text = c.call("state")
    check("and the design is the one that kept to the layout", "link2" in text, text[:200])
finally:
    c.close()

# ── geom-feedback ───────────────────────────────────────────────────────────
section("geom-feedback: measured overlaps and joint sweeps after every program")
c = Client("geom-feedback", "feedback")
try:
    bad, text = c.call("program", code=ARM_PROGRAM)
    check("the program builds and is answered with MEASURED", not bad and "MEASURED" in text,
          text[-400:])
    check("the elbow's sweep is reported", "SWEEP elbow" in text, text[-400:])
    # A wall right where the forearm swings: the elbow turning about +y by
    # +60 lowers the forearm's far end onto it.
    hit = ARM_PROGRAM.replace('part("Base", ["base"], grounded=True)',
                              'body("wall", box(20, 60, 30, center=(160, 0, 15)))\n'
                              'part("Base", ["base", "wall"], grounded=True)')
    bad, text = c.call("program", code=hit)
    check("a collision in the elbow's range is found", "HITS" in text, text[-500:])
finally:
    c.close()

# ── freecad-python ──────────────────────────────────────────────────────────
section("freecad-python: FreeCAD's Part API, parts and joints")
c = Client("freecad-python", "freecad")
try:
    code = ("add_body('base', Part.makeBox(40, 40, 10))\n"
            "add_body('arm', Part.makeBox(80, 10, 10, App.Vector(0, 15, 10)))\n"
            "make_part('Base', 'base', grounded='yes')\n"
            "make_part('Arm', 'arm')\n"
            "make_joint('j', 'Arm', 'Base', 'revolute', origin_x_mm=20, origin_y_mm=20,"
            " origin_z_mm=10, axis='z')\n")
    bad, text = c.call("script", code=code)
    check("a FreeCAD script builds parts and a joint", not bad, text[-300:])
    bad, text = c.call("script", code="ops.primitive('s', 'sphere', 10)")
    check("Intuition CAD's operations are not in scope", bad and "ops" in text, text[-200:])
    bad, text = c.call("script", code="open('/etc/hosts').read()")
    check("open() is not available in a script", bad and "open" in text, text[-200:])
finally:
    c.close()
joints = json.loads((c.run_dir / "joints.json").read_text()) if (c.run_dir / "joints.json").exists() else {}
check("its joint reaches joints.json", [j["name"] for j in joints.get("joints", [])] == ["j"], joints)

# ── b123d-python ────────────────────────────────────────────────────────────
section("b123d-python: a build123d program in its own process, filed in the kernel")
if not os.path.exists(research_arms.B123D_PYTHON):
    print("SKIP  build123d's environment is not installed")
else:
    c = Client("b123d-python", "b123d")
    try:
        code = ("from build123d import *\n"
                "base = fillet(Box(60, 60, 10).edges().group_by(Axis.Z)[-1], 1) if False else Box(60, 60, 10)\n"
                "base = fillet(base.edges().group_by(Axis.Z)[-1], radius=1)\n"
                "arm = Pos(40, 0, 10) * Box(80, 10, 10)\n"
                "body('base', base); body('arm', arm)\n"
                "part('Base', ['base'], grounded=True); part('Arm', ['arm'])\n"
                "joint('j', moving='Arm', fixed='Base', origin=(0, 0, 5), axis='z')\n"
                "assert overlap(base, arm) < 1\n")
        bad, text = c.call("program", code=code)
        check("a build123d program builds parts and a joint in the kernel", not bad, text[-400:])
        bad, text = c.call("program", code="from build123d import *\nimport os\nbody('x', Box(1,1,1))")
        check("an import beyond build123d is refused", bad and "not allowed" in text, text[-200:])
        bad, text = c.call("program", code="from build123d import *\nopen('/etc/hosts')")
        check("open() is not available", bad and "open" in text, text[-200:])
        bad, text = c.call("program", code="from build123d import *\nbody('b', Box(1,1,1))\nassert False, 'stop here'")
        check("a failed assert is refused with its message", bad and "stop here" in text, text[-200:])
        bad, text = c.call("state")
        check("and the design is the previous one", "arm" in text and "base" in text, text[:200])
    finally:
        c.close()
    j = json.loads((c.run_dir / "joints.json").read_text()) if (c.run_dir / "joints.json").exists() else {}
    check("its joint reaches joints.json", [x["name"] for x in j.get("joints", [])] == ["j"], j)

# ── kernel-python ───────────────────────────────────────────────────────────
section("kernel-python: the kernel's own operations as Python")
c = Client("kernel-python", "kernelpy")
try:
    check("the prompt lists the operations as calls", "ops.extrude_rectangle(" in c.instructions)
    code = ("ops.extrude_rectangle(body_name='plate', length_mm=40, width_mm=20, height_mm=5, "
            "center_x_mm=0, center_y_mm=0, base_z_mm=0)")
    bad, text = c.call("script", code=code, expect={"volume": "increase", "bodies": 1})
    check("an ops call builds", not bad, text[-300:])
    bad, text = c.call("script", code="import os", expect={"volume": "same"})
    check("an import is refused", bad, text[-200:])
    code = ("ops.extrude_rectangle(body_name='post', length_mm=10, width_mm=10, height_mm=10, "
            "center_x_mm=40, center_y_mm=0, base_z_mm=0)\n"
            "assembly.make_component('Base', 'plate', grounded='yes')\n"
            "assembly.make_component('Post', 'post')\n"
            "assembly.joint('j', 'Post', 'Base', 'revolute', origin_x_mm=40, origin_y_mm=0,"
            " origin_z_mm=5, axis='z')\n")
    bad, text = c.call("script", code=code, expect={"volume": "increase", "bodies": 2})
    check("parts and a joint are filed by a script", not bad, text[-300:])
    c.call("accept", items=[{"id": "two", "says": "two bodies", "kind": "bodies", "count": 2}])
    bad, text = c.call("check")
    check("the checks read the script's parts: no D5 'separate bodies' block",
          "D5" not in text, text[-400:])
finally:
    c.close()

raise SystemExit(report(min_checks=40))
