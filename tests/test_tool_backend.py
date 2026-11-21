"""tool_backend.py — one tool-use turn on any provider, in the loops' own shape.

The one agent, its workers and its tree keep their conversation as Anthropic's
content blocks and append them to a list. `tool_backend` translates that list to
chat-completions messages for any other provider and reads the reply back into
the same `Turn`. Nothing here needs a network: the client is a recording stub.

What is load-bearing:

  * A TOOL RESULT IS A MESSAGE OF ITS OWN, one per call id, directly after the
    assistant message that made the calls. Anything else is a 400 on OpenAI.
  * A PICTURE NEVER REACHES A MODEL THAT CANNOT READ IT, and the model is told,
    not left guessing why none came.
  * ARGUMENTS THAT ARE NOT JSON ARE NOT RUN: the call carries a sentence, and
    the loop hands it back as the tool's error.
  * THE STOP REASONS ARE THE ONES THE LOOPS BRANCH ON, including a host that
    says `stop` while returning tool calls.
  * ON CLAUDE NOTHING CHANGES: `create` and `read` are the SDK helpers.
"""

import json
import types

from _harness import check, report, section

import anthropic_client as AC
import llm
import providers
import tool_backend as TB

saved = llm.ACTIVE
OPENAI = providers.openai_compatible_provider("box", "Box", "http://box.test/v1", "model-x")
VISION = OPENAI.__class__(**{**OPENAI.__dict__, "vision_model": "model-x"})

TOOLS = [{"name": "state", "description": "Read the part.", "input_schema": {
              "type": "object", "properties": {"deep": {"type": "boolean"}}},
          "cache_control": {"type": "ephemeral"}},
         {"name": "done", "description": "Finish."}]
PNG = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}

