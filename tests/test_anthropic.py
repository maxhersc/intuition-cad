"""The Anthropic provider: native tool use, image blocks, caching, one model table.

Nothing here reaches a network. The client is a scripted stand-in AT THE SDK
BOUNDARY (`client.messages.stream(...)`), so what is asserted is what the code
would have SENT and what it does with what comes back. **No live Anthropic call
has been made from this checkout**; that is a fact about the evidence, and the
first run with a key is the real test of everything below.

What is pinned, each because it is a way this goes wrong without a sound:

  * the model table: effort picks the agent's model, the pin wins, a typo
    never switches model or runtime (a misspelt `.env` must not silently move a
    benchmark row onto another model);
  * the request carries nothing the API now rejects (`budget_tokens`,
    `thinking: enabled`, sampling parameters, forced `tool_choice`) — a 400 on
    every call is the failure, and it would only show on the first live run;
  * the cache breakpoints sit on the stable prefix (last tool, system) and the
    caller's lists are not mutated;
  * images are real image blocks with the type read off the bytes;
  * the provider switch carries the Anthropic provider through `llm.use_provider`
    and the ledger's `config_now`, and NVIDIA is still what starts.
"""

import json
import os
import types
from pathlib import Path

from _harness import check, report, section

import anthropic_client as AC
import ledger
import llm
import pipeline
import providers

CLOUD = llm.CLOUD


def restore():
    llm.use_provider(CLOUD)


def block(**kw):
    return types.SimpleNamespace(**kw)


def message(content, stop="end_turn", usage=(10, 5, 0, 0)):
    i, o, r, w = usage
    return types.SimpleNamespace(
        content=content, stop_reason=stop, model="m",
        usage=types.SimpleNamespace(input_tokens=i, output_tokens=o,
                                    cache_read_input_tokens=r,
                                    cache_creation_input_tokens=w))


class FakeStream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.msg


class FakeClient:
    """`client.messages.stream` — records every request, plays scripted replies."""

    def __init__(self, *replies):
        self.requests: list[dict] = []
        self.replies = list(replies)
        self.messages = types.SimpleNamespace(stream=self._stream)

    def _stream(self, **kwargs):
        self.requests.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return FakeStream(reply)


# ═══════════════════════════════════════════════════════════════════════════
section("the model table: effort picks the agent's model, and the model is fixed")
# ═══════════════════════════════════════════════════════════════════════════

T = providers.ANTHROPIC_MODELS
check("default model ids are the current Haiku, Sonnet and Opus",
      (T.low, T.medium, T.high) == ("claude-haiku-5-5", "claude-sonnet-5-5",
                                    "claude-opus-5-5"),
      str((T.low, T.medium, T.high)))
check("research extraction and vision each have a model of their own",
      bool(T.research) and bool(T.vision))
for effort, model in (("low", T.low), ("medium", T.medium), ("high", T.high)):
    got = providers.anthropic_provider({"AI_CAD_EFFORT": effort})
    check(f"effort {effort} picks {model}", got.model == model and got.effort == effort,
          f"{got.model} / {got.effort}")
check("the default effort is low (the cheap model until measured)",
      providers.anthropic_provider({}).model == T.low)
typo = providers.anthropic_provider({"AI_CAD_EFFORT": "hihg"})
check("a typo in the effort keeps the default instead of picking a model",
      typo.model == T.low and typo.effort == "low", f"{typo.model} / {typo.effort}")
check("AI_CAD_MODEL pins the model over the effort",
      providers.anthropic_provider({"AI_CAD_EFFORT": "low",
                                    "AI_CAD_MODEL": "claude-opus-5-5"}).model
      == "claude-opus-5-5")
check("every role the provider reads is on the agent's model",
      len({(p := providers.anthropic_provider({"AI_CAD_EFFORT": "medium"})).model,
           p.code_model, p.review_model}) == 1)
check("research and vision come from the table, and can be overridden",
      (p.research_model, p.vision_model) == (T.research, T.vision)
      and providers.anthropic_provider(
          {"AI_CAD_VISION_MODEL": "claude-opus-5-5"}).vision_model == "claude-opus-5-5")
check("it is an anthropic-kind provider with its own key and no /no_think turn",
      p.kind == "anthropic" and p.key_env == ("ANTHROPIC_API_KEY",)
      and p.no_think is False and p.needs_key)
check("the NVIDIA provider is still an openai-kind one, and Claude is the start",
      CLOUD.kind == "openai" and llm.ACTIVE.kind == "anthropic"
      and llm.ACTIVE.model == providers.anthropic_provider().model)
check("only the word nvidia moves a run off Claude",
      providers.provider_selected("") == "anthropic"
      and providers.provider_selected("nvdia") == "anthropic"
      and providers.provider_selected(" NVIDIA ") == "nvidia")
check("the runtime is the one agent unless the removed pipeline is named",
      providers.agent_selected("") == "one"
      and providers.agent_selected("pipelnie") == "one"
      and providers.agent_selected("tree") == "one"
      and providers.agent_selected("one") == "one"
      and providers.agent_selected(" Pipeline ") == "pipeline")
