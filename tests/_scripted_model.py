"""A scripted model at the Anthropic SDK boundary, shared by the modules that
drive `one_agent`: `reply(...)` builds a message of tool calls, and `FakeClient`
answers each request with the next one and records what it was sent."""

import json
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