try:
    section("tools")
    tools = TB.to_tools(TOOLS)
    check("a tool is an OpenAI function with its schema as parameters",
          tools[0] == {"type": "function", "function": {
              "name": "state", "description": "Read the part",
              "parameters": {"type": "object", "properties": {"deep": {"type": "boolean"}}}}}
          or tools[0]["function"]["parameters"] == TOOLS[0]["input_schema"], tools[0])
    check("the Anthropic cache breakpoint is not sent", "cache_control" not in json.dumps(tools))
    check("a tool with no schema gets an empty object one",
          tools[1]["function"]["parameters"] == {"type": "object", "properties": {}})

    section("the conversation")
    llm.use_provider(OPENAI)
    messages = [
        {"role": "user", "content": [PNG, {"type": "text", "text": "make a box"}]},
        {"role": "assistant", "content": [
            {"type": "text", "text": "Starting."},
            {"type": "tool_use", "id": "c1", "name": "state", "input": {"deep": True}},
            {"type": "tool_use", "id": "c2", "name": "done", "input": {}},
            {"type": "thinking", "thinking": "hm", "signature": "s"}]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "c1", "content": [PNG, {"type": "text", "text": "a box"}]},
            {"type": "tool_result", "tool_use_id": "c2", "content": "refused", "is_error": True},
            {"type": "text", "text": "a note"}]},
    ]
    chat = TB.to_chat("SYS", messages, vision=False)
    check("the system prompt is the first message", chat[0] == {"role": "system", "content": "SYS"})
    check("a first user turn with a picture it cannot read is words, with a note",
          chat[1]["role"] == "user" and isinstance(chat[1]["content"], str)
          and "make a box" in chat[1]["content"] and "cannot read pictures" in chat[1]["content"], chat[1])
    check("the assistant turn keeps its text and its calls, as JSON strings",
          chat[2]["role"] == "assistant" and chat[2]["content"] == "Starting."
          and [c["id"] for c in chat[2]["tool_calls"]] == ["c1", "c2"]
          and json.loads(chat[2]["tool_calls"][0]["function"]["arguments"]) == {"deep": True}, chat[2])
    check("a thinking block is not replayed", "thinking" not in json.dumps(chat))
    check("each result is a tool message right after, in order",
          [m["role"] for m in chat[3:5]] == ["tool", "tool"]
          and [m["tool_call_id"] for m in chat[3:5]] == ["c1", "c2"], chat[3:5])
    check("a picture inside a result is dropped for a model that cannot read it, with a note",
          "a box" in chat[3]["content"] and "cannot read pictures" in chat[3]["content"]
          and "image_url" not in json.dumps(chat))
    check("the rest of that turn follows as a user message", chat[5] == {"role": "user", "content": "a note"}, chat[5])

    llm.use_provider(VISION)
    chat = TB.to_chat(None, messages, vision=True)
    check("with vision the first picture is an image_url part",
          chat[0]["role"] == "user" and any(p["type"] == "image_url" and p["image_url"]["url"].startswith("data:image/png;base64,QUJD")
                                            for p in chat[0]["content"]), chat[0])
    check("a result's picture follows the tool messages, with the rest of that turn, as one user message",
          [m["role"] for m in chat[2:5]] == ["tool", "tool", "user"]
          and any(p["type"] == "image_url" for p in chat[4]["content"])
          and any(p.get("text") == "a note" for p in chat[4]["content"]), [m["role"] for m in chat])
    check("a string turn passes through", TB.to_chat(None, [{"role": "user", "content": "hi"}], True)
          == [{"role": "user", "content": "hi"}])
    check("a result with no text still has some", TB.to_chat(None, [{"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "z", "content": ""}]}], True)[0]["content"] == "(no output)")

    section("the reply")
    def reply(content=None, calls=None, finish="stop", usage=None):
        msg = types.SimpleNamespace(content=content, tool_calls=[
            types.SimpleNamespace(id=i, function=types.SimpleNamespace(name=n, arguments=a))
            for i, n, a in (calls or [])] or None)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg, finish_reason=finish)],
                                     usage=usage)

    turn = TB.read(reply("Done.", [("a", "state", '{"deep": true}')], "tool_calls",
                         types.SimpleNamespace(prompt_tokens=100, completion_tokens=20,
                                               prompt_tokens_details=types.SimpleNamespace(cached_tokens=40))))
    check("text and calls are read", turn.text == "Done." and [(c.id, c.name, c.input) for c in turn.calls]
          == [("a", "state", {"deep": True})], turn)
    check("tool_calls is tool_use", turn.stop_reason == "tool_use")
    check("the content is neutral blocks again, ready for the next turn",
          turn.content == [{"type": "text", "text": "Done."},
                           {"type": "tool_use", "id": "a", "name": "state", "input": {"deep": True}}], turn.content)
    check("tokens: cached ones are read, not double-counted",
          (turn.input_tokens, turn.output_tokens, turn.cache_read) == (60, 20, 40), turn)
    check("a content-only reply with `stop` is end_turn", TB.read(reply("ok")).stop_reason == "end_turn")
    check("`stop` with tool calls is tool_use",
          TB.read(reply(None, [("a", "done", "{}")], "stop")).stop_reason == "tool_use")
    check("length is max_tokens", TB.read(reply("cut", None, "length")).stop_reason == "max_tokens")
    check("content_filter is refusal", TB.read(reply(None, None, "content_filter")).stop_reason == "refusal")
    check("a call with no id gets one", TB.read(reply(None, [("", "done", "{}")], "tool_calls")).calls[0].id == "call_1")
    check("no usage reads as zero", TB.read(reply("x")).total_tokens == 0)
    bad = TB.read(reply(None, [("b", "state", "{not json")], "tool_calls")).calls[0]
    check("arguments that are not JSON are an error to hand back, not a guess",
          bad.error and "not valid JSON" in bad.error and bad.input == {}, bad)
    check("a fenced JSON object is read",
          TB.parse_arguments('```json\n{"a": 1}\n```') == ({"a": 1}, ""))
    check("empty arguments are an empty object", TB.parse_arguments("") == ({}, ""))
    check("a JSON list is an error", TB.parse_arguments("[1]")[1] != "")
    check("a dict (some hosts decode it) passes", TB.parse_arguments({"a": 1}) == ({"a": 1}, ""))
    check("a reply with no choices does not raise", TB.read(types.SimpleNamespace(choices=[], usage=None)).text == "")
    check("a ToolCall made the old way has no error", AC.ToolCall("i", "n", {}).error == "")

    section("create picks the wire by the provider in force")
    sent = []

    class Client:
        chat = types.SimpleNamespace(completions=types.SimpleNamespace(
            create=lambda **kw: sent.append(kw) or reply("hi")))

    llm.use_provider(OPENAI)
    out = TB.create(Client(), "model-x", "SYS", TOOLS, [{"role": "user", "content": "go"}])
    check("on another provider it is a chat-completions call with no max_tokens",
          sent[0]["model"] == "model-x" and "max_tokens" not in sent[0] and "max_completion_tokens" not in sent[0]
          and sent[0]["messages"][0]["role"] == "system" and sent[0]["tools"][0]["type"] == "function", sent[0].keys())
    check("and what comes back reads as a Turn", TB.read(out).text == "hi")
    sent.clear()
    TB.create(Client(), "m", None, None, [{"role": "user", "content": "go"}])
    check("no tools means no tools key", "tools" not in sent[0])

    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "low"}))
    used = []
    real = AC.create
    AC.create = lambda *a, **k: used.append(a) or "anthropic-message"
    try:
        check("on Claude it is the SDK helper, untouched", TB.create(object(), "m", "s", [], []) == "anthropic-message" and used)
    finally:
        AC.create = real
    anth = types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="yo")], stop_reason="end_turn",
                                 usage=types.SimpleNamespace(input_tokens=1, output_tokens=2,
                                                             cache_read_input_tokens=0, cache_creation_input_tokens=0))
    check("a Claude message reads with Claude's reader", TB.read(anth).text == "yo")
finally:
    llm.use_provider(saved)

section("a host's own note on a call (Gemini's thought_signature) goes back unchanged")
# Gemini's thinking models return `extra_content.google.thought_signature` on a
# tool call and answer HTTP 400 ("missing a thought_signature") to the next
# request if it is not sent back. Found 2026-11-21: every prompt in the app on
# gemini-3.5-flash failed on its second model call.
SIG = {"google": {"thought_signature": "EsEDCr4D"}}
signed = {"choices": [{"finish_reason": "tool_calls", "message": {
    "content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "state", "arguments": "{}"},
         "extra_content": SIG},
        {"id": "c2", "type": "function", "function": {"name": "state", "arguments": "{}"}}]}}]}
turn = TB.read_chat(signed)
check("the signature is kept on the block", turn.content[0].get("extra_content") == SIG)
check("a call without one gets none", "extra_content" not in turn.content[1])
sent = TB._assistant(turn.content)["tool_calls"]
check("the signature is sent back on the same call", sent[0].get("extra_content") == SIG)
check("and not invented on the other", "extra_content" not in sent[1])
check("a call with no note is sent as before",
      TB._assistant([{"type": "tool_use", "id": "c3", "name": "state", "input": {}}])["tool_calls"][0]
      == {"id": "c3", "type": "function", "function": {"name": "state", "arguments": "{}"}})

raise SystemExit(report(min_checks=41))
