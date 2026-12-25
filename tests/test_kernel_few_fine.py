"""Many rough answers corrected by a few fine ones (docs/sim/script.md, "Few fine runs"), through
the REAL MCP server and kernel: the example `docs/sim/scripts/few_fine.py` and the table link
beside it.

What has to stay true:

  * where the rough answer is wrong in a smooth way the corrected table is close to solving every
    design finely, and far closer than the rough one;
  * the miss it says is of the order of the real one, and where the rough answer is no help it says
    a large one;
  * what was solved is picked up from `keep` after a stop, with what was unsound about it;
  * on the box flow solver, coarse cells corrected by a few fine runs beat the coarse ones;
  * a `coupled` code link reads the table without solving anything again.

SKIPS when no kernel is installed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-fewfine-"))
PROJECT = TMP / "project"
(PROJECT / "scripts").mkdir(parents=True)
(PROJECT / "parts").mkdir()
for name in ("few_fine.py", "table_link.py"):
    shutil.copy(ROOT / "docs" / "sim" / "scripts" / name, PROJECT / "scripts")
(PROJECT / "parts" / "block.py").write_text('''P = {"L": 30, "H": 30}
add_body("Block", Part.makeBox(P["L"], 10, P["H"], V(100, 0, 100 - P["H"] / 2)))
''', encoding="utf-8")
# the example as it stands, asked of functions with a known error in place of a query
(PROJECT / "scripts" / "made_up.py").write_text('''
import numpy as np
def truth(v):
    a, b = v["a"], v["b"]
    return 2 + np.sin(2 * a + 1.5 * b) + 0.5 * (a * a + b * b)
ROUGH = {"smooth": lambda v: truth(v) * (1.15 + 0.1 * v["a"]) - 0.2 * v["b"],
         "unrelated": lambda v: 2 + float(np.cos(9 * (v["a"] + v["b"])))}
def variant(values):
    class Copy:
        def query(self, name, level):
            y = truth(values) if level else ROUGH[args["rough_is"]](values)
            return {"measured": True, "y": float(y), "settled": not (values["a"] == 0 and level == 1)}
    return Copy()
line = list(np.linspace(0, 1, 6))
inner = {"vary": {"a": line, "b": line}, "query": "made up", "answer": ["y"], "rough": {"level": 0},
         "fine": {"level": 1}, **args}
scope = {"args": inner, "variant": variant, "log": log, "time_left": time_left, "seed": seed}
exec(compile(open("few_fine.py").read(), "few_fine.py", "exec"), scope)
result = {k: v for k, v in scope["result"].items() if k != "table"}
''', encoding="utf-8")


class Client:
    def __init__(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF", "AI_CAD_DYN_PYTHON")}
        env.update(OMP_NUM_THREADS="1")
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve", "--workspace", str(TMP / "ws")],
            cwd=str(PROJECT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "t", "version": "0"}})

    def send(self, method, params=None):
        self.n += 1
        message = {"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()
        while True:
            got = json.loads(self.proc.stdout.readline())
            if got.get("id") == self.n:
                return got

    def run(self, **given):
        """(the `run_code` answer's numbers, its whole text)"""
        reply = self.send("tools/call", {"name": "run_code", "arguments": given})
        if "error" in reply:
            return {}, reply["error"]["message"]
        text = "".join(b.get("text", "") for b in reply["result"].get("content", []))
        numbers = text.split("\nNumbers: ", 1)
        return (json.JSONDecoder().raw_decode(numbers[1])[0] if len(numbers) > 1 else {}), text

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=60)
        except Exception:
            self.proc.kill()


