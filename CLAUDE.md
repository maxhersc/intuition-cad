# ai_CAD

Natural-language → parametric CAD. A user describes a part in plain English; a
pipeline of LLM agents plans it, writes Autodesk Fusion 360 API Python, executes
it inside Fusion, reads back the resulting geometry + a render, and iterates
until the design is correct.

## The two runtimes

There are **two independent pipelines** that both drive the same Fusion bridge:

1. **Single-agent loop** — `llm.py`. One LLM iterates with three tools
   (`run_script`, `get_state`, `done`). Run: `python llm.py`, then `/design <request>`.
2. **Multi-agent pipeline** — `pipeline.py` + `agents/`. Nine specialized agents.
   This is the primary system. Run via the desktop app / web GUI / CLI (below).

`llm.py` also holds the **shared infrastructure** both use — Fusion IPC, state
formatting, the NVIDIA client, logging, the Rich console. `pipeline.py` imports
these from `llm.py`; don't duplicate them.

## Entry points

| Command | What it is |
|---|---|
| `python desktop.py [--demo]` | **Native desktop app** (pywebview window). Primary UX. |
| `python gui_server.py [--demo]` | Flask web server for the same UI at http://127.0.0.1:5000 |
| `python pipeline.py` | Multi-agent pipeline in the terminal |
| `python llm.py` | Original single-agent loop (`/design ...`) |

`--demo` runs a **scripted pipeline with no NVIDIA key or Fusion needed** — use it
to exercise/verify the GUI. The desktop app and web server are thin layers over
`pipeline.py`; the GUI talks to it via structured events over SSE (see `gui/`).

## LLM provider — NVIDIA (not Gemini/Ollama)

Provider is NVIDIA's free, OpenAI-compatible endpoint (`build.nvidia.com`), via
the `openai` SDK. Configured in `.env` (see `.env.example`). Env vars:

- `NVIDIA_API_KEY` — required, `nvapi-...`
- `NVIDIA_MODEL` — reasoning agents (default `meta/llama-3.3-70b-instruct`)
- `NVIDIA_CODE_MODEL` — the agents that **write Fusion code** (geometryAgent,
  materialsAgent), default: same as `NVIDIA_MODEL` (see below for why)
- `NVIDIA_VISION_MODEL` — review agents that see the render
  (default `meta/llama-3.2-90b-vision-instruct`)
- `NVIDIA_BASE_URL` — override the endpoint

The free tier is **flaky and slow**: requests can queue for minutes and the
gateway sometimes returns 504. The code already handles this — client retries
are bumped, and a failed vision call **falls back to a text-only review** rather
than aborting the run. Don't treat slowness as a bug by default.

NVIDIA also **retires models outright** — a retired model returns HTTP 410
Gone with an explicit end-of-life date, not a slow/flaky response. If you see
a 410, the model itself is gone, not just unreachable: pick a replacement from
https://build.nvidia.com and update the relevant env var default in `llm.py`
(and `.env.example` / README).

A **different** failure looks like `404 - {"detail": "Function '<uuid>': Not
found for account '<id>'"}`. This means the model exists and is documented,
but isn't enabled for the calling account — being listed on
build.nvidia.com/docs doesn't guarantee every free-tier account can actually
invoke it. Don't treat this the same as a 410; the fix isn't "find the
successor," it's "find a model this account can actually reach" (check the
account's own build.nvidia.com dashboard).

