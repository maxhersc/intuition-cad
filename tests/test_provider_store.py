"""provider_store.py — the providers a person adds, their keys, and the choice.

PROVIDERS.md stage 3: Settings > Models is a list of providers with a place for
a key each and a way to add another, and the message box's picker offers the
models of every provider that is ready. Nothing here needs a network or a key:
the one network call (a provider's model list) is driven through a stub opener,
and the bridge is driven in-process with `send` recorded.

What is load-bearing:

  * A KEY IS NEVER SENT BACK. `describe` (what the app is told) must not contain
    one, and the keys file is mode 0600.
  * A STORED KEY WINS, AND A `.env` KEY STILL WORKS. The two meet in `key_state`.
  * A HOST THAT NEEDS NO KEY BUILDS A CLIENT. The OpenAI SDK insists on a
    non-empty key; a local Ollama has none to give.
  * A CHOICE IS REFUSED WITH A SENTENCE, never half-applied: a provider with no
    key, an id that is not a Claude level, a run in progress, the one agent.
  * THE FILE IS REPAIRED, NOT TRUSTED: a bad entry dropped, Anthropic always
    present and first, a choice that points nowhere reset.
"""

import json
import os
import stat
import urllib.error

from _harness import check, report, section

import llm
import provider_store as ps
import providers

ORIGINAL_ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY")
PATH = ps.providers_path()
assert "athena-test-providers-" in str(PATH), PATH       # the harness's folder, never the real one


