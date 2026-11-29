"""
providers.py — where the models come from, as one object.

The default configuration is Claude through the native `anthropic` SDK
(`anthropic_provider`); NVIDIA's hosted endpoint, which everything before
2026-11 was measured on, is kept as an opt-in. It is a `Provider` rather than four module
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

**A SECOND KIND OF HOST: ANTHROPIC (FRONTIER.md section 5).** `kind="anthropic"`
says the call path is the native `anthropic` SDK (`anthropic_client.py`), not an
OpenAI-compatible `/v1`: native tool use, image blocks, prompt caching. It is
the same object with the same fields, so `llm.use_provider`, the ledger's
`config_now` and the banner need no second code path. ANTHROPIC IS THE DEFAULT
for every agent in both runtimes (`provider_selected`); NVIDIA is reached only by
`AI_CAD_PROVIDER=nvidia`. `ModelTable` is the one place the Anthropic model ids
live: the agent per effort level, research extraction, and vision.

No model is asked anything here and Fusion is not involved, like
`design_checks.py`, `budget.py` and `filepicker.py`.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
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
    #: How calls are made: "openai" is an OpenAI-compatible `/v1` through the
    #: `openai` SDK (every provider before Anthropic); "anthropic" is the native
    #: `anthropic` SDK. `llm._get_client` and the call paths read it.
    kind: str = "openai"
    #: The effort level that chose `model` ("low" / "medium" / "high"), "" for
    #: a provider with no such table. Recorded so a row says why it ran on that
    #: model, not just which.
    effort: str = ""
    #: The model research extraction runs on ("" when the provider has none of
    #: its own; the pipeline's reasoning model is used then).
    research_model: str = ""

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
        if self.effort:
            parts.append(f"effort={self.effort}")
        if self.research_model and self.research_model != self.model:
            parts.append(f"research={self.research_model}")
        parts.append(f"vision={self.vision_model}" if self.vision_model
                     else "no vision")
        if self.no_think:
            parts.append("+no_think")
        return parts

    def summary(self) -> str:
        """The whole configuration on one line. See `notes()` about width."""
        return ", ".join([self.short(), *self.notes()])


# ─── Anthropic: the model table, and which runtime a run uses ───────────────

@dataclass(frozen=True)
class ModelTable:
    """Every Anthropic model id Intuition CAD uses, in one place (FRONTIER.md section 5).

    The agent's model is picked by effort level; research extraction and vision
    have one model each. For the benchmark the model is FIXED per run: the
    effort is read once when the provider is built, never per call. This table
    is also what the model picker (section 6.11) chooses from and what its
    served list fills in, so nothing else in the code names a model id.
    """

    low: str
    medium: str
    high: str
    research: str
    vision: str

    def agent(self, effort: str) -> str:
        return {"low": self.low, "medium": self.medium,
                "high": self.high}.get(effort, self.low)


ANTHROPIC_MODELS = ModelTable(
    low="claude-haiku-5-5",
    medium="claude-sonnet-5-5",
    high="claude-opus-5-5",
    # Reading a datasheet into numbers is bounded work (FRONTIER.md 6.6 `extract`).
    research="claude-haiku-5-5",
    # Judging a render is the one place a weak model costs a wrong "it looks
    # right"; Sonnet reads images well at a price a review can afford.
    vision="claude-sonnet-5-5",
)

EFFORTS = ("low", "medium", "high")

#: Low until the mapping is measured, as ANTHROPIC_PROVIDER.md proposed: the
#: cheap model unless a run asks for more.
DEFAULT_EFFORT = "low"

AGENT_ENV = "AI_CAD_AGENT"
EFFORT_ENV = "AI_CAD_EFFORT"

#: The runtime names. "pipeline" is kept only so that asking for the ten-agent
#: pipeline, which was removed (PIPELINE_REMOVAL.md), is answered with a
#: sentence saying so (`pipeline.handle_input`) rather than silently ignored.
RUNTIMES = ("one", "pipeline")

#: What `AI_CAD_AGENT` says when it asks for the removed pipeline.
PIPELINE_NAMES = ("pipeline", "ten", "ten-agent", "multi", "multi-agent", "lead")

#: Said when `AI_CAD_AGENT` names the pipeline.
PIPELINE_REMOVED = ("The ten-agent pipeline was removed (PIPELINE_REMOVAL.md): Intuition "
                    "CAD runs one agent now. Unset AI_CAD_AGENT, or set it to one or tree.")


def agent_selected(raw: str | None = None) -> str:
    """Which runtime a run uses: "one", or "pipeline" when `AI_CAD_AGENT`
    asks for the ten-agent pipeline, which was removed.

    The one agent is the only runtime, so unset, a typo and "tree" are all
    "one" ("tree" is the one agent with the lead tools of `agent_tree.py`:
    the same runtime, provider and tool loop). "pipeline" is returned only so
    the turn can say the pipeline is gone (`PIPELINE_REMOVED`).
    """
    raw = os.environ.get("AI_CAD_AGENT") if raw is None else raw
    value = (raw or "").strip().lower()
    return "pipeline" if value in PIPELINE_NAMES else "one"


def tree_selected(raw: str | None = None, condition: str | None = None) -> bool:
    """True for condition T: the one agent as the root of a TREE of agents.

    `AI_CAD_AGENT=tree`, or `AI_CAD_CONDITION=T` on top of `AI_CAD_AGENT=one`.
    Never when the process was told it is some OTHER condition (the tools being
    present and the ledger saying `B` would be a T run recorded as B): one
    function, so the tool list and the ledger's label cannot disagree.
    """
    raw = os.environ.get("AI_CAD_AGENT") if raw is None else raw
    named = (os.environ.get("AI_CAD_CONDITION", "") if condition is None
             else condition).strip()
    wanted = (raw or "").strip().lower() == "tree" or named == "T"
    return wanted and agent_selected(raw if raw is not None else None) == "one" \
        and named in ("", "T")


def tree_models(env: Mapping[str, str] | None = None,
                table: ModelTable = ANTHROPIC_MODELS) -> dict[str, str]:
    """The model at each level of a tree: `root` (the provider's own agent
    model, `AI_CAD_EFFORT`), `lead` (sub-leads: the table's `medium`, Sonnet,
    unless `AI_CAD_TREE_LEAD_MODEL`) and `worker` (`worker_model`, Haiku).
    Claude models only; recorded in the ledger row."""
    if env is None:
        env = {"AI_CAD_TREE_ROOT_MODEL": os.environ.get("AI_CAD_TREE_ROOT_MODEL") or "",
               "AI_CAD_TREE_LEAD_MODEL": os.environ.get("AI_CAD_TREE_LEAD_MODEL") or "",
               "AI_CAD_WORKER_MODEL": os.environ.get("AI_CAD_WORKER_MODEL") or "",
               "AI_CAD_MODEL": os.environ.get("AI_CAD_MODEL") or "",
               "AI_CAD_EFFORT": os.environ.get("AI_CAD_EFFORT") or ""}
    effort = effort_selected(env.get("AI_CAD_EFFORT"))
    root = ((env.get("AI_CAD_TREE_ROOT_MODEL") or "").strip()
            or (env.get("AI_CAD_MODEL") or "").strip() or table.agent(effort))
    return {"root": root,
            "lead": (env.get("AI_CAD_TREE_LEAD_MODEL") or "").strip() or table.medium,
            "worker": worker_model(env, table)}




def delegate_selected(raw: str | None = None, condition: str | None = None) -> bool:
    """True for condition B2: the one agent with the `delegate` tool.

    `AI_CAD_DELEGATE=1` on top of `AI_CAD_AGENT=one`, or `AI_CAD_CONDITION=B2`
    (a benchmark runner naming it). Never when the runtime is not the one
    agent, and never when the process was told it is some OTHER condition: the
    tool being present and the ledger saying `B` would be a B2 run recorded as
    B. One function, so the tool list and the ledger's label cannot disagree.
    """
    raw = os.environ.get("AI_CAD_DELEGATE") if raw is None else raw
    named = (os.environ.get("AI_CAD_CONDITION", "") if condition is None
             else condition).strip()
    wanted = (raw or "").strip().lower() in ("1", "true", "yes", "on") \
        or named == "B2"
    return (wanted and agent_selected() == "one" and named in ("", "B2")
            and not tree_selected())


def worker_model(env: Mapping[str, str] | None = None,
                 table: ModelTable = ANTHROPIC_MODELS) -> str:
    """The model `delegate` workers run on: the table's `low` (Haiku) unless
    `AI_CAD_WORKER_MODEL` names another, recorded in the ledger either way."""
    env = {"AI_CAD_WORKER_MODEL": os.environ.get("AI_CAD_WORKER_MODEL") or ""} if env is None else env
    return (env.get("AI_CAD_WORKER_MODEL") or "").strip() or table.agent("low")


def effort_selected(raw: str | None = None) -> str:
    """`AI_CAD_EFFORT` as low / medium / high; the default for anything else."""
    raw = os.environ.get("AI_CAD_EFFORT") if raw is None else raw
    value = (raw or "").strip().lower()
    return value if value in EFFORTS else DEFAULT_EFFORT


#: Which host serves the models. Claude (Anthropic) is the default for every
#: agent, in both runtimes; `nvidia` is the old free endpoint, kept only as an
#: explicit opt-in until its code is deleted.
PROVIDER_ENV = "AI_CAD_PROVIDER"
ANTHROPIC = "anthropic"
NVIDIA = "nvidia"


def provider_selected(raw: str | None = None) -> str:
    """`AI_CAD_PROVIDER` as `anthropic` or `nvidia`; Anthropic for anything else.

    Only the word `nvidia` moves a run off Claude: a typo in `.env` must not be
    what silently puts a run back on the old endpoint.
    """
    raw = os.environ.get("AI_CAD_PROVIDER") if raw is None else raw
    return NVIDIA if (raw or "").strip().lower() == NVIDIA else ANTHROPIC


def anthropic_wanted() -> bool:
    """True unless the environment names the NVIDIA endpoint outright. Which
    runtime a run uses no longer decides the host: the one agent runs on any
    provider through `tool_backend.py`."""
    return provider_selected() == ANTHROPIC


def use_one_agent_by_default() -> None:
    """Make the one agent the runtime of this process unless the environment
    already names one (`tree` for the tree). Called by the entry points (the
    Mac app's bridge and the terminal UI). Since the pipeline was removed the
    one agent is also the library's default (`agent_selected`), so this only
    writes down in the environment what is already true."""
    os.environ.setdefault(AGENT_ENV, "one")


def anthropic_key_set() -> bool:
    """Whether `ANTHROPIC_API_KEY` is set, for a message before the first call."""
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def anthropic_provider(env: Mapping[str, str] | None = None,
                       table: ModelTable = ANTHROPIC_MODELS) -> Provider:
    """The Anthropic configuration, from *env* (default: the environment).

    `AI_CAD_MODEL` pins the agent's model outright (a benchmark run names the
    model it measures); otherwise `AI_CAD_EFFORT` picks it from the table.
    `AI_CAD_RESEARCH_MODEL` and `AI_CAD_VISION_MODEL` override those two roles.
    The retry budget is the SDK's own (`AI_CAD_MODEL_RETRIES`, default 2) with
    the harness's gateway layer on top, as on the other provider.
    """
    if env is None:
        env = {
            "AI_CAD_EFFORT": os.environ.get("AI_CAD_EFFORT") or "",
            "AI_CAD_MODEL": os.environ.get("AI_CAD_MODEL") or "",
            "AI_CAD_RESEARCH_MODEL": os.environ.get("AI_CAD_RESEARCH_MODEL") or "",
            "AI_CAD_VISION_MODEL": os.environ.get("AI_CAD_VISION_MODEL") or "",
            "AI_CAD_MODEL_RETRIES": os.environ.get("AI_CAD_MODEL_RETRIES") or "",
            "AI_CAD_MODEL_TIMEOUT": os.environ.get("AI_CAD_MODEL_TIMEOUT") or "",
            "AI_CAD_GATEWAY_RETRY_WAITS":
                os.environ.get("AI_CAD_GATEWAY_RETRY_WAITS") or "",
        }
    effort = effort_selected(env.get("AI_CAD_EFFORT"))
    model = (env.get("AI_CAD_MODEL") or "").strip() or table.agent(effort)
    research = (env.get("AI_CAD_RESEARCH_MODEL") or "").strip() or table.research
    vision = (env.get("AI_CAD_VISION_MODEL") or "").strip() or table.vision
    return Provider(
        name="anthropic",
        host="Anthropic",
        base_url="",        # the SDK's own default; ANTHROPIC_BASE_URL moves it
        model=model,
        code_model=model,
        review_model=model,
        vision_model=vision,
        no_think=False,
        max_retries=int(env.get("AI_CAD_MODEL_RETRIES") or "2"),
        timeout=float(env.get("AI_CAD_MODEL_TIMEOUT") or "600"),
        gateway_retry_waits=gateway_retry_waits(
            env.get(GATEWAY_RETRY_ENV) or None),
        key_env=("ANTHROPIC_API_KEY",),
        key_hint=("Anthropic API key not set.\n"
                  "  export ANTHROPIC_API_KEY=sk-ant-... or add it to .env — see .env.example"),
        kind="anthropic",
        effort=effort,
        research_model=research,
    )


def openai_compatible_provider(pid: str, host: str, base_url: str, model: str,
                               key_env: tuple[str, ...] = (),
                               env: Mapping[str, str] | None = None) -> Provider:
    """Any host that speaks the OpenAI chat-completions API (PROVIDERS.md).

    One object for OpenAI, Ollama, LM Studio, OpenRouter, Gemini's compatibility
    endpoint and a company's own gateway, because what differs between them is a
    base URL, a key and a model id, and those are the person's to supply
    (`provider_store.py`). Every role runs on *model*: the stages are not routed
    to different models on a host nothing has been measured on.

    **NO VISION, ON PURPOSE.** `vision_model=None` is a value, not a failure
    (see this module's docstring): whether a given model reads images is a fact
    about that model that nothing here can know, and attempting a call that cannot
    succeed is the bill run `20260813_233134` paid. A render is therefore reviewed
    from the numbers alone on these hosts until a person says otherwise.
    `no_think` is False: `/no_think` is an NVIDIA reasoning-model contract and
    would be a stray system turn on every call anywhere else.

    The retry budget is the same SDK-level one the Anthropic provider has
    (`AI_CAD_MODEL_RETRIES`, `AI_CAD_MODEL_TIMEOUT`), with the harness's gateway
    layer on top; a local model that takes minutes to answer wants the long
    timeout, which is why it is 600 s and not the hosted gateway's 300.
    """
    if env is None:
        env = {"AI_CAD_MODEL_RETRIES": os.environ.get("AI_CAD_MODEL_RETRIES") or "",
               "AI_CAD_MODEL_TIMEOUT": os.environ.get("AI_CAD_MODEL_TIMEOUT") or "",
               "AI_CAD_GATEWAY_RETRY_WAITS": os.environ.get("AI_CAD_GATEWAY_RETRY_WAITS") or ""}
    return Provider(
        name=pid,
        host=host,
        base_url=base_url.rstrip("/"),
        model=model,
        code_model=model,
        review_model=model,
        vision_model=None,
        no_think=False,
        max_retries=int(env.get("AI_CAD_MODEL_RETRIES") or "2"),
        timeout=float(env.get("AI_CAD_MODEL_TIMEOUT") or "600"),
        gateway_retry_waits=gateway_retry_waits(env.get(GATEWAY_RETRY_ENV) or None),
        key_env=tuple(key_env),
        key_hint=(f"No key for {host}. Add it in Settings > Models." if key_env else ""),
        kind="openai",
        effort="",
        research_model="",
    )