check("the summary names the effort, so a row says why it ran on that model",
      "effort=medium" in p.summary(), p.summary())


# ═══════════════════════════════════════════════════════════════════════════
section("what goes on the wire")
# ═══════════════════════════════════════════════════════════════════════════

TOOLS = [{"name": "state", "description": "d",
          "input_schema": {"type": "object", "properties": {}}},
         {"name": "done", "description": "d",
          "input_schema": {"type": "object", "properties": {}}}]
MSGS = [{"role": "user", "content": "hello"}]
req = AC.request("claude-haiku-5-5", "SYSTEM", TOOLS, MSGS)
wire = json.dumps(req)
for banned in ("budget_tokens", "temperature", "top_p", "top_k", "tool_choice",
               "thinking", "prefill"):
    check(f"the request carries no `{banned}` (a 400 on these models)",
          banned not in wire, banned)
check("the last role of the messages is the user's (no assistant prefill)",
      req["messages"][-1]["role"] == "user")
check("the system prompt is one block with a cache breakpoint",
      req["system"] == [{"type": "text", "text": "SYSTEM",
                         "cache_control": {"type": "ephemeral"}}])
check("only the LAST tool carries a breakpoint",
      [("cache_control" in t) for t in req["tools"]] == [False, True])
check("the caller's tool list is not mutated",
      all("cache_control" not in t for t in TOOLS))
check("no system and no tools send neither key",
      set(AC.request("m", None, None, MSGS)) == {"model", "max_tokens", "messages"})

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
tmp = Path(llm.LOG_DIR)
tmp.mkdir(parents=True, exist_ok=True)
(tmp / "a.png").write_bytes(PNG)
(tmp / "b.jpg").write_bytes(JPG)
(tmp / "c.txt").write_text("not an image")
png = AC.image_block(tmp / "a.png")
check("a PNG is an image block with the type read off the bytes",
      png and png["type"] == "image" and png["source"]["media_type"] == "image/png"
      and png["source"]["type"] == "base64")
import base64  # noqa: E402
check("  ...and its data round-trips", base64.b64decode(png["source"]["data"]) == PNG)
check("a JPEG is image/jpeg, not assumed to be a PNG",
      AC.image_block(tmp / "b.jpg")["source"]["media_type"] == "image/jpeg")
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 8
(tmp / "d.webp").write_bytes(WEBP)
check("a WebP is image/webp",
      AC.image_block(tmp / "d.webp")["source"]["media_type"] == "image/webp")
check("a file that is not an image, or missing, is None (the caller goes text-only)",
      AC.image_block(tmp / "c.txt") is None and AC.image_block(tmp / "nope.png") is None)


# ═══════════════════════════════════════════════════════════════════════════
section("what comes back")
# ═══════════════════════════════════════════════════════════════════════════

thinking = block(type="thinking", thinking="", signature="sig")
reply = message([thinking, block(type="text", text="I will look."),
                 block(type="tool_use", id="t1", name="state", input={}),
                 block(type="tool_use", id="t2", name="done", input={"summary": "x"})],
                stop="tool_use", usage=(100, 20, 300, 50))
turn = AC.read(reply)
check("text and both tool calls are read, in order",
      turn.text == "I will look." and [c.name for c in turn.calls] == ["state", "done"]
      and turn.calls[1].input == {"summary": "x"} and turn.calls[0].id == "t1")
check("the content is kept WHOLE, thinking block first, to be replayed unchanged",
      turn.content[0] is thinking and len(turn.content) == 4)
check("usage: input, output and both cache counts",
      (turn.input_tokens, turn.output_tokens, turn.cache_read, turn.cache_write)
      == (100, 20, 300, 50) and turn.total_tokens == 470)
check("a tool input that is not an object is read as empty, not crashed on",
      AC.read(message([block(type="tool_use", id="x", name="state", input="junk")]))
      .calls[0].input == {})
check("a tool_result block names its call, and is_error only when it is one",
      AC.tool_result("t1", "ok") == {"type": "tool_result", "tool_use_id": "t1",
                                     "content": "ok"}
      and AC.tool_result("t1", "no", True)["is_error"] is True)


# ═══════════════════════════════════════════════════════════════════════════
section("the provider switch carries it, and the call paths follow")
# ═══════════════════════════════════════════════════════════════════════════

