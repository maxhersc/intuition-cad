# Athena

**The product is `Athena`.** It was renamed from `ai_CAD` to `Nurbs` (a
non-uniform rational B-spline is the mathematics real CAD is built on, and
that name was the shortest statement of what this outputs: parametric solids
in Fusion's own kernel, not a mesh) and has since been renamed again, from
`Nurbs` to `Athena`. See **Brand** in `README.md` for the mark, palette and
type — all built for `Nurbs` and carried over unchanged, since none of it was
specific to the old name — and the naming history: the six names killed by
collision screening before `Nurbs` was chosen, and the 16 px test any new mark
has to pass.

Two things deliberately kept the old name, and both would break installs if
changed: the Fusion add-in **directory and manifest `id`**
(`ai_CAD_action_runner` — renaming it leaves the old add-in installed and
running, so two bridges race on the same `fusion_request.json`) and the
**`AI_CAD_*` environment variables** (renaming them silently ignores existing
`.env` files). The manifest's display `name` *is* `Athena Action Runner`, and
that is what Fusion's Add-Ins panel lists — so every instruction telling a user
what to click must say that, not the directory name.

Natural-language → parametric CAD. A user describes a part in plain English; a
pipeline of LLM agents plans it, writes Autodesk Fusion 360 API Python, executes
it inside Fusion, reads back the resulting geometry + a render, and iterates
until the design is correct.

## The two runtimes

There are **two independent pipelines** that both drive the same Fusion bridge:

1. **Single-agent loop** — `llm.py`. One LLM iterates with three tools
   (`run_script`, `get_state`, `done`). Run: `python llm.py`, then `/design <request>`.
2. **Multi-agent pipeline** — `pipeline.py` + `agents/`. Ten specialized agents.
   This is the primary system, and the only one with a UI over it (below).
   The user talks to `leadAgent`, which starts runs from any stage, and builds
   a change onto the part as it stands (`rewind`: the lead writes changes to the
   part's recipe and the harness replays it with no model, see `REWIND.md`; or
   `amend`, see `CHANGES.md`); see
   **The lead agent** below.

`llm.py` also holds the **shared infrastructure** both use — Fusion IPC, state
formatting, the NVIDIA client, logging, the Rich console. `pipeline.py` imports
these from `llm.py`; don't duplicate them.

## Entry points

| Command | What it is |
|---|---|
| `gui/build-app.sh` | **The app.** Builds and opens `Athena.app`, the SwiftUI front end over the multi-agent pipeline. Primary UX. |
| `python pipeline.py [--demo] [-v]` | The same pipeline in the terminal (`tui.py`). |
| `python llm.py` | Original single-agent loop (`/design ...`) |

`/cad` chooses the CAD a design is built in (Athena's own, or Fusion) in the
terminal. The Mac app offers no choice: it asks for Athena's own CAD each time
the pipeline starts (`AppModel.cadRequest`). See **The Mac app** below.

The models always run on NVIDIA's hosted endpoint. A local mode (`/local`,
Ollama) existed until 2026-10-21 and was removed; the `Provider` object it
forced is kept, and `docs/notes/runtime-and-ui.md` (**A provider is not a model
name**) says why. The client is the `openai` SDK against an OpenAI-compatible
`/v1`, so a second host is a new `Provider`, not a second integration.

`--demo` runs a **scripted pipeline with no NVIDIA key or Fusion needed** — use it
to exercise/verify either front end (the Mac app's **Design > Run a Demo Design**
is the same script). Both front ends are thin layers over `pipeline.py`'s event
stream; see **The Mac app** below.

## LLM provider — NVIDIA (not Gemini/Ollama)

Provider is NVIDIA's free, OpenAI-compatible endpoint (`build.nvidia.com`), via
the `openai` SDK. Configured in `.env` (see `.env.example`). Env vars:

- `NVIDIA_API_KEY` — required, `nvapi-...`
- `NVIDIA_MODEL` — reasoning agents (default `nvidia/nemotron-3.5-super-vl-120b-a12b`,
  a **reasoning** model; see **The loop has to close** below for what settled
  it). `NVIDIA_NO_THINK` defaults on and sends a `/no_think` turn, which **this
  model ignores**: it reasons on every call either way (measured 2026-10-08 on
  its predecessor, 10,487 of a planner call's 11,875 output tokens; measured
  2026-10-23 on this one, 15,287 of 17,015 with the turn and 14,355 of 16,754
  without it). Read whether a run reasoned
  from the reasoning column of `summary.txt`'s cost table and the ledger's
  `reasoning_tokens`, never from the flag; see **The no-think turn never
  switched reasoning off** in `docs/notes/budgets-and-measurement.md`. The
  default was `nvidia/nemotron-3-super-120b-a12b` until 2026-10-23, when it
  began answering 404 `Function ...: Not found for account` on the project's
  key (it had worked on 10-21). That is the not-enabled failure below, not a
  410, so the replacement is the same-size model the account can reach:
  `model_bench.py` passes it 3/3 on the plan checks and the other reachable
  candidates were `nemotron-3-ultra-550b-a55b` (2/3, bigger) and
  `nemotron-3.5-lightning-30b-a3b` (smaller). Its reasoning arrives in
  `reasoning_content`, separate from `content`, unlike its predecessor, which
  reasoned in prose inside `content`. `chat_template_kwargs={"enable_thinking":
  False}` does switch it off (611 tokens, 5 s, against 16,754 tokens, 124 s on
  the same planner call); nothing sends it yet
- `NVIDIA_CODE_MODEL` — the agents that **write Fusion code** (geometryAgent),
  default: same as `NVIDIA_MODEL` (see below for why)
- `NVIDIA_VISION_MODEL` — review agents that see the render
  (default `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`). Probed on 2026-10-14
  with a test image: `meta/llama-3.2-90b-vision-instruct` and
  `meta/llama-3.2-11b-vision-instruct` also answered correctly on the free key,
  but the omni model had the steadiest latency. Still not benchmarked on a real
  render — see **The vision model was never benchmarked** below, and
  `python model_bench.py --vision`.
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

**Fusion is frozen (MAX-57, `CAD_BACKEND.md` §11).** It is being removed as a
backend, so nothing new gets a Fusion template: not an action, the core API,
the editor or the parts library. A new catalog action is a kernel operation
(`kernel/athena_kernel/ops.py`) marked `Action.kernel_only=True`; Fusion
neither lists nor renders it. `tests/test_fusion_freeze.py` pins the 37
actions that still have a template and fails when another gains one. A Fusion
bug is fixed only if it blocks the fillet measurement (§11, step 3).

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

## The CAD kernel — Fusion's replacement, behind `AI_CAD_BACKEND=kernel`

Athena is moving off Fusion 360. `CAD_BACKEND.md` is the design note: why
FreeCAD, why the kernel is hidden inside Athena, how Athena stays closed
source, what the spike measured, and (section 10) what is built and what is
not verified. Read it before touching anything under `kernel/`.

With `AI_CAD_BACKEND=kernel` the same pipeline builds in a headless
FreeCAD 1.1 that Athena starts itself. Fusion is still the default. Nothing
has to be opened or installed into: `llm.ensure_fusion_ready()` starts the
process, and every bridge function (`run_script_in_fusion`,
`get_fusion_state`, `api_lookup`) is routed to it by `backend.is_kernel()`.

Three contracts are held fixed, which is why everything above the bridge runs
unchanged: the bridge protocol (execute_script / get_state / revert and the
response keys), the state dict (the keys the Fusion add-in exported), and the
catalog (action ids, slots and planner notes). `design_checks.py`,
`revise.py`, `session.py`, `ledger.py`, `lessons.py`, `budget.py` and
`research.py` have no backend in them at all.

What is different underneath, and each of these is load-bearing:

- **There is one copy.** The code the kernel runs is `kernel/` in this
  checkout, loaded when the process starts. No installed add-in to go stale,
  no module kept in memory, no checkout to be pointed at. Restarting the
  kernel is the whole of "reinstall".
- **An action is a function, not a script template.** On the kernel
  `fusion_actions.render` returns ONE call, `ops.<id>(slot=literal, ...)`,
  into `kernel/athena_kernel/ops.py`. The outcome guards live there as real
  code, executed against the real kernel on every run of the suite. The
  Fusion templates are untouched and still what Fusion gets.
- **Direct modelling.** Each body is one named solid; an operation replaces
  its shape. There is no feature tree, so there are no sketches left behind:
  `state["sketches"]` is always `[]`, and the two checks that read sketches
  (`_sketch_debris_findings`, `_consumed_gear_findings`) are silent on the
  kernel. `timeline` is the kernel's own operation log.
- **A script either happens or it does not.** Each one runs in a
  transaction, and a raise aborts it, so a refused operation changes nothing
  at all. That is why the kernel preflight refuses an `except` that swallows
  a failed operation: the first live run did exactly that and recorded two
  failed fillets as a success.
- **Athena owns the kinematics.** A joint is a record; a pose is computed by
  turning or sliding the moving part about its stated axis; a link by its
  ratio; a collision by a boolean. The part named first moves, and a
  positive value turns it right-handed about the axis. That is a definition,
  so the "which part did Fusion turn" history above cannot repeat. Gear links
  are still DRIVEN and measured, because the definition says nothing about
  whether the teeth were placed to mesh.
- **Three silent failures are guarded because the spike measured them.** An
  impossible shell returns the solid unchanged. An oversize fillet returns an
  invalid solid. `Shape.BoundBox` is loose on curved faces, so every size is
  read with `model.bbox` (`optimalBoundingBox`).
- **A filed body is still reachable.** `make_component` is not a one-way door
  here: operations find a body by name whether or not it is in a part. The
  gate's filing-order findings still fire on a kernel plan, which costs a
  replan and never a wrong part. Not yet changed.
- **The kernel keeps its own settings.** It is started with
  `FREECAD_USER_HOME` under Athena's support folder, so it neither reads nor
  writes a FreeCAD the user has installed. It sets `DuplicateLabels`, because
  a part is routinely named after the body filed in it and bodies and parts
  are told apart by kind, never by label.
- **Stdout belongs to the protocol**, the rule `gui_bridge.py` already
  follows: the server keeps a duplicate of fd 1 and points fd 1 at stderr
  before FreeCAD can print.
- **A crash is recoverable.** The kernel saves the design after every script
  that succeeded; if the process dies, the next request restarts it, reopens
  that file, and answers with a failure that says the operation itself is
  what stopped it.
- **Several designs are open at once.** A request names its design (the front
  end's session id, `llm.use_design`); the kernel keeps the four most recently
  used open, each a document with its own history, and saves and closes the
  least recently used when a fifth is named. So switching designs in the app
  is not `FOREIGN` on the kernel; `FOREIGN` is left for a document Athena did
  not build. A design the kernel never held (after a restart) is a new empty
  one: it still reads as `FOREIGN` until it is opened from its `.athena`
  file, which replays its recipe (`design_store.open_file`, `DESIGN_FILES.md`).
- **A script can declare what it does** (`expect`, `kernel/athena_kernel/guard.py`,
  MAX-45): the same transaction that rolls back a raise rolls back a script whose
  declared postconditions were not met, and the failure carries the numbers.
  Snapshots are taken only for a guarded script; an unguarded one runs exactly as
  before. See `guarded_script.py` in **Layout**.
- **Measurements read and never write** (`kernel/athena_kernel/measure.py`,
  MAX-43). One `measure` request answers `distance`, `clearance`,
  `interference`, `wall_thickness` or `section` from the body's own exact
  solid, through `llm.measure(query, **args)` or, inside a script, the
  `measure` module. They open no transaction, log nothing and take no history
  step, and they are about no kind of part: a target is a body, a face of one
  or a point. `wall_thickness` is a SAMPLE (rays inward from points on every
  face, the thinnest walked to their minimum) and says so; it reads a wall
  thicker than it is when it cannot find it, never thinner. See **Measurements
  are read-only and the wall is sampled** in `docs/notes/layout.md`.

The tests that drive the real kernel are `test_kernel` (the bridge, the state
and every single-body and assembly operation), `test_kernel_gears` (gears,
double gears, links and trains), `test_kernel_measure` (the five measurements
against shapes with known answers) and `test_kernel_pipeline` (the real
`run_builder` against the real kernel, with only the model scripted).
`test_backend` covers the switch with a fake kernel. The kernel ones print
`SKIP` and pass when no kernel is installed, which is the ordinary case for a
fresh clone. `tests/_kernel_harness.py` starts one kernel per module with its
own settings folder.

Two things worth knowing before running them. **They are slow when the Mac
sleeps**: a run that takes 35 seconds of work took fifteen minutes with the
lid closed, and every assertion still passed. Wrap long runs in
`caffeinate -is`. And **a mutation run that is killed leaves its mutation in
the file**: `kernel/athena_kernel/surface.py` was left with one in it while
it was still untracked, so there was no git copy to compare against. Restore
on a signal, and check the tree after any interrupted run.

## Layout

One line per module. The long per-module reasoning (the TUI chip, the keepawake release, the ledger columns) is in `docs/notes/layout.md`, verbatim — read it before changing that module.

- `backend.py` / `kernel_client.py` / `kernel/` — which CAD a run builds in (`fusion` or `kernel`), Athena's side of the kernel, and the code that runs inside it. `kernel/athena_kernel/pick.py` — selectors: faces, edges and bodies picked by geometry, adjacency and the operation that made them (`docs/notes/action-catalog.md`, last section). `kernel/athena_kernel/core.py` — the general core operations (a profile on any plane or face, extruded, revolved or lofted; holes of every kind; mirror, move, split, offset, thicken, draft, text on a face), none of them knowing what is being made (`docs/notes/action-catalog.md`, **The core operations**).
- `llm.py` — single-agent loop **and the shared infra** (Fusion IPC, state formatting, NVIDIA client, logging, Rich console, review sheet, `check_script` preflight). `pipeline.py` imports from it; never duplicate.
- `anthropic_client.py` / `one_agent.py` — FRONTIER.md §5. The native `anthropic` SDK behind the `Provider` object (tool_use blocks, image blocks, cache breakpoints on the tools and system prompt, streaming, none of `budget_tokens`/sampling/forced `tool_choice`), and ONE agent that takes a turn in place of the lead and the stages when `AI_CAD_AGENT=one`: tools `state`, `accept`, one typed tool per catalog action, `check`, `rewind`, `ask_user`, `done` (refused while an acceptance item fails, below), inside `_metered_run` (budget, log, ledger condition `B` and the model). The model table is `providers.ANTHROPIC_MODELS` (`AI_CAD_EFFORT` low/medium/high picks haiku/sonnet/opus-5-5). NVIDIA and the pipeline stay the default. **No live Anthropic run has been made**: `tests/test_anthropic.py` and `tests/test_one_agent.py` drive a scripted client at the SDK boundary.
- `acceptance.py` — FRONTIER.md §6.2.1 (MAX-44): the acceptance list that gates the one agent's `done`. The agent declares checkable items with numbers (`accept`); the harness checks each against the state and, for a gap, an overlap or a wall, the read-only kernel measurements; `done` is refused while a measured item fails, naming the item and its number, unless the agent names it in `give_up` with a reason, and a run that gives one up (or builds and never says `done`) ends `not done` in `summary.txt`, the ledger (`items`, `items_passed`, `items_given_up`) and the UI, never `completed`. A `stated` item (a judgement) and a measurement the backend cannot make read NOT MEASURED, never passed and never failed; a re-declared item is reported REVISED with what it first said. Pure functions, no model and no CAD; `tests/test_acceptance.py`, the loop in `test_one_agent`, real kernel numbers in `test_kernel_one_agent`. The pipeline declares no list and is unchanged.
- `athena_mcp.py` / `mcp_stdio.py` — FRONTIER.md §6.3 (MAX-46): Athena's one-agent toolset as a stdio MCP server, so any MCP client can drive the kernel under the harness's guards (acceptance list for `done`, guarded `script`, `rewind`). The tool specs are `one_agent.tools()` and the handlers `one_agent._Run` (no second copy); `ask_user` is left out, `begin` and `render` are added; a run is `pipeline._metered_run`, ending at an accepted `done` or at disconnect. Kernel only, no API key. `mcp_stdio.py` is the protocol (no `mcp` package), shared with condition K's `benchmark/kernel_mcp.py`. Register it as `python3 athena_mcp.py` in a client's MCP config (FRONTIER.md §6.3). `tests/test_athena_mcp.py`, `test_kernel_athena_mcp.py`.
- `TREE_BRIEFS.md` / `benchmark/sheets/quad-frame.json` / `tests/_quad_frame_fixture.py` — large briefs for judging the agent tree (`VISION_AGENT_TREE.md`): brief 6, a 5-inch FPV quad frame of eleven separate bodies, 14 items (`max_items`), scored at the INTERFACES between bodies by five assembly kinds added to the scorer (`count/hole_patterns`, `interference/pairwise`, `size/volume`, `clearance/props_apart`, `clearance/props_frame`; `BENCHMARK.md` §3). Every external number (motor 16 × 16 mm, stack 30.5 mm, 5.1 in prop) is sourced in the note with URL, date and hash of the fetched text; `props-over-frame` is `blocked` until the owner supplies the prop plane and margin. `tests/test_quad_frame_sheet.py` scores a hand-made frame and 12 broken variants on the real scorer. No tree has been run on it.
- `baseline_run.py` — MAX-38's runner for condition A: one baseline brief on one model through `claude -p` (headless, the owner's Claude login, no API key) against Autodesk's own local Fusion MCP (`AI_CAD_FUSION_MCP_URL`, default `http://127.0.0.1:27182/mcp`). It probes the server's tool list, writes the `--mcp-config`, stops a run at 150 turns or 60 minutes (counted from the stream), and writes a run folder plus one ledger row (condition `A`). Design and decisions in `BASELINE_BRIEFS.md`. Never run against a live Fusion; `tests/test_baseline_run.py` uses a fake `claude` and a fake MCP server.
- `guarded_script.py` — FRONTIER.md §6.1 (MAX-45): the one agent's `script` tool, the escape hatch for when no action fits. The agent writes kernel Python and DECLARES the change (`expect`: which way the volume moves, how many bodies afterwards, extents, pieces, openings); `kernel/athena_kernel/guard.py` checks it INSIDE the script's own transaction, so a miss aborts that transaction and the design is exactly as it was, with the numbers in the refusal. Validity of every touched body is always checked, and anything not declared must stay as it was (no new body, no more pieces, no lost hole). A script that holds is a recipe entry whose action is `script` (code and declaration as its args), replayed WITH its postconditions by `rewind`, `undo` and a reopened `.athena` (`pipeline._replay_entries`), so a change earlier in the recipe that breaks what a script declared fails the replay. Every script's shape (the kernel calls it makes, without its numbers) is appended to `script_shapes.jsonl` in the log directory; `python guarded_script.py` lists the shapes used three or more times, the candidates for a catalog action or a core-API function. Kernel only: Fusion is frozen. `tests/test_kernel_guard.py` (arithmetic), `test_kernel_script.py` (real kernel), `test_guarded_script.py`, and the loop in `test_one_agent` / `test_kernel_one_agent`.
- `agent_tree.py` / `contract.py` — VISION_AGENT_TREE.md (**Built**), condition `T` (`AI_CAD_AGENT=tree`): the one agent as the ROOT of a tree of agents. Nine tools (`spawn` a worker or a section lead, `message`, `status`, `wait`, `stop`, `collect`, `apply`, `integrate`, `contract`); a lead controls only its own children, children run in parallel on `kernel_pool` forks (`fork(source=)`), ask their parent through `ask_parent`, and never reach the user; siblings meet only in the CONTRACT (`contract.py`: envelopes, interfaces with one owner, held change requests, rechecks); a child's token budget is carved out of its parent's and a node stops before a call that would pass it, so the tree cannot pass the root's; depth, live-agent and kernel caps refuse with a sentence; `integrate` measures envelopes and interference and tells each section involved. Workers reuse `delegate._Worker`. Ledger: condition `T`, `Row.tree`. **No live run; nothing says it beats one agent.** `tests/test_agent_tree.py` (scripted), `test_kernel_agent_tree.py` (real kernel).
- `shadow.py` — CURSOR.md 3.3 (MAX-52): the shadow workspace for the no-model recipe edits (rewind changes, face edits, hand edits; all `run_from("rewind")`). `pipeline._run_rewind` calls `shadow.preview` before `build_rewind`: the changed recipe is built on a `kernel_pool` copy (`kernel_client.using`, so the real `_replay_entries` runs there) and the blocking checks (new `design_checks` findings, acceptance items that held) are read off it; a step that fails or a finding the change brings refuses the edit in words and the real design is never touched. A copy that cannot be made or crashes is one note and the edit goes ahead as before; Fusion is skipped. `AI_CAD_SHADOW=0` stops it (default on: +0.06 to 0.4 s warm). Nothing for agent-written edits. `tests/test_shadow.py`, `test_kernel_shadow.py`.
- `kernel_pool.py` — FRONTIER.md §6.6 (MAX-30, part): a small pool of `Kernel` processes (cap `AI_CAD_KERNEL_POOL`, default 3), each with its own settings, autosave and render paths, and `fork(design)`, a copy of a design in one of them via `save_document` / `open_document`; only `delegate.py` uses it and `kernel_client.shared()` is untouched (`CAD_BACKEND.md` §10, **Kernel pool**). `tests/test_kernel_pool.py`.
- `delegate.py` — FRONTIER.md §6.6 (MAX-30, step 1–2): condition B2. With `AI_CAD_AGENT=one` and `AI_CAD_DELEGATE=1` (`providers.delegate_selected`, which also decides the ledger label, so tool and label cannot disagree) the one agent gets a `delegate(tasks)` tool: bounded jobs (research, variant, component, diagnose, extract) run in parallel threads, each a small tool loop on a Haiku-class worker (`providers.worker_model`) with a RESTRICTED toolset (no `done`, `ask_user`, `rewind`, `script`, `accept`) on a `kernel_pool` FORK of the part, so nothing a worker does reaches the lead's design; it changes only when the lead runs a returned recipe fragment through its own action tools. Capped by the pool size, `MAX_TURNS`, `SECONDS` and `MAX_TASKS_PER_RUN`; a crash, timeout or full pool is a one-line failure. Research facts are marked VERIFIED only by a quote found in a page the worker fetched. Worker tokens are metered as `worker:<kind>` in the run's usage table (so in the budget) and the ledger row gets `delegated`, `worker_model`, `worker_tokens`, `worker_calls`. **No live run has been made and nothing says B2 beats or loses to B**: that needs the baseline (MAX-38) and a key. `tests/test_delegate.py` (scripted), `test_kernel_delegate.py` (real kernel and pool).
- `instructions.py` — the single-agent system prompt (Fusion API cheatsheet).
- `pipeline.py` — multi-agent harness: agents, review loops, events, pauses, `handle_input`, the lead agent, `run_from`.
- `agents/` — one file per agent (`INSTRUCTIONS` string) plus shared `design_knowledge.py`. See `agents/CLAUDE.md`.
- `design_checks.py` — the design rules as arithmetic over a plan dict and a state dict. No model, no Fusion.
- `fusion_actions.py` — the action catalog: typed slots plus a template per operation.
- `fusion_api_surface.py` / `fusion_api_probe.py` — the Fusion API surface as data (optional, generated, gitignored).
- `convergence.py` — whether a reviewer's objection is one it already made, which is what lets a redesign loop end; pure functions over strings. See **Redesign loops did not end, and a part could pass without working** in `docs/notes/design-checks.md`. `plan_repair.py` — fixes, without a model call, the plan defects whose fix is certain (filing before geometry, finishing after `[hinge]`, the access also listed as closed, an unmarked parameters step) on every plan the planner returns, so the gate never spends a round on them. It lays out no object: a board's posts and ports, and the openings a spec places, are the planner's and builder's to write and cut (OBJECT_TOOLS.md, step 1; the notes that describe the removed layouts are history); see **Plans in an order that cannot run are repaired, not reviewed** in `docs/notes/design-checks.md`. `plan_diff.py` — an amendment as edits to the plan (insert, replace, remove, set a parameter) applied without a model, so the steps a change does not name cannot move; see `CHANGES.md`. `rewind_edit.py` — a change as numbers, additions and removals on the recipe's actions, applied to the recipe and the plan together without a model; see `REWIND.md`. `research.py` — fetch, extract and **verify** facts from the internet. `revise.py` — the parametric fast path. `session.py` — the design a conversation is about. `budget.py` — wall-clock/token/call ceilings. `lessons.py` — cross-run lessons mined from the logs. `ledger.py` — one JSONL row per run. `providers.py` — the model configuration as one object. `filepicker.py` — `/image`. `keepawake.py` — `/awake`. `projects.py` — what a project folder gets. `exports.py` — `/export` and File > Export: the part as STEP, STL or 3MF, named after the design in its project folder (else the working directory, or a save panel in the app), refused on Fusion and whenever the kernel holds another design's part; it reaches the CAD only through `llm.export_part`. `project_rules.py` — MAX-55 (CURSOR.md 3.6): `ATHENA.md` in the project folder, the user's own markdown (printer, nozzle, material, preferred wall, "no supports"), read on every request and given to the lead, the one agent and every stage (`pipeline._rules_block`, in `_lead_prompt`, `_brief_block` and `one_agent._context_text`) as a labelled block of preferences. It can never silence a blocking check: `design_checks` does not import it, and a line asking to skip checks is dropped. A line that contradicts a table (a wall under `MIN_WALL`, outside a named family's wall range, a handle opening under `MIN_OPENING`) is left out of the block and reported to the user as a `note`, once per turn. Read only from inside the project folder (symlinks resolved) and size-bounded. Beside it, `ATHENA-answers.md` holds `- question :: answer` lines: `pipeline.ask_user` returns a remembered answer instead of pausing, and records a new one, but only for a standing-preference question (`DURABLE`: material, printer, nozzle, tolerance, colour...), never one about a single part; hand-written lines are offered whatever they ask. The front end points it at the folder each turn with `pipeline.use_project`; with no folder nothing changes. `tests/test_project_rules.py`. `mentions.py` — what a pill in the Mac app's message box becomes for the lead. A part, a marked render (a page of the drawing that goes with the message, `[marked render n]`, n counting as the sheet's `VIEW n` caption does, or `[marked Name]` once the user has named it: a right click on its chip in the message box opens a rename box, `AppModel.renameCanvas`, the name being the sheet's caption; resting the pointer on the chip opens the same preview `@` shows; a pill goes back to words if a page is removed or renamed), project file or the reference photo is picked with `@` (or the + photo is dragged in) and sits IN the sentence; it is sent written out in place as `[kind name]`, and `mentions.py` leads each entry of the attached block with the same token (a part named, a project file's text read only from inside the project folder and bounded in size, a picture as the reference photo) under a header telling the lead the tokens mark where the user pointed. The editor is `gui/Sources/AthenaApp/PromptEditor.swift`, the list `Mentions.swift`. `faces.py` — the faces a user picked on the part in the Mac app, rebuilt from a whitelist and said in words and millimetres for the lead; see `CANVAS.md`. `face_origin.py` — which recipe action made a picked face, by comparing the action's own position and size slots with the face's (a hole's centres, a block's box, a pocket's rectangle, a fillet's radius), claiming nothing it cannot match exactly; the lead is shown it as "action N made this face" and `rewind` can `split` a multi-centre hole so one can change alone; see `CANVAS.md`. All have no model and no Fusion.
- `parts_library.py` / `parts/` — FRONTIER.md §6.9 (MAX-22, first slice; `PARTS_LIBRARY.md`, "Step 2 done"): real parts as sourced JSON (`parts/<category>/<id>.json`, `parts/sources.json`), the loader (a project's own `parts/` merged over it, private to the project), the validator and the lookup `part(query)` (no model, no kernel, no network). NO DIMENSION COMES FROM MEMORY: every value cites a source id (kind, publisher, URL, retrieval date, redistribution note) or is a formula over values that do; `verified` needs two source kinds from two publishers; a source whose terms say nothing about redistribution cannot be cited. The query is matched against names and aliases, a word with a digit in it must appear in the entry (an M7 nut is not an M6), several matches ask, none says so and offers `research`. Read-only tool for the lead (`part`, a cheap tool) and the one agent (`part`). The first slice's 33 fastener entries (ISO 4762, 7380-1, 4032, 7089, 273; M2 to M8), and the families added since, each with its own note in `parts/notes/` and its own `tests/test_parts_<family>.py` (PARTS_LIBRARY.md, step 4); an entry's sources are inline in the entry. Not built: boards, connectors, the `BOARDS` / `CONNECTORS` migration (`place_part` / `fit` for the fasteners below). `python3 parts_library.py [query]`. `tests/test_parts_schema.py`, `test_parts_tools.py`.
- `library_page.py` / `library_add.py` — the Mac app's Library page (sidebar row `books.vertical`, View > Library, ⇧⌘L; it takes the window's place, `gui/Sources/AthenaApp/LibraryView.swift` and `LibraryModel.swift`). `library_page` shapes the library for a person: every entry once, by category, sizes of one kind folded into one row by comparing the words of their names (a Pi 5 is never a size of a Pi 4), one entry's numbers each with its sources, and `preview_spec`, which the bridge builds with the kernel's `part_mesh` (in no document, so no open design is touched; all 223 solids in about 2 s) and keeps under `library-meshes/` by what was built. Previews are built by a kernel of the Library's OWN (`Bridge._preview_kernel`, its own settings folder, let go after `PREVIEW_KERNEL_IDLE_SECONDS` idle), never the design's, so they neither wait behind a replay or a build nor depend on which CAD designs use; the app asks for the catalogue when the pipeline is first ready, the catalogue carries every preview already built (`library_page.previews`), and the cards' missing ones are built ahead of time (38 in under 2 s cold). Thumbnails are drawn one per turn of the main loop and kept as `*.thumb-<side>.png` beside their mesh. Stars (a card stars every size of it; a Starred section first) and the preview size (small, medium, large) are kept in UserDefaults. `library_add` is the + button and `/part <name>` in any message box: the pipeline's own research pass, then ONE model call that names the part and picks VERIFIED facts by index (it never writes a number), then the harness writes the entry (a value is the fact's own; `verified` only for two pages of different kinds and publishers) and `validate_entry` must pass; it is saved in the user's own library (`parts_library.user_parts_dir`, `AI_CAD_USER_PARTS`, merged as `Library.mine`), never the built-in set, and with no checked fact nothing is saved. Numbers only: no solid is written. The bridge's `library`, `library_item`, `library_mesh` and `library_add`. No live add has been made (needs the network and a model). `tests/test_library_page.py`, `test_kernel_library.py`, `gui/Tests/AthenaAppTests/LibraryTests.swift`.
- `git_repo.py` / `github_api.py` / `git_bridge.py` — `GITHUB.md`: a project folder as a git repository kept on GitHub. `git_repo` runs ONE git (`AI_CAD_GIT`, else `vendor/git/bin/git`, else the system's; bundling it in the app is not done yet) and says a design's change in words from `edit_record`'s recipe diff, never JSON lines; a folder that is not the TOP of a repository is never committed into. Every accepted change is committed by itself (`git_bridge.auto_commit`, from `Bridge._save_design`, marked `Athena-Auto: yes`, never pushed); `commit_named` (the Commit button) folds the UNPUSHED automatic ones into one named commit and never rewrites a pushed one. `github_api` is GitHub's REST API over `urllib` with `research.tls_context()`; the token is `ATHENA_GITHUB_TOKEN`/`GITHUB_TOKEN`, else `gh auth token`, until the GitHub App is registered (GITHUB.md §9, Q4). `git_bridge` is the bridge's `git` command (one event `git {op, ok, message, data}` per op, on threads of its own) and draws a design at any commit by replaying that version's recipe in the preview kernel with `llm.scoped_design()` and `pipeline.quiet()`, cached by the file's git blob hash; a switch, pull or merge that rewrote design files sends `git_designs_changed` and the app reopens them (`open_design` `reload`). The lead's `git` tool (`pipeline._lead_git`) does status, history, commit and branch, and asks the user before `push` or `pull_request`. The Mac app's Git page (the Project page in the code) replaced the Library page (sidebar row "Git", View > Git, ⇧⌘L; `ProjectView.swift`, `ProjectModel.swift`, `ProjectActions.swift`) and the title bar's Commit button sits right of Export. Comment, pull request and release bodies are drawn as GitHub draws them (`GitMarkdown.swift`: hidden `<!-- -->` state dropped, `<details>` folds closed until clicked, tables, lists, code, links, `<relative-time>` as an age; an app's `name[bot]` login is its name and a "bot" tag). A design that a GitHub pull request touches wears its number in the sidebar (`design_pulls`: open green, merged purple, draft grey; `PullBadge`). `/part` still adds to the parts library and says so under the message box. `tests/test_git_repo.py`, `gui/Tests/AthenaAppTests/ProjectTests.swift`.
- `kernel/athena_kernel/parts.py` / `measure.fit` — PARTS_LIBRARY.md step 3 (MAX-22): `place_part`, a kernel-only action that builds a library fastener (ISO 4762 screw, 4032 nut, 7089 washer; solid and interfaces are data in the entry, resolved to numbers by `parts_library.solid_spec`, which also fails a replay whose id or revision is gone) and places it by mates `interface=Body:selector` (a seat on one flat face, an axis on one cylindrical face; too few, too many or inconsistent mates are refused and change nothing), as a `reference` (not exported) or a `component`; `fit` (a measurement, and the acceptance kind `fit`) reports overlap volume, gaps and a screw's depth in its hole. Fasteners only; a thread is not modelled, so a tapped hole reads as an overlap. `tests/test_kernel_parts.py`.
- `board.py` — CANVAS_BOARD.md slice 1 (MAX-70, the Python half; the Swift board is `gui/Sources/AthenaApp/Board*.swift`): the user's whiteboard as the app sends it (`input.board`, **Wire format (slice 1)** in the note). `normalize` is a whitelist that never raises (40 items, 60 lines, text clipped to one line; what the caps removed is counted in `not_shown` and said), `digest` says it in words (groups are the connected components of the lines, loose notes, photos, parts, library parts, drawings, then `section`s (named areas, each with what lies in it, innermost first) and `comment`s (pinned remarks, each with the item it is `on`, else its section, else the open board); a drawing whose `source` is `session` or `project` is a picture of the real part with the user's marks, not a sketch; a line drawn with the arrow tool may carry `from_at`/`to_at`, a spot on the item it points at, said in words by thirds; a drawing's text boxes (`texts`) and dimensions (`dimensions`: the value given and, on a view of the part, `measured_mm`, and a slant's `angle_deg`) are said as words (`MAX_MARKS` each); its `linked` parts (marks the user linked across views and named, each filled or as lines) say which marks are one part, so the same name is the same part in every drawing and lines are internal: the digest tells it once and lists where each part shows up; a library item is a pointer whose numbers are `parts_library`'s own, and the agent is told no tool places it), `problem` refuses another `format`. Held on `sess.board` (replaced every turn, never in `.athena`), shown to the lead as `THE USER'S BOARD` (`LEAD_BOARD_BLOCK_CHARS`) and to every stage that reads the brief (`_board_block` in `_brief_block`); image kind `board` has its own wording in the four reference helpers and is never the reviewers' WANTED cell. Inert without a board: 48 prompt/helper outputs are byte-identical to before. `design_checks` does not import it. Not read by the one agent yet. `tests/test_board.py`, and a section of `test_contracts`.
- `edit_stream.py` — FRONTIER.md §6.8 part 1 (MAX-33): the local edit stream. One JSONL row per edit event (proposed, accepted, rejected, reverted, undone, superseded) appended to `edits.jsonl` beside the run ledger (`llm.LOG_DIR`, so `AI_CAD_LOG_DIR` relocates it), written where the status changes (`pipeline._record_edit`, `decide_edit`, `_run_undo`, `_absorb`) by comparing statuses before and after. A row holds the action ids with their slots as numbers (text slots are `<text>`), the parameters moved, the measured size and volume, the number of faces picked and the models and condition, and NOT the request's words. NOTHING LEAVES THE MACHINE (no upload; sharing is undecided, FRONTIER.md Q13 and MAX-36). `python edit_stream.py` summarises by action id, `--rows` shows every record, `--delete [--design ID]` deletes them; `AI_CAD_EDIT_STREAM=0` stops it. A hand change after an edit is not recorded, and stream 2 (printed outcomes) is not built. `tests/test_edit_stream.py`.
- `design_file.py` / `design_store.py` — a design as one plain JSON file, `<name>.athena` (`DESIGN_FILES.md`): the brief, spec, plan, material plan and recipe, written atomically and read defensively (no kernel); the save at the end of every turn, and the open, which replays the recipe into the kernel and names the step that fails, leaving the file untouched. `/save`, `/open`, and the bridge's `save_design` and `open_design`.
- `edit_record.py` — an edit to the part as a record, a diff and a decision (FRONTIER.md §6.10 step 1, MAX-49): the recipe actions it added, removed and changed, the parameters it moved, the size and volume before and after, and accepted / rejected / reverted / undone. Pure functions over dicts; the part is put back by `pipeline._restore_design`, the recipe replay `undo` uses, through `pipeline.decide_edit`, and a decision is written only once the part is where it asked. Kept on `DesignSession.edits`. The bridge's `edit_decision` and `edit_history`, the `edit` event, and `gui/Sources/AthenaApp/EditDiff.swift`.
- `face_edit.py` — FRONTIER.md §6.10 step 2 (MAX-50): an edit to the faces the user picked, served as numbers on the recipe. `pipeline.handle_input` calls `face_edit.serve` after the parametric fast path and before the lead. Each picked face is placed by `face_origin` (any face not placed EXACTLY ends the attempt and the lead gets the turn unchanged); a closed grammar reads a size by or to a number ("3 mm thicker", "make this hole 10 mm") or a hole moved by or to a position ("move it 5 mm to the right", "to x 10 y 5"); `rewind_edit` changes follow with no model (a hole of several centres is split so only the picked one changes), run through `run_from(sess, "rewind")`, so the edit is recorded by `edit_record` (accept, reject, undo). A word the grammar does not know is AMBIGUOUS, not guessed: then ONE model call may name the edit as numbers (`{"decision": edit|ask|cannot}`), and the harness applies it only if every change is a number or split on an action a picked face names and `rewind_edit` accepts it; otherwise the user is asked through `ask_user`, and the answer is read by the same grammar or goes to the lead beside the original words. `tests/test_face_edit.py`, `test_kernel_face_edit.py` (about 1 s per no-model turn on the kernel). The call is not metered or in the ledger.
- `hand_edit.py` — FRONTIER.md §6.10 step 3 (MAX-51, the Python/bridge half): the person edits the same recipe the agent does. Four hand edits, each a list of `rewind_edit` changes run through `run_from(sess, "rewind")` (no model, recorded by `edit_record`, so undoable, diffable and shown with Accept/Reject): `parameter` (a user parameter's value), `slot` (one numeric slot of one action, the size and sign guard being `face_edit._Edits.number`'s), `move` and `rotate` (a `transform` action ADDED after the last recipe entry; kernel only, since Fusion is frozen; rotate defaults to turning about the middle of the body's box). The pure functions return a `Plan` or a refusal string; `serve(pipeline, sess, kind, args)` is the entry point. The bridge's `hand_edit` command answers `hand_edited` (`edit_kind`, not `kind`: `send` already takes that name). A repeated nudge adds another `transform`, it does not merge into the last. Not built: dragging on the part, placing a library part by mate. `gui/Sources/AthenaApp/ParameterList.swift` is a parameter list with editable fields, only parsed (`swiftc -parse`), never run. `tests/test_hand_edit.py`, `test_kernel_hand_edit.py`.
- `gui/Sources/AthenaApp/DesignView.swift` / `DesignPlacement.swift` / `Shortcuts.swift` / `ShortcutSettings.swift` / `SettingsSearch.swift` — Settings is panes down the side under a search field (`SettingsIndex`: every word must begin a word of a row's name, keywords or pane); the panes are General (folder, Python, keep awake, and the CAD's status line, with the Fusion add-in only while the pipeline has fallen back to it), Models (model, host, vision, the API key) and Keyboard Shortcuts, and none of it is in the system's accent colour (the chosen pane a grey tint as the sidebar's rows are, switches and buttons tinted with the ink colour, status marks never green, no focus ring: `SettingsSearchTests` pins it); the part's pane is the part and nothing else: no header row, no buttons, no parameters (`ParameterList` is no longer drawn anywhere: the owner removed it from above the message box too, so parameters are edited only through the lead and the recipe); its commands are the View menu and the keyboard, and MOVING THE POINTER OVER IT WITH SHIFT HELD draws, no press (`AppModel.updateShiftDrawing`, driven by `ShiftWatcher` and the pane's hover; the pointer's places come from the part's own view, `PartSceneView.mouseMoved`, as 0...1 across and down, `AppModel.addPartStrokePoint`; a stroke is lightly smoothed, `PartStroke.smooth`). The marks are drawn over the LIVE part (`PartDrawingSurface`, never taking a click or scroll) and are one page of the design's annotation each; letting go of shift puts the caret in the message box (`composerFocusTick`), where Return sends a drawing on its own; TURNING, SLIDING OR ZOOMING THE PART (`PartSceneView.onMove`, `AppModel.partMoved`) or resetting its view puts the drawing away from over the part but keeps it with the message, and the next shift is a new page, so there can be several. Two fingers turn the part, shift and two fingers slide it across and up and down, a pinch zooms, twisting two fingers does nothing (`PartSceneView.rotate(with:)` is empty), a drag does not turn it, and no tooltip or hint is drawn over it. Clicking a face picks it, in blue as Fusion's selection is (`PartMesh.accent`; picking is on from the start, `pickingFaces`; View > Select Faces turns it off), ⌘-click adds a face; ⌘Z undoes a stroke, no bar under the part; Beside the chat and filling the window are ONE pane (`DesignSplit`): a hairline between it and the chat, no card and no glass (`PlacementState.inset` is 0), on `Ground.chat`, a near-black grey in dark mode (`Ground.raised` lifts the message box off it); filling grows it to the left from its fixed right edge, with `PlacementState.animation`, over a chat that keeps its width (`PlacementState.chatWidth`) and fades. The title bar is Codex's: taller (`.unified`), the design's name in 17 pt with its project's folder icon muted beside it, an outlined "Export" capsule (a menu of STEP, STL and 3MF) at the trailing end, the folder ICON (no name) beside the title being the button that opens the project's folder in Finder, and the part's toggle, a hairline under it across the chat and the part, and it draws no background of its own (`toolbarBackgroundVisibility(.hidden)`), so the chat's colour runs up under it without a band over the sidebar; once messages scroll up under it, `TitleBarGlass` lays a `.hudWindow` blur tinted with `Ground.chat` at 0.75 over it (the sidebar's material alone made the bar lighter); the sidebar is `.underWindowBackground` glass kept active, 17 pt text and larger icons, no mark on a failed design, and ONE list with no headers: the projects, each with its designs under it, the design titles on the same line as the folder names (`DesignRowMetrics.nameInset`). The list has no `selection:` binding, so the system never paints its accent colour on a chat: `DesignRow` draws its own grey selection and a tap sets `model.selection`. Only a folder's icon and name fold it; its "…" and new-design buttons are its own. Every design is in a project (`AppModel.newDesign` picks one, `send` refuses and opens the folder dialog when there is none); the runs the pipeline recorded before the app (`imported`) are no longer listed. A design row never changes size under the pointer (`DesignRow`: the age, "…" and Go key are an overlay, the name fades under them). `Ground.chat` is 0.085 grey, `Ground.line` the visible hairline. Draw (`PartDrawing.swift`) freezes the part as seen (`PartSnapshotter`, the live SceneKit view; the latest picture on Fusion) and the marks are drawn on it in the part's own pane, no editor window: they are the design's annotation, sent with the next message and spent by it (`partMarks`), with Undo and Clear under them. The sidebar's and title bar's icons are Athena's own, drawn like the folder (`Glyphs.swift`). File > New Folder… (⇧⌘N) is in the registry. Sidebar rows are drawn as Claude Code's chats (`DesignRow`): the age and a "…" with the row's menu only under the pointer, a hover tint lighter than the selection, and the Go key without its ⌘, in a small key-cap box ("1", `NumberKey`; `AppModel.goToKey`, from the registry) on the first nine rows while ⌘ alone is held (`CommandHold`); the chat's trailing margin gives up the grip's width beside the panel so the message box is as far from it as from the sidebar (`ChatMargins`). `SidebarRowTests`. the design view and the keys. ONE persistent view of the selected design's latest part per window (the live mesh on the kernel, the latest picture on Fusion; turning, double-click reset, Select Faces, Mark Up, the picked faces and the parameter list), placed hidden, beside the chat (trailing, a drag on its left edge resizes it, width written only by a drag), filling the window (Esc or the same command goes back) or in a window of its own (`Window` id `design`; closing it puts the part back beside the chat). `PlacementState` is the state machine (pure), `DesignPlacementStore` keeps it per app in UserDefaults. The chat carries no part card any more: a render item is one "Part updated · run N · time" line that brings the part into sight. The camera survives the move between windows and a new mesh (`PartCameraMemory`, per design). Every command's key is in ONE registry (`AppCommand.all`, `ShortcutStore`): menus, the message box and the board read their key from it, Settings > Shortcuts lists every command with recording, conflict and system-key refusal, reset one and reset all, and only the user's changes are stored. `ShortcutTests`, `DesignViewTests` (state machine, width, persistence, camera, renders of each placement).
- `gui/Sources/AthenaApp/ThinkingCharacter.swift` / `CharacterGeometry.swift` / `CharacterActivity.swift` / `CharacterProps.swift` / `tools/trace_character.py` — MAX-21: the logo's mascot as the app's loader, doing what the agent is doing. The outline is three traced cubic-Bezier pieces (body, hammer, eyes; `CharacterGeometry.swift` is GENERATED by the script from `tools/character.png`, never edited by hand). `CharacterActivity.of(stage:agent:)` maps a stage (the names `tui._STAGE_NAMES` gives them, and the agent) to thinking, researching, planning, building or inspecting; `CharacterMotion`/`CharacterPhases` give each its loop (building: two hammer blows and a blink per 1.8 s) and `CharacterProps` what it holds, each facing the character (laptop in profile with the fist on its keys, a sheet and a pencil in the fist, a magnifier held over its own eyes, a thought bubble) with a gap cut round it so it does not merge into the body. `CharacterRender.paths` is the one drawing routine the view and `CharacterTests` share. `ThinkingCharacter(activity:)` is the loop on a `TimelineView` (Reduce Motion: standing still, fading); used in `ThinkingRow` (thinking) and inside `RunSpinner`, the ring that heads the live `StageCard`. The card is a compact checklist, as Claude Code's task list is (`StageCardTests`): the chat's full width, a 10 pt continuous corner and a hairline edge (`Ground.line`), no shadow. One line names the stage it is in (the spinner round the mascot), what it is doing in grey beside it (`Stage.live`), the stage in progress having no row of its own while it runs (the header is its row, so it is never named twice and only one spinner turns); a hairline, then the last five OTHER stages as rows, each a small plain status mark (a tick, an orange triangle for issues, a red cross), the name in a fixed column and the result in grey beside it; no chevrons: a stage with steps tints under the pointer and opens when clicked, "Show N earlier" brings the rest. When it ends the line is a plain green tick "Done" (red cross "Failed", grey "Stopped" or "Paused" otherwise, no ring) and the rows stay. It shows no time, no +/− counts and no Open run button. There are no approve, pause or stop buttons on it: the composer's button stops a run. Its motion and timing have never been seen running. A sent message (`UserBubble`) shows Copy and Edit to its left while the pointer is anywhere along its row (`MessageActionStyle`): Copy puts its words on the pasteboard with each pill as its name, Edit puts the sentence back in the message box with its part, file and folder pills (`AppModel.editPrompt`, `PromptController.load`); a photo or marked render pill comes back as its name (`UserBubble.editable`).
- `tui.py` — the terminal UI and the only thing that decides what a user sees; `gui_bridge.py` — JSON Lines bridge for the Mac app; `gui/` — the SwiftUI app.
- `fusion_addin/ai_CAD_action_runner/` — the current Fusion add-in (see `fusion_addin/CLAUDE.md`); `fusion_addin/ai_CAD/`, `command_variables.py`, `test_fusion_watch.py` are legacy, do not build on them.
- `install_action_runner_addin.py` — installs the add-in into Fusion (see **The Fusion bridge**: it repoints Fusion at the checkout it runs from; use `--dry-run`).
- `tests/` — standalone scripts plus `run_tests.py`. `self_correction_logs/{timestamp}/` — per-run logs (primary debugging tool; `AI_CAD_LOG_DIR` relocates them, and the test suite sets it).

## Where the history lives (docs/notes/)

The root file used to carry every incident write-up inline (about 845 KB, roughly 200k tokens, loaded into every session). Those write-ups now live in `docs/notes/`, **moved verbatim**. Each file starts with its own list of section titles; open the file, find the section, and read only that part (`Grep` for the title, then `Read` with an offset). Cross-references written as **Bold titles** in this file point into them.

| File | Read it when you touch |
|---|---|
| `layout.md` | the long per-module notes: `tui.py` chip and shell, `keepawake`, `ledger`, `projects`, `gui_bridge` |
| `runtime-and-ui.md` | the Mac app, the lead agent, the parametric fast path, `/image`, providers, gateway retries |
| `fusion-live-runs.md` | the clean-document start, App Nap and modal dialogs, live-Fusion self-test results, add-in staleness check |
| `budgets-and-measurement.md` | the budget meter, the ledger, lessons, vision-model bench, held-out briefs, the vacuity sweep, why runs never finished |
| `research.md` | `research.py`, its verifier and its trigger |
| `design-checks.md` | `design_checks.py`, `design_knowledge.py`, the gate, the D1–D9 rubric and every false-positive/negative history |
| `action-catalog.md` | `fusion_actions.py`, every action's template and guard, the cheatsheets, preflight (`check_script`), the API surface |
| `assemblies-and-hinges.md` | parts, joints, `hinge`, `gear_train`, `motion_link`, the reviewer's catalog view |
| `builder-reliability.md` | `run_builder`'s stall guards, retry escalation, output-contract checks, and the Pi 5 run's thirteen causes |

Several test modules pin figures stated in those notes (catalog size and id list, constants quoted in backticks, prompt sizes). `tests/test_contracts.py` reads `CLAUDE.md` **and** `docs/notes/*.md` together, so a stale number in either fails the suite; update the note, not the test.

## Conventions & workflow

- **Python 3.14.** Deps in `requirements.txt`: `openai`, `python-dotenv`, `rich`,
  and `pillow` (optional — only the review sheet needs it).
- **Lint before done:** `python -m ruff check . --select F,E9 --exclude fusion_addin`
  (the add-in `import adsk`, which only exists inside Fusion, so it can't be
  imported/linted standalone — but it must still `python -c "import ast; ast.parse(...)"` cleanly).
- **Tests:** `python tests/run_tests.py` (or `... run_tests.py preflight` to
  filter). **A fresh clone must `pip install -r requirements.txt` first, and
  the runner now says so instead of failing 24 modules.** It refuses to start
  when `openai`, `python-dotenv` or `rich` is missing and exits **2** — one
  means the code is wrong, two means the machine is not set up, and the two
  want completely different responses. Before this it ran all 29 modules and
  reported 24 FAILED with a `ModuleNotFoundError` apiece, which at a glance is
  indistinguishable from 24 regressions; that is this project's own D0 rule (a
  check that COULD NOT RUN is reported as such, never as one that failed)
  applied to its own runner. It must never refuse over **Pillow or
  prompt_toolkit**: both are enhancements the code degrades without, and
  `test_review_sheet` and `test_tui_shell` SKIP on their absence, which is a
  result rather than a problem. `test_contracts` pins that every line of
  `requirements.txt` is classified as one or the other, because a package in
  neither set is not pre-checked and brings the 24-red-modules failure
  straight back. Plain scripts, no pytest — the project has no test deps and these
  need none. They mock the LLM/Fusion layers at `get_agent_decision` /
  `get_fusion_state` / `run_script_in_fusion`, and every case in them is a
  regression that actually happened; read the module docstring before changing
  one. `test_design_checks` is the exception to "every case actually happened":
  half of it is **false-positive** coverage, driving every corner of every
  family range through `check_plan` and demanding silence — because a check
  that rejects correct geometry is the failure mode that matters most there. `test_addin_helpers` exec's helper bodies out of the add-in **source**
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
  **It now also pins that `pipeline.py` EMITS and never DRAWS**, which the
  file above states as a rule and nothing enforced. `run_builder` called
  `llm._print_script_panel(script)` on the line directly above
  `emit("script", ...)`, so every generated Fusion script was
  syntax-highlighted straight into the transcript — while `tui._on_script` sat
  there as a deliberate no-op and `-v` was documented as the way to see one.
  Reported twice. The first fix "confirmed" itself by grepping `pipeline.py`
  for `console.print`, which came back clean because the call is spelled
  `llm._print_*` — a presentation helper belonging to `llm.py`'s own
  single-agent REPL, where it is still correct. **`--demo` cannot reach this
  at all**: `run_demo` scripts the event stream directly and never enters
  `run_builder`, so the documented way of verifying the UI is blind to
  anything only the real build loop does. The check reads `llm.py`'s own
  `_print_*` definitions rather than a hardcoded list, so a new helper is
  covered the day it is added, and `console.input` in `ask_user` is the one
  sanctioned exception because it collects an answer rather than drawing.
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
- **A module must end `raise SystemExit(report(...))`, not a bare `report(...)`.**
  `run_tests.py` drives each module as a subprocess and decides PASS/FAIL from
  its **return code**; a module that prints `RESULT: 2 FAILED` and then falls
  off the end exits 0, and the suite summarises it as PASS. Both TUI modules
  did precisely that from the day they were added, so for as long as they
  existed neither could fail the suite — every "verified by reintroducing the
  bug" claim about them had been checked by reading the FAIL lines rather than
  the runner's verdict, which is how it survived. It is the vacuity
  `min_checks` guards against, one level up: the checks ran, and their verdict
  reached nobody. 15 of the 17 modules already did this; the two that did not
  were the two newest.
  The runner now also fails a module that exits 0 **without printing a
  `RESULT:` line** (`NO VERDICT`): on 2026-10-29 six modules printed nothing
  and exited 0 in one run, and the summary counted them as PASS with `?`
  assertions, so the total silently dropped by thousands.
- Still verify UI changes with `--demo` mode; the tests cover the harness, not
  the front end. `--demo` now **pauses for an answer** partway through, on
  purpose: the pause composer drives `setPauseUI()` and an a11y
  announcement, and was the one significant UI surface demo mode could not
  reach, so a regression there was invisible to the documented way of
  checking the GUI. It goes through the real `pipeline.ask_user`, not faked
  events, so the whole path runs. Cancel unblocks it.
  **It now also drives one BATCHED turn** — a single `run_actions` tool event
  followed by three scripts — because every other turn in the demo is one tool
  event, one script and one result, so a renderer that quietly assumed that
  pairing looked perfectly healthy under `--demo` and would break the moment a
  real marked plan batched its steps. `test_contracts` pins it by **driving
  `run_demo` with a collecting sink** rather than by grepping the source: the
  batch emits its three scripts from a `for` loop, so a source scan counts ONE
  `script_result` literal and reports the un-batched shape — the same mistake
  as counting a check that runs zero times.
  **It also has to MOVE THE TIMELINE, because the timeline's length is what
  drives the `+N −M` counter and the colour of every settled row.** It emitted
  exactly two `state` events — an empty one before the run and one during the
  first build — so the whole removal half of the UI was unreachable by the one
  way this file documents for verifying it, and the rebuild that adds a hole
  settled grey. The failed hole attempts now land a sketch and then have it
  rolled back (which is what a real failed script does, and the only thing that
  produces a red row), and the rebuild reports its cut, so a demo run shows one
  red chip, one green one, and a footer reading `+5 −1`.
- **Git:** work on a branch, PR to `main`. Commit messages end with a
  `Co-Authored-By:` trailer. Don't commit `.env`, `self_correction_logs/`, or the
  `fusion_*.json` / `latest_render.png` runtime files (all gitignored).
- When touching anything LLM/model-related, keep it provider-agnostic through the
  `openai` client in `llm.py` — there is no Gemini/Ollama code left; don't reintroduce it.
