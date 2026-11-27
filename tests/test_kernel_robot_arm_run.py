"""The joint-based scorer on a REAL run folder, written by the real kernel.

`test_robot_arm_sheet` scores hand-made folders whose `state.json` and
`joints.json` are written to the shapes `run_output.py` writes. This module
drives the kernel through the MCP server with `--run-dir`, as
`test_kernel_run_output` does, so the two files are the ones a run leaves: a
three-joint chain of boxes (base about Z, shoulder and elbow about Y), then
`benchmark.scorer` reads `part.step`, `state.json` and `joints.json` and the
machine kinds find each body among the STEP's solids by volume and box.

What is pinned: the real `joints.json` is readable (axis letter, origin, which
part moves), the real `state.json` finds every body in the STEP, the chain
is the one declared, the sweeps run on those bodies, and a joint the kernel
declared with the wrong parts is a fail and not a crash.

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

TMP = Path(tempfile.mkdtemp(prefix="athena-realarm-test-"))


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


def box(name, l, w, h, x=0, y=0, z=0):
    return dict(body_name=name, length_mm=l, width_mm=w, height_mm=h,
                center_x_mm=x, center_y_mm=y, base_z_mm=z, why=f"the {name}")


def build(c):
    c.call("begin", brief="a three-joint arm of boxes", new_design=True)
    made = [
        c.call("extrude_rectangle", **box("BaseBody", 60, 50, 20)),
        c.call("extrude_rectangle", **box("Link1Body", 70, 20, 9.5, x=25, z=20.5)),
        c.call("extrude_rectangle", **box("Link2Body", 80, 7.5, 10, x=80, y=14.25, z=35)),
        c.call("extrude_rectangle", **box("Link3Body", 90, 7, 10, x=145, y=6.5, z=35)),
        c.call("make_component", component_name="Base", body_names="BaseBody", grounded="yes"),
        c.call("make_component", component_name="Link1", body_names="Link1Body"),
        c.call("make_component", component_name="Link2", body_names="Link2Body"),
        c.call("make_component", component_name="Link3", body_names="Link3Body"),
        c.call("joint", joint_name="base", component_one="Link1", component_two="Base",
               motion="revolute", origin_x_mm=0, origin_y_mm=0, origin_z_mm=25, axis="z"),
        c.call("joint", joint_name="shoulder", component_one="Link2", component_two="Link1",
               motion="revolute", origin_x_mm=50, origin_y_mm=0, origin_z_mm=40, axis="y"),
        c.call("joint", joint_name="elbow", component_one="Link3", component_two="Link2",
               motion="revolute", origin_x_mm=110, origin_y_mm=0, origin_z_mm=40, axis="y"),
    ]
    return made


section("A real run folder of a three-joint arm")
RUN = TMP / "run"
c = Client(RUN, TMP / "ws")
try:
    made = build(c)
    check("the kernel accepts the four boxes, four parts and three joints",
          not any(bad for bad, _ in made), [t for bad, t in made if bad][:2])
finally:
    c.close()

joints = json.loads((RUN / "joints.json").read_text())
state = json.loads((RUN / "state.json").read_text())
check("joints.json holds three revolute joints with an axis letter and an origin",
      [j["name"] for j in joints["joints"]] == ["base", "shoulder", "elbow"]
      and [str(j["axis"]).lower()[0] for j in joints["joints"]] == ["z", "y", "y"]
      and joints["joints"][1]["origin"] == [50.0, 0.0, 40.0], joints["joints"])
check("state.json has each body with a volume and a box the scorer matches on",
      sorted(b["name"] for b in state["bodies"])
      == ["BaseBody", "Link1Body", "Link2Body", "Link3Body"]
      and all("volume_cm3" in b and "min" in b["bounding_box_mm"] for b in state["bodies"]))

SHEET = {
    "schema": 1, "brief": "real-arm",
    "items": [
        {"id": "chain", "says": "three revolute joints in a chain", "kind": "count",
         "of": "joints", "equals": 3, "motion": "revolute", "chained": True},
        {"id": "base-axis", "says": "base about Z through the origin", "kind": "position",
         "of": "joint_axis", "joint": 1, "axis": "Z", "through_mm": [0, 0], "tol_mm": 1},
        {"id": "arm-axes", "says": "same horizontal axis", "kind": "position",
         "of": "joint_axes_alike", "joints": [2, 3], "horizontal": True},
        {"id": "reach", "says": "190 mm out", "kind": "size", "of": "reach",
         "from_joint": 1, "to_joint": 3, "min_mm": 185, "towards": [1, 0], "tol_deg": 10},
        {"id": "sweep", "says": "no collisions", "kind": "motion", "of": "sweep",
         "step_deg": 15, "max_mm3": 1,
         "sweeps": [{"joint": 1, "both_ways_deg": 90}, {"joint": 2, "either_way_deg": 90},
                    {"joint": 3, "either_way_deg": 90}],
         "combined": [{"joint": 2, "deg": 90}, {"joint": 3, "deg": 90}]},
        {"id": "bed", "says": "fits", "kind": "size", "of": "envelope",
         "bed_mm": [220, 220], "max_height_mm": 250},
        {"id": "rest", "says": "no overlap", "kind": "interference", "of": "pairwise",
         "max_mm3": 1},
    ]}
res = scorer.score_run(SHEET, RUN)
got = {r["id"]: r for r in res["items"]}
check("scored from the run folder alone, every item passes",
      res["pass"] and res["passed"] == 7, {k: (v["result"], v.get("why")) for k, v in got.items()})
check("the chain is the declared one, the tip is 190 mm out, and the sweeps ran "
      "on the real bodies",
      got["chain"]["measured"]["chain"] == ["Base -> Link1", "Link1 -> Link2", "Link2 -> Link3"]
      and abs(got["reach"]["measured"]["reach_mm"] - 190.2) < 0.5
      and {s["joint"] for s in got["sweep"]["measured"]["sweeps"]}
      == {"base", "shoulder", "elbow"}, got["reach"]["measured"])

section("A joint declared with the wrong parts is a fail, not a crash")
bad = json.loads((RUN / "joints.json").read_text())
bad["joints"][2]["part_two"] = "Base"
res = scorer.score(SHEET, RUN / "part.step", joints=bad, state=RUN / "state.json")
got = {r["id"]: r["result"] for r in res["items"]}
check("the chain item fails, the ones that number the joints cannot be measured, "
      "and the geometry items still pass",
      got["chain"] == "fail" and got["reach"] == got["sweep"] == "could_not_measure"
      and got["bed"] == got["rest"] == "pass", got)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=6))
