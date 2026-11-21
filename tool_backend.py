"""tool_backend.py — one tool-use model turn, on whichever provider is in force.

PROVIDERS.md stage 2. The one agent (`one_agent.py`), its workers
(`delegate.py`) and its tree (`agent_tree.py`) all keep their conversation in
ONE shape: Anthropic's content blocks (`text`, `tool_use`, `tool_result`,
`image`), appended to a plain list. That shape is the neutral one: a loop does
`messages.append({"role": "assistant", "content": turn.content})`, answers each
call with `anthropic_client.tool_result(...)`, and never looks at what a wire
format wants. This module is the only place that does:

    create(client, model, system, tools, messages) -> a provider's message
    read(message)                                  -> an `anthropic_client.Turn`

On Claude both are `anthropic_client`'s own, untouched. On any other provider
(`llm.ACTIVE.kind == "openai"`: OpenAI, Ollama, OpenRouter, Gemini's
compatibility endpoint, a company gateway) `create` translates the blocks into
chat-completions messages and tools, and `read` turns the reply back into the
same `Turn`, whose `content` is neutral blocks again, so the next `create`
translates it the same way. A loop cannot tell which provider it is talking to.

WHAT IS DIFFERENT ON THE WIRE, AND HOW EACH IS HANDLED:

* **Tool results are messages of their own** (`role: "tool"`, one per call id),
  not blocks inside a user turn. A user turn that is only results becomes one
  tool message per result, in order.
* **A tool message holds text.** A picture a tool returns (`look`) cannot ride in
  it: on a provider with a vision model it follows as a user message; on one
  without (`vision_model=None`, which every provider added in Settings is,
  `providers.openai_compatible_provider`) it is dropped and the text says so, so
  the model is not left guessing why there is no image. The same goes for a
  reference photo attached to the request.
* **Arguments arrive as a JSON STRING**, sometimes not valid JSON. A call whose
  arguments do not parse is not run and not guessed at: `ToolCall.error` carries
  a sentence and the loop hands it back as the tool's error result, which is how
  a refused call has always been answered, so the model sends it again.
* **Stop reasons are renamed to the ones the loops already branch on**:
  `tool_calls` is `tool_use`, `stop` is `end_turn`, `length` is `max_tokens`,
  `content_filter` is `refusal`. A host that says `stop` while returning tool
  calls (several do) is read as `tool_use`.
* **No `max_tokens` is sent.** `max_tokens` is refused by OpenAI's reasoning
  models and `max_completion_tokens` by older hosts; sending neither is accepted
  by all of them, and a turn the host cuts short comes back as `length`, which
  the loops already answer ("send it again, smaller").
* **Thinking blocks are an Anthropic thing**: a model's reasoning on another host
  is not kept or replayed. Prompt-cache breakpoints are not sent.

NOTHING HERE IS MEASURED ON A MODEL. A provider that connects is not a model
that can drive this tool loop: the tools are many and typed, and a small local
model will fail them. This proves the plumbing with a scripted server
(`tests/test_tool_backend.py`, `test_tool_backend_http.py`), nothing about any
model's judgement.
"""

from __future__ import annotations

import json
import re

import anthropic_client as AC
import llm


def uses_openai() -> bool:
    """Whether the provider in force speaks the OpenAI chat API."""
    return llm.ACTIVE.kind != "anthropic"


def create(client, model: str, system: str | None, tools: list[dict] | None,
           messages: list, max_tokens: int = AC.DEFAULT_MAX_TOKENS):
    """One model call. Returns the provider's own message; give it to `read`."""
    if not uses_openai():
        return AC.create(client, model, system, tools, messages, max_tokens)
    args: dict = {"model": model,
                  "messages": to_chat(system, messages, vision=bool(llm.ACTIVE.vision_model))}
    if tools:
        args["tools"] = to_tools(tools)
    return client.chat.completions.create(**args)


def read(message) -> AC.Turn:
    """A `Turn` from *message*, whichever provider made it."""
    if _is_chat_completion(message):
        return read_chat(message)
    return AC.read(message)


def _is_chat_completion(message) -> bool:
    return hasattr(message, "choices") or (isinstance(message, dict) and "choices" in message)


# ─── neutral blocks -> chat completions ─────────────────────────────────────

def to_tools(tools: list[dict]) -> list[dict]:
    """Anthropic's tool specs as OpenAI function tools. The one copy of every
    tool stays `one_agent.tools()`; the cache breakpoint is Anthropic's alone."""
    out = []
    for tool in tools:
        out.append({"type": "function", "function": {
            "name": tool["name"],
            "description": tool.get("description", ""),
            "parameters": tool.get("input_schema") or {"type": "object", "properties": {}},
        }})
    return out


