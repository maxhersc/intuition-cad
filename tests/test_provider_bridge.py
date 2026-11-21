"""The bridge's provider commands, driven in-process with `send` recorded.

Settings > Models and the message box's picker reach the pipeline through
`gui_bridge.Bridge`: `provider_add` / `provider_edit` / `provider_remove` /
`provider_refresh`, `set` with a provider and a model, and `restore_provider`
at hello. The Swift side only draws what these events say, so what matters is
here: what is sent (and that a key never is), what is refused with a sentence,
and that a choice reaches `llm.ACTIVE` and survives a relaunch.

No network and no model: the model list is a stub, and the run guard is a
thread that is merely alive.
"""

import json
import os
import threading

from _harness import check, report, section

import gui_bridge
import llm
import provider_store as ps
import providers

saved_active = llm.ACTIVE
saved_env = {k: os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "AI_CAD_AGENT", "AI_CAD_PROVIDER", "AI_CAD_EFFORT")}
for k in ("AI_CAD_AGENT", "AI_CAD_PROVIDER", "AI_CAD_EFFORT"):
    os.environ.pop(k, None)
for f in (ps.providers_path(), ps.keys_path()):
    if f.exists():
        f.unlink()
for k in ("AI_CAD_KEY_OPENAI", "OPENAI_API_KEY", "AI_CAD_KEY_MY_HOST"):
    os.environ.pop(k, None)


def make():
    """A bridge whose events are collected, and whose model-list thread runs inline."""
    b = gui_bridge.Bridge()
    b.events = []
    b.send = lambda kind, **data: b.events.append({"kind": kind, **data})
    b.spawn = lambda work, name: work()
    return b


def last(b, kind):
    return next((e for e in reversed(b.events) if e["kind"] == kind), None)


def notices(b):
    return [e["text"] for e in b.events if e["kind"] == "notice"]


real_fetch = ps.fetch_models
ps.fetch_models = lambda e, *a, **k: ["m-one", "m-two"]
real_thread = threading.Thread


