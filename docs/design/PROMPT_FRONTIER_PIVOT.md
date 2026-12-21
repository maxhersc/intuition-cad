# Prompt: make Intuition CAD produce better CAD with frontier models

> **2026-12-09:** Written for the app-and-pipeline era; the product is now the local MCP server (`MCP_ONLY.md`). Kept as history; do not paste it as written.

Paste everything below the line into a new Claude Code session in the Intuition CAD
repo. Recommended model: **Opus 5.5** for Phase 0 and Phase 2; **Sonnet 5.5**
is enough for Phase 1 and Phase 3 once their designs are approved.

---

You are working on Intuition CAD (`CLAUDE.md` is loaded; read it, and read
`docs/notes/` sections only as you touch them). Intuition CAD turns a plain-English
description into a parametric CAD part through a pipeline of LLM agents, a
catalog of guarded actions, measured design checks, and a CAD kernel.

## The goal

Make Intuition CAD produce **better parts than the same frontier model driving a bare
CAD MCP**, by giving the model what it cannot get for itself: guarded
operations, measured facts, verified research, cheap edits, and an honest
notion of "done". Do **not** claim Intuition CAD is "best" at anything. Make it
measurably better where you can, and say where you could not show it.

The direction (`FRONTIER.md`, revised 2026-10-22): measure a bare Fusion MCP
first, then replace the ten-agent pipeline with **one Claude agent** over
Intuition CAD's toolset, without porting the pipeline. The effort level
(low / medium / high) picks that agent's model from one table.

## What is already established (verify before relying on it)

All from `self_correction_logs/` in the **main checkout**
(`/Users/Max/Documents/GitHub/ai_cad/self_correction_logs`) and `main`:

- 66 ledger rows: 21 completed, 26 failed, 18 cancelled, 1 over budget. A
  full design takes 27–56 minutes on the free tier.
- **A run can end `completed` with a failed review.** `20261014_000458` (Pi 5
  case) closed with 3 open issues. `20261012_204700` (vase with ribs) delivered
  no ribs: the step was "set aside — could not be built; the rest of the plan
  was", and the run ended `completed`.
- **The vase's ribs cannot be built.** `radial_ribs` takes two diameters (a
  straight cone); the vase bulges (arc profile). Reproduced on the real
  kernel; the guard's message blamed groove depth, so the builder lowered
  heights it did not need to. Not fixed.
- `unknown_action` appears only 4 times across all logs (sketch circle twice,
  `make_component` in a one-component document, an inner lip). **Missing
  actions are not where most time goes**: existing actions failing, and
  mistakes the builder was told about wrongly, are.
- `geometryAgent` is actions-only since `0e9880b` (no `run_script`, no
  `lookup_api`), which cut its instructions from ~70,000 to ~9,900 characters.
  `materialsAgent` kept both.
- The Pi 5 case works because `design_knowledge.BOARDS` / `CONNECTORS` hold
  hand-entered board data and `plan_repair._board_case_layout` lays out posts
  and openings itself. Boards not in the table get none of that help.
- Research read irrelevant pages (Xbox 360 accessories, Computer mouse, Dell
  Inspiron laptops) and marked four iPhone button positions "VERIFIED" at the
  same 0.45 mm.
- PR #327 (merged) made `_rebuild_warranted` require a blocking
  `check_geometry` finding. It may skip a rebuild a real reviewer objection
  warranted (the vase review was correct). PR #330 (open) says when a shell
  was already done and where a borrowed slot came from.
- `FRONTIER.md`, `ANTHROPIC_PROVIDER.md` and this prompt are on `main`.
  `FRONTIER.md` is the plan; `ANTHROPIC_PROVIDER.md` is superseded by its
  Phase 1.

## How to work (project rules, not suggestions)

- **A design note first, then stop and wait.** This is a large change. Phase 0
  produces a note in the repo and ends your turn. Do not write code before I
  have answered its questions.
- After approval: **small ordered commits**, behaviour-preserving refactors as
  their own commits, deletions as their own **last** commit after listing every
  reference. Run `python3 tests/run_tests.py` after each commit; it must be
  green before the next.
- **Break each new guard on purpose** and confirm its test fails (restore on a
  signal; check the tree after any interrupted run). A mutation left in a
  file has happened here.
