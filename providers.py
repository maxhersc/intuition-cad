"""
providers.py — where the models come from, and how to say so.

Two configurations, switched as one object. `/cloud` is NVIDIA's hosted
endpoint, which is everything this project has ever measured; `/local` is
`qwen2.5-coder:7b` served by Ollama on this machine.

**There is no Ollama code here, and that is the point.** CLAUDE.md's standing
rule is to keep everything provider-agnostic through the `openai` client in
`llm.py` — *"there is no Gemini/Ollama code left; don't reintroduce it"* — and
this obeys that rule rather than making an exception to it. Ollama serves an
OpenAI-compatible `/v1`, so a provider is four model names, a base URL, a key
and a retry budget. Every call path below `llm._get_client()` is untouched: the
same `chat.completions.create`, the same `chat_messages`, the same
`message_text`, the same `parse_agent_output`. What would break the rule is a
second SDK or a branch in the call path, and there is neither.

Six things are load-bearing.

**A PROVIDER IS SWITCHED AS ONE OBJECT, NEVER FIELD BY FIELD.** CLAUDE.md's own
worked example of this is `NVIDIA_MODEL` and `NVIDIA_NO_THINK`: the two "are
one configuration and changing one without the other lands on a combination
nothing has run". A local model with `no_think` left on IS that combination —
`qwen2.5-coder:7b` is not a reasoning model and never saw Qwen3's `/no_think`
convention, so it would be handed a system turn consisting of one stray slash
command for every call of the run. The switch therefore carries `no_think`
inside the same frozen object as the model names, and there is no supported way
to move one without the other.

**NO VISION IS A VALUE, NOT A FAILURE.** `vision_model=None` says this provider
has none, and `pipeline.call_vision_model` must then take the text path
immediately instead of attempting a call that cannot succeed. The alternative —
try it and let it fail — is a bill this project has already paid in full: run
`20260813_233134` spent 1646.8 s and 1553.3 s on two vision calls that returned
nothing, 51% of its model time, because a dead vision model exhausts the client
retry budget before degrading. A provider that is KNOWN to have no vision model
must not re-buy that.

**THE RETRY BUDGET BELONGS TO THE PROVIDER.** `max_retries=4, timeout=300.0` is
tuned for a flaky shared gateway that queues for minutes and 504s, and CLAUDE.md
measures a 24x latency spread on identical work an hour apart to justify it.
None of that describes a socket on localhost. There, a failure is a real failure
— the daemon is down, the model is not pulled, the machine is out of memory —
and retrying it four times at five minutes each is twenty minutes of nothing,
which is the same shape as the vision bill above. Local gets one retry.

**THE TIMEOUT IS MEASURED, NOT COPIED.** On this machine (M-series, 6.4 GB
resident, 100% GPU) `qwen2.5-coder:7b` prefills at roughly 100 tokens/s: a cold
10,484-token builder prompt took **81.1 s**, and 6,800 *new* tokens on top of an
already-warm prefix took **70.7 s** while the same prefix with a short new
suffix took **0.5 s**. So the cost tracks NEW tokens, not total, and the number
that matters is the worst single step rather than the average. CLAUDE.md
measures the geometry builder's prompt at 73,171 characters by step 40; at the
3.74 chars/token this tokenizer actually returned that is ~19.6k tokens, so a
cold worst case is minutes, not seconds. 600 s is that with room, and it is a
ceiling rather than an expectation.

**THE CONTEXT CEILING IS REAL AND IT FITS — WITH LESS ROOM THAN THE CLOUD.**
Ollama 0.32.9 loads this model at its full 32,768 (`ollama ps` reports the
figure it chose), so nothing is silently truncated at the default, which is
worth checking on any other machine because an older Ollama defaults to 4,096
and a truncated prompt fails as a model that has stopped following its
instructions. Against 32,768, the measured builder prompt is ~9.9k tokens at
step 1 and ~19.6k at step 40. It fits, at about 1.7x headroom in the worst
measured case — which makes the context-economy work CLAUDE.md spends a section
on (`_trim_recipes`, `format_history`'s elided scripts) worth more here than it
is on the cloud, not less.

**LOCAL IS PROBED AND CLOUD IS NOT.** The asymmetry is deliberate. Locally the
two ordinary failures — the daemon is not running, the model is not pulled —
are both cheap to detect over a loopback socket and each has an exact one-line
fix, so refusing the switch and printing that line beats arming a configuration
that dies forty calls into a run. For the cloud, CLAUDE.md records the opposite:
being listed is NOT being usable (three of the eight models probed on
2026-08-14 were listed and returned 404), so a catalogue listing proves little
while costing a round trip to a gateway this project measures in minutes.
`/cloud` is also a RESTORE — it is the configuration the process started in and
has been running under — so there is nothing about it a probe would newly learn.

No model is asked anything here and Fusion is not involved, like
`design_checks.py`, `budget.py` and `filepicker.py`. The probe is the one thing
that touches the network, and it is confined to `probe()`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace

#: Ollama's OpenAI-compatible endpoint. The `/v1` suffix is what makes the
#: `openai` SDK work against it unchanged; the native `/api/*` routes are the
#: ones this file deliberately does not use.
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")

#: The local model. A coder model rather than a general one because the two
#: agents that dominate a run by volume are the ones writing Fusion API Python:
#: CLAUDE.md measures geometryAgent at 880,436 tokens over 40 calls, 86% of its
#: run's total. That is also the honest limit of this configuration — the same
#: 7B model then plans the part and reviews it, roles CLAUDE.md's own vision
#: bench is careful to say a mechanical contract check says nothing about.
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")

#: The `notes()` entry for a provider with no vision model. Named because the
#: UI replaces it with a fuller sentence and has to know which one to drop; a
#: literal there would silently stop matching if this wording ever changed, and
#: the user would get the same fact twice.
NO_VISION_NOTE = "no vision"

#: What the `openai` SDK is handed when the host wants no key. It requires a
#: non-empty string and Ollama ignores whatever it is given; naming it here
#: keeps `llm._get_client` from growing a second rule about keys.
NO_KEY_PLACEHOLDER = "ollama"

#: How long the HARNESS waits before each of its own retries of a call the
#: gateway refused for a TRANSIENT reason (429/502/503/504, or no connection),
#: after the `openai` client's own `max_retries` have already been spent. The
#: client's backoff is seconds — tuned for a blip — and an overloaded free-tier
#: gateway is not a blip: `20260917_204626` died 26 minutes in on
#: `503 - Service temporarily overloaded` and `20260821_121808` on
#: `Connection error.`, each having already retried inside the SDK. So the
#: second layer waits in the tens of seconds, and there are only two of it:
#: a gateway still overloaded after two minutes is an outage, and the run
#: should say so rather than sit there. See `llm.call_with_gateway_retry`.
GATEWAY_RETRY_WAITS: tuple[float, ...] = (30.0, 90.0)

#: The environment override for the waits above, in the `AI_CAD_*` family.
#: A comma list of seconds (`"30,90"`); `"0"`, `"off"` or `"none"` turns the
#: layer off altogether.
GATEWAY_RETRY_ENV = "AI_CAD_GATEWAY_RETRY_WAITS"


def gateway_retry_waits(raw: str | None = None) -> tuple[float, ...]:
    """The harness retry waits, from *raw* or the environment.

    Returns `GATEWAY_RETRY_WAITS` for anything it cannot read, rather than
    silently turning the layer off: a typo in `.env` must not be the reason a
    run dies on the first 503 again. Only an explicit off word, or a list of
    zeros, turns it off — a negative or non-finite entry reads as a typo and
    keeps the default, and zeros inside a list are dropped. The list is capped
    at four entries so a mistyped override cannot hold a run
    hostage to a gateway that is not coming back.
    """
    raw = os.environ.get(GATEWAY_RETRY_ENV) if raw is None else raw
    if raw is None or not raw.strip():
        return GATEWAY_RETRY_WAITS
    text = raw.strip().lower()
    if text in ("0", "off", "none", "no", "false"):
        return ()
    waits: list[float] = []
    for part in text.split(","):
        try:
            value = float(part)
        except ValueError:
            return GATEWAY_RETRY_WAITS
        if value != value or value in (float("inf"), float("-inf")) or value < 0:
            return GATEWAY_RETRY_WAITS
        if value > 0:
            waits.append(value)
    return tuple(waits[:4])


@dataclass(frozen=True)
class Provider:
    """One complete model configuration — every field that moves together.

    Frozen because half a switch is the failure this module exists to prevent
    (see `no_think` in the docstring above). Mutating one field of a live
    provider is not supported; build a new one with `dataclasses.replace`.
    """

    name: str               # "cloud" / "local" — the slash command without the /
    host: str               # "NVIDIA" / "Ollama" — what a person calls the host
    base_url: str
    model: str
    code_model: str
    review_model: str
    #: None means this provider HAS no vision model, which is different from
    #: one that is configured and failing. See the docstring.
    vision_model: str | None
    no_think: bool
    max_retries: int
    timeout: float
    #: The HARNESS's own retry layer for transient gateway failures, on top of
    #: `max_retries`: one wait per extra attempt, in seconds. Empty means none.
    #: It belongs to the provider for the reason `max_retries` does — see THE
    #: RETRY BUDGET BELONGS TO THE PROVIDER: a queueing shared gateway wants a
    #: long pause, and a refused socket on localhost wants none at all.
    gateway_retry_waits: tuple[float, ...] = ()
    #: Environment variables holding the key, in order. Empty when the host
    #: needs none — not a key of "", which would read as one that is missing.
    key_env: tuple[str, ...] = ()
    #: What to print when there is no key and the host needs one.
    key_hint: str = ""
    #: The command-line tool that manages this host, when one exists. DECLARED
    #: rather than sniffed from the base URL: `OLLAMA_BASE_URL` is overridable,
    #: so a hint keyed on the default string silently stops giving Ollama
    #: advice for an Ollama provider the moment someone moves the port — which
    #: is how `tests/test_providers.py` caught it, probing a dead port and
    #: getting the generic sentence back instead of `ollama serve`.
    cli: str = ""

    @property
    def needs_key(self) -> bool:
        return bool(self.key_env)

    def api_key(self) -> str | None:
        """The key to send, or None when one is needed and not set."""
        if not self.needs_key:
            return NO_KEY_PLACEHOLDER
        for name in self.key_env:
            value = os.environ.get(name)
            if value:
                return value
        return None

    def short(self) -> str:
        """Just the model and the host, for places with a width budget.

        The banner is one: `summary()` runs to ~95 characters on the cloud
        configuration, which does not fit a terminal the wordmark already has
        to stack onto two lines to fit.
        """
        return f"{self.model} via {self.host}"

    def notes(self) -> list[str]:
        """Everything about this configuration that `short()` leaves out.

        Separate from `summary()` because the two have different width
        budgets: a line reading them all runs to ~95 characters on the cloud
        configuration and wraps in an 80-column terminal, which in this UI
        destroys the column alignment of the rows around it. The caller with
        room joins them; the caller without puts them on their own line.

        The same discipline as `ledger.describe`: `code_model` and
        `review_model` both default to `model`, so printing all four on the
        ordinary configuration repeats one string three times and says nothing.
        """
        parts = []
        for value, label in ((self.code_model, "code"),
                             (self.review_model, "review")):
            if value and value != self.model:
                parts.append(f"{label}={value}")
        parts.append(f"vision={self.vision_model}" if self.vision_model
                     else NO_VISION_NOTE)
        if self.no_think:
            parts.append("+no_think")
        return parts

    def summary(self) -> str:
        """The whole configuration on one line. See `notes()` about width."""
        return ", ".join([self.short(), *self.notes()])


def local(model: str = "") -> Provider:
    """The Ollama configuration.

    `vision_model` is None because `qwen2.5-coder:7b` has none — see the
    docstring for why that has to be a value rather than a failed call.
    `no_think` is off because this is not a reasoning model, which is the other
    half of the same object.
    """
    model = model or OLLAMA_MODEL
    return Provider(
        name="local",
        host="Ollama",
        base_url=OLLAMA_BASE_URL,
        model=model,
        code_model=model,
        review_model=model,
        vision_model=None,
        no_think=False,
        # One retry, not four: on localhost a failure is a real failure, and
        # four of them at the timeout below is forty minutes of nothing.
        max_retries=1,
        # Measured, not copied — see THE TIMEOUT IS MEASURED above.
        timeout=600.0,
        # None, deliberately: on localhost a failure is a real failure, and a
        # 90-second wait for a daemon that is not running is not a retry.
        gateway_retry_waits=(),
        cli="ollama",
    )


def with_model(provider: Provider, model: str) -> Provider:
    """*provider* with every text role pointed at *model*.

    All three roles together, because pointing one of them somewhere the others
    are not is the field-by-field switch this module refuses to offer. Vision is
    untouched: a text model named here says nothing about whether the provider
    has a vision model, and silently promoting one would be a guess.
    """
    return replace(provider, model=model, code_model=model, review_model=model)


# ═══════════════════════════════════════════════════════════════════════════
# Is it actually there?
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Reachable:
    """What a probe found. `ok` is the only thing a caller should branch on."""

    ok: bool
    detail: str
    models: tuple[str, ...] = ()


def probe(provider: Provider, timeout: float = 5.0) -> Reachable:
    """Ask *provider* to list its models, and say plainly what came back.

    Returns rather than raises, in all cases including an unimportable SDK: the
    caller is a slash command deciding whether to switch, and every outcome here
    is a sentence for the user rather than an error for the run.

    `models.list()` and not a bespoke health endpoint, for the reason at the top
    of this file: it is the same OpenAI-compatible call against either host, so
    nothing about the probe is particular to Ollama.

    The 5 s default is for a loopback socket. It is NOT enough for a cold model
    load — but a listing does not load a model, and a longer default would turn
    "the daemon is down" (which fails instantly) into a five-minute wait to be
    told so.
    """
    try:
        from openai import OpenAI
    except Exception as exc:                        # noqa: BLE001
        return Reachable(False, f"the openai package is not importable: {exc}")

    key = provider.api_key()
    if key is None:
        return Reachable(False, provider.key_hint or
                         f"no API key — set {' or '.join(provider.key_env)}")
    try:
        client = OpenAI(base_url=provider.base_url, api_key=key,
                        max_retries=0, timeout=timeout)
        models = tuple(sorted(m.id for m in client.models.list().data))
    except Exception as exc:                        # noqa: BLE001
        return Reachable(False, unreachable_hint(provider, exc))

    wanted = {provider.model, provider.code_model, provider.review_model}
    missing = sorted(m for m in wanted if m and m not in models)
    if missing:
        return Reachable(False, missing_hint(provider, missing), models)
    return Reachable(True, f"{provider.host} is up and has "
                           f"{', '.join(sorted(wanted))}", models)


def unreachable_hint(provider: Provider, exc: Exception) -> str:
    """Why the listing failed, in the words of a fix where there is one."""
    text = f"{type(exc).__name__}: {exc}"
    if provider.cli and _looks_refused(text):
        return (f"nothing is listening on {provider.base_url} — start "
                f"{provider.host} (`{provider.cli} serve`, or open the "
                f"{provider.host} app) and try again")
    return f"could not reach {provider.host} at {provider.base_url} — {text[:160]}"


def missing_hint(provider: Provider, missing: list[str]) -> str:
    """A model the host does not have.

    Locally this is a firm answer and a one-line fix, which is the opposite of
    what a NVIDIA listing supports: CLAUDE.md records three listed models
    returning 404 for an account that could not invoke them, so being listed
    there is not being usable. Ollama's list is the set of models on this disk,
    so absent really does mean absent, and `ollama pull` really is the fix.
    """
    names = ", ".join(missing)
    if provider.cli:
        pulls = "  ".join(f"{provider.cli} pull {m}" for m in missing)
        return f"{provider.host} is running but does not have {names} — {pulls}"
    return f"{provider.host} does not list {names}"


def _looks_refused(text: str) -> bool:
    """Is this the daemon being down rather than something subtler?

    Matched on the message because the `openai` SDK wraps the underlying
    socket error in `APIConnectionError` with a flat "Connection error."
    string, so the exception type alone cannot tell a refused port from a DNS
    failure or a proxy. Falling through to the generic sentence is harmless —
    it still names the URL that did not answer.
    """
    lowered = text.lower()
    return any(s in lowered for s in ("connection error", "connection refused",
                                      "connect call failed", "max retries",
                                      "failed to establish", "econnrefused"))
