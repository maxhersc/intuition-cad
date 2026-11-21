"""A provider added by address, over real HTTP: the model list and a model call.

`test_provider_store` drives the logic with stubs. This is the part a stub
cannot say: that the `openai` SDK, pointed at a base URL from the providers
file, with the key the person typed (or none), actually reaches a server, lists
its models and gets a reply back through `llm.call_text_model` — the path every
stage of the pipeline takes. The server is a local one that answers like an
OpenAI-compatible host (a local Ollama or LM Studio is the same shape); it is
NOT any real provider, so this proves the plumbing and nothing about a model.

What is load-bearing:

  * THE KEY REACHES THE SERVER as a bearer token, and a keyless host gets the
    SDK's placeholder, not a refusal to build a client.
  * THE MODEL NAME SENT IS THE ONE CHOSEN, not a Claude or NVIDIA default.
  * THE REPLY COMES BACK THROUGH `call_text_model` unchanged.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from _harness import check, report, section

import llm
import provider_store as ps

SEEN: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body: dict, code: int = 200):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        SEEN.append({"method": "GET", "path": self.path, "auth": self.headers.get("Authorization")})
        if self.path == "/v1/models":
            self._send({"object": "list", "data": [{"id": "local-b", "object": "model"}, {"id": "local-a", "object": "model"}]})
        else:
            self._send({"error": "no"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        SEEN.append({"method": "POST", "path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        self._send({"id": "x", "object": "chat.completion", "created": 0, "model": body.get("model"),
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hello from the local host"},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}})


server = HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_address[1]}/v1"
saved_active = llm.ACTIVE

try:
    state = ps.load()
    for f in (ps.providers_path(), ps.keys_path()):
        if f.exists():
            f.unlink()
    state = ps.load()

    section("a keyless host")
    local = ps.add_provider(state, "Local Box", base, needs_key=False)
    ids = ps.fetch_models(local)
    check("the model list is read over HTTP and sorted", ids == ["local-a", "local-b"], ids)
    check("no key was sent", SEEN[-1]["auth"] is None, SEEN[-1])
    ps.set_models(state, local["id"], ids)
    ps.select(state, local["id"], "local-b")
    llm.use_provider(ps.build_provider(local, "local-b"))
    reply = llm.call_text_model("say hello")
    check("the reply comes back through the pipeline's own call", reply == "hello from the local host", reply)
    sent = [s for s in SEEN if s["method"] == "POST"][-1]
    check("the model sent is the one chosen", sent["body"]["model"] == "local-b", sent["body"])
    check("the path is the OpenAI chat route under the base URL", sent["path"] == "/v1/chat/completions", sent["path"])
    check("the SDK's placeholder key is what a keyless host gets", sent["auth"] == "Bearer not-needed", sent["auth"])
    check("no /no_think system turn is sent to a host that is not NVIDIA",
          all("no_think" not in json.dumps(m) for m in sent["body"]["messages"]), sent["body"]["messages"])

    section("a host with a key")
    keyed = ps.add_provider(state, "Keyed Box", base)
    try:
        ps.fetch_models(keyed)
        check("no key: the list is not asked for", False)
    except ps.ProviderError as exc:
        check("no key: the list is not asked for", "key first" in str(exc), exc)
    ps.set_key(keyed, "secret-123")
    check("with a key it is a bearer token", (ps.fetch_models(keyed), SEEN[-1]["auth"])[1] == "Bearer secret-123", SEEN[-1])
    ps.select(state, keyed["id"], "local-a")
    llm.use_provider(ps.build_provider(keyed, "local-a"))
    llm.call_text_model("again")
    sent = [s for s in SEEN if s["method"] == "POST"][-1]
    check("a model call carries the key and the chosen model",
          sent["auth"] == "Bearer secret-123" and sent["body"]["model"] == "local-a", sent)
    ps.clear_key(keyed)
finally:
    llm.use_provider(saved_active)
    server.shutdown()

raise SystemExit(report(min_checks=10))
