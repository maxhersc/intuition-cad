"""The `freecad-plus` and `freecad-sim` arms (`kernel/athena_kernel/plus.py`,
`research_arms.py`, `brief_terms.py`) through the REAL MCP server and kernel.

What exp2 relies on:
  * FreeCAD's own API builds, and the plus layer adds frames, explicit joints
    and measurements by name;
  * a joint declared with a grounded `moving` part is refused, not silently
    swapped (exp1's backwards-joint failure);
  * `require` keeps an expression, every script re-checks it with its number,
    and `done` is refused while one fails, then accepted when it holds;
  * the brief's numbers no requirement names are listed;
  * `simulate` is offered to freecad-sim and freecad-plus and answers;
  * the prompts fit under Claude Code's 2,000-character cap.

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
import brief_terms  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-plus-test-"))
BRIEF = ("A two-link arm. With every joint at its starting position the arm points "
         "straight out along +X and its tip is at least 150 mm from the base axis.")


class Client:
    def __init__(self, arm, name):
        env = {**os.environ, "ATHENA_ARM": arm,
               "ATHENA_BRIEF": BRIEF}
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


section("prompts and tools")
for arm in ("freecad-python", "freecad-sim", "freecad-plus", "b123d-python"):
    os.environ["ATHENA_PROMPT"] = "compact"
    text = research_arms.instructions(arm)
    check(f"{arm}: the compact prompt fits under 2,000 characters", len(text) < 2000, len(text))
os.environ.pop("ATHENA_PROMPT", None)
check("brief terms: the direction and the reach are found",
      {"+X", "150 mm"} <= set(brief_terms.terms(BRIEF)), brief_terms.terms(BRIEF))
check("brief terms: a requirement naming 150 covers it",
      "150 mm" not in brief_terms.uncovered(BRIEF, ["reach >= 150 mm"]))
run = type("R", (), {"items": [{"id": "reach", "says": "tip far out", "kind": "size",
                                "axis": "x", "lo": 150, "hi": None}]})()
texts = [f"{r['says']} {r['expr']}" for r in research_arms._accept_rows(run)]
check("an acceptance item counts as naming a brief number (exp2 pilot)",
      "150 mm" not in brief_terms.uncovered(BRIEF, texts), texts)

c = Client("freecad-sim", "sim")
try:
    got = set(c.tools())
    check("freecad-sim offers script and simulate beside the harness",
          got == set(research_arms.HARNESS) | {"script", "simulate"}, sorted(got))
finally:
    c.close()

ARM = """
add_body('base', Part.makeBox(40, 40, 10, App.Vector(-20, -20, 0)))
add_body('link', Part.makeBox(160, 10, 10, App.Vector(0, -5, 20)))
make_part('Base', ['base'], grounded=True)
make_part('Arm', ['link'])
joint('yaw', moving='Arm', fixed='Base', kind='revolute', origin=(0, 0, 10), axis='+Z', range=(-90, 90))
require('reach', "math.hypot(*farthest('Arm')[:2]) >= 150", 'tip at least 150 mm from the base axis')
require('points-x', "angle_from(farthest('Arm'), '+X') <= 10", 'points along +X')
require('free', "sweep('yaw', -90, 90)", 'turns 90 each way freely')
"""

section("freecad-plus: build, require, the gate")
c = Client("freecad-plus", "plus")
try:
    got = set(c.tools())
    check("freecad-plus offers script and simulate beside the harness",
          got == set(research_arms.HARNESS) | {"script", "simulate"}, sorted(got))
    check("its prompt explains require and the gate", "require(id, expr, says)" in c.instructions)
    bad, text = c.call("script", code=ARM)
    check("FreeCAD's API with the plus layer builds an arm", not bad, text[-500:])
    check("every requirement is re-checked with its number", "REQUIREMENTS: 3/3 hold" in text,
          text[-600:])
    check("the brief nudge lists nothing left (150 and +X are named)",
          "Every number and direction in the brief is named" in text, text[-300:])
    bad, text = c.call("script", code=(
        "add_body('b2', Part.makeBox(5, 5, 5, App.Vector(200, 0, 0)))\n"
        "make_part('B2', ['b2'])\n"
        "joint('bad', moving='Base', fixed='B2', kind='revolute', origin=(0, 0, 0), axis='z')"))
    check("a grounded part as `moving` is refused, not swapped", bad and "grounded" in text,
          text[-300:])
    bad, text = c.call("script", code="joint('neg', moving='Arm', fixed='Base', kind='revolute', "
                                      "origin=(0, 0, 0), axis='-Y')")
    check("a negative axis is taken as given (it was refused, 4 of 39 exp5 program calls)",
          not bad, text[-300:])
    bad, text = c.call("script", code="joint('stuck', moving='Arm', fixed='Base', kind='fixed', "
                                      "origin=(0, 0, 0), axis='z')")
    check("kind='fixed' is read as rigid, and the answer says so (it was refused)",
          not bad and "read as rigid" in text, text[-300:])
    bad, text = c.call("script", code="joint('odd', moving='Arm', fixed='Base', kind='glued', "
                                      "origin=(0, 0, 0), axis='z')")
    check("a kind that is not one is still refused, naming the fixed alias",
          bad and "'fixed', read as rigid" in text, text[-300:])
    bad, text = c.call("script", code="open('/etc/hosts')")
    check("the sandbox holds: no open()", bad and "open" in text, text[-200:])
    bad, text = c.call("script", code="require('short', \"farthest('Arm')[0] <= 100\", 'tip within 100 mm')")
    check("a requirement that fails is shown failing, with its value",
          "FAIL short" in text and "3/4 hold" in text, text[-500:])
    c.call("accept", items=[{"id": "two", "says": "two bodies", "kind": "bodies", "count": 2}])
    bad, text = c.call("done", summary="x")
    check("done is refused while one of the agent's requirements fails",
          bad and "your own requirements fail" in text and "short" in text, text[-300:])
    bad, text = c.call("script", code="drop_requirement('short')")
    bad, text = c.call("script", code=("b = Part.makeBox(40, 40, 10, App.Vector(-20, -20, 0))\n"
                                       "set_body('base', b.makeFillet(1, b.Edges[:4]))"))
    check("a FreeCAD fillet in a script builds", not bad, text[-300:])
    bad, text = c.call("simulate", query="sweep", args={"joints": ["yaw"]})
    check("simulate answers a sweep directly", not bad and "collision" in text.lower(), text[:300])
    bad, text = c.call("done", summary="x")
    check("done passes the plus gate once every requirement holds",
          "your own requirements fail" not in text, text[-400:])
    check("  ...and the product's gate reads the script's fillet (no D1 block)",
          not bad, text[-400:])
finally:
    c.close()

section("freecad-plus: a mount declared before its carrier is filed is made by a later script")
c = Client("freecad-plus", "plusmount")
try:
    bad, text = c.call("script", code=(
        "add_body('Plate', Part.makeBox(60, 40, 10))\n"
        "add_body('Block', Part.makeBox(20, 12, 6, App.Vector(20, 14, 10)))\n"
        "mount('Block', on='Plate', by=[], why='test')\n"))
    check("a mount whose carrier is in no part yet is accepted, and the script says it waits",
          not bad and "not made yet" in text, text[-400:])
    bad, text = c.call("script", code="make_part('Base', ['Plate'], grounded=True)\n")
    check("the script that files the carrier makes the mount: a rigid joint, the block a part",
          not bad and "mount_Block" in text and "carried by 'Base'" in text, text[-600:])
    bad, text = c.call("script", code="print([j for j in [1]])\n")
finally:
    c.close()

section("freecad-gate: done waits on every brief term")
c = Client("freecad-gate", "gate")
try:
    got = set(c.tools())
    check("freecad-gate adds waive", got == set(research_arms.HARNESS) | {"script", "simulate", "waive"},
          sorted(got))
    check("its prompt fits", len(c.instructions) < 2000, len(c.instructions))
    two = ("add_body('base', Part.makeBox(40, 40, 10, App.Vector(-20, -20, 0)))\n"
           "b = Part.makeBox(160, 10, 10, App.Vector(0, -5, 20))\n"
           "add_body('link', b.makeFillet(1, b.Edges[:4]))\n"
           "make_part('Base', ['base'], grounded=True)\nmake_part('Arm', ['link'])\n")
    bad, text = c.call("script", code=two)
    check("it builds", not bad, text[-300:])
    c.call("accept", items=[{"id": "two", "says": "two bodies", "kind": "bodies", "count": 2}])
    bad, text = c.call("done", summary="x")
    check("done is refused while +X and 150 mm are unchecked",
          bad and "+X" in text and "150 mm" in text and "waive" in text, text[-400:])
    c.call("script", code="require('reach', \"math.hypot(*farthest('Arm')[:2]) >= 150\", 'reach 150 mm')")
    bad, text = c.call("done", summary="x")
    check("  ...a requirement naming 150 removes it from the list",
          bad and "150 mm" not in text and "+X" in text, text[-300:])
    bad, text = c.call("waive", term="+X", reason="test")
    check("waive records a term", not bad, text)
    bad, text = c.call("done", summary="x")
    check("  ...and with every term checked or waived, the gate lets done through",
          "no acceptance item or requirement" not in text, text[-300:])
finally:
    c.close()
arm = json.loads((c.run_dir / "arm.json").read_text()) if (c.run_dir / "arm.json").exists() else {}
check("arm.json records the waived term and why", arm.get("waived") == {"+x": "test"}, arm)

raise SystemExit(report(min_checks=25))
