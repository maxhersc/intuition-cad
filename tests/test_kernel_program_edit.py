"""`program_edit` through the REAL MCP server and kernel (the product, no arm).

The one agent built every change by sending the whole program again (3.3k
characters a call in exp5, 2026-11-28). `program_edit` changes part of the
program the recipe holds with exact replacements, then runs the whole edited
program as `program` does. What has to stay true:

  * an edit is applied to the program `program` LAST built, and the edited
    program is what the recipe then holds (the next edit starts from it);
  * an `old` that is not there, or is there twice, is refused and nothing runs;
  * an edited program that raises changes nothing, as a program does;
  * with no program yet there is nothing to edit.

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

TMP = Path(tempfile.mkdtemp(prefix="athena-program-edit-"))


class Client:
    def __init__(self, name):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / f"ws-{name}"), "--run-dir", str(TMP / name)],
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

    def tools(self):
        return [t["name"] for t in self.send("tools/list")["result"]["tools"]]

    def call(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        text = "".join(b.get("text", "") for b in result.get("content", []))
        return bool(result.get("isError")), text

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=60)
        except Exception:
            self.proc.kill()


BOX = '''P = {"w": 20, "d": 10}
add_body("Box", Part.makeBox(P["w"], P["d"], 5))
add_body("Peg", Part.makeCylinder(2, 8, V(5, 5, 5)))
'''


c = Client("edit")
try:
    section("the tool is offered, and needs a program first")
    check("program_edit is in the product's tools, beside program",
          {"program", "program_edit"} <= set(c.tools()), c.tools())
    bad, text = c.call("program_edit", edits=[{"old": "x", "new": "y"}])
    check("with no program yet it is refused: build with `program` first",
          bad and "no program yet" in text, text[-200:])

    section("an edit changes part of the program, and the whole program runs")
    bad, text = c.call("program", code=BOX, why="a box and a peg")
    check("the program builds", not bad, text[-300:])
    bad, text = c.call("program_edit", edits=[{"old": '"w": 20', "new": '"w": 30'}],
                       why="wider")
    check("the edit runs", not bad and "Edited 1 place" in text, text[-300:])
    bad, state = c.call("state")
    check("  ...and the box is 30 x 10, measured (the edited program's P)",
          "Box (solid): 1.50 cm³  BB 30.0×10.0×5.0" in state, state[:300])
    bad, text = c.call("program_edit", edits=[{"old": '"d": 10', "new": '"d": 12'},
                                              {"old": "Part.makeCylinder(2,", "new": "Part.makeCylinder(3,"}])
    check("two edits in one call, in order, starting from the EDITED program",
          not bad and "Edited 2 place" in text, text[-300:])
    bad, state = c.call("state")
    check("  ...the width edit is still there and the depth is 12: 30 x 12, measured",
          "BB 30.0×12.0×5.0" in state and "P: w=30, d=12" in text, (state[:300], text[-120:]))

    section("what is refused, and changes nothing")
    bad, before = c.call("state")
    bad, text = c.call("program_edit", edits=[{"old": '"w": 99', "new": '"w": 40'}])
    check("an `old` that is not in the program is refused, and says so",
          bad and "occurs 0 times" in text, text[-300:])
    bad, text = c.call("program_edit", edits=[{"old": "add_body", "new": "add_body"}])
    check("an `old` that occurs twice is refused: include more of the lines round it",
          bad and "occurs 2 times" in text and "more of the lines" in text, text[-300:])
    bad, text = c.call("program_edit", edits=[{"old": 'add_body("Peg"', "new": 'raise ValueError("no"); add_body("Peg"'}])
    check("an edited program that raises FAILS and the design is as it was",
          bad and "design is as it was" in text, text[-300:])
    bad, after = c.call("state")
    check("  ...the state is the same after all three", before == after, (before[:300], after[:300]))
    bad, text = c.call("program_edit", edits=[{"old": '"w": 30', "new": '"w": 25'}])
    check("and the next edit still starts from the last program that BUILT (w is 30 there)",
          not bad, text[-300:])
finally:
    c.close()

raise SystemExit(report(min_checks=12))
