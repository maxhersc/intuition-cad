# Design note: choosing a model provider

> **2026-12-09:** Settings > Models, `provider_store.py` and every model call went with the Mac app on 2026-12-08 (`MCP_ONLY.md`). Intuition CAD calls no model; `providers.py` only names the configuration a ledger row records.

Status: **stage 3 built for the pipeline (2026-11-20); stages 1 and 2 as
the note first drew them are not.** Settings > Models is a list of providers
with a place for a key each and a way to add one, and the message box's model
menu offers the models of every provider that is ready (`provider_store.py`,
`ProviderSettings.swift`). What was NOT built, and why it is not the same plan:
the capabilities record (a model's tools / vision / context) is replaced by two
fixed values on `openai_compatible_provider` (no vision, no `/no_think`). The
neutral tool-loop backend (stage 2) IS built, as `tool_backend.py`, after the
owner said the ten-agent pipeline is not wanted for anything: the one agent,
`delegate` and the tree run on any provider, and the Mac app and the terminal
run the one agent by default. Keys are in a 0600 file in Intuition CAD's support folder, not the Keychain.
A provider's host-listed models are filtered to chat-capable ones and the person ticks which to offer (2026-11-21). No live request has been made to any provider but Claude. Written 2026-11-20; it follows `ANTHROPIC_PROVIDER.md`, which made Claude the only
default, and reverses none of it: Claude stays the default and the only
provider anything has been measured on.

## Decision (proposed)

Let the user pick the host and the model: Anthropic, OpenAI, Ollama, and any
other server that speaks the OpenAI chat-completions API (LM Studio, vLLM,
llama.cpp, OpenRouter, Groq, Together, Gemini's compatibility endpoint, NVIDIA).
Do it with **one generic OpenAI-compatible provider plus presets**, not one
adapter per vendor, and in two stages: first the pipeline (text in, text out),
then the tool-use loops (the one agent, `delegate`, the tree).

"Works with everything" is not a goal. Everything that speaks the standard
*connects*; whether a given model can drive the pipeline is a separate, measured
question (see **What this does not promise**).

## What is there now (read off the code, 2026-11-20)

- `providers.Provider` is one frozen object: `kind` ("openai" or "anthropic"),
  `base_url`, `model`, `code_model`, `review_model`, `vision_model` (`None` is
  "no vision", a value and not a failure), `no_think`, retry budget, `key_env`,
  `key_hint`, `effort`, `research_model`. `llm.use_provider` switches all of it
  at once and drops the cached client.
- Two call paths already exist below `llm._get_client()`:
  - **Text.** `llm.call_text_model` goes to `call_anthropic_text` when
    `ACTIVE.kind == "anthropic"`, else to the `openai` client's
    `chat.completions.create`. `pipeline.call_vision_model` does the same for a
    render (image block vs `image_data_url`), degrading to a text-only review
    when vision is missing or fails.
  - **Tool loops.** `one_agent.py`, `delegate.py` and `agent_tree.py` import
    `anthropic_client as AC` and use its wire shapes directly: `AC.create` with
    `tools`, the raw `turn.content` appended as the assistant message (thinking
    blocks must go back unmodified), `AC.tool_result`, `AC.block_dicts` for the
    log, and `stop_reason` values such as `refusal` and `max_tokens`.
    `providers.anthropic_wanted()` forces Anthropic whenever the runtime is the
    one agent.
- `CLOUD` (NVIDIA) is the only user of the `openai` kind. Its model names come
  from `NVIDIA_*` variables, and `llm.MODEL` etc. are module globals rebound by
  `use_provider` (`test_contracts` pins that nothing copies them at import).
- The Mac app asks for `provider` events (`gui_bridge.provider_info`): the model
  switcher is Claude's three levels, `providers.ANTHROPIC_MODELS.agent(effort)`,
  and `set_effort` rebuilds `anthropic_provider()`. It is absent when
  `AI_CAD_MODEL` pins a model or the host is NVIDIA.

So the OpenAI-compatible text path is real and exercised (it carried every
measurement before 2026-11), but it is wired to NVIDIA's names and quirks
(`NO_THINK`, `/no_think`, the reasoning-field fallback in `message_text`).

## Design

### 1. One generic OpenAI-compatible provider, with presets

A preset is a `Provider` factory plus a few facts, kept in `providers.py` beside
`ANTHROPIC_MODELS`:

| preset | base URL | key | notes |
|---|---|---|---|
| `openai` | `https://api.openai.com/v1` | `OPENAI_API_KEY` | reasoning models reject sampling parameters and take `max_completion_tokens` |
| `ollama` | `http://localhost:11434/v1` | none | context window must be raised (below); models come from what is pulled |
| `lmstudio` | `http://localhost:1234/v1` | none | |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | one key, many models; also the cheapest way to try many |
| `gemini` | Google's OpenAI-compatible endpoint | `GEMINI_API_KEY` | |
| `nvidia` | today's `NVIDIA_BASE_URL` | today's `NVIDIA_API_KEY` | becomes a preset; its `no_think` and reasoning quirks stay on it |
| `custom` | `AI_CAD_BASE_URL` | `AI_CAD_API_KEY` | anything else |

Selection stays in the `AI_CAD_*` family (`AI_CAD_PROVIDER` already exists;
today only `nvidia` moves a run, and a typo still falls back to Anthropic):
`AI_CAD_PROVIDER=<preset>`, `AI_CAD_BASE_URL`, `AI_CAD_MODEL`,
`AI_CAD_VISION_MODEL`. Keys come from each preset's own variable.

Per-model facts do not live in the preset; they are a small **capabilities**
record on the `Provider`: `tools` (native tool calling), `vision`,
`context_tokens`, `reasoning` (does it reject sampling parameters / need
`max_completion_tokens`), `cache` (Anthropic only). The pipeline reads these
instead of guessing from a name. Unknown model: assume text only, no vision,
no tools, and say so; a user can override in settings.

An API quirk is a field on the provider, never a branch in the call path
(the rule `providers.py` already states).

### 2. A neutral tool-loop interface (stage 2)

`Turn` (text, calls, stop reason, token counts) is already provider-neutral.
What is not is the message list: the raw `content` echo, `tool_result` blocks and
image blocks. Move those behind one small interface, with two implementations:

```
Backend.turn(system, tools, messages, max_tokens) -> Turn
Backend.assistant_message(turn) -> message      # Anthropic: raw blocks, thinking kept
Backend.tool_results(results)   -> message(s)   # Anthropic: tool_result blocks
                                                # OpenAI: role "tool", one per call id
Backend.image(path)             -> content part # image block / image_url data URL
```

The Anthropic implementation is today's `anthropic_client`, moved not rewritten.
The OpenAI one maps `input_schema` to `{"type": "function", "function": ...}`,
parses `tool_calls[].function.arguments` (a JSON *string*, sometimes malformed:
a bad parse becomes a tool error the model can read, never an exception),
maps `finish_reason` to the stop reasons the loops already branch on, and
reads usage into the same counters. The three loops change in about four places
each (the call, the assistant append, the result, the log). `tool_specs`
(`one_agent.tools()`) stays in Anthropic's shape and is converted per backend,
so there is still one copy of every tool.

If a model has no native tool calling, the one agent is **refused for that
model with a sentence**, not emulated: a pretend tool loop over free text is the
trap `docs/notes/runtime-and-ui.md` records (NVIDIA, "no-think turn"), and the
pipeline runtime is available for those models.

### 3. The app (stage 3)

- A provider and model picker in the Models pane of Settings, and the message
  box switcher, replacing "Claude's three levels" with the active provider's
  list. For Anthropic it stays low / medium / high. For a compatible host the
  list is read from `GET /v1/models` (Ollama, LM Studio, OpenRouter and OpenAI
  all answer it) with a field to type a name when the host does not.
- One key per provider, in the Keychain if the app already uses it for the
  Anthropic key; otherwise the same store, never in a log or a ledger row.
- The bridge's `provider` event gains `provider`, `models` and the capabilities,
  so the app can grey out what the model cannot do (no vision: no render
  review; no tools: no one-agent).
- Ledger rows already carry `config_now`; add the preset and base URL host (not
  the URL's credentials) so a run on OpenRouter does not read as a run on
  Claude. Cost accounting differs per provider; the budget meter counts tokens
  and keeps doing so, with no dollar figure for a provider whose prices are not
  in the table.

### 4. Out of scope until measured

Native Gemini, Bedrock and Vertex SDKs; emulated tool calling; a provider
fallback chain; routing different agents to different providers (the
`code_model` / `review_model` fields already allow different names on one host,
nothing more). LiteLLM is not bundled: it is a large dependency that hides
differences (caching, thinking blocks) this harness depends on, and it would
have to ship inside a closed Mac app. A user who needs a provider outside the
standard can run a LiteLLM proxy themselves and choose `custom`.

## What this does not promise

- **Quality.** The prompts, the gate and every number measured so far are on
  Claude (and earlier NVIDIA). A local mode (Ollama) was removed on 2026-10-21;
  small models fail the long plans and the tool loop. A model that connects is
  not a model that finishes a design. The UI says what a model lacks; it does
  not say a model is good.
- **Ollama's context window.** Its default is a few thousand tokens and it
  truncates silently, which would cut Intuition CAD's prompts without any error. The
  `ollama` preset must set `num_ctx` (through the request's `options`, or the
  native `/api/chat`) from `context_tokens`, and a test must pin that it does.
- **Prompt caching and extended thinking** are Anthropic features. Elsewhere
  every call pays full price and thinking is whatever the host exposes.
- **Parameter drift between OpenAI's own models**: sampling parameters,
  `max_tokens` vs `max_completion_tokens`. The `reasoning` capability carries
  this; a new model that breaks it is a one-line table change.

## Order of work

Small commits, tests per commit, a PR to `main` (the rule in `CLAUDE.md`):

1. **Provider table.** `Capabilities`, the presets, `AI_CAD_PROVIDER` accepting
   them, NVIDIA expressed as a preset with unchanged behaviour. Tests in
   `test_providers` for each preset's `Provider` and for a typo still landing on
   Anthropic. No call path changes.
2. **Text path on a generic host.** `call_text_model` and
   `call_vision_model` through the compatible client for any preset; `num_ctx`
   for Ollama; usage parsing; `message_text` quirks scoped to the providers that
   have them. A scripted client at the SDK boundary, as `test_anthropic` does.
   **Live check before this merges**: one real brief on OpenAI or OpenRouter and
   one on a local Ollama, kernel backend (the "test live before committing"
   rule). Pipeline only.
3. **Backend interface.** Move the Anthropic wire shapes behind it with the one
   agent, `delegate` and the tree unchanged in behaviour (the existing
   `test_one_agent`, `test_delegate`, `test_agent_tree` must pass untouched),
   then add the OpenAI backend with its own scripted tests.
4. **App.** The picker, per-provider keys, model list, capability greying, the
   bridge event, the ledger fields; Swift tests beside `ComposerControls`.
5. **Docs.** `CLAUDE.md` provider section and `docs/notes/runtime-and-ui.md`
   updated, not left stale (`test_contracts` reads both).

## Not verified (as of this note)

- That the OpenAI-compatible path still works at all for a non-NVIDIA host: it
  has not been run since the default moved to Claude on 2026-11-11.
- Any tool loop on any non-Anthropic model.
- Whether any non-Claude model completes a brief; no benchmark has been run and
  there is no API key for any provider in this environment.
- The exact request shape each host accepts (Gemini's compatibility endpoint,
  OpenRouter's passthrough of tools and images, Ollama's `options` on `/v1`).
  Each needs a live request before the preset is trusted.

## Open questions for the owner

1. **Stage 2 is the cost.** Is the pipeline alone (stages 1 to 2 and the app)
   enough for a first release, with the one agent staying Claude-only?
2. **Local models.** Ollama is on the list, but small models are known to fail
   here. Should the picker show them, with a warning, or hide them until one
   passes a brief?
3. **Keys.** One key per provider in the Keychain, or the `.env` file as now?
4. **Default.** Anthropic stays the default for every new project. Confirm.
