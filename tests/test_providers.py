"""The provider object — one configuration, and the ways half of it could move.

A provider here is not a model name. A second host would move the base URL, the
API key rule, the retry budget, whether a `/no_think` system turn is sent and
whether there is a vision model at all — and CLAUDE.md's own worked example of
why that has to be one object is `NVIDIA_MODEL` and `NVIDIA_NO_THINK`, which
"are one configuration and changing one without the other lands on a
combination nothing has run".

There is one shipped provider, so the switch is exercised with a synthetic
second one (`OTHER`, built by `dataclasses.replace` from the real one). Every
check was confirmed to fail with its mechanism reverted; the ones worth naming,
because they passed at first and were the reason a mutation was written:

* Asserting `llm.NO_THINK is False` after a switch passes with `chat_messages`
  reading something else entirely. The check drives the real message builder.
* Asserting `llm.MODEL` changed passes with `pipeline` still holding its old
  import-time copies, which is the actual routing bug. The check asks
  `pipeline.model_for`.
* Asserting `VISION_MODEL is None` passes with `call_vision_model` attempting
  the call anyway — which is the 1646.8-second failure this is here to prevent.
  The check counts calls against a client that records them.

Nothing here needs a network: the client is a recording stub.
"""

import dataclasses
import os
import types
from pathlib import Path

from _harness import check, report, section

import llm
import pipeline

CLOUD = llm.CLOUD

#: A second provider that differs from the real one in every field a switch has
#: to carry: the host, the retry budget, the `/no_think` turn, the vision model.
OTHER = dataclasses.replace(
    CLOUD, name="other", host="Other", base_url="http://other.test/v1",
    model="other-model", code_model="other-model", review_model="other-model",
    vision_model=None, no_think=False, max_retries=1, timeout=600.0,
    gateway_retry_waits=(), key_env=("OTHER_API_KEY",), key_hint="set OTHER_API_KEY")


def restore():
    llm.use_provider(CLOUD)


class FakeClient:
    """Records what it was constructed with and what was asked of it."""

    made: list[dict] = []
    completions: list[str] = []

    def __init__(self, **kwargs):
        FakeClient.made.append(kwargs)
        self.chat = types.SimpleNamespace(
            completions=types.SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        FakeClient.completions.append(kwargs.get("model"))
        raise RuntimeError("no model is actually called here")


# ═══════════════════════════════════════════════════════════════════════════
section("a provider is one object, and the switch moves all of it")
# ═══════════════════════════════════════════════════════════════════════════

other = OTHER
check("the cloud provider needs a key, and reads the NVIDIA variables",
      CLOUD.needs_key is True and "NVIDIA_API_KEY" in CLOUD.key_env)
check("the cloud provider has a vision model", bool(CLOUD.vision_model))

# The retry budget is part of the provider and not shared.
check("the cloud keeps the budget tuned for a flaky shared gateway",
      (CLOUD.max_retries, CLOUD.timeout) == (2, 300.0))
check("  ...and a provider built from it can carry its own",
      other.max_retries < CLOUD.max_retries,
      f"{other.max_retries} vs {CLOUD.max_retries}")

try:
    llm.use_provider(other)
    check("the switch moves every text role together",
          (llm.MODEL, llm.CODE_MODEL, llm.REVIEW_MODEL)
          == (other.model, other.model, other.model),
          f"{llm.MODEL} / {llm.CODE_MODEL} / {llm.REVIEW_MODEL}")
    check("  ...and vision, as None rather than a string saying so",
          llm.VISION_MODEL is None)
    check("  ...and the switch, which is the half that gets left behind",
          llm.NO_THINK is False)
    check("  ...and ACTIVE names it", llm.ACTIVE.name == "other")

    # The consequence, not the flag. `llm.NO_THINK is False` passes with
    # `chat_messages` reading something else, and that function is what every
    # agent call actually goes through.
    roles = [m["role"] for m in llm.chat_messages("hello")]
    check("no /no_think system turn is sent when the provider has it off",
          roles == ["user"], str(roles))
finally:
    restore()
roles = [m["role"] for m in llm.chat_messages("hello")]
check("  ...and it comes back with the cloud provider", roles == ["system", "user"], str(roles))
check("switching back restores what the process started with",
      (llm.MODEL, llm.NO_THINK) == (CLOUD.model, CLOUD.no_think))


# ═══════════════════════════════════════════════════════════════════════════
section("the client follows the switch, and so does the key rule")
# ═══════════════════════════════════════════════════════════════════════════
# Rebinding the names without dropping the cached client sends the new model's
# name to the OLD host, which fails as an unknown model rather than as a
# misconfiguration — so this asserts on what the client was BUILT with.

_saved_openai = llm.OpenAI
_saved_client = llm._client
_saved_env = {k: os.environ.pop(k, None)
              for k in ("NVIDIA_API_KEY", "NVIDIA_API_TOKEN", "OTHER_API_KEY")}
try:
    llm.OpenAI = FakeClient

    FakeClient.made.clear()
    os.environ["OTHER_API_KEY"] = "other-key"
    llm.use_provider(other)
    llm._get_client()
    built = FakeClient.made[-1]
    check("the client is rebuilt at the new base URL",
          built["base_url"] == other.base_url, str(built.get("base_url")))
    check("  ...with the provider's retry budget, not the gateway's",
          (built["max_retries"], built["timeout"])
          == (other.max_retries, other.timeout), str(built))
    check("  ...and the provider's own key, not an NVIDIA one",
          built["api_key"] == "other-key", str(built))

    # Switching back must build a THIRD client. Reusing the other one would
    # send cloud model names to the other host.
    before = len(FakeClient.made)
    restore()
    raised = None
    try:
        llm._get_client()
    except llm.PipelineError as exc:
        raised = exc
    check("a cloud switch with no key still refuses, and says how to fix it",
          raised is not None and "build.nvidia.com" in str(raised), str(raised))
    check("  ...having not silently reused the other client",
          len(FakeClient.made) == before, f"{len(FakeClient.made)} vs {before}")
finally:
    llm.OpenAI = _saved_openai
    llm._client = _saved_client
    os.environ.pop("OTHER_API_KEY", None)
    for key, value in _saved_env.items():
        if value is not None:
            os.environ[key] = value
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("the routing reads the switch, and the copies are gone")
# ═══════════════════════════════════════════════════════════════════════════
# `pipeline` used to copy the four model names at import. Every check above
# passes with those copies in place — they shadow `llm` for the only readers
# that matter — so this asks the router itself.

try:
    llm.use_provider(other)
    for agent in ("geometryAgent", "designReviewAgent", "designPlannerAgent"):
        check(f"{agent} routes to the switched model",
              pipeline.model_for(agent) == other.model,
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

    llm.use_provider(other)
    pipeline.call_vision_model("review this", _image, text_model=llm.MODEL)
    check("no vision call is attempted when the provider has none",
          FakeClient.completions == [], str(FakeClient.completions))
    check("  ...the review still happens, on the text path",
          TEXT == [other.model], str(TEXT))
    check("  ...and the note names the host rather than crying outage",
          any("Other" in n and "no vision model" in n for n in NOTES),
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
section("the banner says which models are serving")
# ═══════════════════════════════════════════════════════════════════════════

check("the banner says which host is serving",
      CLOUD.model in CLOUD.short() and CLOUD.host in CLOUD.short(), CLOUD.short())
check("  ...and short() is short enough for a narrow terminal",
      len(CLOUD.short()) < len(CLOUD.summary()),
      f"{len(CLOUD.short())} vs {len(CLOUD.summary())}")

raise SystemExit(report(min_checks=27))
