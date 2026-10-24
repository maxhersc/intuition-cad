"""Condition K's MCP server: a bare CAD kernel and nothing of Athena's.

    python -m benchmark.kernel_mcp          # speaks MCP on stdin/stdout

`FRONTIER.md` §4.3: condition K is the same model as B with only `script`,
`state` and `render` on Athena's kernel, so that B against K measures
Athena's tools and nothing else. The kernel is the same headless FreeCAD the
pipeline drives, through `kernel_client`; everything Athena puts on top of it
is left out on purpose:

  * scripts run with `bare: true`, so they see FreeCAD's `App` and `Part`,
    `math`, and the four calls that put a shape in the design. Not `ops`,
    `assembly` or `helpers`, which are the action catalog's kernel half;
  * `state` passes on a fixed subset of the kernel's state: each body's name,
    volume, bounding box, whether it is a valid solid, and its face and edge
    counts. Not the analysis the kernel computes for Athena's checks
    (overhangs, tangent edges, footprints, openings), which a bare CAD would
    not give;
  * no catalog, no design checks, no parts, no rewind, no prompts.

The protocol is written here directly (JSON-RPC 2.0, one message per line,
MCP's stdio transport) rather than with the `mcp` package: three tools need
about a hundred lines of it, and the package would be a new dependency.
STDOUT BELONGS TO THE PROTOCOL; anything else goes to stderr.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import kernel_client  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
SERVER = {"name": "athena-bare-kernel", "version": "1"}

#: The body fields `state` passes on. Everything else the kernel reports is
#: Athena's analysis, and K must not have it.
BODY_FIELDS = ("name", "volume_cm3", "bounding_box_mm", "is_solid",
               "face_count", "edge_count")

TOOLS = [
    {"name": "script",
     "description": (
         "Run Python in a headless FreeCAD 1.1 CAD kernel. Units are mm. "
         "Available without importing: App (FreeCAD), Part, math, and "
         "add_body(name, shape), set_body(name, shape), body(name) -> shape, "
         "remove_body(name), which keep the design's named solids. Print to "
         "report values. A script that raises changes nothing."),
     "inputSchema": {"type": "object",
                     "properties": {"code": {"type": "string",
                                             "description": "Python source"}},
                     "required": ["code"]}},
    {"name": "state",
     "description": ("The design's bodies: name, volume, bounding box, "
                     "whether each is a valid solid, face and edge counts."),
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "render",
     "description": "A shaded isometric picture of the design, as a PNG.",
     "inputSchema": {"type": "object", "properties": {}}},
]


class Server:
    def __init__(self, kernel: kernel_client.Kernel | None = None):
        self.tmp = Path(tempfile.mkdtemp(prefix="athena-bare-kernel-"))
        self.kernel = kernel or kernel_client.Kernel(
            autosave=self.tmp / "design.FCStd",
            log_path=self.tmp / "kernel.log",
            # Its own settings, so condition K shares nothing with the
            # kernel the pipeline uses, or with a FreeCAD the user has.
            home=self.tmp / "home")
        self.started = False

    def _ensure(self):
        if not self.started:
            self.kernel.start()
            self.kernel.request("new_document", label="Design")
            self.started = True

    # ── tools ───────────────────────────────────────────────────────────────

    def _bodies(self, state: dict) -> list[dict]:
        return [{k: b.get(k) for k in BODY_FIELDS}
                for b in (state or {}).get("bodies") or []]

    def tool_script(self, args: dict) -> tuple[list[dict], bool]:
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            return [_text("script needs 'code', the Python to run")], True
        self._ensure()
        reply = self.kernel.request("execute_script", script=code, bare=True,
                                    timeout=300)
        ok = reply.get("status") == "success"
        lines = ["ok" if ok else "failed: nothing was changed"]
        if reply.get("stdout"):
            lines.append("stdout:\n" + reply["stdout"].rstrip())
        if reply.get("error"):
            lines.append("error:\n" + str(reply["error"]).rstrip())
        lines.append("bodies: " + json.dumps(self._bodies(reply.get("state"))))
        return [_text("\n".join(lines))], not ok

    def tool_state(self, args: dict) -> tuple[list[dict], bool]:
        self._ensure()
        reply = self.kernel.request("get_state")
        return [_text(json.dumps({"bodies": self._bodies(reply.get("state"))},
                                 indent=1))], False

    def tool_render(self, args: dict) -> tuple[list[dict], bool]:
        self._ensure()
        path = self.tmp / "iso.png"
        if path.exists():
            path.unlink()
        reply = self.kernel.request("render", render={"iso": str(path)},
                                    timeout=120)
        if not path.exists():
            why = reply.get("error") or "the design is empty"
            return [_text(f"no picture: {why}")], True
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return [{"type": "image", "data": data, "mimeType": "image/png"}], False

    # ── protocol ────────────────────────────────────────────────────────────

    def handle(self, message: dict) -> dict | None:
        """One JSON-RPC message in, its reply out (None for a notification)."""
        method = message.get("method")
        msg_id = message.get("id")
        if msg_id is None:                     # a notification: no reply
            return None
        params = message.get("params") or {}
        try:
            if method == "initialize":
                version = params.get("protocolVersion") or PROTOCOL_VERSION
                result = {"protocolVersion": version,
                          "capabilities": {"tools": {}},
                          "serverInfo": SERVER}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                name = params.get("name")
                tool = getattr(self, f"tool_{name}", None)
                if name not in {t["name"] for t in TOOLS} or tool is None:
                    return _error(msg_id, -32602, f"unknown tool {name!r}")
                content, is_error = tool(params.get("arguments") or {})
                result = {"content": content, "isError": is_error}
            else:
                return _error(msg_id, -32601, f"method not found: {method}")
        except kernel_client.KernelError as exc:
            result = {"content": [_text(f"the kernel is not available: {exc}")],
                      "isError": True}
        except Exception as exc:   # noqa: BLE001 — a tool error is a reply
            result = {"content": [_text(f"{type(exc).__name__}: {exc}")],
                      "isError": True}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def serve(self, stdin=None, stdout=None) -> None:
        stdin = stdin or sys.stdin
        stdout = stdout or sys.stdout
        try:
            for line in stdin:
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    reply = _error(None, -32700, "parse error")
                else:
                    reply = (self.handle(message) if isinstance(message, dict)
                             else _error(None, -32600, "invalid request"))
                if reply is not None:
                    stdout.write(json.dumps(reply) + "\n")
                    stdout.flush()
        finally:
            self.kernel.stop()


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


def _error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id,
            "error": {"code": code, "message": message}}


def main() -> int:
    # Nothing but protocol may reach stdout: point fd 1 at stderr for
    # anything a library prints, and keep a private copy for the replies.
    out = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    Server().serve(sys.stdin, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
