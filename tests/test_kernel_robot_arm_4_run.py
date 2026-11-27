"""The four-joint scorer items on a REAL run folder, written by the real kernel.

`test_robot_arm_4_sheet` scores hand-made folders. This module drives the kernel
through the MCP server with `--run-dir`, as `test_kernel_robot_arm_run` does,
builds a four-joint arm of boxes (base about Z; shoulder, elbow and wrist about
Y), and has `benchmark.scorer` read `part.step`, `state.json` and `joints.json`
the run left: the chain of four, the reach from joint 1 to joint 4, the
four-joint sweep with the three horizontal joints together, and `size/footprint`
on the grounded part the kernel declared.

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

TMP = Path(tempfile.mkdtemp(prefix="athena-realarm4-test-"))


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


def joint(c, name, one, two, origin, axis):
    return c.call("joint", joint_name=name, component_one=one, component_two=two,
                  motion="revolute", origin_x_mm=origin[0], origin_y_mm=origin[1],
                  origin_z_mm=origin[2], axis=axis)


def build(c, base_len=90):
    c.call("begin", brief="a four-joint arm of boxes", new_design=True)
    return [
        c.call("extrude_rectangle", **box("BaseBody", base_len, 50, 20)),
        c.call("extrude_rectangle", **box("Link1Body", 70, 20, 9.5, x=25, z=20.5)),
        c.call("extrude_rectangle", **box("Link2Body", 80, 7.5, 10, x=80, y=14.25, z=35)),
        c.call("extrude_rectangle", **box("Link3Body", 90, 7, 10, x=145, y=6.5, z=35)),
        c.call("extrude_rectangle", **box("Link4Body", 100, 6, 10, x=240, y=-1, z=35)),
        c.call("make_component", component_name="Base", body_names="BaseBody", grounded="yes"),
        c.call("make_component", component_name="Link1", body_names="Link1Body"),
        c.call("make_component", component_name="Link2", body_names="Link2Body"),
        c.call("make_component", component_name="Link3", body_names="Link3Body"),
        c.call("make_component", component_name="Link4", body_names="Link4Body"),
        joint(c, "base", "Link1", "Base", (0, 0, 25), "z"),
        joint(c, "shoulder", "Link2", "Link1", (50, 0, 40), "y"),
        joint(c, "elbow", "Link3", "Link2", (110, 0, 40), "y"),
        joint(c, "wrist", "Link4", "Link3", (190, 0, 40), "y"),
    ]


section("A real run folder of a four-joint arm")
RUN = TMP / "run"
c = Client(RUN, TMP / "ws")
try:
    made = build(c)
    check("the kernel accepts the five boxes, five parts and four joints",
          not any(bad for bad, _ in made), [t for bad, t in made if bad][:2])
finally:
    c.close()

joints = json.loads((RUN / "joints.json").read_text())
state = json.loads((RUN / "state.json").read_text())
check("joints.json holds four revolute joints, axes z y y y, the base grounded",
      [j["name"] for j in joints["joints"]] == ["base", "shoulder", "elbow", "wrist"]
      and [str(j["axis"]).lower()[0] for j in joints["joints"]] == ["z", "y", "y", "y"]
      and [p["name"] for p in joints["parts"] if p["is_grounded"]] == ["Base"],
      joints["joints"])

SHEET = {
    "schema": 1, "brief": "real-arm-4",
    "items": [
        {"id": "chain", "says": "four revolute joints in a chain", "kind": "count",
         "of": "joints", "equals": 4, "motion": "revolute", "chained": True},
        {"id": "arm-axes", "says": "joints 2 to 4 alike", "kind": "position",
         "of": "joint_axes_alike", "joints": [2, 3, 4], "horizontal": True},
        {"id": "reach", "says": "290 mm out", "kind": "size", "of": "reach",
         "from_joint": 1, "to_joint": 4, "min_mm": 285, "towards": [1, 0], "tol_deg": 10},
        {"id": "sweep", "says": "no collisions", "kind": "motion", "of": "sweep",
         "step_deg": 15, "max_mm3": 1,
         "sweeps": [{"joint": 1, "both_ways_deg": 90}, {"joint": 2, "either_way_deg": 90},
                    {"joint": 3, "either_way_deg": 90}, {"joint": 4, "either_way_deg": 90}]},
        {"id": "footprint", "says": "the base fits 120 x 120", "kind": "size",
         "of": "footprint", "max_mm": [120, 120]},
        {"id": "bed", "says": "fits", "kind": "size", "of": "envelope",
         "bed_mm": [220, 220], "max_height_mm": 250},
    ]}
res = scorer.score_run(SHEET, RUN)
got = {r["id"]: r for r in res["items"]}
check("scored from the run folder alone, every item passes",
      res["pass"] and res["passed"] == 6, {k: (v["result"], v.get("why")) for k, v in got.items()})
check("the chain has four links, the tip is 290 mm out, four joints are swept",
      got["chain"]["measured"]["chain"]
      == ["Base -> Link1", "Link1 -> Link2", "Link2 -> Link3", "Link3 -> Link4"]
      and abs(got["reach"]["measured"]["reach_mm"] - 290.0) < 0.6
      and {s["joint"] for s in got["sweep"]["measured"]["sweeps"]}
      == {"base", "shoulder", "elbow", "wrist"}
      , got["reach"]["measured"])
check("the footprint is the kernel's grounded part: 90 x 50 mm in plan",
      got["footprint"]["measured"]["parts"] == ["Base"]
      and got["footprint"]["measured"]["extent_mm"] == [90.0, 50.0],
      got["footprint"]["measured"])

section("The three horizontal joints together, on the real bodies")
TOGETHER = dict(SHEET, items=[dict(SHEET["items"][3], id="together", combined=[
    {"joint": 2, "deg": 90}, {"joint": 3, "deg": 90}, {"joint": 4, "deg": 90}])])
res = scorer.score_run(TOGETHER, RUN)
it = res["items"][0]
check("this toy arm folds into its base when the three turn together in the signs "
      "each was clear in alone (a tie goes to +): a fail naming the pose and the "
      "two parts, which is what the sheet's combined pose is for",
      it["result"] == "fail" and it["measured"]["combined"]["collides"] is True
      and sorted(it["measured"]["first_collision"]["parts"]) == ["Base", "Link4"]
      and len(it["measured"]["combined"]["turns"]) == 3, it)

section("A base too long for the square, and joints with the wrong parts")
RUN2 = TMP / "run2"
c = Client(RUN2, TMP / "ws2")
try:
    build(c, base_len=130)
finally:
    c.close()
res = scorer.score_run(SHEET, RUN2)
got = {r["id"]: r["result"] for r in res["items"]}
check("a 130 x 50 base fails the footprint alone",
      got["footprint"] == "fail" and [k for k, v in got.items() if v == "fail"] == ["footprint"],
      got)
bad = json.loads((RUN / "joints.json").read_text())
bad["joints"][3]["part_two"] = "Base"
res = scorer.score(SHEET, RUN / "part.step", joints=bad, state=RUN / "state.json")
got = {r["id"]: r["result"] for r in res["items"]}
check("a wrist declared on the wrong part is a chain fail, and the items that number "
      "the joints cannot be measured (the footprint still reads the grounded base)",
      got["chain"] == "fail" and got["reach"] == got["sweep"] == "could_not_measure"
      and got["footprint"] == got["bed"] == "pass", got)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=8))