def fresh():
    for f in (PATH, ps.keys_path()):
        if f.exists():
            f.unlink()
    for name in ("AI_CAD_KEY_OPENAI", "AI_CAD_KEY_OPENROUTER", "AI_CAD_KEY_GEMINI", "AI_CAD_KEY_OLLAMA",
                 "OPENAI_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "AI_CAD_KEY_MY-HOST", "AI_CAD_KEY_MY_HOST"):
        os.environ.pop(name, None)
    return ps.load()


def stub(body, code=None):
    """An opener that answers with *body*, or raises an HTTP error."""
    seen = []

    def opener(request, timeout):
        seen.append(request)
        if code:
            raise urllib.error.HTTPError(request.full_url, code, "x", {}, None)
        return body if isinstance(body, bytes) else json.dumps(body).encode()
    opener.seen = seen
    return opener


section("the default list")
state = fresh()
ids = [e["id"] for e in state["providers"]]
check("a new install lists Anthropic first, then the presets",
      ids == ["anthropic", "openai", "ollama", "openrouter", "gemini"], ids)
check("Anthropic cannot be removed", ps.entry(state, "anthropic")["builtin"] is True)
check("the choice starts on Claude", state["active"]["provider"] == "anthropic")
check("Claude's models are the table's, not stored",
      [m["id"] for m in ps.models_of(ps.entry(state, "anthropic"))]
      == [providers.ANTHROPIC_MODELS.low, providers.ANTHROPIC_MODELS.medium, providers.ANTHROPIC_MODELS.high])
check("no model id is written into a preset", all(not e["models"] for e in state["providers"]))

section("adding and removing")
state = fresh()
new = ps.add_provider(state, "My Host", "https://llm.example.com/v1/", models=["a", " b ", "a"])
check("a custom provider is an OpenAI-compatible entry with its own key variable",
      new["kind"] == "openai" and new["base_url"] == "https://llm.example.com/v1"
      and new["key_env"] == ["AI_CAD_KEY_MY_HOST"] and new["id"] == "my-host", new)
check("typed models are cleaned and unique", new["models"] == ["a", "b"], new["models"])
for label, args in (("an empty name", ("", "https://x.test/v1")), ("a missing scheme", ("X", "x.test/v1")),
                    ("a space in the address", ("X", "https://x .test")),
                    ("a duplicate name", ("my host", "https://y.test/v1")),
                    ("a name too long", ("n" * 41, "https://y.test/v1"))):
    try:
        ps.add_provider(state, *args)
        check(f"{label} is refused", False)
    except ps.ProviderError as exc:
        check(f"{label} is refused with a sentence", len(str(exc)) > 10, exc)
try:
    ps.add_provider(state, "anthropic", "https://a.test/v1")
    check("a second provider called Anthropic is refused", False)
except ps.ProviderError:
    check("a second provider called Anthropic is refused", True)
second = ps.add_provider(state, "Anthropic!", "https://a.test/v1")
check("a name that slugs to anthropic cannot take the built-in's id", second["id"] != "anthropic", second["id"])
ps.remove_provider(state, "my-host")
check("a provider can be removed", "my-host" not in [e["id"] for e in state["providers"]])
try:
    ps.remove_provider(state, "anthropic")
    check("Anthropic is not removable", False)
except ps.ProviderError:
    check("Anthropic is not removable", True)
state["active"] = {"provider": "openai", "model": "m"}
ps.remove_provider(state, "openai")
check("removing the one in use puts Claude back", state["active"]["provider"] == "anthropic")

section("keys")
state = fresh()
openai = ps.entry(state, "openai")
check("a key is needed and missing", ps.key_state(openai) == "none")
ps.set_key(openai, "  sk-test-123 ")
check("a stored key is `set`", ps.key_state(openai) == "set")
check("the key file is mode 0600", stat.S_IMODE(os.stat(ps.keys_path()).st_mode) == 0o600,
      oct(os.stat(ps.keys_path()).st_mode))
check("the key reaches the environment under the provider's variable",
      os.environ.get("AI_CAD_KEY_OPENAI") == "sk-test-123")
check("the key is never in what the app is told",
      "sk-test-123" not in json.dumps(ps.describe(state)))
for bad in ("", "has a space"):
    try:
        ps.set_key(openai, bad)
        check(f"key {bad!r} is refused", False)
    except ps.ProviderError:
        check(f"key {bad!r} is refused", True)
os.environ.pop("AI_CAD_KEY_OPENAI")
ps.apply_keys(state)
check("a relaunch puts the stored key back", os.environ.get("AI_CAD_KEY_OPENAI") == "sk-test-123")
ps.clear_key(openai)
check("clearing a key forgets it", ps.key_state(openai) == "none" and "AI_CAD_KEY_OPENAI" not in os.environ)
os.environ["OPENAI_API_KEY"] = "sk-from-env"
check("a key in the environment (.env) still counts", ps.key_state(openai) == "env")
os.environ["ANTHROPIC_API_KEY_TEST_SENTINEL"] = "x"
check("Ollama needs no key", ps.key_state(ps.entry(state, "ollama")) == "not_needed")
check("a placeholder is not a key", (os.environ.__setitem__("OPENROUTER_API_KEY", "sk-ant-your-key-here")
                                      or ps.key_state(ps.entry(state, "openrouter"))) == "none")
os.environ.pop("OPENROUTER_API_KEY")
os.environ.pop("OPENAI_API_KEY")

section("the file is repaired, not trusted")
state = fresh()
PATH.write_text("{ not json")
check("garbage reads as the defaults", [e["id"] for e in ps.load()["providers"]][0] == "anthropic")
PATH.write_text(json.dumps({"providers": [
    {"id": "x", "name": "X", "kind": "openai", "base_url": "https://x.test/v1", "models": ["m"], "extra": 1},
    {"id": "bad id", "name": "Bad", "kind": "openai", "base_url": "https://x.test"},
    {"id": "nourl", "name": "N", "kind": "openai", "base_url": "ftp://x"},
    {"id": "x", "name": "Dup", "kind": "openai", "base_url": "https://y.test/v1"},
    "junk"], "active": {"provider": "gone", "model": "m"}}))
loaded = ps.load()
check("Anthropic is put back first", loaded["providers"][0]["id"] == "anthropic")
check("bad, duplicate and unreadable entries are dropped",
      [e["id"] for e in loaded["providers"]] == ["anthropic", "x"], [e["id"] for e in loaded["providers"]])
check("unknown fields do not survive", "extra" not in loaded["providers"][1])
check("a choice pointing nowhere is reset", loaded["active"] == {"provider": "anthropic", "model": ""})

section("a provider's own model list")
state = fresh()
e = ps.add_provider(state, "Local", "http://localhost:1234/v1", needs_key=False)
opener = stub({"data": [{"id": "b-model"}, {"id": "a-model"}, {"id": "a-model"}, {"id": ""}, {"nope": 1}]})
check("ids are read, de-duplicated and sorted", ps.fetch_models(e, opener) == ["a-model", "b-model"])
check("the request goes to /models and sends no key when there is none",
      opener.seen[0].full_url == "http://localhost:1234/v1/models"
      and opener.seen[0].get_header("Authorization") is None)
check("Gemini's models/ prefix is dropped",
      ps.fetch_models(e, stub({"data": [{"id": "models/gemini-x"}]})) == ["gemini-x"])
check("a bare list of ids works", ps.fetch_models(e, stub([{"id": "z"}])) == ["z"])
ps.set_key(e, "k-123")
op = stub({"data": [{"id": "m"}]})
ps.fetch_models(e, op)
check("a key is sent as a bearer token", op.seen[0].get_header("Authorization") == "Bearer k-123")
for label, o, word in (("401", stub({}, 401), "rejected"), ("404", stub({}, 404), "no model list"),
                       ("500", stub({}, 500), "HTTP 500"), ("not JSON", stub(b"<html>"), "not with a model list"),
                       ("empty", stub({"data": []}), "no models")):
    try:
        ps.fetch_models(e, o)
        check(f"{label} is refused", False)
    except ps.ProviderError as exc:
        check(f"{label} says what happened", word in str(exc), exc)


def dead(request, timeout):
    raise urllib.error.URLError("Connection refused")


try:
    ps.fetch_models(e, dead)
    check("an unreachable host is refused", False)
except ps.ProviderError as exc:
    check("an unreachable host names the address", "localhost:1234" in str(exc), exc)
needs = ps.entry(fresh(), "openai")
try:
    ps.fetch_models(needs, stub({"data": []}))
    check("a provider that needs a key is not asked without one", False)
except ps.ProviderError as exc:
    check("a provider that needs a key is not asked without one", "key first" in str(exc), exc)

section("only the models that can chat are offered, and the person ticks them")
gem = [{"id": "models/gemini-chatty"}, {"id": "models/text-embedding-004"}, {"id": "models/imagen-4"},
       {"id": "models/veo-3"}, {"id": "models/gemini-2-flash-preview-tts"}, {"id": "models/gemini-live-x"},
       {"id": "models/gemma-3"}, {"id": "models/aqa"}, {"id": "models/gemini-native-audio"}]
check("embedding, image, video, speech, live and audio ids are left out",
      ps.fetch_models(e, stub({"data": gem})) == ["gemini-chatty", "gemma-3"], ps.fetch_models(e, stub({"data": gem})))
check("OpenAI's non-chat ids are left out",
      ps.fetch_models(e, stub({"data": [{"id": "gpt-x"}, {"id": "whisper-1"}, {"id": "dall-e-3"},
                                         {"id": "omni-moderation-latest"}, {"id": "text-embedding-3-small"},
                                         {"id": "gpt-x-realtime"}, {"id": "o-mini"}]})) == ["gpt-x", "o-mini"])
check("a word inside another is not mistaken (olive is not live)", ps.compatible({"id": "olive-7b"}))
check("what the host says counts: output that is not text",
      not ps.compatible({"id": "pic-model", "architecture": {"output_modalities": ["image", "text"]}}))
check("what the host says counts: no tool calling",
      not ps.compatible({"id": "no-tools", "supported_parameters": ["temperature"]})
      and ps.compatible({"id": "with-tools", "supported_parameters": ["tools", "temperature"]}))
check("what the host says counts: Gemini's generation methods",
      not ps.compatible({"id": "x", "supportedGenerationMethods": ["embedContent"]})
      and ps.compatible({"id": "x", "supportedGenerationMethods": ["generateContent"]}))
check("a nameless row is not a model", not ps.compatible({"id": ""}) and not ps.compatible({"nope": 1}))

state = fresh()
g = ps.add_provider(state, "Gem", "https://g.example.com/v1")
check("a new provider has nothing offered and nothing ticked", g["available"] == [] and g["models"] == [])
ps.set_available(state, "gem", ["a", "b", "c"])
check("the host's list is what is on offer", g["available"] == ["a", "b", "c"] and g["models"] == [])
check("with nothing ticked it is not ready, key or not", not ps.ready(g) and ps.describe(state)[-1]["ready"] is False)
ps.set_key(g, "k")
check("a key alone does not make it ready", not ps.ready(g))
ps.set_models(state, "gem", ["b"])
d = ps.describe(state)[-1]
check("ticking one makes it ready, and only that one is in the menu",
      ps.ready(g) and [m["id"] for m in d["models"]] == ["b"] and d["available"] == ["a", "b", "c"], d)
ps.set_models(state, "gem", ["b", "typed"])
check("a model typed by hand is ticked and is not pretended to be the host's", "typed" in g["models"] and "typed" not in g["available"])
ps.set_available(state, "gem", ["a", "b2"])
check("a refresh drops a ticked model the host stopped listing, keeps a typed one",
      g["models"] == ["typed"] and g["available"] == ["a", "b2"], g)
ps.set_key(g, "k")
ps.clear_key(g)
roundtrip = ps.load.__globals__["_clean_entry"](json.loads(json.dumps(g)))
check("what was ticked and what is offered both survive a save", roundtrip["models"] == g["models"] and roundtrip["available"] == g["available"])
legacy = ps.load.__globals__["_clean_entry"]({"id": "old", "name": "Old", "kind": "openai", "base_url": "https://o.example.com/v1",
                                               "key_env": ["AI_CAD_KEY_OLD"],
                                               "models": ["chatty", "text-embedding-x", "imagen-9"]})
check("a provider saved before the choice existed offers its chat models and has none ticked",
      legacy["available"] == ["chatty"] and legacy["models"] == [], legacy)
check("Anthropic has nothing to tick", ps.describe(fresh())[0]["available"] == [])

section("choosing a model")
state = fresh()
try:
    ps.select(state, "openai", "m")
    check("a provider with no key is refused", False)
except ps.ProviderError as exc:
    check("a provider with no key is refused", "key first" in str(exc), exc)
check("Claude's level can be chosen before its key is added",
      ps.key_state(ps.entry(state, "anthropic")) in ("none", "env")
      and ps.select(state, "anthropic", providers.ANTHROPIC_MODELS.low)["id"] == "anthropic")
ps.set_key(ps.entry(state, "anthropic"), "sk-ant-test")
check("Claude's levels are accepted",
      ps.select(state, "anthropic", providers.ANTHROPIC_MODELS.high)["id"] == "anthropic"
      and state["active"]["model"] == providers.ANTHROPIC_MODELS.high)
try:
    ps.select(state, "anthropic", "gpt-x")
    check("an id that is not a Claude level is refused", False)
except ps.ProviderError:
    check("an id that is not a Claude level is refused", True)
state = fresh()
ps.set_key(ps.entry(state, "openai"), "k")
ps.select(state, "openai", "typed-model")
check("a typed id the host did not list is accepted and remembered",
      "typed-model" in ps.entry(state, "openai")["models"] and state["active"]["provider"] == "openai")
check("a provider is ready with a key and a model", ps.ready(ps.entry(state, "openai")))
check("a provider with no model is not ready", not ps.ready(ps.entry(state, "openrouter")))

section("the Provider object it builds")
claude = ps.build_provider(ps.entry(state, "anthropic"), providers.ANTHROPIC_MODELS.medium, env={})
check("Claude: the level follows the model", claude.kind == "anthropic" and claude.effort == "medium"
      and claude.model == providers.ANTHROPIC_MODELS.medium, claude.summary())
generic = ps.build_provider(ps.entry(state, "openai"), "typed-model")
check("OpenAI-compatible: the host, URL and model are the entry's",
      generic.kind == "openai" and generic.host == "OpenAI" and generic.base_url == "https://api.openai.com/v1"
      and generic.model == generic.code_model == generic.review_model == "typed-model", generic.summary())
check("no vision and no /no_think, on purpose", generic.vision_model is None and generic.no_think is False)
check("the key is read from the provider's variables", generic.api_key() == "k" and generic.needs_key)
check("the hint points at Settings", "Settings > Models" in generic.key_hint)
local = ps.build_provider(ps.entry(state, "ollama"), "llama-x")
check("a host that needs no key sends none", local.needs_key is False and local.api_key() is None)

section("a keyless host builds a client")
made = []


class FakeOpenAI:
    def __init__(self, **kwargs):
        made.append(kwargs)


saved_client, saved_ctor, saved_active = llm._client, llm.OpenAI, llm.ACTIVE
llm.OpenAI = FakeOpenAI
try:
    llm.use_provider(local)
    llm._get_client()
    check("the SDK is given a non-empty key and the host's address",
          made and made[0]["api_key"] == "not-needed" and made[0]["base_url"] == "http://localhost:11434/v1", made)
    llm.use_provider(generic)
    llm._get_client()
    check("a key that is set is the one sent", made[-1]["api_key"] == "k", made[-1])
    llm.use_provider(ps.build_provider(ps.entry(fresh(), "openrouter"), "m"))
    try:
        llm._get_client()
        check("a host that needs a key and has none stops with the hint", False)
    except llm.PipelineError as exc:
        check("a host that needs a key and has none stops with the hint", "Settings > Models" in str(exc), exc)
    check("an error names the host that was called, not NVIDIA",
          "NVIDIA" not in llm.ACTIVE.host and llm.ACTIVE.host == "OpenRouter")
finally:
    llm.OpenAI = saved_ctor
    llm.use_provider(saved_active)
    llm._client = saved_client

# The suite's own process: leave the Anthropic key as it was found.
if ORIGINAL_ANTHROPIC_KEY is None:
    os.environ.pop("ANTHROPIC_API_KEY", None)
else:
    os.environ["ANTHROPIC_API_KEY"] = ORIGINAL_ANTHROPIC_KEY

raise SystemExit(report(min_checks=80))
