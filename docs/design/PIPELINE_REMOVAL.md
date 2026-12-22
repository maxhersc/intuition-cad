# Removing the ten-agent pipeline

> **2026-12-09:** Done. The Mac app and the terminal, which this note keeps, went too on 2026-12-08 (`MCP_ONLY.md`).

Status: **approved 2026-11-29**, with the owner's addition: "I want all the
tools and everything those agents were given to be ported to the single agent.
But remember how this has to work as a Claude code mcp." Commit 0 is made
(`1088f7f`); the port (commit 4 and the board in commit 5) is built, ahead of
the move, so nothing is lost when the deletion comes (section 7). The rest
follows in section 4's order. **Commits 1-8 are made** (2026-11-29): the move
into `runtime.py` and `recipe_runs.py`, the callers pointed at them, the turn
run by the one agent only, the rules and the shadow freed of the rulebook,
the deletion, the one-agent `--demo`, and the docs. Left: the live check
(commit 9, the owner's), and two pieces kept rather than deleted, for the
reasons in section 8.

## 1. What the pipeline is, measured

| what | lines | used by the one agent or the app? |
|---|---|---|
| `pipeline.py` | 11,312 (9,884 of top-level code) | about 2,400 lines of it (section 2) |
| `agents/` (ten prompts, `design_knowledge.py`) | 4,309 | `one_agent.core_tools` reads one name from `leadAgent`; `web_facts.py` reads `design_knowledge`'s board table |
| `design_checks.py` | 9,941 | `physical_findings` (25 lines); `shadow.py` still runs `check_geometry`; `project_rules.py` reads `MIN_WALL`, `MIN_OPENING`, `resolve_family`; `rewind_edit.py` reads `_dim_name` |
| `plan_repair.py`, `plan_diff.py`, `convergence.py` | 575, 335, 99 | `rewind_edit.py` uses `plan_diff.apply` to edit the PLAN beside the recipe; a one-agent design has no plan |
| `revise.py` (the parametric fast path) | 610 | runs before every turn (`try_parametric_edit`), reading `sess.requirements`, which only the pipeline writes |
| `lessons.py`, `model_bench.py` | 382, 687 | `lessons` by `benchmark/dev_tools.py`; `model_bench` by nothing |
| tests | 55 modules reference the stages, the lead or the rulebook | each to be sorted: deleted with what it tests, or pointed at the moved code |

How it was measured: a reachability pass over `pipeline.py`'s top-level names
from what other runtime modules call (`gui_bridge`, `tui`, `one_agent`,
`athena_mcp`, `design_store`, `git_bridge`, `face_edit`, `hand_edit`,
`shadow`, `delegate`, `agent_tree`, `library_add`), with the lead
(`lead_turn`), the stage dispatcher (`run_from` beyond `rewind` and `undo`),
`run_pipeline` and `amend` cut off. 106 of 343 names, 2,393 lines, stay
reachable.

## 2. What stays, and where it goes

The part of `pipeline.py` the one agent and the app need is run machinery,
not agents:

- **events and the run** — `emit`, `set_event_sink`, `set_ask_handler`,
  `ask_user`, `clean_options`, cancel (`PipelineCancelled`,
  `raise_if_cancelled`), `_metered_run`, `_check_budget`, `PipelineContext`,
  `BuildOutcome`, `LeadResult`, `STAGES`, `_save_between_runs`, `_write_outcome`;
- **sessions** — `get_session`, `_context_from_session`, `sync_session`,
  `start_in_clean_document`, `_close_session`, `use_project`,
  `_project_folder`, `_rules_block`, `_lead_faces_block`;
- **the recipe** — `_replay_entries`, `replay_recipe`, `_replay_from`,
  `build_rewind`, `_run_rewind`, `_run_undo`, `_restore_design`,
  `decide_edit`, `_record_edit`, `_absorb`, `_heal_recipe_labels`,
  `_resolve_slot_names`, `_recipe_args`, `_param_names`;
- **the turn** — `handle_input` (the no-model edits, then the agent).

These move to two modules, `runtime.py` (events, the run, sessions) and
`recipe_runs.py` (replay, rewind, undo, edit decisions), under their present
names, so the one agent, the bridge, `face_edit`, `hand_edit` and `shadow`
change only their import.

## 3. What goes, and what that loses

Deleted: the ten agents' stages (requirements, research stage, plan, design
gate, geometry builder, analysis, critique, materials, review), the lead agent
(`lead_turn` and its blocks), `amend`, `run_pipeline`, `AGENT_TOOL_SPECS`, the
builder's stall and retry guards, `agents/` except what section 2 needs,
`design_checks.py` except `physical_findings`, `plan_repair.py`,
`plan_diff.py`, `convergence.py`, `model_bench.py`, and their tests.
`AI_CAD_AGENT=pipeline` is answered with a sentence saying it was removed.
The notes in `docs/notes/` stay as history.

