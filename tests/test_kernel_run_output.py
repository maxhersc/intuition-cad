"""`--run-dir`: the finished design written for a benchmark RUNNER, against the
REAL kernel (`benchmark_launch.py`, `SWARM.md`).

A benchmark scores the part the agent built with a scorer that shares nothing
with the app, so the runner needs the part as a STEP file and, for the machine
briefs, the joints. The agent must not be able to get either: no tool exposes
them, and they are written only when the run ends. What this pins:

  * `part.step` is a real STEP of the design (it re-imports with the volume the
    design had), `state.json` is the state, and `run_output.json` is written
    last and says how the run ended;
  * `joints.json` carries what `state["joints"]` does not (the axis, origin and
    limits the kernel stores), the part that moves and the part that is fixed,
    and each part's bodies;
  * it is written whether the run ended with an accepted `done` or the client
    simply left, and a design with nothing in it records the reason instead of
    writing a file;
  * the ledger row carries `run_dir` and condition `B-mcp`, with the REQUESTED
    model the runner passed, and the agent has no tool that reads the folder.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import os as _os  # noqa: E402
# These drive the TYPED tools over MCP; the `program` default (2026-11-27)
# is tested in test_program_recipe.py and test_kernel_program.py.
_os.environ["AI_CAD_AUTHORING"] = "actions"

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

import ledger  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-runout-test-"))


class Client:
    def __init__(self, run_dir, workspace, extra_env=None):
        env = {**os.environ, **(extra_env or {})}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(workspace), "--run-dir", str(run_dir)],
            cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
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


def build_hinged(c):
    c.call("begin", brief="a hinged box", new_design=True)
    c.call("extrude_rectangle", **box("BaseShell", 60, 40, 20))
    c.call("extrude_rectangle", **box("LidShell", 60, 40, 5, z=20))
    c.call("extrude_rectangle", **box("Pin", 4, 4, 4, x=0, y=-20, z=20))
    c.call("make_component", component_name="Base", body_names="BaseShell", grounded="yes")
    c.call("make_component", component_name="Lid", body_names="LidShell,Pin")
    return [c.call("joint", joint_name="hinge", component_one="Lid", component_two="Base",
                   motion="revolute", origin_x_mm=0, origin_y_mm=-20, origin_z_mm=20, axis="x"),
            c.call("joint_limit", joint_name="hinge", min_angle_deg=0, max_angle_deg=110)]


# ── the client leaves without saying done ───────────────────────────────────
section("a hinged part, the client disconnects")
run1 = TMP / "run1"
c = Client(run1, TMP / "ws1", {"AI_CAD_CONDITION": "B-mcp", "ATHENA_CLIENT_MODEL": "claude-test-model"})
try:
    made = build_hinged(c)
    check("the joint and its limit are accepted by the kernel", not any(b for b, _ in made), made)
finally:
    c.close()

out = json.loads((run1 / "run_output.json").read_text()) if (run1 / "run_output.json").exists() else {}
check("run_output.json is written, and says the run did not end with done",
      out.get("ended", "").startswith("not done") and out.get("session") == "main", out)
check("  ...with no errors and the three files named",
      not out.get("errors") and set(out.get("files", {})) == {"state", "step", "joints"}, out)
step = run1 / "part.step"
check("part.step exists and is a STEP file", step.exists() and step.read_bytes()[:20].startswith(b"ISO-10303-21"))
state = json.loads((run1 / "state.json").read_text()) if (run1 / "state.json").exists() else {}
check("state.json is the design's state: three bodies", len(state.get("bodies", [])) == 3, list(state)[:6])

joints = json.loads((run1 / "joints.json").read_text()) if (run1 / "joints.json").exists() else {}
hinge = next((j for j in joints.get("joints", []) if j.get("name") == "hinge"), {})
check("the joint record carries the kind, which part moves and which is fixed",
      hinge.get("motion") == "revolute" and hinge.get("part_one") == "Lid"
      and hinge.get("part_two") == "Base", hinge)
check("  ...the origin and the axis, which `state` does not carry",
      hinge.get("origin") == [0.0, -20.0, 20.0] and str(hinge.get("axis")).lower().startswith("x"), hinge)
check("  ...and the range that was stated", hinge.get("min") == 0.0 and hinge.get("max") == 110.0, hinge)
check("state.json itself has no axis (so joints.json had to go to the kernel)",
      "axis" not in json.dumps(state.get("joints", [])))
parts = {p["name"]: p for p in joints.get("parts", [])}
check("each part is listed with its bodies",
      parts.get("Base", {}).get("bodies") == ["BaseShell"]
      and sorted(parts.get("Lid", {}).get("bodies", [])) == ["LidShell", "Pin"], parts)
check("the grounded part is marked", parts.get("Base", {}).get("is_grounded") is True, parts)

section("the ledger row names the route, the requested model and the folder")
rows = [r for r in ledger.read(Path(str(TMP / "ws1" / "run" / "self_correction_logs")))]
check("one row, condition B-mcp, not done",
      len(rows) == 1 and ledger.condition_of(rows[0].config) == "B-mcp"
      and rows[0].ended.startswith("not done"), [r.ended for r in rows])
check("its model is what the runner asked for, its provider the client",
      rows and rows[0].config.get("model") == "claude-test-model"
      and rows[0].config.get("provider") == "claude-code", rows[0].config if rows else None)
check("run_dir is the folder, which is the join key",
      rows and Path(rows[0].run_dir).resolve() == run1.resolve(), rows[0].run_dir if rows else None)
check("B-mcp is a group of its own, never merged with the in-app B",
      ledger.config_key({**rows[0].config, "condition": "B"}) != ledger.config_key(rows[0].config))

# ── the client says done ────────────────────────────────────────────────────
section("a plate, done accepted")
run2 = TMP / "run2"
c = Client(run2, TMP / "ws2")
try:
    c.call("begin", brief="a plate", new_design=True)
    c.call("accept", items=[{"id": "size", "says": "60 mm", "kind": "size",
                             "axis": "longest", "mm": 60, "tol_mm": 0.5}])
    c.call("extrude_rectangle", **box("Plate", 60, 40, 8))
    c.call("fillet_edges", body_name="Plate", radius_mm=1.0)
    bad, text = c.call("done", summary="A 60 x 40 plate.")
    check("done is accepted", not bad and "Run ended." in text, text[:200])
    names = {t["name"] for t in c.send("tools/list")["result"]["tools"]}
    check("no tool reads or writes the run folder",
          not (names & {"run_output", "export", "get_part", "joints", "part_step"}), sorted(names)[:5])
finally:
    c.close()
out = json.loads((run2 / "run_output.json").read_text())
check("the output says done was accepted", out["ended"] == "done accepted", out)
check("with no joints, joints.json is empty rather than missing",
      json.loads((run2 / "joints.json").read_text())["joints"] == [])
rows2 = ledger.read(TMP / "ws2" / "run" / "self_correction_logs")
check("without AI_CAD_CONDITION the row is the in-app agent's B, with the folder",
      rows2 and ledger.condition_of(rows2[-1].config) == "B"
      and Path(rows2[-1].run_dir).resolve() == run2.resolve(), rows2[-1].config if rows2 else None)

# ── nothing built ───────────────────────────────────────────────────────────
section("an empty design records why there is no part")
run3 = TMP / "run3"
c = Client(run3, TMP / "ws3")
try:
    c.call("begin", brief="nothing", new_design=True)
finally:
    c.close()
out = json.loads((run3 / "run_output.json").read_text())
check("no part.step, and the reason is recorded", not (run3 / "part.step").exists()
      and any(e.startswith("step:") for e in out["errors"]), out)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=21))
