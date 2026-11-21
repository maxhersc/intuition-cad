"""
anthropic_client.py — the native `anthropic` SDK behind the Provider object.

FRONTIER.md section 5. Everything the OpenAI-compatible path could not do or
did badly is here, in one place and with no `llm` import (so `llm.py` can use
it, and a test can drive it with a scripted client at the SDK boundary):

  * NATIVE TOOL USE. The model answers with `tool_use` blocks, so the whole
    JSON-in-text contract (`parse_agent_output`, `_repair_agent_output`, the
    mend passes) has nothing to repair. It exists because weaker models emitted
    malformed JSON; a block that parsed is a block the SDK already validated
    as JSON.
  * IMAGES AS IMAGE BLOCKS, base64 with the media type read off the bytes.
  * PROMPT CACHING on the stable prefix: the tool definitions and the system
    prompt each end in a breakpoint. Render order is tools, system, messages,
    so the volatile part of a turn (the part's state, the user's words) comes
    after both and never invalidates them. Nothing volatile may enter
    `system` or `tools`: a timestamp there would silently zero the hit rate,
    and `Turn.cache_read` is how a run shows whether it works.
  * STREAMING, then `get_final_message()`. A long turn on a large `max_tokens`
    hits request timeouts non-streaming; the helper hands back the whole message.

What is deliberately NOT sent, each for a reason that came from the API:

  * `budget_tokens` / `thinking={"type": "enabled"}`: removed (a 400) on every
    model in the table. Thinking is left to the model's own default, which is
    adaptive on all three, and `thinking` is not sent at all.
  * `temperature` / `top_p` / `top_k`: removed (a 400 from 2026-10-21).
  * `tool_choice` of `any` / `tool`: a 400 on Opus 5.5 and Sonnet 5.5. The
    harness steers from the prompt and validates what comes back.
  * assistant prefill: a 400. Nothing here prefills.

A thinking block is bound to the model and the conversation that produced it,
so the assistant turn is replayed UNCHANGED (`Turn.content`) and an earlier
turn is never edited; `one_agent` only ever appends.

No harness state and no Fusion, like `providers.py`.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path

#: A turn that is cut off at `max_tokens` has a `tool_use` input that may be
#: half written. Large enough for a long script-free turn; a turn that needs
#: more is a turn that should have been two.
DEFAULT_MAX_TOKENS = 32_000


class AnthropicUnavailable(RuntimeError):
    """The SDK is not installed, or no key is set. The message says which."""


def build_client(provider):
    """An `anthropic.Anthropic` for *provider*, or `AnthropicUnavailable`.

    The retry budget and timeout come off the provider (the SDK retries 408,
    409, 429 and 5xx itself); `llm.call_with_gateway_retry` is the harness's
    longer second layer on top.
    """
    try:
        import anthropic
    except ImportError as exc:
        raise AnthropicUnavailable(
            "the `anthropic` package is not installed — "
            "`pip install -r requirements.txt`") from exc
    key = provider.api_key()
    if key is None:
        raise AnthropicUnavailable(provider.key_hint or "no Anthropic API key set")
    return anthropic.Anthropic(api_key=key, max_retries=provider.max_retries,
                               timeout=provider.timeout)


# ─── what goes on the wire ──────────────────────────────────────────────────

def media_type(data: bytes) -> str | None:
    """The image type of *data* from its magic bytes, or None if not an image."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def image_block(path: Path | str) -> dict | None:
    """An image content block for the file at *path*, or None.

    None for a missing or unreadable file or one that is not an image, so the
    caller degrades to text rather than sending a broken block: the same rule
    `llm.image_data_url` follows for the other provider.
    """
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    kind = media_type(data)
    if kind is None:
        return None
    return {"type": "image",
            "source": {"type": "base64", "media_type": kind,
                       "data": base64.standard_b64encode(data).decode("ascii")}}


def system_blocks(text: str | None) -> list[dict]:
    """The system prompt as one block ending in a cache breakpoint."""
    if not text:
        return []
    return [{"type": "text", "text": text,
             "cache_control": {"type": "ephemeral"}}]