**Features that exist only through the lead.** The app has run the one agent
by default since 2026-11-20, so every one of these is already out of the
app's reach today; removing the lead loses only `AI_CAD_AGENT=pipeline`'s
access to them:

| lead tool | what it does | proposal |
|---|---|---|
| `git` | status, history, commit, branch; asks before push or a pull request | **port** to the one agent (`pipeline._lead_git` is 47 lines) |
| `component` | publishes a component into `<project>/components/` | **port** (`workspace_tools.py` holds the handler) |
| `doc` | writes markdown notes in the project | **port** (same) |
| `start_chat` | asks to queue a new chat | **port** (same) |
| `research` | a verified-fact research pass | **keep the pass, drop the stage**: `library_add` (`/part`) needs it; `delegate`'s research worker already does it for the one agent |
| `use_photo`, `note`, `inspect`, `recipe` | lead bookkeeping | drop: the one agent has `look`, `state` and the recipe already |
| `undo` | the recipe one step back | **port** (`_run_undo` stays in `recipe_runs.py`) |

**Also only on the pipeline side:**

- **The board.** `sess.board` is shown to the lead and the stages; the one
  agent never reads it (CLAUDE.md, `board.py`). Proposal: add
  `board.digest` to the one agent's context, as the rules and the picked
  faces already are.
- **The parametric fast path** (`revise.py`) reads `sess.requirements`,
  which a one-agent design never has, so it should never fire for one. To
  check before deleting: if it never fires, it goes; a program's numbers are
  already edited with no model by `program_recipe` and `hand_edit`.
- **`project_rules.py` drops an `ATHENA.md` line that contradicts a family
  table** (a wall under `MIN_WALL`, say). That is the harness overruling the
  person with a rule written for the pipeline. Proposal: keep every line and
  say nothing; the one agent reads it as the person's preference.
- **`shadow.py`** previews a no-model edit and refuses one that brings a new
  `check_geometry` blocking finding: the pipeline's rulebook, on the one
  agent's edits. Proposal: refuse only on an acceptance item that held and
  now fails, and on a replay that fails.
- **`tui.py --demo`** scripts a pipeline run's events (stages, a pause, a
  batched turn). It is the documented way to check the front ends without a
  key, so it is rescripted as a one-agent run, keeping the pause and the
  batch.

## 4. The commits, in order

0. **Commit what is on the branch now** (the simulation work, the gate
   removal), so the deletion is its own reviewable set. The owner's call.
1. Move the run machinery into `runtime.py` and `recipe_runs.py`;
   `pipeline.py` re-exports the names. No behaviour change; the whole suite
   passes unchanged.
2. Point the one agent, the bridge, the terminal UI, `face_edit`,
   `hand_edit`, `shadow`, `design_store`, `git_bridge`, `athena_mcp` and
   `library_add` at the new modules. Suite unchanged.
3. `handle_input` runs the one agent (or the tree) only;
   `AI_CAD_AGENT=pipeline` says it was removed. The lead's tests go.
4. Port `git`, `component`, `doc`, `start_chat` and `undo` to the one agent,
   each with a test through the scripted client and one through the real
   kernel where it touches the kernel.
5. The board into the one agent's context; `project_rules` keeps every
   line; `shadow` stops reading the rulebook. Tests for each.
6. Delete the stages, the lead, `agents/`, the rest of `design_checks.py`,
   `plan_repair.py`, `plan_diff.py` (and the plan half of `rewind_edit`),
   `convergence.py`, `model_bench.py`, `revise.py` if section 3's check says
   it never fires, and their tests. `test_contracts`' prompt-against-harness
   checks are rewritten for the one agent's prompt and tools.
