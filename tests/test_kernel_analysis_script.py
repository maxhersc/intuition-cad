"""The `run_code` tool through the REAL MCP server and kernel (docs/sim/script.md).

A steel bar, 100 x 10 x t mm, with `t` in `P`. Under 10 N at its tip it bends by
`P L^3 / (3 E I)`, `I = 10 t^3 / 12`: at E = 200 GPa the thinnest bar that bends
no more than 1 mm is t = 20^(1/3) mm.

What has to stay true:

  * a script's own stepping of what `coupled` steps gives `coupled`'s own numbers;
  * a script that bisects `P["t"]` on copies finds the thinnest bar, and the design
    and its file are as they were;
  * a query that is NOT MEASURED comes back as that and the script goes on;
  * an error comes back with its line; a time limit keeps what was logged.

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

TMP = Path(tempfile.mkdtemp(prefix="athena-script-"))
PROJECT = TMP / "project"
(PROJECT / "scripts").mkdir(parents=True)

CODE = ('P = {"t": 4, "w": 10}\n'
        'add_body("Bar", Part.makeBox(100, P["w"], P["t"]))\n'
        'ops.set_material("steel", ["Bar"])\n')

FILES = {
    "own.py": '''
step, x = 0.05, 1.0
for _ in range(200):
    x += step * (-0.5 * x)
got = query("coupled", duration_s=10, step_s=step, check=False,
            states={"charge": {"start": 1, "rate": "=-0.5*charge"}})
result = [x, got["signals"]["charge"]["end"]]
''',
    "thinnest.py": '''
def sag(t):
    got = variant({"t": t}).query("beam", case="cantilever_tip", E_gpa=200, source="brief: steel",
                                  section={"body": "Bar", "axis": "x", "load_along": "z"},
                                  load_n=args["load_n"])
    return got["deflection_mm"]

low, high = 1.0, 6.0
for i in range(16):
    mid = (low + high) / 2
    low, high = (mid, high) if sag(mid) > 1.0 else (low, mid)
    log("bracket", [low, high])
result = high
''',
    "carries.py": '''
bad = query("beam", case="cantilever_tip")
log("bad", bad["measured"])
guess = query("beam", case="cantilever_tip", E_gpa=200, source="guess: any steel", load_n=10,
              section={"body": "Bar", "axis": "x", "load_along": "z"})
result = [bad["measured"], guess["measured"]]
print("said aloud")
''',
    "breaks.py": "log('one', 1)\nx = 1\ny = x / 0\n",
    "forever.py": "import time\nlog('started', True)\nquery('mass')\nwhile True:\n    time.sleep(0.1)\n",
    "nope.py": "variant({'nope': 1}).query('mass')\n",
    # a program it starts, which holds none of its pipes and says it is alive until it is stopped
    "starts.py": '''
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c",
                          "import time\\nwhile True: time.sleep(0.2)"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
open("child.pid", "w").write(str(child.pid))
log("child", child.pid)
while args["wait"]:
    time.sleep(0.1)
result = child.poll()
''',
    "gaps.py": '''
def gap(g):
    return variant({"gap": g}).query("clearance", a="One.Bar", b="Two.Bar")["gap_mm"]
result = [query("clearance", a="One.Bar", b="Two.Bar")["gap_mm"], gap(3), gap(7.5)]
''',
}
for name, text in FILES.items():
    (PROJECT / "scripts" / name).write_text(text, encoding="utf-8")


class Client:
    def __init__(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / "ws"), "--run-dir", str(TMP / "run")],
            cwd=str(PROJECT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "t", "version": "0"}})

    def send(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        while True:
            got = json.loads(self.proc.stdout.readline())
            if got.get("id") == self.n:
                return got

    def call(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        text = "".join(b.get("text", "") for b in result.get("content", []))
        return bool(result.get("isError")), text

    def script(self, name, design="parts/bar.py", **more):
        return self.call("run_code", design=design, file=f"scripts/{name}", **more)

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=60)
        except Exception:
            self.proc.kill()


def result_of(text):
    """The `result` the summary line states."""
    if ". result " not in text:
        return None
    return json.JSONDecoder().raw_decode(text.split(". result ", 1)[1])[0]


client = Client()
try:
    bad, text = client.call("program", design="parts/bar.py", code=CODE)
    check("the bar builds into its file", not bad, text)
    before = (PROJECT / "parts" / "bar.py").read_text(encoding="utf-8")
    _, mass_before = client.call("simulate", design="parts/bar.py", query="mass", args={})

    section("its own stepping against coupled's")
    bad, text = client.script("own.py")
    mine, theirs = result_of(text) or (0.0, 1.0)
    check("the script's own Euler is coupled's, to its rounding",
          not bad and abs(mine - theirs) < 1e-5 * mine, (mine, theirs, text[:600]))

    section("the thinnest bar that bends 1 mm, on copies")
    bad, text = client.script("thinnest.py", args={"load_n": 10}, time_limit_s=600)
    found = result_of(text) or 0.0
    check("bisection finds t = 20^(1/3) mm", not bad and abs(found - 20 ** (1 / 3)) < 2e-3,
          (found, 20 ** (1 / 3), text[:900]))
    check("the design's file is as it was",
          (PROJECT / "parts" / "bar.py").read_text(encoding="utf-8") == before)
    _, mass_after = client.call("simulate", design="parts/bar.py", query="mass", args={})
    check("and so is the design itself", mass_after == mass_before, (mass_before, mass_after))

    section("what could not be measured, and what rests on a guess, are carried up")
    bad, text = client.script("carries.py")
    check("a refused query comes back NOT MEASURED and the script goes on",
          not bad and "DONE" in text and result_of(text) == [False, True]
          and "NOT MEASURED in a call" in text, text[:1500])
    check("the guess made inside it is named, with the call it came from",
          "rests on" in text and "guess: any steel [call 2, beam]" in text, text[:1500])
    check("what it printed is shown", "said aloud" in text)

    section("an error, a time limit, an unknown P")
    bad, text = client.script("breaks.py")
    check("the error has its line, and what was logged is kept",
          "ERROR at line 3: y = x / 0" in text and "one" in text, text[:800])
    check("...and it is not `measured`", '"measured":false' in text.split("Numbers:")[-1], text[:800])
    bad, text = client.script("forever.py", time_limit_s=8)
    check("stopped at its limit, the log and the finished call kept",
          "STOPPED" in text and "started" in text and "mass" in text and "time_limit_s" in text, text[:800])
    bad, text = client.script("nope.py")
    check("an unknown P name says what `P` states", "`P` states no number 'nope'" in text and "t = 4" in text,
          text[:500])
    bad, text = client.script("missing.py")
    check("a missing file is refused", bad and "not a file" in text, text)
    bad, text = client.call("simulate", design="parts/bar.py", query="script", args={"file": "scripts/own.py"})
    check("`simulate` runs no script, and names the tool that does", bad and "run_code" in text, text)

    ctl = {"duration_s": 0.1, "controller": {"file": "controllers/none.py", "actuators": {}}}
    bad, text = client.call("simulate", design="parts/bar.py", query="motion", args=ctl)
    check("`simulate` runs no controller either", bad and "`run_code`" in text and "only reads" in text, text)
    bad, text = client.call("run_code", design="parts/bar.py", query="motion", args=ctl)
    check("...and `run_code` goes on to look for its file", bad and "only reads" not in text
          and "controllers/none.py" in text, text)
    bad, text = client.call("study", design="parts/bar.py", vary={"t": [3]},
                            tests=[{"id": "m", "query": "motion", "args": ctl}])
    check("...nor does `study`, marked read-only too", "`run_code`" in text, text[:600])

    section("nothing it started outlives it")

    def alive():
        time.sleep(0.5)
        pid = int((PROJECT / "scripts" / "child.pid").read_text())
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        os.kill(pid, 9)                         # this test's own, left by a failure
        return True

    if os.name != "nt":
        bad, text = client.script("starts.py", args={"wait": True}, time_limit_s=4)
        check("a program it started is stopped with it at the time limit",
              "STOPPED" in text and "child" in text and not alive(), text[:500])
        bad, text = client.script("starts.py", args={"wait": False})
        check("...and when it ends by itself", "DONE" in text and not alive(), text[:500])

    section("a variant of an assembly")
    (PROJECT / "assemblies").mkdir()
    (PROJECT / "assemblies" / "pair.py").write_text(
        'P = {"gap": 5}\n'
        'use("parts/bar.py", at=(0, 0, 0), name="One", grounded=True)\n'
        'use("parts/bar.py", at=(0, 10 + P["gap"], 0), name="Two")\n', encoding="utf-8")
    bad, text = client.call("build", design="assemblies/pair.py")
    check("the assembly builds", not bad, text[:600])
    bad, text = client.script("gaps.py", design="assemblies/pair.py", time_limit_s=600)
    got = result_of(text) or []
    check("the gap follows `P` on the copies, and the design keeps its own",
          len(got) == 3 and all(abs(a - b) < 1e-6 for a, b in zip(got, (5, 3, 7.5))), text[:900])
finally:
    client.close()

raise SystemExit(report(min_checks=16))