`NVIDIA_CODE_MODEL` **no longer has a hardcoded coder-model default**, because
chasing NVIDIA's newest flagship coder release for it kept failing: 
`qwen/qwen2.5-coder-32b-instruct` (EOL) → `qwen/qwen3-coder-480b-a35b-instruct`
(EOL'd 2026-06-11 after only ~a month as the default here) →
`moonshotai/kimi-k2.6` (documented, but 404'd — not enabled for the account
this was tested against). It now defaults to whatever `NVIDIA_MODEL` is set
to, since that one is known to work. If you want code-specialization back,
set `NVIDIA_CODE_MODEL` to a coder model *you've confirmed your own account
can reach* — don't just swap in another new-looking name from the catalog
without a way to verify it actually works, since docs existence isn't
sufficient (see above).

## The Fusion bridge (critical mental model)

`pipeline.py`/`llm.py` never call Fusion directly. They write
`fusion_request.json`; a Fusion **add-in** (`fusion_addin/ai_CAD_action_runner/`)
watches for it, runs the script on Fusion's main thread, and writes
`fusion_response.json` + `latest_render.png`. See `fusion_addin/CLAUDE.md`.

Two gotchas that bite constantly:
- **Fusion internal units are centimetres.** Scripts must use the injected
  helpers `mm()`, `p3d()`, `val_mm()`, `val_deg()` (all take mm). This is
  drilled into the agent instructions.
- **The add-in that runs is the *installed* copy**, not the repo copy. After
  editing anything under `fusion_addin/`, run `python install_action_runner_addin.py`
  and re-run the add-in in Fusion, or your change has no effect.
  That installer **deletes and replaces** the installed directory and repoints
  Fusion at whichever checkout it is run from. Run it from a worktree and Fusion
  silently starts driving the worktree — which has happened. Use
  `--dry-run` to see what it would change first; it reports the checkout an
  existing install points at, and warns when the path it found is only a guess.

## Layout

- `llm.py` — single-agent loop **+ shared infra** (IPC, state, NVIDIA client, logging,
  the multi-view review sheet)
- `instructions.py` — the single-agent system prompt (Fusion API cheatsheet)
- `pipeline.py` — multi-agent harness (drives agents, review loops, events, pauses)
- `agents/` — one file per agent, each an `INSTRUCTIONS` string, plus the shared
  `design_knowledge.py`. See `agents/CLAUDE.md`.
- `gui_server.py` / `gui/index.html` — web backend + single-page app. See `gui/CLAUDE.md`.
- `desktop.py` — wraps the GUI in a native window
- `fusion_addin/ai_CAD_action_runner/` — current Fusion add-in. See `fusion_addin/CLAUDE.md`.
- `fusion_addin/ai_CAD/`, `command_variables.py`, `test_fusion_watch.py` — **legacy**
  `latest_actions.json` protocol, kept only for backward compat. Don't build on it.
- `install_action_runner_addin.py` — installs the current add-in into Fusion
- `tests/` — standalone regression scripts + `run_tests.py`
- `self_correction_logs/{timestamp}/` — per-run logs (spec, plan, design verdict,
  scripts, responses, renders). These are the primary debugging tool: a build
  that goes wrong is almost always readable straight off this trail.

## Design quality (the thing this system is actually for)

Generated CAD fails in a specific way: it satisfies the spec and still looks
machine-made. Four mechanisms exist to prevent that; if you change one, know
what it was load-bearing for.

- **`agents/design_knowledge.py`** — one place for the numbers (ergonomic
  clearances, typical dimensions per object family, process rules, edge
  treatment, the D1–D9 defect rubric). Agents compose it into their prompts.
  Without it, an LLM invents dimensions that are plausible and wrong.
- **`design_intent`** — the planner must commit to archetype, stance, key move,
  finishing and `envelope_mm`, which makes the design *checkable* downstream
  instead of implicit in a list of steps. `envelope_mm` is the one part that is
  checked **arithmetically**: `_envelope_check()` measures the built bounding
  box against it and hands the reviewer the comparison, because "is H/Ø really
  1.12" is the judgement a language model does least reliably. It catches a
  part built at the wrong scale and, more usefully, a swapped axis — the same
  numbers in the wrong order, which a bounding box alone does not reveal.
  Silent when no envelope is declared, so older plans degrade rather than fail.
- **The design gate** (`designReviewAgent`, before any Fusion work) — the only
  review that can still redesign rather than patch, because it runs before the
  build. Bounded by `MAX_DESIGN_REVISIONS`.
- **`llm.review_image(reference)`** — reviewers get a contact sheet (ISO +
  front/right/top, plus the user's photo as a `WANTED` cell when they attached
  one) instead of one ISO screenshot, since proportion, stance and edge
  treatment are not judgeable from a single camera angle. The reference cell
  matters because the photo otherwise reached only `requirementsAgent`, was
  compressed into a text spec and dropped — so on a "make me this" request
  nothing ever compared the built part to the picture, which is the one
  judgement that request is asking for. `ctx.ref_photo()` also feeds the
  planner and the design gate, the two stages that decide and vet the form. Needs Pillow and
  a current add-in; **falls back to the single ISO render** whenever either is
  missing, so it is always an enhancement, never a dependency.
- **The state text elides the MIDDLE of the timeline, never the end**
  (`llm.TIMELINE_SHOWN`). Finishing features are built last by design, so the
  old `timeline[:12]` truncation hid them on any part with more than 12
  features — while the inspector was told to confirm the part was finished and
  the builder to confirm the fillet was in the timeline. D1 was undetectable on
  exactly the parts complex enough to need checking. `tests/test_defect_evidence.py`
  now asserts, per rubric code, that the evidence a reviewer needs actually
  reaches it, and records which defects are vision-only (D3, D7, D8).
- **`bbox_fill` and `base_footprint_mm2`** in the body state — a bounding box
  cannot tell a mug from a cone (both Ø60×100). Fill ratio catches "you
  revolved a triangle" and "this was never hollowed"; footprint catches "it
  balances on a point". These make stance and shape *measurable*, so review
  does not depend on a weak vision model noticing.

Two review flaws worth not reintroducing: the design gate must never approve
while listing issues (`stage_design_gate` enforces this in code, because the
prompt alone did not hold), and unresolved gate findings are carried to the
builder via `ctx.design_notes` rather than dropped.

## Builder reliability

The build loop, not the design reasoning, is what makes runs fail to finish.
One observed build spent 8 of 13 steps flailing and never reached the
inspector at all. Two guards, both with tests:

- **A read-only probe beats an assumption.** The bridge accepts any script, so
  attribute introspection — `hasattr` and `print`, creating nothing — answers
  "does this API member exist in the user's Fusion?" without building geometry.
  That is how the ortho-view and planarity assumptions were finally settled (see
  `fusion_addin/CLAUDE.md`); reach for it before writing another fallback chain.
- **`fusion_selftest.py`** is the answer to "the add-in can't be tested here."
  It drives the real bridge and asserts what the prompts promise — helpers
  injected, `poly()` closing a profile, a cylinder reporting a real base and a
  cone reporting none. Run it after any add-in change; it is the only check
  that covers Fusion's actual API surface. `tests/test_selftest.py` drives it
  against fake healthy/stale/broken-planarity add-ins so the reporter itself
  is trustworthy.
- **`llm.check_script()`** runs before every Fusion round-trip and rejects what
  cannot possibly work — syntax errors, undefined names (with a "did you mean",
  since a `_s` typo cost a whole step), and helpers reached for as
  `adsk.core.val_deg` instead of bare `val_deg`. Nothing is sent, nothing in
  the design changes, and the agent gets a precise correction. It only flags
  what is *certainly* wrong: a false positive would block a valid build, so the
  name scan deliberately over-approximates what counts as defined — and after
  `PREFLIGHT_OVERRIDE_AFTER` rejections of the same script it steps aside and
  lets Fusion judge, so the heuristic can never permanently block a build.
- **`_retry_block` escalates on two different patterns** — the same error
  repeating (agent re-sending one bad call) *and* a run of `STUCK_AFTER_FAILURES`
  failures with different errors (agent guessing at the API). Only checking the
  first missed the worse case entirely.

**The knowledge must agree with itself.** `tests/test_knowledge_consistency.py`
checks the family table arithmetically against the rules that govern it —
proportion ratios, stability, corner radii, wall thickness, and the derivation
formulas — because a disagreement makes the planner and the reviewer reach
opposite conclusions from the same source and a correct part gets rejected.

Where they conflict, **the family table wins** — it holds measured ranges; the
rule is what gets fixed. That is not a preference, it is the observed record:
five contradictions have been found this way and the general rule was wrong in
all five (base ≥ 0.5 × height, the H/Ø bands, the two-finger opening, corner
R = 0.15–0.25 × face, wall = Ø/25). The tables came from real objects; the rules
were inferred over them, and inference lost every time. Check a new rule against
every family it governs before trusting it.

**How good is it, measurably?** `python tests/design_coverage.py` prints the
scorecard: for each D1–D9 defect, whether the catch is MEASURED (harness
computes it from state — cannot be missed), VISION (a reviewer must notice it in
the render) or PROMPTED (only an instruction; nothing detects a miss). Today
that is **5 MEASURED / 2 VISION / 2 PROMPTED**, and each non-measured entry
records what would upgrade it. It fails if coverage regresses, and a MEASURED
claim must be backed by a signal the file actually verifies — otherwise the
score would be trivially inflatable. This measures *detection* of bad design,
not whether the parts are good; only a live run shows that.

## Conventions & workflow

- **Python 3.14.** Deps in `requirements.txt`: `openai`, `python-dotenv`, `rich`,
  `flask`, `pywebview`, and `pillow` (optional — only the review sheet needs it).
- **Lint before done:** `python -m ruff check . --select F,E9 --exclude fusion_addin`
  (the add-in `import adsk`, which only exists inside Fusion, so it can't be
  imported/linted standalone — but it must still `python -c "import ast; ast.parse(...)"` cleanly).
- **Tests:** `python tests/run_tests.py` (or `... run_tests.py preflight` to
  filter). Plain scripts, no pytest — the project has no test deps and these
  need none. They mock the LLM/Fusion layers at `get_agent_decision` /
  `get_fusion_state` / `run_script_in_fusion`, and every case in them is a
  regression that actually happened; read the module docstring before changing
  one. `test_addin_helpers` exec's helper bodies out of the add-in **source**
  (it can't be imported outside Fusion), so it breaks if you rename them.
  `test_review_sheet` skips without Pillow.
- **Prompts are checked against the harness, not just against each other.**
  A prompt is the only place a claim about the system can be wrong without
  anything failing: the orchestrator's said it relayed pauses, wrote summaries
  and had a `resume` tool, and none of that was true. `test_contracts` now
  checks systematically that every tool a prompt describes is one
  `AGENT_TOOL_SPECS` allows (otherwise the model is taught to emit output that
  gets rejected), that every `*Agent` name a prompt mentions exists, and that
  no prompt repeats a claim from the known-false list. That last one is a
  blocklist of claims that were actually wrong here — there is no mechanical way
  to verify prose against a harness, so it guards regressions rather than
  proving correctness.
- **`test_contracts` is the one that earns its keep without Fusion.** The
  add-in and the Python side can never run together in a test, but their
  agreements are facts about the source: injected globals vs
  `FUSION_SCRIPT_GLOBALS` (drift makes `check_script` reject *valid* scripts),
  render filenames (drift silently disables the contact sheet forever),
  `AGENT_TOOL_SPECS` vs the registry, contact-sheet cell order vs what
  `analysisAgent` is told to expect. Each was verified to fail when the
  contract is deliberately broken.
- **`test_cheatsheet` checks the code the builders copy**, in both
  `geometryAgent.INSTRUCTIONS` and `instructions.py` — the snippets get
  reproduced almost verbatim, so a mistake there is a bug in every build.
  Its extractor is **deliberately indentation-agnostic**: it takes the longest
  run of lines that parses as Python *and calls something*. Indentation was
  the wrong signal twice — grouping by indented region dropped
  geometryAgent's REVOLVE example (prose and code share an indent there), and
  then found almost nothing in `instructions.py`, whose cheatsheet sits at
  column 0, so the block count passed on JSON fragments while the real code
  went unchecked. **When adding a check here, break the thing on purpose and
  confirm the test fails** — four checks in this file passed vacuously at
  first, and a test that cannot fail on its own subject is worse than none.
- **Every module declares an assertion floor** via `report(min_checks=N)`, and
  `run_tests.py` prints the per-module count. This exists because the vacuity
  above was *silent*: a check driven by a loop over something the extractor
  stopped finding runs zero times, so it cannot fail and the module still
  reports ALL PASSED. If a floor trips, find what stopped being found — do not
  lower the floor.
- Still verify UI changes with `--demo` mode; the tests cover the harness, not
  the front end. `--demo` now **pauses for an answer** partway through, on
  purpose: the pause composer drives `setPauseUI()` and an a11y
  announcement, and was the one significant UI surface demo mode could not
  reach, so a regression there was invisible to the documented way of
  checking the GUI. It goes through the real `pipeline.ask_user`, not faked
  events, so the whole path runs. Cancel unblocks it.
- **Git:** work on a branch, PR to `main`. Commit messages end with a
  `Co-Authored-By:` trailer. Don't commit `.env`, `self_correction_logs/`, or the
  `fusion_*.json` / `latest_render.png` runtime files (all gitignored).
- When touching anything LLM/model-related, keep it provider-agnostic through the
  `openai` client in `llm.py` — there is no Gemini/Ollama code left; don't reintroduce it.
