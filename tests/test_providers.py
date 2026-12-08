"""The provider object — one configuration, and the ways half of it could move.

A provider here is not a model name. A second host would move the base URL, the
API key rule, the retry budget, whether a `/no_think` system turn is sent and
whether there is a vision model at all — and CLAUDE.md's own worked example of
why that has to be one object is `NVIDIA_MODEL` and `NVIDIA_NO_THINK`, which
"are one configuration and changing one without the other lands on a
combination nothing has run".

There is one shipped provider, so the switch is exercised with a synthetic
second one (`OTHER`, built by `dataclasses.replace` from the real one). Every
check was confirmed to fail with its mechanism reverted. The checks on the
message builder, the client and the vision call went with the model client
(MCP_ONLY.md). Nothing here needs a network.
"""

import dataclasses

from _harness import check, report, section

import llm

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

finally:
    restore()
check("switching back restores what the process started with",
      (llm.MODEL, llm.NO_THINK) == (CLOUD.model, CLOUD.no_think))


# The per-agent routing (`model_for`) and the vision call went with the research
# pass (MCP_ONLY.md): 7 checks. The model client and its message builder went
# with the app's model loop: the `/no_think` turn (2 checks) and the client's
# rebuild on a switch (5 checks). The provider object stays (the ledger and
# `llm`'s configuration read it). Every check whose subject is left still runs:
# the floor is those 11.

# ═══════════════════════════════════════════════════════════════════════════
section("the banner says which models are serving")
# ═══════════════════════════════════════════════════════════════════════════

check("the banner says which host is serving",
      CLOUD.model in CLOUD.short() and CLOUD.host in CLOUD.short(), CLOUD.short())
check("  ...and short() is short enough for a narrow terminal",
      len(CLOUD.short()) < len(CLOUD.summary()),
      f"{len(CLOUD.short())} vs {len(CLOUD.summary())}")

raise SystemExit(report(min_checks=11))
