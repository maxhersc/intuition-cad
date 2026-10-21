"""`/cloud` and `/local` — the switch, and the four ways half of it could move.

A provider here is not a model name. Moving to Ollama moves the base URL, the
API key rule, the retry budget, whether a `/no_think` system turn is sent and
whether there is a vision model at all — and CLAUDE.md's own worked example of
why that has to be one object is `NVIDIA_MODEL` and `NVIDIA_NO_THINK`, which
"are one configuration and changing one without the other lands on a
combination nothing has run".

So most of this module is about the SECOND half of a switch. Every check was
confirmed to fail with its mechanism reverted; the ones worth naming, because
they passed at first and were the reason a mutation was written:

* Asserting `llm.NO_THINK is False` after `/local` passes with `chat_messages`
  reading something else entirely. The check drives the real message builder.
* Asserting `llm.MODEL` changed passes with `pipeline` still holding its old
  import-time copies, which is the actual routing bug. The check asks
  `pipeline.model_for`.
* Asserting `VISION_MODEL is None` passes with `call_vision_model` attempting
  the call anyway — which is the 1646.8-second failure this is here to prevent.
  The check counts calls against a client that records them.
* Every command check passes with the command absent from ONE of the two front
  ends. Both dispatchers are driven.

Nothing here needs Ollama running. The reachable and not-pulled cases use a
stub `openai` module (`providers.probe` imports it inside the function for
exactly this reason) and the not-running case uses a port nothing listens on,
so the answers are the same on any machine.
"""

import sys
import types
from pathlib import Path

from _harness import check, report, section

import llm
import pipeline
import providers

CLOUD = llm.CLOUD


def restore():
    llm.use_provider(CLOUD)


class FakeClient:
    """Records what it was constructed with and what was asked of it."""

    made: list[dict] = []
    completions: list[str] = []

    def __init__(self, **kwargs):
        FakeClient.made.append(kwargs)
        self.models = types.SimpleNamespace(list=self._list)
        self.chat = types.SimpleNamespace(
            completions=types.SimpleNamespace(create=self._create))
        self._ids = kwargs.pop("_ids", ("qwen2.5-coder:7b",))

    def _list(self):
        return types.SimpleNamespace(
            data=[types.SimpleNamespace(id=i) for i in self._ids])

    def _create(self, **kwargs):
        FakeClient.completions.append(kwargs.get("model"))
        raise RuntimeError("no model is actually called here")


def with_fake_openai(ids):
    """Install a stub `openai` module whose client lists *ids*."""
    module = types.ModuleType("openai")

    class _C(FakeClient):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self._ids = tuple(ids)

    module.OpenAI = _C
    return module


# ═══════════════════════════════════════════════════════════════════════════
section("a provider is one object, and the switch moves all of it")
# ═══════════════════════════════════════════════════════════════════════════

local = providers.local()
check("the local provider is the model the user asked for",
      local.model == "qwen2.5-coder:7b", local.model)
check("  ...on Ollama's OpenAI-compatible endpoint, not a second SDK",
      local.base_url.endswith("/v1") and "11434" in local.base_url,
      local.base_url)
check("  ...with no vision model, because this one cannot see",
      local.vision_model is None)
check("  ...and no /no_think turn, because it is not a reasoning model",
      local.no_think is False)
check("  ...needing no API key", local.needs_key is False
      and local.api_key() == providers.NO_KEY_PLACEHOLDER)
check("the cloud provider does need one", CLOUD.needs_key is True)

# The retry budget is part of the provider and not shared. Two retries at a
# 300 s timeout is minutes spent discovering that a daemon on
# localhost is down — the same shape as the vision call that cost run
# 20260813_233134 1646.8 s before degrading.
check("the cloud keeps the budget tuned for a flaky shared gateway",
      (CLOUD.max_retries, CLOUD.timeout) == (2, 300.0))
check("  ...and local does not inherit it",
      local.max_retries < CLOUD.max_retries,
      f"{local.max_retries} vs {CLOUD.max_retries}")

