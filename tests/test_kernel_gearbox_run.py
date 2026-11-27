"""The gear scorer on a REAL run folder, written by the real kernel.

`test_gearbox_sheet` scores hand-made folders whose gears are cut here from the
textbook involute. This module drives the kernel through the MCP server with
`--run-dir`, as `test_kernel_robot_arm_run` does, so `part.step`, `state.json`
and `joints.json` are the ones a run leaves: a base plate, an input gear of 12
teeth, a compound middle gear (36 and 12 teeth on one body, `stack_gear`) and an
output gear of 36 teeth, each gear meshed by the kernel's own `spur_gear`
(`mesh_with`) and each given a revolute joint with `at_gear`. The kernel's
teeth and the scorer's reading of them share no code, so what is pinned is that
the scorer finds the kernel's gears (four, at their tooth counts), reads their
pitch radii and centre distances, the 9:1 train, the joints on the gears' axes,
and that the train turns half a turn with no overlap.

A second run, whose output gear the kernel is told to place 4 mm too far
(`center_x_mm` given by hand, so no mesh), shows the scorer calls it: the
output gear meshes with nothing, and there is no single train.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

# the typed tools are opt-in on newer branches; this module drives them
os.environ.setdefault("AI_CAD_AUTHORING", "actions")

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

from benchmark import scorer  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-realgear-test-"))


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
            self.proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def build(c, far_mm=0.0):
    c.call("begin", brief="a two-stage gearbox", new_design=True)
    out_kw = dict(mesh_with="MidBig", mesh_angle_deg=0.0) if not far_mm else dict(
        center_x_mm=48 + 48 + far_mm, center_y_mm=0.0, rotation_deg=0.0)
    made = [
        c.call("extrude_rectangle", body_name="Plate", length_mm=160, width_mm=90,
               height_mm=5, center_x_mm=48, center_y_mm=0, base_z_mm=0, why="the plate"),
        c.call("spur_gear", body_name="Input", module_mm=2, teeth=12, thickness_mm=6,
               base_z_mm=6, center_x_mm=0, center_y_mm=0, rotation_deg=0, why="input"),
        c.call("spur_gear", body_name="MidBig", module_mm=2, teeth=36, thickness_mm=6,
               base_z_mm=6, mesh_with="Input", mesh_angle_deg=0, why="mid, big"),
        c.call("stack_gear", onto="MidBig", teeth=12, thickness_mm=6, base_z_mm=14,
               why="mid, small"),
        c.call("spur_gear", body_name="Output", module_mm=2, teeth=36, thickness_mm=6,
               base_z_mm=14, why="output", **out_kw),
        c.call("make_component", component_name="Housing", body_names="Plate", grounded="yes"),
        c.call("make_component", component_name="Input", body_names="Input"),
        c.call("make_component", component_name="Mid", body_names="MidBig"),
        c.call("make_component", component_name="Output", body_names="Output"),
        c.call("joint", joint_name="input", component_one="Input", component_two="Housing",
               motion="revolute", at_gear="Input"),
        c.call("joint", joint_name="mid", component_one="Mid", component_two="Housing",
               motion="revolute", at_gear="MidBig"),
        c.call("joint", joint_name="output", component_one="Output", component_two="Housing",
               motion="revolute", at_gear="Output"),
    ]
    return made


SHEET = {
    "schema": 1, "brief": "real-gearbox",
    "items": [
        {"id": "gears", "says": "four gears", "kind": "count", "of": "gears", "min": 4},
        {"id": "joints", "says": "three revolute joints", "kind": "count", "of": "joints",
         "min": 3, "motion": "revolute"},
        {"id": "gear-joints", "says": "a joint on every gear's axis", "kind": "position",
         "of": "gear_joints", "tol_mm": 0.5},
        {"id": "meshing", "says": "every gear meshes", "kind": "position", "of": "gear_mesh",
         "tol_mm": 0.6},
        {"id": "ratio", "says": "9:1", "kind": "size", "of": "gear_ratio", "ratio": 9,
         "tol_rel": 0.05},
        {"id": "turn", "says": "half a turn, no overlap", "kind": "motion", "of": "gear_turn",
         "turn_deg": 180, "step_deg": 15, "max_mm3": 1},
        {"id": "wall", "says": "the plate is not thin", "kind": "wall", "of": "min",
         "min_mm": 2.5, "part": "grounded"},
        {"id": "bed", "says": "fits", "kind": "size", "of": "envelope",
         "bed_mm": [180, 180], "max_height_mm": 100},
    ]}

section("A real run folder of a two-stage gearbox")
RUN = TMP / "run"
c = Client(RUN, TMP / "ws")
try:
    made = build(c)
    check("the kernel accepts the plate, the gears, the components and the joints",
          not any(bad for bad, _ in made), [t for bad, t in made if bad][:2])
finally:
    c.close()

joints = json.loads((RUN / "joints.json").read_text())
check("joints.json holds three revolute joints about z, at the gears' centres",
      [j["name"] for j in joints["joints"]] == ["input", "mid", "output"]
      and [str(j["axis"]).lower()[0] for j in joints["joints"]] == ["z", "z", "z"]
      and [round(j["origin"][0]) for j in joints["joints"]] == [0, 48, 96], joints["joints"])
res = scorer.score_run(SHEET, RUN)
got = {r["id"]: r for r in res["items"]}
check("scored from the run folder alone, every item passes",
      res["pass"] and res["passed"] == 8,
      {k: (v["result"], v.get("why")) for k, v in got.items() if v["result"] != "pass"})
found = got["gears"]["measured"]["gears"]
check("the scorer finds the kernel's four gears, 12 / 36 / 12 / 36 teeth, module 2.0, and the "
      "compound gear is two levels of one body",
      [int(g["label"].split("-")[0]) for g in found] == [12, 36, 12, 36]
      and all(abs(g["module_mm"] - 2.0) < 0.02 for g in found), found)
check("the kernel's two meshes are 48.0 mm between centres, within 0.1 mm of the pitch radii's "
      "sum, and the train is 9.0:1 from Input to Output",
      [m["centre_distance_mm"] for m in got["meshing"]["measured"]["meshes"]] == [48.0, 48.0]
      and all(abs(m["error_mm"]) < 0.1 for m in got["meshing"]["measured"]["meshes"])
      and got["ratio"]["measured"]["ratio"] == 9.0
      and (got["ratio"]["measured"]["input"], got["ratio"]["measured"]["output"])
      == ("Input", "Output"), got["ratio"]["measured"])

section("An output gear placed 4 mm too far is a gear that meshes with nothing")
FAR = TMP / "far"
c = Client(FAR, TMP / "ws2")
try:
    made = build(c, far_mm=4.0)
    check("the kernel builds it (nothing makes it mesh)", not any(bad for bad, _ in made),
          [t for bad, t in made if bad][:2])
finally:
    c.close()
res = scorer.score_run(SHEET, FAR)
got = {r["id"]: r["result"] for r in res["items"]}
check("meshing and ratio fail, the turn cannot be measured (no single train), and the "
      "rest pass",
      got["meshing"] == got["ratio"] == "fail" and got["turn"] == "could_not_measure"
      and got["gears"] == got["gear-joints"] == got["wall"] == got["bed"] == "pass", got)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=7))
