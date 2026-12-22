"""The MCP server answers calls concurrently (ENGINEERING_MCP.md section 6).

Measured 2026-11-29 (`benchmark/research/mcp_probe/`, Claude Code 2.1.332): subagents'
`tools/call`s reach ONE server on the shared connection at the same time, and
the main session's own parallel calls overlap for tools carrying
`readOnlyHint`. `mcp_stdio.StdioServer.serve` used to answer one message at a
time, so one 20 s sweep stalled every other agent. This drives the REAL
`serve` over REAL pipes with a fake slow handler (no kernel, no model) and
holds it to what it promises:

  * calls in different lanes overlap in wall-clock time; calls in one lane do
    not, and run in the order they ARRIVED;
  * `initialize`, `ping` and `tools/list` are answered while a call runs;
  * forty replies written from forty threads never interleave on the line;
  * progress goes out only for a call that sent a token, and rises;
  * a cancel before a call starts means it never runs and gets no reply; a
    cancel of a running call is seen by the tool and its reply is dropped;
  * `CONCURRENT = False` (condition K's server) is the old one-at-a-time loop;
  * input that ends while calls run still gets them answered.
"""
import json
import os
import threading
import time

from _harness import check, report, section

import mcp_stdio
from mcp_stdio import StdioServer, text_block

TOOLS = [{"name": "slow", "description": "sleeps", "inputSchema": {"type": "object"}},
         {"name": "big", "description": "a large answer", "inputSchema": {"type": "object"}},
         {"name": "walker", "description": "reports progress",
          "inputSchema": {"type": "object"}},
         {"name": "boom", "description": "raises", "inputSchema": {"type": "object"}}]


class Fake(StdioServer):
    SERVER = {"name": "fake", "version": "0"}

    def __init__(self):
        self.events = []          # (time, "start"|"end", tag)
        self.cancel_seen = []
        self.cancelled_notes = []
        self.lock = threading.Lock()

    def tool_list(self):
        return TOOLS

    def lane_key(self, name, arguments):
        if arguments.get("free"):
            return None
        return arguments.get("lane", "all")

    def cancelled_call(self, name, arguments, started):
        self.cancelled_notes.append((arguments.get("tag"), started))

    def note(self, kind, tag):
        with self.lock:
            self.events.append((time.monotonic(), kind, tag))

    def call_tool(self, name, arguments):
        tag = arguments.get("tag")
        self.note("start", tag)
        try:
            if name == "boom":
                raise RuntimeError("the tool blew up")
            if name == "big":
                return [text_block("x" * 200_000 + f"|{tag}")], False
            if name == "walker":
                for n in range(3):
                    mcp_stdio.progress(f"step {n}", done=n, total=3)
                return [text_block("walked")], False
            deadline = time.monotonic() + float(arguments.get("seconds", 0.5))
            while time.monotonic() < deadline:
                if mcp_stdio.cancelled():
                    self.cancel_seen.append(tag)
                    return [text_block("stopped")], False
                time.sleep(0.01)
            return [text_block(f"slept {tag}")], False
        finally:
            self.note("end", tag)

    def span(self, tag):
        start = next(t for t, k, g in self.events if k == "start" and g == tag)
        end = next(t for t, k, g in self.events if k == "end" and g == tag)
        return start, end


class Wire:
    """The real `serve` on real pipes, with a reader collecting every line."""

    def __init__(self, server):
        self.server = server
        c2s_r, c2s_w = os.pipe()
        s2c_r, s2c_w = os.pipe()
        self.to_server = os.fdopen(c2s_w, "w", buffering=1)
        self.from_server = os.fdopen(s2c_r, "r")
        self.lines = []
        self.cv = threading.Condition()
        self.n = 0
        self.thread = threading.Thread(
            target=server.serve, args=(os.fdopen(c2s_r, "r"), os.fdopen(s2c_w, "w", buffering=1)),
            daemon=True)
        self.thread.start()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for raw in self.from_server:
            with self.cv:
                self.lines.append(raw)
                self.cv.notify_all()

    def send(self, method, params=None, notify=False):
        message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            self.n += 1
            message["id"] = self.n
        self.to_server.write(json.dumps(message) + "\n")
        return message.get("id")

    def call(self, name, token=None, **arguments):
        params = {"name": name, "arguments": arguments}
        if token is not None:
            params["_meta"] = {"progressToken": token}
        return self.send("tools/call", params)

    def parsed(self):
        out = []
        for line in self.lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def reply(self, msg_id, wait=10.0):
        deadline = time.monotonic() + wait
        with self.cv:
            while time.monotonic() < deadline:
                for message in self.parsed():
                    if message.get("id") == msg_id:
                        return message
                self.cv.wait(0.05)
        return None

    def close(self):
        self.to_server.close()
        self.thread.join(timeout=30)