client = Client()
try:
    section("made-up functions: a smooth error, one that is no help, and a stop")
    got, text = client.run(file="scripts/made_up.py", args={"rough_is": "smooth", "fine_most": 10,
                                                            "check": True, "keep": "made.jsonl"})
    r = got.get("result") or {}
    c = r.get("check") or {}
    check("10 of 36 solved finely, the rest corrected within 4 %", r.get("fine_runs") == 10
          and c["corrected"]["worst"] < 0.04, text[:1500])
    check("the rough answers were far worse", c.get("rough_uncorrected", {}).get("worst", 0)
          > 5 * c.get("corrected", {}).get("worst", 1), c)
    said = r.get("miss_share") or {}
    check("the miss it says is of the order of the real one", c.get("corrected", {}).get("worst", 9)
          < 3 * said.get("worst", 0) and said.get("worst", 9) < 3 * c["corrected"]["worst"], (said, c))
    check("an unsettled answer is named", r.get("doubtful_count", 0) >= 1
          and r["doubtful_answers"][0]["why"] == ["had not settled"], r.get("doubtful_answers"))
    with (PROJECT / "scripts" / "made.jsonl").open("a") as f:
        f.write('["half a li')
    got, text = client.run(file="scripts/made_up.py", args={"rough_is": "smooth", "fine_most": 10,
                                                            "check": True, "keep": "made.jsonl"})
    again = got.get("result") or {}
    check("run again, nothing is solved again, and the unsettled one is still named",
          again.get("seconds", {}).get("rough", {}).get("runs") == 0
          and again["seconds"]["fine"]["runs"] == 0 and again.get("check") == c
          and again.get("doubtful_count") == r.get("doubtful_count"), (again, text[:800]))
    got, text = client.run(file="scripts/made_up.py", args={"rough_is": "unrelated", "fine_most": 10})
    said = (got.get("result") or {}).get("miss_share") or {}
    check("a rough answer that is no help gives a large miss", said.get("worst", 0) > 0.2
          and got["result"]["correction"].startswith("alone"), got.get("result"))

    section("the drag of a block: 5 mm cells corrected by 2.5 mm ones")
    flow = {"bodies": ["Block"], "domain": {"box": [[0, 0, 0], [340, 10, 200]]}, "inlet_c": 20,
            "source": "test", "fans": [{"side": "min x", "flow_m3_h": 2.0 * 0.01 * 0.2 * 3600}],
            "openings": [{"side": "max x"}], "converge": False, "time_limit_s": 300,
            "sides": {s: "symmetry" for s in ("min y", "max y", "min z", "max z")}}
    study = {"vary": {"L": [20, 40, 60], "H": [20, 30, 40, 50]}, "query": "flow",
             "answer": ["bodies", 0, "force_n", 0], "common": flow, "rough": {"cell_mm": [5, 10, 5]},
             "fine": {"cell_mm": [2.5, 10, 2.5]}, "keep": "drag.jsonl", "keep_for": ["../parts/block.py"]}
    got, text = client.run(design="parts/block.py", file="scripts/few_fine.py", time_limit_s=600,
                           args={**study, "plan": True})
    plan = got.get("result") or {}
    check("`plan` says the time first", plan.get("expected_s", 0) > 0 and plan.get("designs") == 12, text[:800])
    got, text = client.run(design="parts/block.py", file="scripts/few_fine.py", time_limit_s=600,
                           args={**study, "fine_most": 7, "check": True})
    r = got.get("result") or {}
    c = r.get("check") or {}
    check("7 of 12 solved finely, the other 5 within 3 % of solving them", r.get("fine_runs") == 7
          and c.get("designs_not_solved_finely_before") == 5 and c["corrected"]["worst"] < 0.03, text[:1500])
    check("the coarse cells alone miss more", c.get("rough_uncorrected", {}).get("worst", 0)
          > 2 * c.get("corrected", {}).get("worst", 1), c)

    section("the table read by a `coupled` code link")
    table = r.get("table") or []
    link = {"drag": {"file": "scripts/table_link.py", "values": {"x": "=20 + 4*t", "y": 30},
                     "state": {"rows": table}}}
    got, text = client.run(design="parts/block.py", query="coupled", args={
        "duration_s": 10, "step_s": 0.5, "code": link, "states": {"s": {"start": 0, "rate": 1}},
        "limits": [{"of": "drag.outside", "max": 0}]})
    signal = (got.get("signals") or {}).get("drag.value") or {}
    ends = {row[0]: row[2] for row in table if row[1] == 30}
    check("it starts and ends on the table's own values", got.get("ok") is True
          and abs(signal.get("start", 0) / ends.get(20, 1) - 1) < 1e-4
          and abs(signal.get("end", 0) / ends.get(60, 1) - 1) < 1e-4, (signal, ends, text[:600]))
finally:
    client.close()
    shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=10))
