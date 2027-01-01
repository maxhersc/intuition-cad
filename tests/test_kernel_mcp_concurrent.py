"""The real MCP server, answering concurrently, against the REAL kernel.

ENGINEERING_MCP.md section 6. One kernel process runs one request at a time,
so a server that answers two subagents at once needs a kernel per design; this
starts `athena_mcp.py` as Claude Code does (a process, stdio), sends calls
WITHOUT waiting for the replies, and holds it to:

  * two designs built at the same moment overlap in wall-clock time, each in
    a kernel process of its own;
  * calls on ONE design run in the order they arrived (a `state` sent right
    behind a long `program` sees the program);
  * every tool carries an explicit annotation, and the ones marked read-only
    leave the design exactly as they found it (the state, the recipe);
  * `progress` reaches a client that sent a token; a cancelled `program`
    sends no reply, does not stop the kernel (the part IS built) and the next
    answer on that design says so;
  * `done` over MCP reports a failing item and ends the run; it does not refuse.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

import ledger  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-mcp-concurrent-"))
PROJECT = TMP / "project"
PROJECT.mkdir()
WORKSPACE = TMP / "ws"


def heavy(n, name="Plate"):
    """A plate with n x n holes cut one by one: about 5 s at n = 14 with its picture and state."""
    return f'''
P = {{"n": {n}}}
b = Part.makeBox(200, 200, 20)
for i in range(P["n"]):
    for j in range(P["n"]):
        b = b.cut(Part.makeCylinder(2, 30, V(10 + i * 10, 10 + j * 10, -5)))
add_body("{name}", b)
'''


SMALL = '''
P = {"l": 20, "w": 20, "h": 5}
add_body("Block", Part.makeBox(P["l"], P["w"], P["h"]))
'''


class Client:
    """The server as a subprocess, with calls in flight at the same time."""

    def __init__(self, *flags, cwd=PROJECT):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF",
                            "AI_CAD_KERNEL_POOL")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(WORKSPACE), "--tools", "all", *flags], cwd=str(cwd),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.replies, self.notes, self.arrived = {}, [], {}
        self.cv = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "test", "version": "0"}})

    def _read(self):
        for line in self.proc.stdout:
            message = json.loads(line)
            with self.cv:
                if "id" in message:
                    self.replies[message["id"]] = message
                    self.arrived[message["id"]] = time.monotonic()
                else:
                    self.notes.append(message)
                self.cv.notify_all()

    def send(self, method, params=None, notify=False):
        message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            self.n += 1
            message["id"] = self.n
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()
        return message.get("id")

    def start(self, tool, token=None, **arguments):
        params = {"name": tool, "arguments": arguments}
        if token is not None:
            params["_meta"] = {"progressToken": token}
        return self.send("tools/call", params)

    def wait(self, msg_id, seconds=120):
        deadline = time.monotonic() + seconds
        with self.cv:
            while msg_id not in self.replies and time.monotonic() < deadline:
                self.cv.wait(0.1)
            return self.replies.get(msg_id)

    def rpc(self, method, params=None):
        return self.wait(self.send(method, params))

    @staticmethod
    def text(reply):
        if reply is None:
            return None
        if "error" in reply:
            return reply["error"]["message"]
        return "\n".join(c.get("text", "") for c in reply["result"]["content"])

    def call(self, tool, **arguments):
        reply = self.wait(self.start(tool, **arguments))
        if reply is None or "error" in reply:
            return True, self.text(reply)
        return reply["result"]["isError"], self.text(reply)

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


c = Client()
try:
    section("every tool says whether it only reads")
    tools = c.rpc("tools/list")["result"]["tools"]
    check("every listed tool carries an explicit readOnlyHint",
          all(isinstance(t.get("annotations", {}).get("readOnlyHint"), bool) for t in tools),
          [t["name"] for t in tools if "readOnlyHint" not in t.get("annotations", {})])
    ro = {t["name"] for t in tools if t["annotations"]["readOnlyHint"]}
    check("the reads are marked read-only",
          {"state", "measure", "simulate", "render", "part", "catalog",
           "recipe", "search", "fetch", "facts", "bom"} <= ro and "check" not in ro, sorted(ro))
    check("the builders are not", not ({"program", "program_edit", "rewind", "undo",
                                         "accept", "done", "photo"} & ro))

    # The two together, against one alone: one after the other reads 2. GitHub's
    # shared Windows runners overlap less (1.56 and 1.60 in the release runs of
    # 2026-12-31), so the limit is looser there.
    OVERLAP = 1.75 if sys.platform == "win32" else 1.55
    section("two designs built at the same moment run in two kernels, at once")
    # Warm both sessions (each starts its own kernel) so the timing is the
    # work and not the process start.
    for name in ("a", "b"):
        bad, text = c.call("program", session=name, code=SMALL, why="warm up")
        check(f"session {name} builds a small block", not bad and "Block" in text, text[:200])
    t0 = time.monotonic()
    bad, text = c.call("program", session="a", code=heavy(14, "PlateA"), why="alone")
    alone = time.monotonic() - t0
    check("a heavy program alone builds", not bad and "PlateA" in text, text[:200])
    check("  ...and takes a measurable time (so overlap can show)", alone > 1.2, round(alone, 2))
    t0 = time.monotonic()
    ia = c.start("program", session="a", code=heavy(14, "PlateA"), why="together")
    ib = c.start("program", session="b", code=heavy(14, "PlateB"), why="together")
    ra, rb = c.wait(ia), c.wait(ib)
    both = time.monotonic() - t0
    check("both heavy programs built",
          ra and rb and not ra["result"]["isError"] and not rb["result"]["isError"],
          (c.text(ra) or "")[:150])
    check(f"together they took {both:.1f} s: well under the {2 * alone:.1f} s two in a row would",
          both < OVERLAP * alone, (round(both, 2), round(alone, 2)))
    check("each design has its own part",
          "PlateA" in c.call("state", session="a")[1] and "PlateB" in c.call("state", session="b")[1]
          and "PlateB" not in c.call("state", session="a")[1])
    pool = sorted(WORKSPACE.glob("mcp-kernels/*/k*"))
    check("the server made a kernel process folder for each design (k0, k1)",
          [p.name for p in pool][:2] == ["k0", "k1"], [str(p) for p in pool])

    section("calls on ONE design run in the order they arrived")
    started = time.monotonic()
    i_prog = c.start("program", session="seq", code=heavy(14, "Seq"), why="long")
    i_state = c.start("state", session="seq")            # sent behind it, not waited for
    i_ping = c.send("ping")
    r_state = c.wait(i_state)
    r_prog = c.wait(i_prog)
    check("the state sent behind a long program saw the program's part",
          "Seq" in c.text(r_state), c.text(r_state)[:200])
    check("  ...and its reply arrived after the program's",
          c.arrived[i_state] >= c.arrived[i_prog], (c.arrived[i_state], c.arrived[i_prog]))
    check("a ping sent behind them was answered at once (before the program ended)",
          c.arrived[i_ping] < c.arrived[i_prog], (c.arrived[i_ping], c.arrived[i_prog]))
    i1 = c.start("program", session="seq", code=heavy(14, "First"), why="one")
    i2 = c.start("program", session="seq", code=SMALL, why="two")
    c.wait(i1), c.wait(i2)
    bad, text = c.call("state", session="seq")
    check("two programs on one design: the second, sent second, is what stands",
          "Block" in text and "First" not in text, text[:200])

    section("read-only tools leave the design as they found it")
    c.call("program", session="ro", code=SMALL, why="the part")
    bad, text = c.call("accept", session="ro", items=[
        {"id": "size", "says": "20 mm long", "kind": "size", "axis": "longest",
         "mm": 20, "tol_mm": 0.5}])
    check("an acceptance item is declared", not bad, text)

    def fingerprint():
        return (c.call("state", session="ro")[1], c.call("recipe", session="ro")[1])

    before = fingerprint()
    calls = [("state", {}), ("recipe", {}), ("catalog", {}), ("part", {"query": "M3 hex nut"}),
             ("measure", {"query": "distance", "args": {"a": "Block", "b": [100, 0, 0]}}),
             ("simulate", {"query": "mass", "args": {}}), ("render", {}), ("check", {})]
    for tool, args in calls:
        # `check` is not read-only over MCP (with a `scope` it builds and writes a
        # table), but with none it still leaves the design as it found it
        assert tool in ro or tool == "check", tool
        bad, text = c.call(tool, session="ro", **args)
        check(f"{tool} answers", not bad, text[:160])
        check("  ...and leaves the state and recipe as they were", fingerprint() == before)

    section("progress reaches a client that asked, and only that one")
    token = "check-1"
    reply = c.wait(c.start("check", token=token, session="ro"))
    mine = [n for n in c.notes if n["method"] == "notifications/progress"
            and n["params"]["progressToken"] == token]
    check("`check` sent progress for its token", len(mine) >= 1, c.notes[-3:])
    check("  ...naming the acceptance item", any("item" in n["params"].get("message", "") for n in mine),
          [n["params"].get("message") for n in mine])
    seen = len(c.notes)
    c.call("check", session="ro")
    check("a call with no token sent none", len(c.notes) == seen)
    c.wait(c.start("program", token="beat-1", session="hb", code=heavy(14, "Beat"), why="long"))
    beats = [n for n in c.notes if n["method"] == "notifications/progress"
             and n["params"]["progressToken"] == "beat-1"]
    check("a call that waits on the kernel sends a heartbeat naming the wait",
          len(beats) >= 1 and "waiting on the CAD kernel" in beats[0]["params"]["message"],
          [b["params"] for b in beats])

    section("a cancelled program: no reply, the kernel still finishes it, and the next answer says so")
    c.call("program", session="cx", code=SMALL, why="the block")
    victim = c.start("program", session="cx", code=heavy(14, "Cancelled"), why="long")
    time.sleep(0.8)
    c.send("notifications/cancelled", {"requestId": victim, "reason": "test"}, notify=True)
    time.sleep(0.5)
    check("the cancelled call has no reply", c.replies.get(victim) is None)
    bad, text = c.call("state", session="cx")
    check("the next answer on that design says a call was cancelled mid-kernel",
          "cancelled while the kernel was running it" in text, text[:300])
    check("  ...and the kernel DID finish it (the part is there: cancel does not undo)",
          "Cancelled" in text, text[:300])
    bad, text = c.call("state", session="cx")
    check("the note is said once", "cancelled while" not in text, text[:200])

    section("done over MCP reports and ends; it never refuses")
    c.call("program", session="dn", code=SMALL, why="a 20 mm block")
    c.call("accept", session="dn", items=[
        {"id": "size", "says": "60 mm long", "kind": "size", "axis": "longest",
         "mm": 60, "tol_mm": 0.5}])
    bad, text = c.call("done", session="dn", summary="A small block.")
    check("done with a failing item is NOT an error and ends the run",
          not bad and "Run ended." in text, text[:300])
    check("  ...and names the failing item and its number",
          "1 measured item(s) fail: size" in text and "FAIL" in text.upper(), text[:500])
    check("  ...and does not say REFUSED", "REFUSED" not in text)
    bad, text = c.call("program", session="dn2", code=SMALL, why="no list")
    bad, text = c.call("done", session="dn2", summary="Built, no list declared.")
    check("done with no acceptance list ends too, and says nothing was measured",
          not bad and "Run ended." in text and "nothing was measured" in text, text[:300])
finally:
    c.close()

section("the ledger recorded the run that failed an item as not done")
rows = ledger.read(WORKSPACE / "run" / "self_correction_logs")
ended = [r.ended for r in rows]
check("one row says not done (an item was not met)",
      any(e.startswith("not done") and "not met" in e for e in ended), ended)
check("the kernels' folders are gone with the server",
      not list(WORKSPACE.glob("mcp-kernels/*/k*")), list(WORKSPACE.glob("mcp-kernels/*/*")))

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=40))
