"""Intuition CAD's toolset as an MCP server (FRONTIER.md 6.3, MAX-46).

    python athena_mcp.py          # speaks MCP on stdin/stdout

The same tools `one_agent.py` offers its model — `state`, `accept`, one typed
tool per catalog action, `script`, `check`, `rewind`, `done` — for any MCP
client to drive, so condition B can be run from any client and a better agent
can use Intuition CAD's environment. KERNEL BACKEND ONLY (Fusion is frozen): the
server sets `AI_CAD_BACKEND=kernel` itself.

ONE SOURCE OF TRUTH. The tool specs are `one_agent.tools()` and the handlers
are `one_agent._Run`'s, so the harness holds the line exactly as it does for
the one agent: every action is a guarded operation that happens or is refused,
`script` is rolled back when its declared postconditions are not met, and
`done` is REFUSED while a measured acceptance item fails or a blocking finding
is open. The only differences:

  * `ask_user` is left out: the client is the person's, so it asks them.
  * `begin` is added. A run (one turn) opens at the first tool call, or at
    `begin`, which names the request and may start a new design instead of
    continuing the open part. The run is `pipeline._metered_run`, so the log
    directory, `summary.txt`, the ledger row (condition `B`) and the saved
    design are the harness's, as for any run.
  * `render` is added: the iso view as an MCP image.
  * A run ends at an accepted `done` (the next call opens a continuation of
    the same part) or when the client disconnects (not done, if it built).

The model behind the client is not known here, so the ledger row carries
this process's configured model, not the client's.

The protocol is `mcp_stdio.py`'s. STDOUT BELONGS TO THE PROTOCOL.
"""

from __future__ import annotations

import base64
import contextlib
import os
import sys
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Before anything reads it: this server is the kernel's, and a benchmark row
# from it is condition B unless the runner says otherwise.
os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.setdefault("AI_CAD_CONDITION", "B")

import llm  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
from mcp_stdio import StdioServer, main_stdio, text_block  # noqa: E402

#: The tools the model has in `one_agent` that a client cannot offer, or that
#: this server offers in MCP's own shape (`look` is `render` here: an MCP
#: image, not an Anthropic image block).
LEFT_OUT = ("ask_user", "look")

BEGIN = {
    "name": "begin",
    "description": (
        "Open a run on a request. Optional: any other tool opens one on its "
        "own. Say the person's request in their words as `brief`. By default "
        "the run continues the part already built; `new_design: true` starts "
        "an empty one. A run ends when `done` is accepted."),
    "inputSchema": {"type": "object", "properties": {
        "brief": {"type": "string",
                  "description": "The request, in the person's words."},
        "new_design": {"type": "boolean",
                       "description": "Forget the part built so far."}},
        "required": ["brief"]},
}

RENDER = {
    "name": "render",
    "description": "A shaded isometric picture of the part, as a PNG.",
    "inputSchema": {"type": "object", "properties": {}},
}

#: The one agent's system prompt tells it to `ask_user`; a client has no such
#: tool. Replaced by exact text so a change to the prompt fails loudly (the
#: test asserts nothing of `ask_user` is left).
_ASK = ("- Ask the person (`ask_user`) only when a size you cannot choose is "
        "missing. A\n  size they did not give is yours to choose; say what you "
        "chose.\n")
_ASK_HERE = ("- Ask the person only when a size you cannot choose is missing. "
             "A size they\n  did not give is yours to choose; say what you "
             "chose.\n")


def instructions() -> str:
    return one_agent.SYSTEM.replace(_ASK, _ASK_HERE)


def mcp_tools() -> list[dict]:
    """`one_agent.tools()` in MCP's shape, plus `begin` and `render`."""
    tools = [BEGIN]
    for tool in one_agent.tools():
        if tool["name"] in LEFT_OUT:
            continue
        tools.append({"name": tool["name"], "description": tool["description"],
                      "inputSchema": tool["input_schema"]})
    return tools + [RENDER]


class AthenaServer(StdioServer):
    SERVER = {"name": "athena", "version": "1"}

    def __init__(self, pl=pipeline, session_id: str | None = None):
        self.pl = pl
        self.session_id = session_id or f"mcp-{uuid.uuid4().hex[:8]}"
        self.stack: contextlib.ExitStack | None = None
        self.state: one_agent._Run | None = None
        self.run = None
        self.ctx = None
        self.tmp = Path(tempfile.mkdtemp(prefix="athena-mcp-"))
        self.INSTRUCTIONS = instructions()

    # ── the run ─────────────────────────────────────────────────────────────

    def _open(self, brief: str, new_design: bool = False) -> None:
        """Open a run exactly as `one_agent.turn` does, minus its model loop."""
        pl = self.pl
        sess = pl.get_session(self.session_id)
        if new_design:
            sess.start_new_design(brief)
        ctx, new = one_agent.begin_turn(pl, brief, sess)
        stack = contextlib.ExitStack()
        try:
            run = stack.enter_context(pl._metered_run(
                ctx.brief, None, session=sess, ctx=ctx, clean_document=new))
        except BaseException:
            stack.close()
            raise
        self.stack, self.ctx, self.run = stack, ctx, run
        self.state = one_agent._Run(pl, ctx, run, sess)
        one_agent.start_stage(pl, ctx)

    def _close(self) -> None:
        """End the run: how it ended, the outcome, the ledger row, the save."""
        stack, state, ctx, run = self.stack, self.state, self.ctx, self.run
        self.stack = self.state = self.ctx = self.run = None
        if stack is None:
            return
        try:
            one_agent.conclude(self.pl, state, ctx)
            run.summary = state.summary
        finally:
            stack.close()

    # ── tools ───────────────────────────────────────────────────────────────

    def tool_list(self) -> list[dict]:
        return mcp_tools()

    def call_tool(self, name: str, arguments: dict):
        if name == "render":
            return self._render()
        if name == "begin":
            brief = str(arguments.get("brief") or "").strip()
            if not brief:
                return [text_block("`begin` needs the request as `brief`.")], True
            self._close()
            self._open(brief, bool(arguments.get("new_design")))
            built = "the part built so far" if self.ctx.recipe else "nothing yet"
            return [text_block(f"Run open ({built}). {llm.state_digest(self.ctx.state)}")], False
        if self.state is None:
            self._open("(no request given; opened by a tool call)")
        state = self.state
        state.calls += 1
        text, bad = state.dispatch(
            SimpleNamespace(name=name, input=arguments or {}))
        text = one_agent._clip(text)
        if state.finished:
            summary = state.summary
            self._close()
            text = f"{text}\n{summary}"
        return [text_block(text)], bad

    def _render(self):
        path = self.tmp / "iso.png"
        if path.exists():
            path.unlink()
        if self.state is None:
            self._open("(no request given; opened by a tool call)")
        reply = llm.send_request_to_fusion("render", render={"iso": str(path)},
                                           timeout=120)
        if not path.exists():
            why = reply.get("error") or "the design is empty"
            return [text_block(f"no picture: {why}")], True
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return [{"type": "image", "data": data, "mimeType": "image/png"}], False

    def tool_error(self, exc: Exception):
        if isinstance(exc, llm.PipelineError):
            return [text_block(f"Intuition CAD cannot continue: {exc}")]
        return None

    def close(self) -> None:
        try:
            self._close()
        except Exception as exc:   # noqa: BLE001 — an epitaph never blocks exit
            print(f"athena_mcp: could not close the run: {exc}", file=sys.stderr)


def main() -> int:
    return main_stdio(AthenaServer())


if __name__ == "__main__":
    raise SystemExit(main())