try:
    llm.use_provider(local)
    check("the switch moves every text role together",
          (llm.MODEL, llm.CODE_MODEL, llm.REVIEW_MODEL)
          == (local.model, local.model, local.model),
          f"{llm.MODEL} / {llm.CODE_MODEL} / {llm.REVIEW_MODEL}")
    check("  ...and vision, as None rather than a string saying so",
          llm.VISION_MODEL is None)
    check("  ...and the switch, which is the half that gets left behind",
          llm.NO_THINK is False)
    check("  ...and ACTIVE names it", llm.ACTIVE.name == "local")

    # The consequence, not the flag. `llm.NO_THINK is False` passes with
    # `chat_messages` reading something else, and that function is what every
    # agent call actually goes through.
    roles = [m["role"] for m in llm.chat_messages("hello")]
    check("no /no_think system turn is sent on the local provider",
          roles == ["user"], str(roles))
finally:
    restore()
roles = [m["role"] for m in llm.chat_messages("hello")]
check("  ...and it comes back on /cloud", roles == ["system", "user"], str(roles))
check("/cloud restores what the process started with",
      (llm.MODEL, llm.NO_THINK) == (CLOUD.model, CLOUD.no_think))


# ═══════════════════════════════════════════════════════════════════════════
section("the client follows the switch, and so does the key rule")
# ═══════════════════════════════════════════════════════════════════════════
# Rebinding the names without dropping the cached client sends the new model's
# name to the OLD host, which fails as an unknown model rather than as a
# misconfiguration — so this asserts on what the client was BUILT with.

_saved_openai = llm.OpenAI
_saved_client = llm._client
_saved_env = {k: __import__("os").environ.pop(k, None)
              for k in ("NVIDIA_API_KEY", "NVIDIA_API_TOKEN")}
try:
    llm.OpenAI = FakeClient

    FakeClient.made.clear()
    llm.use_provider(providers.local())
    llm._get_client()
    built = FakeClient.made[-1]
    check("the client is rebuilt at the new base URL",
          built["base_url"] == local.base_url, str(built.get("base_url")))
    check("  ...with the provider's retry budget, not the gateway's",
          (built["max_retries"], built["timeout"])
          == (local.max_retries, local.timeout), str(built))
    check("  ...and a keyless host is not asked for an NVIDIA key",
          built["api_key"] == providers.NO_KEY_PLACEHOLDER, str(built))

    # Switching back must build a THIRD client. Reusing the local one would
    # send cloud model names to localhost.
    before = len(FakeClient.made)
    restore()
    raised = None
    try:
        llm._get_client()
    except llm.PipelineError as exc:
        raised = exc
    check("a cloud switch with no key still refuses, and says how to fix it",
          raised is not None and "build.nvidia.com" in str(raised), str(raised))
    check("  ...having not silently reused the local client",
          len(FakeClient.made) == before, f"{len(FakeClient.made)} vs {before}")
finally:
    llm.OpenAI = _saved_openai
    llm._client = _saved_client
    for key, value in _saved_env.items():
        if value is not None:
            __import__("os").environ[key] = value
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("the routing reads the switch, and the copies are gone")
# ═══════════════════════════════════════════════════════════════════════════
# `pipeline` used to copy the four model names at import. Every check above
# passes with those copies in place — they shadow `llm` for the only readers
# that matter — so this asks the router itself.

try:
    llm.use_provider(providers.local())
    for agent in ("geometryAgent", "designReviewAgent", "designPlannerAgent"):
        check(f"{agent} routes to the local model",
              pipeline.model_for(agent) == local.model,
              pipeline.model_for(agent))
finally:
    restore()
check("  ...and back to the cloud one afterwards",
      pipeline.model_for("geometryAgent") == CLOUD.code_model)


# ═══════════════════════════════════════════════════════════════════════════
section("a provider with no vision model is not CALLED, only reported")
# ═══════════════════════════════════════════════════════════════════════════
# The distinction the whole thing turns on. A vision model that FAILS spends
# the client's entire retry budget before degrading — measured at 1646.8 s and
# 1553.3 s in run 20260813_233134, 51% of its model time, for two reviews that
# came back text-only anyway. A provider known to have none must not re-buy it.

NOTES: list[str] = []
TEXT: list[str] = []
_saved_emit = pipeline.emit
_saved_text_call = llm.call_text_model
_saved_get_client = llm._get_client
_image = Path(__file__).resolve().parents[1] / "latest_render.png"
if not _image.exists():                 # the repo ships none; any bytes will do
    _image = Path(__file__).with_name("_probe_render.png")
    _image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
    _made_image = True
else:
    _made_image = False