section("different lanes overlap, one lane does not")
fake = Fake()
wire = Wire(fake)
t0 = time.monotonic()
a = wire.call("slow", tag="a", lane="A", seconds=0.8)
b = wire.call("slow", tag="b", lane="B", seconds=0.8)
ra, rb = wire.reply(a), wire.reply(b)
took = time.monotonic() - t0
check("both calls answered", ra is not None and rb is not None)
check("two 0.8 s calls in different lanes took well under 1.6 s together", took < 1.35, round(took, 2))
(sa, ea), (sb, eb) = fake.span("a"), fake.span("b")
check("their spans overlap in time", sa < eb and sb < ea, (round(sa, 2), round(ea, 2), round(sb, 2), round(eb, 2)))

fake.events.clear()
ids = [wire.call("slow", tag=f"q{n}", lane="Q", seconds=0.2) for n in range(4)]
replies = [wire.reply(i) for i in ids]
check("four calls in ONE lane all answered", all(r is not None for r in replies))
spans = [fake.span(f"q{n}") for n in range(4)]
check("in one lane no call starts before the one before it ended",
      all(spans[n + 1][0] >= spans[n][1] - 0.005 for n in range(3)),
      [(round(s, 2), round(e, 2)) for s, e in spans])
check("  ...and they ran in the order they ARRIVED",
      [tag for _, kind, tag in sorted(fake.events) if kind == "start"] == ["q0", "q1", "q2", "q3"])

fake.events.clear()
f1 = wire.call("slow", tag="f1", free=True, seconds=0.5)
f2 = wire.call("slow", tag="f2", free=True, seconds=0.5)
wire.reply(f1), wire.reply(f2)
(s1, e1), (s2, e2) = fake.span("f1"), fake.span("f2")
check("a call with no lane (`None`) overlaps another", s1 < e2 and s2 < e1)

section("the protocol stays quick while a call runs")
slow = wire.call("slow", tag="long", lane="L", seconds=1.0)
time.sleep(0.15)
started = time.monotonic()
ping = wire.send("ping")
listing = wire.send("tools/list")
init = wire.send("initialize", {"protocolVersion": "2025-06-18"})
r_ping, r_list, r_init = wire.reply(ping, 5), wire.reply(listing, 5), wire.reply(init, 5)
quick = time.monotonic() - started
check("ping, tools/list and initialize are answered while a 1 s call runs", quick < 0.6, round(quick, 2))
check("  ...with the right answers",
      r_ping["result"] == {} and len(r_list["result"]["tools"]) == len(TOOLS)
      and r_init["result"]["serverInfo"]["name"] == "fake")
check("and the long call still finishes", wire.reply(slow)["result"]["content"][0]["text"] == "slept long")

section("an unknown tool and a tool that raises are replies")
bad = wire.reply(wire.send("tools/call", {"name": "nope", "arguments": {}}))
check("an unknown tool is a protocol error at once", bad["error"]["code"] == -32602)
boom = wire.reply(wire.call("boom", tag="boom"))
check("a tool that raises is an isError reply, not a dead server",
      boom["result"]["isError"] is True and "blew up" in boom["result"]["content"][0]["text"])
check("  ...and the server still answers", wire.reply(wire.send("ping"))["result"] == {})

section("replies written from many threads never interleave")
fake.events.clear()
many = [wire.call("big", tag=f"t{n}", free=True) for n in range(40)]
got = [wire.reply(i, 30) for i in many]
check("forty 200 KB replies all arrived", all(r is not None for r in got))
every = []
whole = True
for raw in wire.lines:
    try:
        every.append(json.loads(raw))
    except ValueError:
        whole = False
check("every line the server wrote is one whole JSON message", whole)
check("each reply carries ITS OWN tag",
      all(r["result"]["content"][0]["text"].endswith(f"|t{n}") for n, r in enumerate(got)))

