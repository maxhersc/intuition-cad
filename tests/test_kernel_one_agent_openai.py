"""The one agent on a non-Claude provider, against the REAL kernel, over real HTTP.

`test_one_agent_openai` proves the tool loop on an OpenAI-compatible provider
with a fake CAD. This is the same loop meeting real geometry: the real
`one_agent.turn`, the real catalog action, the real acceptance gate measured by
the kernel, and a local server answering in the OpenAI chat format with scripted
tool calls (the shape a local Ollama or LM Studio has). Only the MODEL is a
stand-in: this proves the whole path works end to end for a provider added by
address, and nothing about whether any real model can design a part.

SKIPS when no kernel is installed.
"""
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_AGENT"] = "one"

import llm  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
import providers  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-one-agent-openai-"))
llm.RENDER_PATH = TMP / "latest_render.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "go on"
pipeline.review_image = lambda *a, **k: None

QUEUE: list[dict] = []
REQUESTS: list[dict] = []


def completion(calls):
    return {"id": "x", "object": "chat.completion", "created": 0, "model": "model-x",
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": None,
                "tool_calls": [{"id": f"call_{i}", "type": "function",
                                "function": {"name": n, "arguments": json.dumps(a)}}
                               for i, (n, a) in enumerate(calls)]}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        REQUESTS.append(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"))
        raw = json.dumps(QUEUE.pop(0)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


server = HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_address[1]}/v1"
saved = llm.ACTIVE

try:
    section("a plate built and accepted on the kernel's own numbers")
    llm.use_provider(providers.openai_compatible_provider("box", "Box", BASE, "model-x"))
    SIZE = {"id": "size", "says": "60 x 40 x 8 mm", "kind": "size", "axis": "longest", "mm": 60, "tol_mm": 0.5}
    QUEUE[:] = [
        completion([("accept", {"items": [SIZE]}),
                    ("extrude_rectangle", {"body_name": "Plate", "length_mm": 60, "width_mm": 40,
                                           "height_mm": 8, "why": "the plate"})]),
        completion([("done", {"summary": "A 60 x 40 x 8 plate."})]),     # refused: the real check wants a fillet
        completion([("fillet_edges", {"body_name": "Plate", "radius_mm": 1.0})]),
        completion([("done", {"summary": "A 60 x 40 x 8 plate."})]),
    ]
    sess = pipeline.get_session("kok1")
    result = one_agent.turn(pipeline, "make a 60 x 40 x 8 plate", [], sess)
    check("the run completes with the agent's summary", result.kind == "run" and result.text.startswith("A 60 x 40 x 8 plate."),
          f"{result.kind}: {result.text}")
    check("the action built a real body in the kernel", any(b["name"] == "Plate" for b in KERNEL.request("get_state")["state"]["bodies"]))
    refused = [m["content"] for m in REQUESTS[-1]["messages"] if m["role"] == "tool" and m["content"].startswith("`done` REFUSED")]
    check("the first `done` was REFUSED by the real gate and the model read why (no fillet)",
          refused and "D1" in refused[0], refused)
    check("a fillet then made it pass: the recipe has both actions",
          [e["action"] for e in sess.recipe] == ["extrude_rectangle", "fillet_edges"], [e["action"] for e in sess.recipe])
    check("the session ended completed", sess.ended == "completed", sess.ended)
    check("four calls went to the provider, all with the chosen model",
          len(REQUESTS) == 4 and all(r["model"] == "model-x" for r in REQUESTS), len(REQUESTS))
    tool_msgs = [m for m in REQUESTS[1]["messages"] if m["role"] == "tool"]
    check("the first two results came back as tool messages for their call ids",
          [m["tool_call_id"] for m in tool_msgs] == ["call_0", "call_1"], tool_msgs)
finally:
    llm.use_provider(saved)
    server.shutdown()
    KERNEL.stop() if hasattr(KERNEL, "stop") else None

raise SystemExit(report(min_checks=6))
