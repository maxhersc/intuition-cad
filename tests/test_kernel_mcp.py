"""Condition K's MCP server, driven over stdio against the real kernel.

`benchmark/kernel_mcp.py` is the bare CAD the benchmark compares Intuition CAD's
tools with (`FRONTIER.md` §4.3), so two things matter and both are checked
here by speaking MCP to it as a client would: it answers the protocol, and it
is bare. A script cannot reach Intuition CAD's operations, and `state` carries none
of the analysis the kernel computes for Intuition CAD's checks. If either leaked,
B against K would stop measuring Intuition CAD's tools.

SKIPS when no kernel is installed, which is a result and not a failure.
"""
import base64
import json
import subprocess
import sys

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

proc = subprocess.Popen([sys.executable, "-m", "benchmark.kernel_mcp"],
                        cwd=str(ROOT), stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True)
raw_lines = []
_next = [0]


def send(method, params=None, notify=False):
    message = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    if not notify:
        _next[0] += 1
        message["id"] = _next[0]
    proc.stdin.write(json.dumps(message) + "\n")
    proc.stdin.flush()
    if notify:
        return None
    line = proc.stdout.readline()
    raw_lines.append(line)
    return json.loads(line)


def call(name, **arguments):
    return send("tools/call", {"name": name, "arguments": arguments})["result"]


def text(result):
    return "\n".join(c.get("text", "") for c in result["content"])


try:
    section("It speaks MCP")
    init = send("initialize", {"protocolVersion": "2025-06-18",
                               "capabilities": {},
                               "clientInfo": {"name": "test", "version": "0"}})
    check("initialize names the server", init["result"]["serverInfo"]["name"]
          == "athena-bare-kernel", init)
    check("  ...offers tools", "tools" in init["result"]["capabilities"])
    check("  ...and agrees the client's protocol version",
          init["result"]["protocolVersion"] == "2025-06-18")
    send("notifications/initialized", notify=True)
    check("ping answers", send("ping")["result"] == {})
    tools = send("tools/list")["result"]["tools"]
    check("exactly three tools: script, state and render",
          sorted(t["name"] for t in tools) == ["render", "script", "state"],
          [t["name"] for t in tools])
    check("each has an input schema",
          all(t["inputSchema"]["type"] == "object" for t in tools))
    check("an unknown tool is a protocol error",
          send("tools/call", {"name": "rewind", "arguments": {}})["error"]["code"]
          == -32602)
    check("an unknown method is a protocol error",
          send("resources/list")["error"]["code"] == -32601)

    section("It builds")
    empty = json.loads(text(call("state")))
    check("a new design has no bodies", empty == {"bodies": []}, empty)
    made = call("script", code="add_body('Box', Part.makeBox(10, 20, 30))\n"
                               "print(body('Box').Volume)")
    check("a script that adds a body succeeds", made["isError"] is False,
          text(made))
    check("  ...and its print comes back", "6000.0" in text(made), text(made))
    state = json.loads(text(call("state")))
    box = state["bodies"][0] if state["bodies"] else {}
    check("state reports the body", box.get("name") == "Box"
          and box.get("volume_cm3") == 6.0, state)
    check("  ...with its size", box.get("bounding_box_mm", {}).get("max")
          == [10.0, 20.0, 30.0], box)
    bad = call("script", code="set_body('Box', Part.makeBox(1, 1, 1))\n"
                              "raise RuntimeError('stop')")
    check("a script that raises is reported as an error",
          bad["isError"] is True and "stop" in text(bad), text(bad))
    after = json.loads(text(call("state")))
    check("  ...and changed nothing", after["bodies"][0]["volume_cm3"] == 6.0,
          after)
    picture = call("render")
    image = picture["content"][0]
    check("render returns a PNG image",
          image.get("type") == "image" and image.get("mimeType") == "image/png"
          and base64.b64decode(image["data"])[:8] == b"\x89PNG\r\n\x1a\n",
          {k: v for k, v in image.items() if k != "data"})

    section("It is bare")
    for name in ("ops", "assembly", "helpers", "model", "bbox", "pick_edges"):
        reached = call("script", code=f"print({name})")
        check(f"a script cannot reach {name}",
              reached["isError"] is True and "NameError" in text(reached),
              text(reached)[:200])
    check("state carries only the plain body fields",
          set(box) == {"name", "volume_cm3", "bounding_box_mm", "is_solid",
                       "face_count", "edge_count"}, sorted(box))
    check("  ...and nothing else at the top", set(state) == {"bodies"},
          sorted(state))
    check("every line on stdout is a protocol message",
          all(json.loads(line).get("jsonrpc") == "2.0" for line in raw_lines))
finally:
    proc.stdin.close()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()

check("closing stdin stops the server", proc.returncode is not None)

raise SystemExit(report(min_checks=25))