try:
    pipeline.emit = lambda kind, **kw: NOTES.append(str(kw.get("text", "")))
    llm.call_text_model = lambda prompt, model=None: TEXT.append(model) or "{}"
    FakeClient.completions.clear()
    llm._get_client = lambda: FakeClient()

    llm.use_provider(providers.local())
    pipeline.call_vision_model("review this", _image, text_model=llm.MODEL)
    check("no vision call is attempted when the provider has none",
          FakeClient.completions == [], str(FakeClient.completions))
    check("  ...the review still happens, on the text path",
          TEXT == [local.model], str(TEXT))
    check("  ...and the note names the host rather than crying outage",
          any("Ollama" in n and "no vision model" in n for n in NOTES),
          str(NOTES))
    check("  ...which is NOT the wording a failed vision call uses",
          not any("unavailable" in n for n in NOTES), str(NOTES))

    # The control: with a vision model configured the call IS attempted, so the
    # check above is about the provider and not about the image being ignored.
    restore()
    FakeClient.completions.clear()
    TEXT.clear()
    pipeline.call_vision_model("review this", _image, text_model=llm.MODEL)
    check("a provider WITH a vision model still tries it",
          FakeClient.completions == [CLOUD.vision_model],
          str(FakeClient.completions))
finally:
    pipeline.emit = _saved_emit
    llm.call_text_model = _saved_text_call
    llm._get_client = _saved_get_client
    if _made_image:
        _image.unlink(missing_ok=True)
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("the probe answers the two ordinary local failures with the fix")
# ═══════════════════════════════════════════════════════════════════════════

dead = providers.Provider(name="local", host="Ollama",
                          base_url="http://127.0.0.1:1/v1",
                          model="qwen2.5-coder:7b", code_model="qwen2.5-coder:7b",
                          review_model="qwen2.5-coder:7b", vision_model=None,
                          no_think=False, max_retries=0, timeout=2.0,
                          cli="ollama")
found = providers.probe(dead, timeout=2.0)
check("nothing listening reads as the daemon being down", found.ok is False)
check("  ...and the answer is the command that fixes it",
      "ollama serve" in found.detail, found.detail)
# The hint is keyed on the provider's declared CLI, not on its URL matching a
# constant: the port is overridable, and a URL-keyed hint would go quiet for an
# Ollama host on any other port. `dead` above is on port 1 and still gets it.
check("  ...even though this host is not on the default port",
      dead.base_url != providers.OLLAMA_BASE_URL)

_saved_module = sys.modules.get("openai")
try:
    sys.modules["openai"] = with_fake_openai(["some-other-model"])
    found = providers.probe(providers.local())
    check("a running host without the model is not ok", found.ok is False)
    check("  ...and the answer is the pull command, naming the model",
          "ollama pull qwen2.5-coder:7b" in found.detail, found.detail)
    check("  ...and it reports what the host DOES have",
          found.models == ("some-other-model",), str(found.models))

    sys.modules["openai"] = with_fake_openai(["qwen2.5-coder:7b", "other"])
    found = providers.probe(providers.local())
    check("a host with the model is ok", found.ok is True, found.detail)

    # A model the user names has to be probed too, or `/local <model>` arms a
    # configuration whose only failure is forty calls into a run.
    found = providers.probe(providers.with_model(providers.local(), "not-pulled"))
    check("  ...and so is a model named on the command line",
          found.ok is False and "ollama pull not-pulled" in found.detail,
          found.detail)
finally:
    if _saved_module is None:
        sys.modules.pop("openai", None)
    else:
        sys.modules["openai"] = _saved_module

check("with_model moves every text role",
      providers.with_model(local, "m").code_model == "m"
      and providers.with_model(local, "m").review_model == "m")
check("  ...and never invents a vision model",
      providers.with_model(CLOUD, "m").vision_model == CLOUD.vision_model)


# ═══════════════════════════════════════════════════════════════════════════
section("the banner says which models are serving")
# ═══════════════════════════════════════════════════════════════════════════

check("the banner says which host is serving",
      CLOUD.model in CLOUD.short() and CLOUD.host in CLOUD.short(), CLOUD.short())
check("  ...and short() is short enough for a narrow terminal",
      len(CLOUD.short()) < len(CLOUD.summary()),
      f"{len(CLOUD.short())} vs {len(CLOUD.summary())}")

raise SystemExit(report(min_checks=40))
