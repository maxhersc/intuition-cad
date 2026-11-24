"""MCP over stdio, written against the protocol directly (no `mcp` package).

JSON-RPC 2.0, one message per line: `initialize`, `ping`, `tools/list` and
`tools/call` are all a tool server needs, and the official package would be a
new dependency for about a hundred lines. Shared by condition K's bare-kernel
server (`benchmark/kernel_mcp.py`) and Intuition CAD's own (`athena_mcp.py`).

A subclass supplies `SERVER` (name, version), `tool_list()` (the MCP tool
dicts: name, description, inputSchema) and `call_tool(name, arguments)`, which
returns `(content_blocks, is_error)`, and may override `close()`.

STDOUT BELONGS TO THE PROTOCOL; anything else goes to stderr (`main_stdio`
points fd 1 at stderr before anything can print).
"""

from __future__ import annotations

import json
import os
import sys

PROTOCOL_VERSION = "2025-06-18"


def text_block(text: str) -> dict:
    return {"type": "text", "text": text}


def error_reply(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id,
            "error": {"code": code, "message": message}}


class StdioServer:
    SERVER = {"name": "athena", "version": "1"}
    #: Sent to the client at `initialize` when set (MCP's `instructions`).
    INSTRUCTIONS = ""

    def tool_list(self) -> list[dict]:
        raise NotImplementedError

    def call_tool(self, name: str, arguments: dict) -> tuple[list[dict], bool]:
        raise NotImplementedError

    def tool_error(self, exc: Exception) -> list[dict] | None:
        """Content for an exception a tool raised, or None to use the default."""
        return None

    def close(self) -> None:
        pass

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
                          "serverInfo": self.SERVER}
                if self.INSTRUCTIONS:
                    result["instructions"] = self.INSTRUCTIONS
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.tool_list()}
            elif method == "tools/call":
                name = params.get("name")
                if name not in {t["name"] for t in self.tool_list()}:
                    return error_reply(msg_id, -32602, f"unknown tool {name!r}")
                content, is_error = self.call_tool(name, params.get("arguments") or {})
                result = {"content": content, "isError": is_error}
            else:
                return error_reply(msg_id, -32601, f"method not found: {method}")
        except Exception as exc:   # noqa: BLE001 — a tool error is a reply
            content = self.tool_error(exc) or [
                text_block(f"{type(exc).__name__}: {exc}")]
            result = {"content": content, "isError": True}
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
                    reply = error_reply(None, -32700, "parse error")
                else:
                    reply = (self.handle(message) if isinstance(message, dict)
                             else error_reply(None, -32600, "invalid request"))
                if reply is not None:
                    stdout.write(json.dumps(reply) + "\n")
                    stdout.flush()
        finally:
            self.close()


def main_stdio(server: StdioServer) -> int:
    # Nothing but protocol may reach stdout: point fd 1 at stderr for
    # anything a library prints, and keep a private copy for the replies.
    out = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    server.serve(sys.stdin, out)
    return 0
