"""Several Intuition CAD servers at once, against the REAL kernel (`SWARM.md`).

A research swarm is many agents driving the app together. Two failure shapes
were possible and this drives both:

  * one SERVER PER AGENT (a swarm of `claude -p` processes): the servers used
    to share the kernel's settings folder, the renders, the run logs and the
    ledger. Each is started here with its own `--workspace`, both are driven at
    the same time from threads, and each must end with ITS OWN part, ledger row
    and kernel settings, with the research tools (`--dev`) reading both.
  * ONE SERVER, MANY AGENTS (subagents of one Claude Code session): they share
    one process, so a call names a `session`, and each session is a design and
    a run of its own. Calls from two sessions are interleaved and neither may
    see, change or end the other's part.

SKIPS when no kernel is installed.
"""
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import os as _os  # noqa: E402
# These drive the TYPED tools over MCP; the `program` default (2026-11-27)
# is tested in test_program_recipe.py and test_kernel_program.py.
_os.environ["AI_CAD_AUTHORING"] = "actions"

import kernel_client
import ledger

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-swarm-test-"))


class Client:
    """One server process and the MCP calls to it."""

    def __init__(self, *flags):
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve", *flags],
            cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

    def send(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n,
                                          "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def call(self, tool, **arguments):
        result = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in result:
            return True, result["error"]["message"]
        text = "\n".join(c.get("text", "") for c in result["result"]["content"])
        return result["result"]["isError"], text

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def box(name, l, w, h):
    return dict(body_name=name, length_mm=l, width_mm=w, height_mm=h,
                center_x_mm=0, center_y_mm=0, base_z_mm=0, why=f"the {name}")


SIZE = {"id": "size", "says": "60 mm long", "kind": "size", "axis": "longest",
        "mm": 60, "tol_mm": 0.5}

# ── one server per agent ────────────────────────────────────────────────────
section("two servers in two workspaces, driven at the same time")
ROOT_SWARM = TMP / "swarm"
workers = {"w1": ("Alpha", 60, 40, 8), "w2": ("Bravo", 60, 25, 12)}
clients = {name: Client("--workspace", str(ROOT_SWARM / name), "--dev") for name in workers}
outcome: dict[str, dict] = {}


def drive(name):
    body, l, w, h = workers[name]
    c, out = clients[name], {}
    out["brief"] = c.call("brief", name="vase")
    out["accept"] = c.call("accept", items=[SIZE])
    out["build"] = c.call("extrude_rectangle", **box(body, l, w, h))
    c.call("fillet_edges", body_name=body, radius_mm=1.0)
    out["score"] = c.call("score")
    out["state"] = c.call("state")
    out["done"] = c.call("done", summary=f"A {l} x {w} x {h} block.")
    outcome[name] = out


threads = [threading.Thread(target=drive, args=(n,)) for n in workers]
[t.start() for t in threads]
[t.join(timeout=300) for t in threads]
check("both workers finished their runs", set(outcome) == set(workers), list(outcome))

for name, (body, *_dims) in workers.items():
    out = outcome.get(name, {})
    other = next(b for n, (b, *_r) in workers.items() if n != name)
    bad, text = out.get("state", (True, ""))
    check(f"{name}: its part is its own ({body}, not {other})",
          not bad and body in text and other not in text, text[:200])
    bad, text = out.get("brief", (True, ""))
    check(f"{name}: `brief` opened a run on the held brief", not bad and "vase" in text.lower(), text[:150])
    bad, text = out.get("score", (True, ""))
    check(f"{name}: `score` ran the real scorer and said which items it measured",
          not bad and "measured items" in text and "Not blind" in text, text[:300])
    bad, text = out.get("done", (True, ""))
    check(f"{name}: done accepted", not bad and "Run ended." in text, text[:200])

section("each worker kept its own ledger, kernel settings and renders")
for name in workers:
    folder = ROOT_SWARM / name
    ledger_file = folder / "run" / "self_correction_logs" / ledger.LEDGER_NAME
    rows = [json.loads(line) for line in ledger_file.read_text().splitlines()] if ledger_file.exists() else []
    check(f"{name}: exactly one ledger row, in its own folder", len(rows) == 1, (str(ledger_file), len(rows)))
    # One kernel per design, each with its own settings under the workspace
    # (`mcp-kernels/<pid>/k0/home`): two servers never share a FreeCAD config.
    check(f"{name}: the kernel wrote its settings in its own folder",
          any(folder.glob("mcp-kernels/*/k0/home/*")))
    check(f"{name}: the scorer's STEP is in its own scores folder",
          len(list((folder / "scores").glob("*.step"))) == 1)

section("the research tools read the whole swarm")
c1 = clients["w1"]
bad, text = c1.call("swarm")
check("`swarm` lists both workers and writes the combined ledger",
      not bad and "2 worker(s)" in text and "w1" in text and "w2" in text, text)
combined = [json.loads(line) for line in (ROOT_SWARM / "all_runs.jsonl").read_text().splitlines()]
check("all_runs.jsonl has one row per run, each naming its worker",
      sorted(r["worker"] for r in combined) == ["w1", "w2"], [r.get("worker") for r in combined])
bad, text = c1.call("runs", scope="swarm")
check("`runs` with scope swarm shows both runs", not bad and text.startswith("2 run(s)"), text[:120])
bad, text = c1.call("runs")
check("`runs` on its own shows only this worker's", not bad and text.startswith("1 run(s)"), text[:120])
bad, text = c1.call("compare", scope="swarm")
check("`compare` answers", not bad, text[:120])
bad, text = c1.call("run", id="../../etc")
check("a run id cannot leave the log folder", bad and "No such run" in text, text)
bad, text = c1.call("score", name="../../x")
check("a sheet name cannot leave the sheets folder", bad, text)

section("a background job: the test suite, filtered to one fast module")
bad, text = c1.call("tests", filter="test_workspace")
check("`tests` starts a job", not bad and text.startswith("Started t"), text)
job = text.split()[1].rstrip(".")
state = ""
for _ in range(120):
    bad, state = c1.call("job", id=job)
    if "running" not in state.splitlines()[0]:
        break
    time.sleep(1)
check("the job ends, and its verdict is the suite's", "PASSED" in state.splitlines()[0], state[:300])
bad, text = c1.call("tests", filter="x; rm -rf /")
check("a filter with shell characters is refused", bad, text)

for c in clients.values():
    c.close()

section("a server without --dev has none of it")
plain = Client("--workspace", str(TMP / "plain"))
names = {t["name"] for t in plain.send("tools/list")["result"]["tools"]}
check("no research tool is listed", not ({"score", "runs", "tests", "swarm", "brief"} & names))
bad, text = plain.call("runs")
check("calling one is refused", bad, text)
plain.close()

# ── one server, many agents ─────────────────────────────────────────────────
section("one server shared by two sessions, calls interleaved")
shared = Client()
try:
    shared.call("begin", brief="a plate", new_design=True, session="a")
    shared.call("begin", brief="a cube", new_design=True, session="b")
    check("a builds its plate", not shared.call("extrude_rectangle", session="a", **box("Plate", 60, 40, 8))[0])
    check("b builds its cube", not shared.call("extrude_rectangle", session="b", **box("Cube", 20, 20, 20))[0])
    _, state_a = shared.call("state", session="a")
    _, state_b = shared.call("state", session="b")
    check("a sees only its plate", "Plate" in state_a and "Cube" not in state_a, state_a[:200])
    check("b sees only its cube", "Cube" in state_b and "Plate" not in state_b, state_b[:200])
    shared.call("fillet_edges", session="a", body_name="Plate", radius_mm=1.0)
    _, state_b2 = shared.call("state", session="b")
    check("a change in a does not touch b", state_b2 == state_b, state_b2[:200])
    bad, text = shared.call("state", session="no spaces allowed")
    check("a session name is checked", bad and "letters, digits" in text, text)
    shared.call("fillet_edges", session="b", body_name="Cube", radius_mm=1.0)
    shared.call("accept", session="b", items=[{"id": "size", "says": "20 mm", "kind": "size",
                                              "axis": "z", "mm": 20}])
    bad, text = shared.call("done", session="b", summary="A 20 mm cube.")
    check("b ends its run", not bad and "Run ended." in text, text[:200])
    _, state_a2 = shared.call("state", session="a")
    check("  ...and a's run and part are still there", "Plate" in state_a2, state_a2[:200])
finally:
    shared.close()

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=30))
