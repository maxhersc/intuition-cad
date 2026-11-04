"""A scripted model at the Anthropic SDK boundary, shared by the modules that
drive `one_agent`: `reply(...)` builds a message of tool calls, and `FakeClient`
answers each request with the next one and records what it was sent."""

import json
import threading
import time
import types


def block(**kw):
    return types.SimpleNamespace(**kw)


def reply(*calls, text="", stop="tool_use"):
    content = [block(type="thinking", thinking="", signature="s")]
    if text:
        content.append(block(type="text", text=text))
    for i, (name, args) in enumerate(calls):
        content.append(block(type="tool_use", id=f"id{i}_{name}", name=name, input=args))
    return types.SimpleNamespace(
        content=content, stop_reason=stop,
        usage=types.SimpleNamespace(input_tokens=100, output_tokens=20,
                                    cache_read_input_tokens=0,
                                    cache_creation_input_tokens=0))


class FakeStream:
    def __init__(self, msg): self.msg = msg
    def __enter__(self): return self
    def __exit__(self, *e): return False
    def get_final_message(self): return self.msg


class FakeClient:
    def __init__(self, *replies):
        self.requests, self.replies = [], list(replies)
        self.messages = types.SimpleNamespace(stream=self._stream)

    def _stream(self, **kw):
        # Snapshot: the message list is mutated after the call returns.
        self.requests.append({**kw, "messages": json.loads(json.dumps(
            kw["messages"], default=lambda o: {"type": getattr(o, "type", "?")}))})
        if not self.replies:
            raise SystemExit("the scripted model ran out of answers")
        return FakeStream(self.replies.pop(0))


class RoutedClient:
    """ONE client for a lead and its `delegate` workers, which call it from
    different threads in any order. A request is answered by who is asking: the
    worker model's calls go to the queue whose TAG appears in the job text (the
    first user message), everything else is the lead's. `barrier` makes every
    worker's first call wait for the others, which only returns if they really
    run at the same time; `on_first(tag)` runs just after it. A queue item that
    is an Exception is raised instead of answering."""

    def __init__(self, worker_model, lead, workers, barrier=None, delay=0.0,
                 on_first=None):
        self.worker_model = worker_model
        self.lead, self.workers = list(lead), {k: list(v) for k, v in workers.items()}
        self.barrier, self.delay, self.on_first = barrier, delay, on_first
        self.requests, self.lock = [], threading.Lock()
        self.messages = types.SimpleNamespace(stream=self._stream)

    def _stream(self, **kw):
        first = json.dumps(kw["messages"][0], default=str)
        with self.lock:
            self.requests.append({"model": kw["model"], "first": first,
                                  "tools": [t["name"] for t in kw.get("tools", [])],
                                  "system": kw.get("system")})
        if kw["model"] == self.worker_model:
            tag = next((t for t in self.workers if t in first), None)
            if len(kw["messages"]) == 1:
                if self.barrier is not None:
                    self.barrier.wait(timeout=60)
                if self.on_first is not None:
                    self.on_first(tag)
            if self.delay:
                time.sleep(self.delay)
            with self.lock:
                queue = self.workers[tag]
                if not queue:
                    raise SystemExit(f"worker {tag} ran out of answers")
                item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return FakeStream(item)
        with self.lock:
            if not self.lead:
                raise SystemExit("the lead ran out of answers")
            return FakeStream(self.lead.pop(0))


class TaggedClient:
    """ONE client for a whole agent TREE (`agent_tree.py`): every node of the
    tree calls it from its own thread, in any order. A request is answered from
    the queue whose TAG appears in the first user message (a node's opening
    holds its own instruction, so the tag names the node); a request with no tag
    is the root's. A queue item is a `reply(...)`, an Exception (raised), or a
    callable taking the request and returning a reply. `barrier` makes each
    tagged node's FIRST call wait for the others (it only returns if they run at
    the same time); `delay` (seconds, or {tag: seconds}) slows a node's calls.
    Every request is kept, with the messages as they stood, so a test reads what
    a node was TOLD."""

    def __init__(self, nodes, root=(), barrier=None, delay=0.0, on_first=None):
        self.queues = {k: list(v) for k, v in nodes.items()}
        self.root = list(root)
        self.barrier, self.delay, self.on_first = barrier, delay, on_first
        self.requests, self.lock = [], threading.Lock()
        self.messages = types.SimpleNamespace(stream=self._stream)

    def tag_of(self, kw):
        first = json.dumps(kw["messages"][0], default=str)
        return next((t for t in self.queues if t in first), None)

    def _stream(self, **kw):
        tag = self.tag_of(kw)
        snap = json.loads(json.dumps(kw["messages"], default=lambda o: {
            "type": getattr(o, "type", "?"), "name": getattr(o, "name", None),
            "input": getattr(o, "input", None)}))
        with self.lock:
            self.requests.append({"tag": tag, "model": kw["model"], "messages": snap,
                                  "tools": [t["name"] for t in kw.get("tools", [])],
                                  "system": kw.get("system")})
        if tag is not None and len(kw["messages"]) == 1:
            if self.barrier is not None:
                self.barrier.wait(timeout=60)
            if self.on_first is not None:
                self.on_first(tag)
        wait = self.delay.get(tag, 0.0) if isinstance(self.delay, dict) else self.delay
        if wait:
            time.sleep(wait)
        with self.lock:
            queue = self.queues[tag] if tag is not None else self.root
            if not queue:
                raise SystemExit(f"the scripted {'node ' + tag if tag else 'root'} ran out of answers")
            item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            item = item(kw)
        return FakeStream(item)

    def of(self, tag):
        """The requests one node made, oldest first."""
        return [r for r in self.requests if r["tag"] == tag]

    def told(self, tag):
        """Everything the tool results and notes to node *tag* said, as text."""
        return json.dumps([r["messages"] for r in self.of(tag)[-1:]])