- **Pipeline changes get a live run of a real brief on the kernel backend
  before commit.** The mocked suite has missed ~25 faults. Wrap long runs in
  `caffeinate -is`, keep the lid open, and watch for pauses (a waiter that
  matches only milestones sleeps through a clarifying question).
- Work on a branch from `origin/main`, PR to `main`. Commit messages end with
  the `Co-Authored-By:` trailer your session gives you. Never commit `.env`,
  `self_correction_logs/`, or `fusion_*.json` / `latest_render.png`.
- Do **not** run `install_action_runner_addin.py` from a worktree.
- The NVIDIA key lives in the main checkout's `.env`; worktree `.env` files
  carry a placeholder.
- End every phase with an explicit **"not verified"** list.

## Phase 0 — design note (then STOP)

Write `FRONTIER_DESIGN.md` at the repo root covering, for each item below, the
problem with evidence, the proposed change, what it deletes or risks, and how
it will be tested. Start by reading `FRONTIER.md`; correct it where the code
disagrees. End with open questions for me. Items:

1. **An honest "done".** Turn the brief into a checkable acceptance list at
   plan time (measurable items only: sizes, openings, counts, clearances),
   check it after every operation, and keep working while measured items fail,
   within budget. A feature that cannot be built is not "set aside": try
   another route (a different action, a script, a replan) first. If it still
   cannot be built, the run is **not done**, says what is missing, and is
   reported that way in the ledger and the UI. Define what `completed` means.
2. **A guarded script tool for the builder**, used only when no catalog action
   fits. Kernel scripts already run in a transaction. Design the automatic
   checks that follow every script (valid solid, volume change in the expected
   direction, body and lump counts, new holes), because the kernel returns an
   unchanged solid for an impossible shell and an invalid solid for an
   oversize fillet, and a script bypasses the per-action guards. Design the
   short kernel API reference it needs (signatures and helpers, a few pages,
   not the old 70,000-character tutorial), and the logging that turns frequent
   script use into a signal for a new catalog action. Read `0e9880b` for why
   scripts were removed.
3. **Ribs that follow a curved body**, and a guard message that says the
   surface does not match the body. Check `flute_band` for the same limit.
4. **Fit against real reference geometry** for device and board cases:
   build the device as a solid from verified dimensions and measure
   clearance, interference and wall thickness. Include research that ranks
   sources and cross-checks values for plausibility.
5. **Candidates and a measured scorer**: build N variants from kernel
   snapshots and keep the best by an arithmetic score against the acceptance
   list. No model grades a render.
6. **The Anthropic provider and one agent** from `FRONTIER.md` Phase 1:
   native SDK, native tool use (retiring the JSON-in-text repair path), image
   blocks, prompt caching, one model table (agent / research extraction /
   vision) that effort levels point at. The pipeline is not ported. NVIDIA
   stays until the benchmark decides; deletion is the last commit.
7. **Speed.** Name where the 27–56 minutes goes (use `summary.txt` cost
   tables), and what each change above does to it.

Also decide and state: whether PR #327's gate stays as is; what happens to
the reviewer agents once measured checks and the acceptance list exist.

## Phase 1 — benchmark (after approval)

`FRONTIER.md` section 4. **The baseline first** (§4.1): five briefs with
acceptance sheets written **before** any run, through the bare Fusion MCP on
Haiku, Sonnet and Opus, and the failure list it produces. Then grow to 12
frozen briefs, split 6 search / 6 held-out; conditions A (bare MCP) and B
(Intuition CAD tools, one agent) on the same model; 3 runs each; a scorer that
shares no code with `design_checks.py`; visual items scored blind to
condition. A run that ends with open issues is **not** a pass. Record
`condition` and `model` in `ledger.py`. Ask me which Fusion MCP is condition
A and what spend is acceptable before building the runner.

## Phase 2 — the changes, in the order the design note settles

Highest expected value first: items 1 and 2 (an honest "done" and the guarded
script tool), then 3, 6, 4, 5. One item per PR. For each, state what it
should change in the benchmark and compare before and after on the search
set only. Touch the held-out set once, for a decision.

## Phase 3 — remove what lost

Only after the benchmark: agents and paths the results show to be dead
weight, the NVIDIA provider, the JSON repair path.
List every reference first; this is its own last commit.

## What I want back at the end of each phase

What changed and why; test results (module count and assertion count); what
you broke on purpose and what failed; the live run you did and its result; a
**"not verified"** list; and the next decision you need from me.