7. Rescript `--demo` as a one-agent run.
8. CLAUDE.md, `agents/CLAUDE.md`, README rewritten for one runtime.
9. **A live check**: the Mac app driven through a real one-agent run (it has
   never been seen on screen), and exp8 (the exp5-7 briefs) to show the
   items, the sheet, held and apart do not move.

## 5. Not verified, and the risks

- The reachability pass reads names, not behaviour: a name reached only by
  `getattr` or a string elsewhere could be missed. Commits 1 and 2 keep every
  name, so a miss shows as a failing test before anything is deleted.
- The Swift app has not been read for commands or events only the pipeline
  sends (plan approval, stage names the one agent never emits). To do in
  commit 3, by reading `Bridge.swift` and the stage card's sources.
- The benchmark's older conditions (exp1-exp2's typed catalog arms) ran
  through `athena_mcp.py`, not the pipeline, and are untouched; any ledger
  rows from pipeline runs stay readable as history.
- No live run of the one agent through the Mac app has been made; commit 9
  is the first.

## 6. Questions for the owner

Answered 2026-11-29: port everything, and commit first.

## 7. The port, built (2026-11-29)

`agent_tools.py`. Every tool is model-free, because over MCP the server runs on
the person's Claude login with no API key; each tool's rules are in its own
description, because Claude Code cuts a server's instructions at about 2,000
characters. Where each agent's tools went:

| agent | its tools | now |
|---|---|---|
| lead | chat, inspect, part, rewind, amend, review | the one agent's text, `state`, `part`, `rewind`, `program_edit`, `look` / `render` |
| lead | note, research, use_photo, recipe, undo, git, component, doc, start_chat | `note`, `search` / `fetch` / `facts`, `photo`, `recipe`, `undo`, `git`, `component`, `doc`, `start_chat` (the app's only) |
| lead | start_design, revise_spec, replan, rebuild, materials | the one agent designs and builds itself; a material is `ops.set_material` in a program |
| researchAgent | fetch, search, findings | `fetch`, `search`, `facts` (the same quote check, `research.verify`) |
| geometryAgent | run_action(s), get_state, rewind | the whole catalog in a program, `ops.<id>(...)` (`catalog` for slots); `state`; `rewind` |
| requirements, planner, design review, analysis, critique, materials | spec, plan, verdicts, proposals | the acceptance list, `check`, the measurements, `simulate`, `look` |
| every agent | pause | `ask_user` in the app; over MCP the client asks |

And what the prompts and the lead's context carried: the published board and
connector tables answer `part` when the library has none; the one agent's
context has the decisions noted with the person, the board, the project's
components and notes, and where the reference photo came from. Over MCP, the
folder the server is started in is the project, and a picture a tool leaves is
returned as an MCP image.

Not ported: the pipeline's `lessons.py` (mined from the builder's failed
Fusion scripts, nothing in a program to apply them to) and its
`design_checks` rulebook (section 8 of SIM_TESTING.md). Not verified: any of
it in a live run; `search` and `fetch` against the real web from the server
(the suite stubs the network).

## 8. What the deletion kept, and why (2026-11-29)

- **`revise.py` stays.** Section 3 asked whether the parametric fast path can
  fire for a one-agent design. It can: a program's `P` numbers are design
  parameters, and `try_parametric_edit` uses `sess.requirements` only to name
  the part. `tests/test_kernel_one_agent.py` builds a slab with the one agent
  (`P = {"height": 10}`, no requirements written) and "set height to 15 mm"
  is applied with no model call, the slab 15 mm and the program's `P` saying
  so. It moved to `recipe_runs.py`, and its rulebook check was replaced by the
  design's acceptance list (an item that held and now fails is reported).
- **`plan_diff.py` and the plan half of `rewind_edit.py` stay.** The one agent
  keeps a plan of one step per recipe action, and a rewind renumbers it; the
  step renumbering `plan_diff` shared with `plan_repair.py` moved into it when
  `plan_repair` was deleted. Removing the plan from a one-agent design is a
  separate change.
- **The research pass stays** (`research_pass.py`: the researchAgent loop,
  `get_agent_decision` and the JSON output contract, `AGENT_TOOL_SPECS`
  reduced to the research agent), because `/part` (`library_add.py`) runs it.
  It calls a model, so it is the app's and the terminal's, never MCP's.
- **`agents/design_knowledge.py` stays whole**: its board and connector tables
  are read; most of its prose was the planner's and reviewers' and is read by
  nothing now. Trimming it is a separate change.
