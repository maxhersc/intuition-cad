"""Condition K's MCP server: a bare CAD kernel and nothing of Intuition CAD's.

    python -m benchmark.kernel_mcp          # speaks MCP on stdin/stdout

`FRONTIER.md` §4.3: condition K is the same model as B with only `script`,
`state` and `render` on Intuition CAD's kernel, so that B against K measures
Intuition CAD's tools and nothing else. The kernel is the same headless FreeCAD the
pipeline drives, through `kernel_client`; everything Intuition CAD puts on top of it
is left out on purpose:

  * scripts run with `bare: true`, so they see FreeCAD's `App` and `Part`,
    `math`, and the four calls that put a shape in the design. Not `ops`,
    `assembly` or `helpers`, which are the action catalog's kernel half. A
    bare script is fenced like any other (`kernel/athena_kernel/sandbox.py`):
    it can import `math`, `cmath`, `itertools`, `functools`, `collections`,
    `json`, FreeCAD and Part, and nothing that touches files or runs programs;
  * `state` passes on a fixed subset of the kernel's state: each body's name,
    volume, bounding box, whether it is a valid solid, and its face and edge
    counts. Not the analysis the kernel computes for Intuition CAD's checks
    (overhangs, tangent edges, footprints, openings), which a bare CAD would
    not give;
  * no catalog, no design checks, no parts, no rewind, no prompts.

The protocol is `mcp_stdio.py`'s (JSON-RPC 2.0 over stdio, no `mcp` package).
"""

from __future__ import annotations

import base64
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import kernel_client  # noqa: E402
from mcp_stdio import StdioServer, main_stdio, text_block as _text  # noqa: E402

#: The body fields `state` passes on. Everything else the kernel reports is
#: Intuition CAD's analysis, and K must not have it.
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


class Server(StdioServer):
    SERVER = {"name": "athena-bare-kernel", "version": "1"}
    # Condition K is measured as it was: one message at a time. Its handlers
    # share one kernel and a started flag and are not written for threads.
    CONCURRENT = False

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

    def tool_list(self) -> list[dict]:
        return TOOLS

    def call_tool(self, name: str, arguments: dict) -> tuple[list[dict], bool]:
        return getattr(self, f"tool_{name}")(arguments)

    def tool_error(self, exc: Exception):
        if isinstance(exc, kernel_client.KernelError):
            return [_text(f"the kernel is not available: {exc}")]
        return None

    def close(self) -> None:
        self.kernel.stop()


def main() -> int:
    return main_stdio(Server())


if __name__ == "__main__":
    raise SystemExit(main())
