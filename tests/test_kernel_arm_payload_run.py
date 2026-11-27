"""The arm-payload sheet on a REAL run folder, written by the real kernel.

`test_arm_payload_sheet` scores hand-made folders. This module drives the
kernel through the MCP server with `--run-dir`, as `test_kernel_robot_arm_run`
does, builds the same arm out of blocks (a base plate, servo A on it, three links
and three plain servo blocks, four parts and three joints), and has
`benchmark.scorer` read `part.step`, `state.json` and `joints.json` the run left.

What is pinned: the statics read the real files (the kernel's own volumes and
boxes find every body among the STEP's solids, all seven are weighed, nothing is
left out), the torque at the shoulder is the one worked by hand from the blocks
(0.0936 N.m, under the 0.15), the centre of mass is inside the base plate, and
all twelve items pass. Then the same arm with a 45 mm slab for its last link
(fifty grams more) fails the torque item, and only that one, on the kernel's
numbers too.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

# These drive the TYPED tools over MCP; the `program` default (2026-11-27)
# is tested in test_program_recipe.py and test_kernel_program.py.
os.environ["AI_CAD_AUTHORING"] = "actions"

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

from benchmark import scorer  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-realpayload-test-"))


class Client:
    def __init__(self, run_dir, workspace):
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(workspace), "--run-dir", str(run_dir)],
            cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=dict(os.environ))
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "t", "version": "0"}})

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
        return result["isError"], "\n".join(c.get("text", "") for c in result["content"])

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def block(c, name, x0, y0, z0, x1, y1, z1):
    return c.call("extrude_rectangle", body_name=name, length_mm=x1 - x0, width_mm=y1 - y0,
                  height_mm=z1 - z0, center_x_mm=(x0 + x1) / 2, center_y_mm=(y0 + y1) / 2,
                  base_z_mm=z0, why=f"the {name}")


def build(c, link3_width):
    made = [
        c.call("begin", brief="a desktop arm on three servos", new_design=True),
        block(c, "BaseBody", -60, -45, 0, 140, 45, 8),
        block(c, "ServoBase", -6, -6.1, 8, 17, 6.1, 37),
        block(c, "Link1Body", -14, -14, 37, 46, 14, 40),
        block(c, "ServoShoulder", 14, -6.1, 40, 37, 6.1, 69),
        block(c, "Link2Body", 16, 6.3, 49, 130, 9.3, 61),
        block(c, "ServoElbow", 107, 9.4, 49, 130, 21.6, 78),
        block(c, "Link3Body", 108, 21.8, 57, 185, 21.8 + link3_width, 70),
        c.call("make_component", component_name="Base", body_names="BaseBody,ServoBase",
               grounded="yes"),
        c.call("make_component", component_name="Link1", body_names="Link1Body,ServoShoulder"),
        c.call("make_component", component_name="Link2", body_names="Link2Body,ServoElbow"),
        c.call("make_component", component_name="Link3", body_names="Link3Body"),
        c.call("joint", joint_name="base", component_one="Link1", component_two="Base",
               motion="revolute", origin_x_mm=0, origin_y_mm=0, origin_z_mm=37, axis="z"),
        c.call("joint", joint_name="shoulder", component_one="Link2", component_two="Link1",
               motion="revolute", origin_x_mm=25, origin_y_mm=0, origin_z_mm=55, axis="y"),
        c.call("joint", joint_name="elbow", component_one="Link3", component_two="Link2",
               motion="revolute", origin_x_mm=118.5, origin_y_mm=0, origin_z_mm=63.5, axis="y"),
    ]
    return made


sheet = scorer.load_sheet(ROOT / "benchmark" / "sheets" / "arm-payload.json")

section("A real run folder of a three-joint arm on three servo blocks")
RUN = TMP / "run"
c = Client(RUN, TMP / "ws")
try:
    made = build(c, 3.0)
    check("the kernel accepts the seven blocks, four parts and three joints",
          not any(bad for bad, _ in made), [t for bad, t in made if bad][:2])
finally:
    c.close()
joints = json.loads((RUN / "joints.json").read_text())
state = json.loads((RUN / "state.json").read_text())
check("joints.json holds the three joints in a chain and state.json the seven bodies",
      [j["name"] for j in joints["joints"]] == ["base", "shoulder", "elbow"]
      and len(state["bodies"]) == 7 and "ServoElbow" in
      next(p for p in joints["parts"] if p["name"] == "Link2")["bodies"])
res = scorer.score_run(sheet, RUN)
got = {r["id"]: r for r in res["items"]}
check("scored from the run folder alone, all twelve items pass",
      res["pass"] and res["passed"] == 12,
      {k: (v["result"], v.get("why")) for k, v in got.items() if v["result"] != "pass"})
RHO, G = 1.24, 9.81
shoulder = G * 1e-6 * (114 * 3 * 12 / 1000 * RHO * 48 + 9 * 93.5
                       + 77 * 3 * 13 / 1000 * RHO * 121.5 + 50 * 160)
rep = {j["joint"]: j for j in got["holds-payload"]["measured"]["joints"]}
check("the shoulder holds the 0.0936 N.m worked by hand from the blocks, from the kernel's "
      "own volumes and centres of mass, and every one of the seven bodies is weighed once "
      "(servos as 9 g, the rest at volume x 1.24)",
      abs(rep["shoulder"]["torque_nm"] - shoulder) < 2e-5
      and {t["body"] for t in rep["shoulder"]["terms"]}
      == {"Link2Body", "ServoElbow", "Link3Body", "payload"}
      and got["no-tipping"]["measured"]["total_g"] > 270, rep["shoulder"])
check("the centre of mass is inside the base plate and the tip is 186.7 mm out and "
      "level (the far corner is the top one here, 15 mm above the shoulder: 5.3 degrees)",
      got["no-tipping"]["measured"]["margin_mm"] > 30
      and abs(got["reach"]["measured"]["reach_mm"] - 186.65) < 0.1
      and abs(got["straight-out"]["measured"]["slope_deg"]) < 6.0,
      [got["no-tipping"]["measured"], got["reach"]["measured"],
       got["straight-out"]["measured"]])

section("The same arm with a 45 mm slab for its last link fails the torque, alone")
RUN2 = TMP / "run2"
c = Client(RUN2, TMP / "ws2")
try:
    made = build(c, 45.0)
finally:
    c.close()
res = scorer.score_run(sheet, RUN2)
got = {r["id"]: r for r in res["items"]}
failed = sorted(k for k, v in got.items() if v["result"] == "fail")
check("a slab puts 0.1557 N.m on the shoulder: holds-payload fails, and no other item does",
      failed == ["holds-payload"]
      and "shoulder must hold 0.155" in got["holds-payload"]["why"],
      {k: (v["result"], v.get("why")) for k, v in got.items() if v["result"] != "pass"})

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=6))
