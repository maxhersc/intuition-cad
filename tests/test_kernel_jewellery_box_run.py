"""The jewellery-box sheet on a REAL run folder, written by the real kernel.

`test_jewellery_box_sheet` scores hand-made folders. This module drives the
kernel through the MCP server with `--run-dir`, as `test_kernel_robot_arm_run`
does, and builds the box with the harness's own `hinge` action (a tray and a
lid from `extrude_rectangle` and `shell_body`, then `hinge`, two parts and a
`joint`), so `part.step`, `state.json` and `joints.json` are the ones a run
leaves and the hinge is the one a model would build. The scorer reads them with
the sheet a person's brief is scored against: all seven items pass on a box
nobody tuned for the sheet, the lid kept on by the hinge. The pin measurement
(no longer on the sheet, 2026-12-04: the brief asks for no pin) reads the
0.30 mm the action was asked for off the kernel's own cylinders, and a box built
with a 0.5 mm radial clearance still passes the sheet (its lid swings and
closes) while the pin item reads its 1.0 mm.

SKIPS when no kernel is installed.
"""
import json
import os
import re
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

TMP = Path(tempfile.mkdtemp(prefix="athena-realbox-test-"))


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


def build(c, clearance_mm):
    """The harness's steps, the joint where the hinge action says its axis is."""
    steps = [
        c.call("state"),
        c.call("extrude_rectangle", body_name="BaseBody", length_mm=80, width_mm=60,
               height_mm=30, why="the tray"),
        c.call("shell_body", body_name="BaseBody", wall_mm=2, open_face="top", why="hollow"),
        c.call("extrude_rectangle", body_name="LidBody", length_mm=80, width_mm=60,
               height_mm=15, base_z_mm=30, why="the lid"),
        c.call("shell_body", body_name="LidBody", wall_mm=2, open_face="bottom",
               why="hollow lid"),
    ]
    hinge = c.call("hinge", base_body="BaseBody", lid_body="LidBody", edge="max_y",
                   pin_dia_mm=3, clearance_mm=clearance_mm, why="the hinge")
    steps.append(hinge)
    at = re.search(r"HINGE AXIS along x through \(([-\d.]+), ([-\d.]+), ([-\d.]+)\)", hinge[1])
    x, y, z = (float(v) for v in at.groups()) if at else (0.0, 0.0, 0.0)
    steps += [
        c.call("make_component", component_name="Base", body_names="BaseBody,HingePin",
               grounded="yes"),
        c.call("make_component", component_name="Lid", body_names="LidBody"),
        c.call("joint", joint_name="hinge", component_one="Lid", component_two="Base",
               motion="revolute", origin_x_mm=x, origin_y_mm=y, origin_z_mm=z,
               axis="x", why="the hinge"),
    ]
    return steps


sheet = scorer.load_sheet(ROOT / "benchmark" / "sheets" / "jewellery-box.json")

section("A real run folder of a hinged box, built with the hinge action")
RUN = TMP / "run"
c = Client(RUN, TMP / "ws")
try:
    steps = build(c, 0.15)
    check("the kernel accepts the tray, the lid, the hinge, two parts and the joint",
          not any(bad for bad, _ in steps), [t for bad, t in steps if bad][:2])
finally:
    c.close()
joints = json.loads((RUN / "joints.json").read_text())
check("joints.json holds one revolute joint about x through (0, 33.7, 30), the lid "
      "moving and the base fixed, and the pin is in the base's part",
      len(joints["joints"]) == 1 and joints["joints"][0]["part_one"] == "Lid"
      and joints["joints"][0]["part_two"] == "Base"
      and str(joints["joints"][0]["axis"]).lower()[0] == "x"
      and joints["joints"][0]["origin"] == [0.0, 33.7, 30.0]
      and "HingePin" in next(p for p in joints["parts"] if p["name"] == "Base")["bodies"],
      joints["joints"])
res = scorer.score_run(sheet, RUN)
got = {r["id"]: r for r in res["items"]}
check("scored from the run folder alone, all seven measured items pass, the lid kept on",
      res["pass"] and res["passed"] == 7 and got["lid-on"]["measured"]["joints"] == {"hinge": []},
      {k: (v["result"], v.get("why")) for k, v in got.items() if v["result"] != "pass"})
PIN = {"id": "pin-fit", "says": "a pin turns in its bore on the hinge axis, 0.2-0.5 mm diametral clearance",
       "kind": "interference", "of": "hinge_fit", "joint": 1, "diametral_mm": [0.2, 0.5]}


def pin_of(run):
    s = dict({k: v for k, v in sheet.items() if k != "items"}, items=[PIN])
    return scorer.score_run(s, run)["items"][0]


pin = pin_of(RUN)
check("the pin measurement reads the kernel's cylinders: 0.3 mm on the diameter, five bores "
      "(the hinge action's five knuckles), every one with a pin in it",
      pin["result"] == "pass" and pin["measured"]["diametral_mm"] == [0.3]
      and pin["measured"]["bores"] == 5
      and pin["measured"]["bores_without_pin"] == [], pin["measured"])
check("the hinge is at the back edge (3.3 mm from the knuckles' end) and the lid closes "
      "with no overlap and a gap under 0.5 mm",
      abs(got["hinge-at-back"]["measured"]["edge_mm"] - 3.3) < 0.01
      and got["closes"]["measured"]["overlap_mm3"] < 1
      and got["closes"]["measured"]["max_gap_mm"] <= 0.5, got["closes"]["measured"])
sw = got["opens"]["measured"]["sweeps"][0]
check("the lid opens at NEGATIVE angles, as the action says, all 90 degrees clear",
      sw["chosen_sign"] == -1 and sw["clear_to_deg"]["-"] == 90.0, sw)

section("A real box with a loose pin still does what the brief asks")
RUN2 = TMP / "run2"
c = Client(RUN2, TMP / "ws2")
try:
    steps = build(c, 0.5)
finally:
    c.close()
res = scorer.score_run(sheet, RUN2)
got = {r["id"]: r for r in res["items"]}
failed = sorted(k for k, v in got.items() if v["result"] == "fail")
check("a 0.5 mm clearance per side passes the sheet (the lid swings, closes and stays on), and "
      "the pin item reads 1.0 mm on the diameter",
      failed == [] and res["pass"] and pin_of(RUN2)["measured"]["diametral_mm"] == [1.0],
      {k: (v["result"], v.get("why")) for k, v in got.items() if v["result"] != "pass"})

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=7))