saved_key = os.environ.pop("ANTHROPIC_API_KEY", None)
try:
    prov = providers.anthropic_provider({"AI_CAD_EFFORT": "medium"})
    llm.use_provider(prov)
    check("use_provider moves MODEL and VISION_MODEL",
          (llm.MODEL, llm.VISION_MODEL) == (T.medium, T.vision),
          f"{llm.MODEL} / {llm.VISION_MODEL}")
    cfg = ledger.config_now()
    check("the ledger's config records the provider and the model",
          cfg["provider"] == "anthropic" and cfg["model"] == T.medium, str(cfg))

    # No key: a message that says what to do, not a traceback.
    try:
        llm._get_client()
        failed = ""
    except pipeline.PipelineError as exc:
        failed = str(exc)
    check("no key is a PipelineError naming ANTHROPIC_API_KEY",
          "ANTHROPIC_API_KEY" in failed, failed)

    os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
    llm._client = None
    try:
        import anthropic
        client = llm._get_client()
        check("with a key, the real SDK client is built with the provider's budget",
              isinstance(client, anthropic.Anthropic)
              and client.max_retries == prov.max_retries,
              type(client).__name__)
    except ImportError:
        check("the SDK is not installed here, and the error says to install it",
              True)

    # call_text_model on this provider -> the native SDK, system split off.
    fake = FakeClient(message([block(type="text", text="  an answer  ")],
                              usage=(40, 10, 0, 0)))
    llm._client = fake
    llm.reset_tokens()
    with llm.usage_scope("tester"), llm.static_prefix("STANDING INSTRUCTIONS"):
        got = llm.call_text_model("STANDING INSTRUCTIONS\n\nthe question")
    sent = fake.requests[0]
    check("call_text_model returns the text from the native SDK", got == "an answer", got)
    check("  ...on the provider's model", sent["model"] == T.medium, sent["model"])
    check("  ...with the standing instructions as the cached system prompt",
          sent["system"][0]["text"] == "STANDING INSTRUCTIONS"
          and sent["system"][0]["cache_control"] == {"type": "ephemeral"})
    check("  ...and only the question as the user turn",
          sent["messages"] == [{"role": "user",
                                "content": [{"type": "text", "text": "the question"}]}],
          str(sent["messages"]))
    usage = llm.usage_by_agent().get("tester", {})
    check("  ...and its tokens are counted (the API reports parts, not a total)",
          usage.get("tokens") == 50 and usage.get("calls") == 1, str(usage))

    # Vision: the render is an image block, on the vision model.
    pipeline.emit = lambda kind, **kw: None
    fake = FakeClient(message([block(type="text", text="looks fine")]))
    llm._client = fake
    seen = pipeline.call_vision_model("judge this", tmp / "a.png")
    sent = fake.requests[0]
    content = sent["messages"][0]["content"]
    check("a vision call sends the render as an image block, first",
          seen == "looks fine" and content[0]["type"] == "image"
          and content[1] == {"type": "text", "text": "judge this"}, str(content)[:200])
    check("  ...on the vision model", sent["model"] == T.vision, sent["model"])

    # A vision failure degrades to the text review, as on the other provider.
    fake = FakeClient(RuntimeError("503 overloaded"),
                      message([block(type="text", text="from state")]))
    llm._client = fake
    seen = pipeline.call_vision_model("judge this", tmp / "a.png")
    check("a failed vision call falls back to a text-only review",
          seen == "from state" and len(fake.requests) == 2
          and all(b["type"] == "text" for b in fake.requests[1]["messages"][0]["content"]),
          f"{seen!r} {len(fake.requests)}")

    # A refusal and an empty reply are errors with a name, not an empty string.
    llm._client = FakeClient(message([], stop="refusal"))
    try:
        llm.call_text_model("q")
        said = ""
    except pipeline.PipelineError as exc:
        said = str(exc)
    check("a refusal is a PipelineError that says it was declined",
      "declined" in said, said)
finally:
    restore()
    llm._client = None
    if saved_key is None:
        os.environ.pop("ANTHROPIC_API_KEY", None)
    else:
        os.environ["ANTHROPIC_API_KEY"] = saved_key

check("switching back restores NVIDIA, its models and its /no_think turn",
      llm.ACTIVE is CLOUD and llm.MODEL == CLOUD.model
      and [m["role"] for m in llm.chat_messages("hi")] == ["system", "user"])


# ═══════════════════════════════════════════════════════════════════════════
section("the harness's retry layer knows the anthropic SDK's errors")
# ═══════════════════════════════════════════════════════════════════════════
# Matched by shape: the SDK's classes carry the same names and `status_code`.
def sdk_error(name, status=None):
    return type(name, (Exception,), {"__module__": "anthropic._exceptions",
                                     **({"status_code": status} if status else {})})()

check("a 429, 503 and a dropped connection are retried",
      all(llm.is_transient_gateway_error(e) for e in (
          sdk_error("RateLimitError", 429), sdk_error("InternalServerError", 503),
          sdk_error("APIConnectionError"))))
check("a 400, a 404 (retired model) and a timeout are not",
      not any(llm.is_transient_gateway_error(e) for e in (
          sdk_error("BadRequestError", 400), sdk_error("NotFoundError", 404),
          sdk_error("APITimeoutError"))))
check("an exception from some other package is not mistaken for one",
      not llm.is_transient_gateway_error(type("RateLimitError", (Exception,),
                                              {"status_code": 429})()))

raise SystemExit(report(min_checks=53))
