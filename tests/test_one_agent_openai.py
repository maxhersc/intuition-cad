"""The one agent on a provider that is not Claude, over real HTTP.

`test_one_agent` drives the loop with a scripted Anthropic client at the SDK
boundary. This drives the SAME loop on an OpenAI-compatible provider
(`provider_store` / `tool_backend`, PROVIDERS.md stage 2) with the real `openai`
SDK talking to a local server that answers with scripted tool calls: what a
local Ollama or LM Studio would look like on the wire. The CAD is the same fake.

What is asserted is what the HARNESS did: that the typed tools went out as
OpenAI functions, that each result came back as a `role: "tool"` message for its
own call id, that an action reached the CAD and the recipe exactly as it does on
Claude, that arguments that are not JSON were answered and not run, and that the
run is a metered one on the provider that served it. It proves the plumbing. It
says nothing about whether any real model can drive these tools.
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from _harness import check, report, section

import design_checks
import ledger
import llm
import one_agent
import pipeline
import providers

os.environ["AI_CAD_AGENT"] = "one"
os.environ.pop("AI_CAD_DELEGATE", None)

STATE0 = {"design_name": "T", "bodies": [], "sketches": [], "parameters": [], "timeline": []}
LIVE = {"state": STATE0}
SCRIPTS: list[str] = []


def body_state(n):
    return {"design_name": "T", "parameters": [], "sketches": [],
            "bodies": [{"name": "Box", "volume_cm3": 10.0, "is_solid": True, "face_count": 6, "edge_count": 12,
                        "bbox_fill": 1.0, "base_footprint_mm2": 400.0,
                        "bounding_box_mm": {"min": [0, 0, 0], "max": [20, 20, 25]}}],
            "timeline": [{"index": i, "name": f"F{i}", "entity_type": "X"} for i in range(n)]}


def fake_script(script):
    SCRIPTS.append(script)
    n = len(LIVE["state"].get("timeline") or []) + 1
    LIVE["state"] = body_state(n)
    return {"status": "success", "stdout": "ok", "error": None, "render_updated": False, "state": LIVE["state"]}


pipeline.ensure_fusion_ready = lambda: None
pipeline.check_addin_current = lambda: None
pipeline.start_in_clean_document = lambda ctx: ""
pipeline.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
pipeline.run_script_in_fusion = fake_script
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "make it 20 mm"
pipeline.review_image = lambda *a, **k: None
pipeline.sync_session = lambda sess: None
design_checks.check_geometry = lambda *a, **k: []      # the loop is the subject, not the checks

QUEUE: list[dict] = []
REQUESTS: list[dict] = []


def completion(text=None, calls=(), finish=None):
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [{"id": f"call_{i}_{name}", "type": "function",
                                  "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
                                 for i, (name, args) in enumerate(calls)]
    return {"id": "x", "object": "chat.completion", "created": 0, "model": "model-x",
            "choices": [{"index": 0, "message": message,
                         "finish_reason": finish or ("tool_calls" if calls else "stop")}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        REQUESTS.append(body)
        raw = json.dumps(QUEUE.pop(0) if QUEUE else completion("(script ran out)")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


server = HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_address[1]}/v1"
saved = llm.ACTIVE

BOX = ("extrude_rectangle", {"body_name": "Box", "length_mm": 20, "width_mm": 20, "height_mm": 25, "why": "the block"})
ACC = ("accept", {"items": [{"id": "height", "says": "a box 25 mm tall", "kind": "size", "axis": "z", "mm": 25, "tol_mm": 0.5}]})


def run(*replies, user="make a box", sess_id="oai"):
    llm.use_provider(providers.openai_compatible_provider("box", "Box", BASE, "model-x"))
    QUEUE[:] = list(replies)
    REQUESTS.clear()
    SCRIPTS.clear()
    LIVE["state"] = STATE0
    sess = pipeline.get_session(sess_id)
    return one_agent.turn(pipeline, user, [], sess), sess


try:
    section("a build, over HTTP, on a provider that is not Claude")
    result, sess = run(
        completion("Starting.", [("state", {}), ACC, BOX]),
        completion(None, [("check", {})]),
        completion(None, [("done", {"summary": "A 20 x 20 x 25 box."})]),
        sess_id="oai-build")
    check("the turn is a run with the agent's summary", result.kind == "run" and result.text.startswith("A 20 x 20 x 25 box."),
          f"{result.kind}: {result.text}")
    check("the action reached the CAD once, as a rendered script", len(SCRIPTS) == 1 and "Box" in SCRIPTS[0])
    check("it is in the recipe with a derived plan step, as on Claude",
          [e["action"] for e in sess.recipe] == ["extrude_rectangle"] and sess.recipe[0]["plan_step"] == 1)
    check("the session ended completed", sess.ended == "completed", sess.ended)
    check("three model calls", len(REQUESTS) == 3, len(REQUESTS))
    first = REQUESTS[0]
    check("the model named is the provider's", first["model"] == "model-x")
    check("every tool went out as an OpenAI function",
          len(first["tools"]) == len(one_agent.tools()) and all(t["type"] == "function" for t in first["tools"])
          and "cache_control" not in json.dumps(first["tools"]))
    check("no max_tokens is sent", "max_tokens" not in first and "max_completion_tokens" not in first)
    check("the system prompt is the first message", first["messages"][0] == {"role": "system", "content": one_agent.system_text()})
    second = REQUESTS[1]["messages"]
    assistant = second[2]
    check("the assistant turn comes back with its calls", assistant["role"] == "assistant"
          and [c["function"]["name"] for c in assistant["tool_calls"]] == ["state", "accept", "extrude_rectangle"], assistant)
    check("each result is a tool message for its own call id, in order",
          [m["role"] for m in second[3:6]] == ["tool"] * 3
          and [m["tool_call_id"] for m in second[3:6]] == [c["id"] for c in assistant["tool_calls"]], second[3:6])
    check("the message list only grows", len(REQUESTS[0]["messages"]) == 2 and len(second) == 6 and len(REQUESTS[2]["messages"]) == 8)
    rows = ledger.read(llm.LOG_DIR)
    last = rows[-1] if rows else None
    check("the ledger row is condition B, on the provider that served it",
          last is not None and last.config.get("condition") == "B" and last.config.get("model") == "model-x"
          and last.config.get("provider") == "box", str(last.config if last else None))
    check("tokens were counted from the host's usage", llm._tokens_used > 0)

    section("arguments that are not JSON are answered, not run")
    result, sess = run(
        completion(None, [("extrude_rectangle", "{not json")]),
        completion(None, [ACC, BOX]),
        completion(None, [("done", {"summary": "ok"})]),
        sess_id="oai-badjson")
    tool_msgs = [m for m in REQUESTS[1]["messages"] if m["role"] == "tool"]
    check("the model is told, in the tool result, what was wrong",
          tool_msgs and "not valid JSON" in tool_msgs[0]["content"], tool_msgs)
    check("only the good call reached the CAD", len(SCRIPTS) == 1)

    section("an unknown tool and a refusal are error results")
    result, sess = run(
        completion(None, [("no_such_action", {}), ("extrude_rectangle", {"body_name": "Box"})]),
        completion(None, [ACC, BOX]),
        completion(None, [("done", {"summary": "ok"})]),
        sess_id="oai-refuse")
    tool_msgs = [m for m in REQUESTS[1]["messages"] if m["role"] == "tool"]
    check("an unknown tool is an answer", "no tool" in tool_msgs[0]["content"], tool_msgs[0])
    check("missing slots are a refusal", "REFUSED" in tool_msgs[1]["content"], tool_msgs[1])
    check("neither reached the CAD", len(SCRIPTS) == 1)

    section("a reply with no tool is a chat answer")
    result, sess = run(completion("A 3 mm wall is typical."), user="how thick should a wall be?", sess_id="oai-chat")
    check("it is a chat reply with no recipe", result.kind == "chat" and "3 mm" in result.text and not sess.recipe,
          f"{result.kind}: {result.text}")

    section("a turn the host cut short is asked again")
    result, sess = run(
        completion(None, [("extrude_rectangle", '{"body_name": "Bo')], finish="length"),
        completion(None, [ACC, BOX]),
        completion(None, [("done", {"summary": "ok"})]),
        sess_id="oai-cut")
    tool_msgs = [m for m in REQUESTS[1]["messages"] if m["role"] == "tool"]
    check("it is told to send it again, smaller", tool_msgs and "cut off" in tool_msgs[0]["content"], tool_msgs)
    check("nothing half-sent ran", len(SCRIPTS) == 1)
finally:
    llm.use_provider(saved)
    server.shutdown()

raise SystemExit(report(min_checks=22))