def cached_tools(tools: list[dict] | None) -> list[dict]:
    """*tools* with a cache breakpoint on the last one. Never mutates *tools*."""
    out = [dict(t) for t in tools or []]
    if out:
        out[-1] = {**out[-1], "cache_control": {"type": "ephemeral"}}
    return out


def request(model: str, system: str | None, tools: list[dict] | None,
            messages: list, max_tokens: int = DEFAULT_MAX_TOKENS) -> dict:
    """The keyword arguments of one `messages.stream` call.

    A function of its own so a test reads exactly what would be sent. Nothing
    in the module docstring's "not sent" list can appear here.
    """
    args: dict = {"model": model, "max_tokens": max_tokens, "messages": messages}
    if system:
        args["system"] = system_blocks(system)
    if tools:
        args["tools"] = cached_tools(tools)
    return args


def create(client, model: str, system: str | None, tools: list[dict] | None,
           messages: list, max_tokens: int = DEFAULT_MAX_TOKENS):
    """One model call, streamed, returning the whole message."""
    with client.messages.stream(
            **request(model, system, tools, messages, max_tokens)) as stream:
        return stream.get_final_message()


# ─── what comes back ────────────────────────────────────────────────────────

@dataclass
class ToolCall:
    id: str
    name: str
    input: dict
    #: Set when the call cannot be run as sent: arguments that were not valid JSON
    #: (`tool_backend`, on a provider whose arguments arrive as a string). The
    #: loop answers it with this sentence as the tool's error and runs nothing.
    error: str = ""


@dataclass
class Turn:
    """One assistant turn, read once.

    *content* is the response's own content list, kept whole: it is what goes
    back into `messages` as the assistant turn, thinking blocks and all,
    because rewriting it would void them.
    """

    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = ""
    content: list = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0

    @property
    def total_tokens(self) -> int:
        return (self.input_tokens + self.output_tokens
                + self.cache_read + self.cache_write)


def _get(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def read(message) -> Turn:
    """A `Turn` from an SDK message (or anything shaped like one)."""
    turn = Turn(stop_reason=str(_get(message, "stop_reason", "") or ""),
                content=list(_get(message, "content", []) or []))
    texts = []
    for block in turn.content:
        kind = _get(block, "type")
        if kind == "text":
            texts.append(str(_get(block, "text", "") or ""))
        elif kind == "tool_use":
            raw = _get(block, "input", {})
            turn.calls.append(ToolCall(id=str(_get(block, "id", "")),
                                       name=str(_get(block, "name", "")),
                                       input=raw if isinstance(raw, dict) else {}))
    turn.text = "\n".join(t for t in texts if t).strip()
    usage = _get(message, "usage")
    for attr, name in (("input_tokens", "input_tokens"),
                       ("output_tokens", "output_tokens"),
                       ("cache_read", "cache_read_input_tokens"),
                       ("cache_write", "cache_creation_input_tokens")):
        value = _get(usage, name, 0)
        setattr(turn, attr, int(value) if isinstance(value, (int, float)) else 0)
    return turn


def block_dicts(content: list) -> list[dict]:
    """*content* as plain dicts, for the run log. Thinking text is kept."""
    out = []
    for block in content or []:
        if isinstance(block, dict):
            out.append(block)
        elif hasattr(block, "model_dump"):
            out.append(block.model_dump())
        else:
            out.append({k: v for k, v in vars(block).items()
                        if not k.startswith("_")})
    return out


def tool_result(call_id: str, text: str, is_error: bool = False,
                image_path: Path | str | None = None) -> dict:
    """A `tool_result` block answering the call *call_id*: its text, and the
    picture at *image_path* before it when there is one that reads."""
    picture = image_block(image_path) if image_path else None
    content = [picture, {"type": "text", "text": text}] if picture else text
    block = {"type": "tool_result", "tool_use_id": call_id, "content": content}
    if is_error:
        block["is_error"] = True
    return block