try:
    section("the provider event")
    b = make()
    info = b.provider_info()
    check("the event lists every provider with its state", [p["id"] for p in info["providers"]][:2] == ["anthropic", "openai"])
    check("the event says which is in use", info["active"]["provider"] == "anthropic")
    check("no key is in the event", "sk-" not in json.dumps(info))

    section("adding a provider and its key")
    b.provider_command({"cmd": "provider_add", "name": "My Host", "base_url": "https://llm.example.com/v1", "key": "sk-secret-1"})
    res = last(b, "provider_result")
    check("it is added", res["ok"] and res["id"] == "my-host", res)
    mine = next(p for p in last(b, "provider")["provider"]["providers"] if p["id"] == "my-host")
    check("the host's models are on offer to tick", mine["available"] == ["m-one", "m-two"], mine)
    check("none is in the menu until the person ticks it", mine["models"] == [] and not mine["ready"] and mine["key"] == "set", mine)
    check("the pane is told to tick", "Tick" in last(b, "provider_result")["message"], last(b, "provider_result"))
    b.provider_command({"cmd": "provider_edit", "id": "my-host", "models": ["m-one", "m-two"]})
    mine = next(p for p in last(b, "provider")["provider"]["providers"] if p["id"] == "my-host")
    check("ticked, it is ready: a key and models", mine["ready"] and [m["id"] for m in mine["models"]] == ["m-one", "m-two"], mine)
    b.provider_command({"cmd": "provider_refresh", "id": "my-host"})
    mine = next(p for p in last(b, "provider")["provider"]["providers"] if p["id"] == "my-host")
    check("a refresh keeps what was ticked", [m["id"] for m in mine["models"]] == ["m-one", "m-two"], mine)
    check("the key is not in any event sent",
          all("sk-secret-1" not in json.dumps(e) for e in b.events))
    check("it is saved to the file", "my-host" in ps.providers_path().read_text())
    b.provider_command({"cmd": "provider_add", "name": "Bad", "base_url": "nope"})
    check("a bad address is refused in the pane's words",
          last(b, "provider_result")["ok"] is False and "http" in last(b, "provider_result")["message"])

    section("choosing a model from any provider")
    b.events.clear()
    b.choose_model("my-host", "m-two")
    check("the model is in force", llm.ACTIVE.name == "my-host" and llm.ACTIVE.model == "m-two" and llm.ACTIVE.kind == "openai",
          llm.ACTIVE.summary())
    check("the answer names it", last(b, "provider")["provider"]["active"] == {"provider": "my-host", "model": "m-two"})
    check("the choice is saved", json.loads(ps.providers_path().read_text())["active"] == {"provider": "my-host", "model": "m-two"})
    check("the key is what that provider reads", llm.ACTIVE.api_key() == "sk-secret-1")

    b.events.clear()
    b.choose_model("openai", "m")
    check("a provider with no key is refused", any("key first" in n for n in notices(b)), notices(b))
    check("...and nothing changed", llm.ACTIVE.name == "my-host")

    os.environ["AI_CAD_AGENT"] = "one"
    b.events.clear()
    b.choose_model("my-host", "m-one")
    check("the one agent runs on any provider: nothing refuses the choice",
          not notices(b) and llm.ACTIVE.model == "m-one", notices(b))
    b.choose_model("my-host", "m-two")
    os.environ.pop("AI_CAD_AGENT")

    b.worker = real_thread(target=lambda: None)
    b.events.clear()
    b.choose_model("my-host", "m-one")
    check("a run in progress holds the choice", any("finish" in n for n in notices(b)) and llm.ACTIVE.model == "m-two", notices(b))
    b.provider_command({"cmd": "provider_remove", "id": "my-host"})
    check("so does removing the provider in use", last(b, "provider_result")["ok"] is False)
    b.worker = None

    section("Claude through the same picker")
    os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
    b.choose_model("anthropic", providers.ANTHROPIC_MODELS.high)
    check("a level is chosen by its model", llm.ACTIVE.kind == "anthropic" and llm.ACTIVE.effort == "high", llm.ACTIVE.summary())
    b.events.clear()
    b.set_effort("low")
    check("the older effort command still works", llm.ACTIVE.effort == "low" and llm.ACTIVE.model == providers.ANTHROPIC_MODELS.low)

    section("a relaunch puts the choice back")
    b.choose_model("my-host", "m-one")
    llm.use_provider(saved_active)
    b2 = make()
    b2.restore_provider()
    check("the saved provider and model are in force again", llm.ACTIVE.name == "my-host" and llm.ACTIVE.model == "m-one", llm.ACTIVE.summary())
    llm.use_provider(saved_active)
    os.environ["AI_CAD_PROVIDER"] = "nvidia"
    b3 = make()
    b3.restore_provider()
    check("the environment naming a host outright wins", llm.ACTIVE.name == saved_active.name)
    os.environ.pop("AI_CAD_PROVIDER")
    ps.entry(b3.providers_state, "my-host")
    b4 = make()
    ps.clear_key(ps.entry(b4.providers_state, "my-host"))
    b4.restore_provider()
    check("a provider whose key is gone leaves Claude in force", llm.ACTIVE.name == saved_active.name, llm.ACTIVE.summary())

    section("editing and removing")
    b = make()
    b.provider_command({"cmd": "provider_edit", "id": "my-host", "key": "sk-secret-2"})
    check("a key can be replaced", last(b, "provider_result")["ok"] and llm.os.environ.get("AI_CAD_KEY_MY_HOST") == "sk-secret-2")
    b.provider_command({"cmd": "provider_edit", "id": "my-host", "models": ["x", "y", "x"]})
    mine = next(p for p in last(b, "provider")["provider"]["providers"] if p["id"] == "my-host")
    check("the model list can be typed", [m["id"] for m in mine["models"]] == ["x", "y"])
    b.provider_command({"cmd": "provider_edit", "id": "my-host", "clear_key": True})
    check("a key can be removed", "AI_CAD_KEY_MY_HOST" not in os.environ)
    b.provider_command({"cmd": "provider_remove", "id": "anthropic"})
    check("Anthropic is not removable", last(b, "provider_result")["ok"] is False)
    b.provider_command({"cmd": "provider_remove", "id": "my-host"})
    check("another provider is", last(b, "provider_result")["ok"] and "my-host" not in [p["id"] for p in last(b, "provider")["provider"]["providers"]])
    b.provider_command({"cmd": "provider_edit", "id": "nobody", "key": "k"})
    check("an unknown provider is a sentence, not a crash", last(b, "provider_result")["ok"] is False)
finally:
    ps.fetch_models = real_fetch
    llm.use_provider(saved_active)
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

raise SystemExit(report(min_checks=32))
