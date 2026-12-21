# Design note: Anthropic as the only provider

> **2026-12-09:** Superseded. Built as `FRONTIER.md` §5 step 1, and the model client it describes was removed with the Mac app on 2026-12-08 (`MCP_ONLY.md`): Intuition CAD now calls no model and needs no key.

Status: **proposal, not implemented.** Nothing in code has changed yet.

## Decision

Replace NVIDIA entirely. Claude Haiku 5.5 (`claude-haiku-5-5`) becomes the
default and only model for every agent. Later, a low / medium / high effort
setting will map the leading agents to Haiku, Sonnet or Opus.

## Why this needs a note

- The provider is baked into `llm.py` (`NVIDIA_BASE_URL`, four `NVIDIA_*`
  model names, `NO_THINK`, the free-tier retry and timeout constants) and
  into `providers.py`.
- Several tests pin NVIDIA-specific behaviour: `test_model_contract`
  (`NVIDIA_NO_THINK` default and reasoning-model contract) and
  `test_providers`.
- `model_bench.py` and `fusion_selftest.py` both measure NVIDIA candidates.
- `ledger.py` rows carry no provider field, so runs on the two providers
  would sit in one table and read as one series.

## Proposed design

### 1. Client

Use the official `anthropic` Python SDK directly, not the OpenAI-compatible
endpoint. The compatibility layer covers a subset of the API, and this
pipeline depends on image input (review sheet), tool calls (`AGENT_TOOL_SPECS`)
and per-call timeouts. Adds `anthropic` to `requirements.txt`; the `openai`
dependency can go once nothing imports it.

A single `call_model(...)` in `llm.py` replaces the OpenAI request path. It
takes the same arguments the agents already pass, so no agent file changes
for the call shape.

### 2. Configuration

| Name | Meaning |
|---|---|
| `ANTHROPIC_API_KEY` | required, read from `.env` |
| `AI_CAD_EFFORT` | `low` / `medium` / `high`; default `low` until the mapping is measured (see open questions) |
| `AI_CAD_MODEL_TIMEOUT`, `AI_CAD_MODEL_RETRIES` | kept, same meaning |

The four `NVIDIA_*` model variables and `NVIDIA_NO_THINK` are removed.
`/cloud` and `/local` were already removed (2026-10-21); `providers.py` shrinks
to nothing or is deleted.

### 3. Effort to model mapping (phase 2, not built now)

Proposed: `low` → Haiku 5.5, `medium` → Sonnet 5.5, `high` → Opus 5.5. In
this change every agent uses one model, so the mapping lives in a single
table that the later work fills in. Nothing reads it yet.

### 4. Ledger

Add a `model` column (and `provider`, for old rows: `nvidia`). Old rows are
kept, never rewritten, so the NVIDIA history stays comparable to itself and
is not mixed into Haiku numbers.

### 5. Removed

- `model_bench.py` (measures NVIDIA candidates only). Replacement: a
  `--smoke` check that makes one call per model in the table.
- `fusion_selftest.py` lines that print NVIDIA model names.
- `test_model_contract.py`, `test_providers.py`: rewritten or deleted.
- `.env.example` NVIDIA sections.
- The NVIDIA-specific comments in `llm.py` (the long measurement notes stay in
  `docs/notes/` where they are history).

## Commit order (proposed)

1. **Behaviour-preserving**: introduce `call_model()` that still routes to the
   NVIDIA client, and point every caller at it. Tests stay green, no
   behaviour change.
2. **Add the Anthropic path** behind `call_model()`, selected by
   `ANTHROPIC_API_KEY`. Unit tests with a fake client; no live call in the
   suite.
3. **Switch the default** to Haiku 5.5 and set `AI_CAD_EFFORT` plumbing (no
   mapping yet).
4. **Ledger provider/model columns.**
5. **Deletions last**, after listing every reference: NVIDIA config,
   `model_bench.py`, the `openai` dependency.

Each commit runs `python tests/run_tests.py` before the next one.

## Not verified yet

- Whether Haiku 5.5 handles the review-sheet image and the JSON contracts
  every agent depends on. No live call has been made from this checkout.
- Latency and cost per design run on Haiku. The ledger has no Anthropic rows.
- Whether the `anthropic` SDK version pinned in `requirements.txt` supports
  `claude-haiku-5-5` as written. Needs a live check with a key.

## Open questions for you

1. **"Leading agents"**: do you mean only `leadAgent` (the one you talk to),
   or the reasoning agents too (planner, reviewers, orchestrator)? The
   proposal assumes the whole pipeline moves to one model now and only the
   effort mapping is per-role later.
2. **Native SDK or the OpenAI-compatible endpoint?** The proposal uses the
   native `anthropic` SDK. Say so if you want the compatibility route instead,
   which keeps the `openai` client but gives up some features.
3. **Default effort**: `low` (Haiku) until measured, or `high`?
4. **Cost**: runs now bill to an Anthropic key rather than a free tier. Is
   that acceptable for this project?
