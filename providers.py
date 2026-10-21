"""
providers.py — where the models come from, as one object.

There is one configuration, NVIDIA's hosted endpoint, which is everything this
project has ever measured. It is still a `Provider` rather than four module
constants because the pieces move together: CLAUDE.md's own worked example is
`NVIDIA_MODEL` and `NVIDIA_NO_THINK`, which "are one configuration and
changing one without the other lands on a combination nothing has run". Every
call path below `llm._get_client()` reads the active provider, so a second
host is a new `Provider` and a call to `llm.use_provider`, never a branch in
the call path.

**NO VISION IS A VALUE, NOT A FAILURE.** `vision_model=None` says this provider
has none, and `pipeline.call_vision_model` must then take the text path
immediately instead of attempting a call that cannot succeed. The alternative —
try it and let it fail — is a bill this project has already paid in full: run
`20260813_233134` spent 1646.8 s and 1553.3 s on two vision calls that returned
nothing, 51% of its model time, because a dead vision model exhausts the client
retry budget before degrading.

**THE RETRY BUDGET BELONGS TO THE PROVIDER.** `max_retries=2, timeout=300.0` is
tuned for a flaky shared gateway that queues for minutes and 504s, and CLAUDE.md
measures a 24x latency spread on identical work an hour apart to justify it.

No model is asked anything here and Fusion is not involved, like
`design_checks.py`, `budget.py` and `filepicker.py`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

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

    Frozen because half a switch is the failure this module exists to prevent.
    Mutating one field of a live provider is not supported; build a new one
    with `dataclasses.replace`.
    """

    name: str               # "cloud" — recorded on every ledger row
    host: str               # "NVIDIA" — what a person calls the host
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
    #: long pause.
    gateway_retry_waits: tuple[float, ...] = ()
    #: Environment variables holding the key, in order. Empty when the host
    #: needs none.
    key_env: tuple[str, ...] = ()
    #: What to print when there is no key and the host needs one.
    key_hint: str = ""

    @property
    def needs_key(self) -> bool:
        return bool(self.key_env)

    def api_key(self) -> str | None:
        """The key to send, or None when one is needed and not set."""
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
                     else "no vision")
        if self.no_think:
            parts.append("+no_think")
        return parts

    def summary(self) -> str:
        """The whole configuration on one line. See `notes()` about width."""
        return ", ".join([self.short(), *self.notes()])