section("progress")
first = len(wire.lines)
token_call = wire.call("walker", token="tok-1", tag="w1", lane="W")
wire.reply(token_call)
notes = [m for m in wire.parsed()[first:] if m.get("method") == "notifications/progress"]
check("a call with a token gets progress notifications for that token",
      len(notes) == 3 and all(m["params"]["progressToken"] == "tok-1" for m in notes), notes)
values = [m["params"]["progress"] for m in notes]
check("  ...and `progress` only rises", values == sorted(values) and len(set(values)) == 3, values)
check("  ...with the step's message and total",
      notes[0]["params"]["message"] == "step 0" and notes[1]["params"]["total"] == 3.0, notes[1])
first = len(wire.lines)
wire.reply(wire.call("walker", tag="w2", lane="W"))
check("a call WITHOUT a token gets none",
      not [m for m in wire.parsed()[first:] if m.get("method") == "notifications/progress"])
check("progress outside any call is a quiet False", mcp_stdio.progress("x") is False)

section("cancel")
fake.events.clear()
holder = wire.call("slow", tag="holder", lane="C", seconds=0.8)
queued = wire.call("slow", tag="queued", lane="C", seconds=0.2)
time.sleep(0.1)
wire.send("notifications/cancelled", {"requestId": queued}, notify=True)
check("the holder finishes", wire.reply(holder)["result"]["content"][0]["text"] == "slept holder")
time.sleep(0.5)
check("a call cancelled before it started never ran",
      not any(tag == "queued" for _, _, tag in fake.events), fake.events)
check("  ...and got no reply", wire.reply(queued, 0.3) is None)
check("  ...and the server was told it had not started", ("queued", False) in fake.cancelled_notes,
      fake.cancelled_notes)
running = wire.call("slow", tag="running", lane="R", seconds=5.0)
time.sleep(0.2)
began = time.monotonic()
wire.send("notifications/cancelled", {"requestId": running}, notify=True)
time.sleep(0.4)
check("a running call SEES the cancel and stops (long before its 5 s)",
      "running" in fake.cancel_seen and time.monotonic() - began < 2.0, fake.cancel_seen)
check("  ...and its reply was dropped", wire.reply(running, 0.3) is None)
check("  ...and the server was told it had started", ("running", True) in fake.cancelled_notes,
      fake.cancelled_notes)
check("the lane is free again after a cancel",
      wire.reply(wire.call("slow", tag="after", lane="R", seconds=0.05))["result"]["content"][0]["text"] == "slept after")
check("a cancel for a request nobody knows is ignored",
      wire.reply((wire.send("notifications/cancelled", {"requestId": 9999}, notify=True),
                  wire.send("ping"))[1])["result"] == {})

section("input that ends while a call runs")
fake.events.clear()
tail = wire.call("slow", tag="tail", lane="T", seconds=0.6)
wire.to_server.close()
answer = wire.reply(tail, 10)
check("the call in flight at the end of the input is still answered",
      answer is not None and answer["result"]["content"][0]["text"] == "slept tail", answer)
wire.thread.join(timeout=15)
check("  ...and then serve returns", not wire.thread.is_alive())

section("CONCURRENT = False is the old loop (condition K's server)")


class Serial(Fake):
    CONCURRENT = False


serial = Serial()
sw = Wire(serial)
t0 = time.monotonic()
x = sw.call("slow", tag="x", lane="A", seconds=0.4)
y = sw.call("slow", tag="y", lane="B", seconds=0.4)
sw.reply(x), sw.reply(y)
took = time.monotonic() - t0
(sx, ex), (sy, ey) = serial.span("x"), serial.span("y")
check("two calls in different lanes do NOT overlap", sy >= ex - 0.005 and took >= 0.75, round(took, 2))
check("  ...and the replies came in order",
      [m["id"] for m in sw.parsed()] == [x, y], [m["id"] for m in sw.parsed()])
sw.close()

source = open(os.path.join(os.path.dirname(__file__), "..", "benchmark", "kernel_mcp.py"),
              encoding="utf-8").read()
check("condition K's server keeps its handlers one at a time",
      "CONCURRENT = False" in source)

raise SystemExit(report(min_checks=35))