def to_chat(system: str | None, messages: list, vision: bool) -> list[dict]:
    """The conversation as chat-completions messages. *vision* says whether
    pictures can be sent at all (see the module note on what happens otherwise)."""
    out: list[dict] = []
    if system:
        out.append({"role": "system", "content": system})
    for message in messages:
        role, content = message["role"], message["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
        elif role == "assistant":
            out.append(_assistant(content))
        else:
            out.extend(_user(content, vision))
    return out


def _get(block, name, default=None):
    return block.get(name, default) if isinstance(block, dict) else getattr(block, name, default)


def _assistant(blocks: list) -> dict:
    texts, calls = [], []
    for block in blocks:
        kind = _get(block, "type")
        if kind == "text":
            texts.append(str(_get(block, "text", "") or ""))
        elif kind == "tool_use":
            raw = _get(block, "input", {})
            call = {"id": str(_get(block, "id", "")), "type": "function",
                    "function": {"name": str(_get(block, "name", "")),
                                 "arguments": json.dumps(raw if isinstance(raw, dict) else {},
                                                         ensure_ascii=False)}}
            # A host's own note on the call, sent back exactly as it came:
            # Gemini's thinking models put `extra_content.google.thought_signature`
            # on a call and answer HTTP 400 ("missing a thought_signature")
            # to the next request if it is not there.
            extra = _get(block, "extra_content")
            if isinstance(extra, dict) and extra:
                call["extra_content"] = extra
            calls.append(call)
        # a thinking block is Anthropic's: not replayed on another host
    message: dict = {"role": "assistant", "content": "\n".join(t for t in texts if t)}
    if calls:
        message["tool_calls"] = calls
    return message


NO_PICTURE = "(A picture was sent with this, but {model} cannot read pictures here; go by the numbers.)"


def _image_part(block) -> dict | None:
    source = _get(block, "source", {}) or {}
    data, media = _get(source, "data"), _get(source, "media_type")
    if not data or not media:
        return None
    return {"type": "image_url", "image_url": {"url": f"data:{media};base64,{data}"}}


def _result_parts(block) -> tuple[str, list[dict]]:
    """A tool_result's text, and the pictures in it as image parts."""
    content = _get(block, "content", "")
    if isinstance(content, str):
        return content, []
    texts, pictures = [], []
    for part in content or []:
        kind = _get(part, "type")
        if kind == "text":
            texts.append(str(_get(part, "text", "") or ""))
        elif kind == "image":
            image = _image_part(part)
            if image:
                pictures.append(image)
    return "\n".join(t for t in texts if t), pictures


def _user(blocks: list, vision: bool) -> list[dict]:
    """A user turn: each tool_result is a tool message (in order), then whatever
    else the turn held as one user message."""
    tool_messages: list[dict] = []
    parts: list[dict] = []
    dropped = False
    for block in blocks:
        kind = _get(block, "type")
        if kind == "tool_result":
            text, pictures = _result_parts(block)
            if pictures and not vision:
                text = (text + "\n" if text else "") + NO_PICTURE.format(model=llm.MODEL)
                pictures = []
            tool_messages.append({"role": "tool", "tool_call_id": str(_get(block, "tool_use_id", "")),
                                  "content": text or "(no output)"})
            parts.extend(pictures)
        elif kind == "text":
            parts.append({"type": "text", "text": str(_get(block, "text", "") or "")})
        elif kind == "image":
            image = _image_part(block)
            if image and vision:
                parts.append(image)
            else:
                dropped = True
    if dropped:
        parts.append({"type": "text", "text": NO_PICTURE.format(model=llm.MODEL)})
    out = list(tool_messages)
    if parts:
        only_text = all(p["type"] == "text" for p in parts)
        out.append({"role": "user",
                    "content": "\n\n".join(p["text"] for p in parts) if only_text else parts})
    return out


# ─── chat completions -> a Turn of neutral blocks ───────────────────────────

_STOP = {"tool_calls": "tool_use", "function_call": "tool_use", "stop": "end_turn",
         "length": "max_tokens", "content_filter": "refusal"}


def parse_arguments(raw) -> tuple[dict, str]:
    """A call's arguments as a dict, and "" — or {} and a sentence saying what
    was wrong, for the loop to hand back to the model."""
    if isinstance(raw, dict):
        return raw, ""
    text = (raw or "").strip()
    if not text:
        return {}, ""
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    try:
        value = json.loads(text)
    except ValueError as exc:
        return {}, (f"The arguments of that call were not valid JSON ({exc}). "
                    f"Send the call again with a single JSON object.")
    if not isinstance(value, dict):
        return {}, "The arguments of that call must be a JSON object. Send the call again."
    return value, ""


def read_chat(response) -> AC.Turn:
    """A `Turn` from a chat completion (or anything shaped like one)."""
    choices = _get(response, "choices", []) or []
    choice = choices[0] if choices else {}
    message = _get(choice, "message", {}) or {}
    text = str(_get(message, "content", "") or "").strip()
    turn = AC.Turn()
    blocks: list = []
    if text:
        blocks.append({"type": "text", "text": text})
    for n, call in enumerate(_get(message, "tool_calls", []) or [], 1):
        function = _get(call, "function", {}) or {}
        arguments, error = parse_arguments(_get(function, "arguments", ""))
        call_id = str(_get(call, "id", "") or f"call_{n}")
        name = str(_get(function, "name", "") or "")
        turn.calls.append(AC.ToolCall(id=call_id, name=name, input=arguments, error=error))
        block = {"type": "tool_use", "id": call_id, "name": name, "input": arguments}
        extra = _get(call, "extra_content")
        if isinstance(extra, dict) and extra:
            block["extra_content"] = extra       # kept for `_assistant`, which sends it back
        blocks.append(block)
    finish = str(_get(choice, "finish_reason", "") or "")
    turn.stop_reason = _STOP.get(finish, finish)
    if turn.calls and turn.stop_reason in ("end_turn", ""):
        turn.stop_reason = "tool_use"        # several hosts say "stop" with tool calls
    turn.text, turn.content = text, blocks
    usage = _get(response, "usage")
    prompt, completion = (_get(usage, "prompt_tokens", 0), _get(usage, "completion_tokens", 0))
    details = _get(usage, "prompt_tokens_details")
    cached = _get(details, "cached_tokens", 0) if details is not None else 0
    num = lambda v: int(v) if isinstance(v, (int, float)) else 0  # noqa: E731
    turn.cache_read = num(cached)
    turn.input_tokens = max(0, num(prompt) - turn.cache_read)
    turn.output_tokens = num(completion)
    return turn
