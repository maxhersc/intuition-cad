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
   The user talks to `leadAgent`, which starts runs from any stage; see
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

`/cad` chooses the CAD a design is built in (Athena's own, or Fusion); the Mac
app has the same choice in its window's top right corner. See **The Mac app** below.

`/cloud` and `/local` inside the app switch where the models run — NVIDIA, or
`qwen2.5-coder:7b` on Ollama. See **The models can run on this machine** below;
it is the same `openai` client against an OpenAI-compatible `/v1`, not a second
provider integration.

`--demo` runs a **scripted pipeline with no NVIDIA key or Fusion needed** — use it
to exercise/verify either front end (the Mac app's **Design > Run a Demo Design**
is the same script). Both front ends are thin layers over `pipeline.py`'s event
stream; see **The Mac app** below.

## LLM provider — NVIDIA (not Gemini/Ollama)

Provider is NVIDIA's free, OpenAI-compatible endpoint (`build.nvidia.com`), via
the `openai` SDK. Configured in `.env` (see `.env.example`). Env vars:

- `NVIDIA_API_KEY` — required, `nvapi-...`
- `NVIDIA_MODEL` — reasoning agents (default `nvidia/nemotron-3-super-120b-a12b`,
  a **reasoning** model, so `NVIDIA_NO_THINK` defaults on — the two are one
  configuration; see **The loop has to close** below for what settled it)
- `NVIDIA_CODE_MODEL` — the agents that **write Fusion code** (geometryAgent,
  materialsAgent), default: same as `NVIDIA_MODEL` (see below for why)
- `NVIDIA_VISION_MODEL` — review agents that see the render
  (default `meta/llama-3.2-90b-vision-instruct`). **The one model default no
  measurement has ever touched** — see **The vision model was never
  benchmarked** below, and `python model_bench.py --vision`.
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

The tests that drive the real kernel are `test_kernel` (the bridge, the state
and every single-body and assembly operation), `test_kernel_gears` (gears,
double gears, links and trains) and `test_kernel_pipeline` (the real
`run_builder` against the real kernel, with only the model scripted).
`test_backend` covers the switch with a fake kernel. The first three print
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

- `backend.py` — which CAD a run builds in: `fusion` (the add-in) or
  `kernel`. One function reads `AI_CAD_BACKEND` at call time, so a test or a
  session can switch it. `choose()` is the switch both front ends use, and
  `choices()` names the picker's rows.
- `kernel_client.py` — Athena's side of the kernel: find it, start it, send a
  request, restart it after a crash. No model and no Fusion.
- `kernel/` — the code that runs INSIDE the kernel process (FreeCAD's own
  Python, not Athena's): `server.py` (the request loop), `model.py` (bodies,
  parts, history), `state.py` (the state dict), `ops.py`, `surface.py`,
  `assembly.py` and `gears.py` (the catalog's operations), `mesh.py` and
  `render.py` (triangles and the review pictures). See **The CAD kernel**
  above.
- `llm.py` — single-agent loop **+ shared infra** (IPC, state, NVIDIA client, logging,
  the multi-view review sheet)
- `instructions.py` — the single-agent system prompt (Fusion API cheatsheet)
- `pipeline.py` — multi-agent harness (drives agents, review loops, events, pauses)
- `design_checks.py` — the design rules as arithmetic, not prose: pure functions
  over a plan dict and a state dict, no Fusion and no model. See below.
- `research.py` — the internet, reduced to facts the harness can check. Fetch
  (stdlib only), extract, and **verify**: every fact the researcher reports is
  checked against the page text the harness itself fetched. See **Research**
  below. No model and no Fusion, like `design_checks.py`.
- `fusion_actions.py` — the catalog of build actions: typed slots plus a
  template per operation, so the builder fills slots instead of writing Fusion
  API Python. See **The action catalog** below.
- `fusion_api_surface.py` / `fusion_api_probe.py` — the Fusion API surface as
  data rather than as a hand-written guess: which members are properties, and
  which exist at all, read out of the running Fusion by a read-only probe. Feeds
  two `check_script` checks and degrades to silence with no generated table, so
  it is always an enhancement. See **Builder reliability**.
- `revise.py` — "make it 20 mm taller" as one parameter assignment instead of
  a rebuild. Pure functions over the parameter table the bridge already
  exports; no model and no Fusion, like `design_checks.py`. See **The
  parametric fast path** below.
- `session.py` — the design a conversation is about, kept across turns and
  restarts: spec, plan, research facts, last build, the gated plan's key,
  notes agreed with the user, and a snapshot of the document. Plain JSON,
  saved as `context.json` in every run directory with a `sessions/<id>.json`
  pointer. No model and no Fusion, like `ledger.py`. See **The lead agent**.
- `convergence.py` — whether a reviewer's objection is one it already made, which is what lets a redesign loop end. Pure functions over strings; no model and no Fusion, like `design_checks.py`. See **Redesign loops did not end, and a part could pass without working** below.
- `budget.py` — the run's wall-clock, token and call ceilings, and the meter
  that decides they are spent. Pure functions over three integers; no model and
  no Fusion, like `design_checks.py`. See **The run stops itself** below.
- `lessons.py` — what previous runs met more than once, read out of
  `self_correction_logs/` with no model asked anything. Pure functions over the
  log tree, like `design_checks.py`. See **Lessons across runs** below.
- `ledger.py` — one row per run: how far it got, how it ended, what it cost,
  and the configuration it used. Pure functions over a JSONL file, no model and
  no Fusion, like `lessons.py` — and its sibling in the same sense, since that
  one counts recurring *errors* while this one records *outcomes*. See
  **Nothing could be compared across runs** below.
- `providers.py` — where the models come from, and how to say so: the two
  configurations `/cloud` and `/local` switch between, and the probe that
  decides whether the local one is actually there. No model and no Fusion, like
  `design_checks.py`; the probe is the one thing that touches the network. See
  **The models can run on this machine** below.
- `filepicker.py` — the OS file dialog behind `/image`, and the validation of
  whatever it returns. No model and no Fusion, like `design_checks.py`. See
  **The reference photo had no way in** below.
- `keepawake.py` — the `caffeinate` behind `/awake`, and the release that has
  to follow it. No model and no Fusion, like `filepicker.py`. A run this file
  measures at 36–61 minutes, spent idle at the keyboard while the gateway
  queues, outlasts any default sleep timer, and a machine that sleeps mid-run
  takes the run with it — the bridge stops being polled and the call in flight
  dies, which reads exactly like the outage the top of this file says not to
  treat as a bug. Three things are load-bearing. **The release is in
  `Shell._run`'s `finally`, not on its success path**: "until the design is
  finished or cancelled" is one condition, and a run that died on a
  `PipelineError` must not leave the machine awake as its legacy. **It is
  started with `-w <our pid>`**, because `atexit` does not run on a `SIGKILL`
  and an orphaned `caffeinate` holds the machine awake indefinitely with
  nothing left on screen to explain it; that flag makes the OS end it whatever
  happens here. And **it is an enhancement**, the bargain `filepicker.py`
  already makes — a machine with no `caffeinate` gets one line saying so and an
  otherwise unchanged run. `-d` is deliberately not passed: what has to survive
  is the polling and the HTTPS call, and an hour of backlight is the battery
  this exists to spend on the run instead.
- `agents/` — one file per agent, each an `INSTRUCTIONS` string, plus the shared
  `design_knowledge.py`. See `agents/CLAUDE.md`.
- `tui.py` — **the terminal UI, and the only thing that decides what a user
  sees.** A renderer over `pipeline.emit()`, plus the REPL, the slash commands
  and `--demo`. Monochrome on purpose: weight and dimming carry every
  distinction, so it reads the same in any terminal theme. The brand ink is for
  the mark and the add-in icons and deliberately does not apply here.
  **The one exception is the settled stage row, which is drawn as a filled
  chip** (`_chip`) — green when that stage added features, red when it removed
  any, and greyscale when it touched no geometry, which is what keeps the hue
  meaning something rather than decorating.
  **It is ONE row.** Two shapes were built and rejected before this one, and
  both failures were only ever findable by rendering it and looking — the same
  lesson the GD&T logo taught (see `README.md`): rasterise the candidates with
  PIL at a real font and read the picture.
  First a one-line fill capped with the half-circles `◖`/`◗` (U+25D6/7), which
  look like end caps in a code chart. They are drawn at **x-height** in every
  mono font on this machine, so beside a full-height fill they render as a
  small disc stuck to the side rather than a rounded end. That shipped.
  Then a three-line box: a filled row with half-block edges (`▄`/`▀`) above and
  below and rounded corners `╭╮╰╯`, which is the only portable way to round a
  corner on a cell grid — the quadrant blocks that would give a true chamfer
  (`▗▖▝▘`) are **missing from Liberation Mono**, a default mono font on many
  machines, where they come out as tofu. It read correctly as a box and was
  still wrong: it tripled the height of every row that moved geometry, and a
  list alternating one-line and three-line entries stops scanning as a list.
  **What carries the meaning is the fill, not the corners**, so the chip is one
  filled row with a pad cell either side and no box art at all.
  Two things about it are load-bearing. The leading pad takes the **second of
  the two spaces after the mark** rather than adding a column, so the label and
  the result both land in exactly the same columns as on a plain row; adding a
  column instead makes the settled list zigzag wherever a stage happened to
  touch geometry. And the ink is per hue — black on green, bright white on red
  — because ANSI green sits light in every theme and ANSI red sits dark, so one
  ink is illegible on one of them (white on green computes to 2.2:1, black on
  red to 1.9:1, against 9.7:1 and 10.8:1 for the pairing that shipped).
  The mark and the clock stay outside the fill — chrome, not what the stage
  did. Dropped by *fitting* (`fits_chip`), like the elapsed column: below the
  width where the pad cell still leaves `_MIN_RESULT`, the stage settles as one
  tinted line. Only **settled** rows are chipped — the live row's counters are
  still moving, and colouring it would change its meaning under the user while
  they read it.
  **Two traps, both of which let a real breakage through here.** *Do not assert
  the chip against the constants that draw it*: three checks written that way
  (`top[0] == _BOX_TL`) passed whatever the constant was changed to, and
  squaring every corner off was MISSED entirely. Assert literals. And *do not
  check the settled row in plain text*: `render_rich_capture` strips colour, so
  a chipped row and a plain one are both one line with the label in the same
  column — that is the whole point of the grid — and disabling the chip at the
  `_settle` call site was MISSED until the end-to-end check read the ANSI
  (`render_ansi_capture` / `bg_codes`). Parse background SGR as whole
  parameters, too: the greyscale ramp is 256-colour, so `38;5;242m` *contains*
  "42" and a naive substring test reports a green fill on a row that paints
  nothing. These rows are also drawn `no_wrap=True, overflow="crop"`, so a row
  budgeted a cell too narrow does **not** wrap — it silently loses the last
  digit of the clock, which is what the per-width checks assert.
  **Every width is measured, never assumed.** `_width()` is uncapped in both
  directions and read fresh on each draw; it used to be
  `max(60, min(width, 96))`, which drew an 80-column layout on a 40-column
  terminal (every row wrapped, and a wrapped row destroys the column alignment
  of every row above it) and held a 200-column terminal at 96. The elapsed
  column and the footer's three parts are dropped by *fitting*, worst-first,
  rather than at a threshold — a blanket `NARROW` constant dropped the clock at
  70 cells where it fits easily. `tests/test_tui_layout.py` pins this across 11
  widths, and the load-bearing assertion is that a one-line element renders as
  **one line**: the obvious "no line exceeds the terminal" check passes even
  when broken, because Rich wraps rather than overflowing.
  **`prompt_toolkit` is an ENHANCEMENT, never a dependency**, and the same
  goes for Pillow: missing Pillow costs the contact sheet, missing
  prompt_toolkit costs the pinned box. It was briefly imported unconditionally
  inside `message_box`, so a checkout whose requirements had not been
  reinstalled died on `ModuleNotFoundError` at the first prompt — *after* the
  banner had drawn, which reads as the app being broken rather than one package
  being absent. `_prompt_toolkit()` probes and returns `None`; `_plain_box()`
  is the rich fallback and says how to get the good one.
  **`tui.Shell` is a FULL-SCREEN prompt_toolkit app, and owning the screen is
  the point.** Two things line-based output cannot do: keep the input at the
  bottom of the *window* rather than after whatever was last printed, and stop
  the wheel reaching the shell session underneath. Clearing the scrollback with
  `ESC[3J` was the earlier attempt and does not hold — the app keeps printing,
  the terminal keeps saving, and by the end of a run there is plenty above the
  banner to scroll to. The alternate screen has no scrollback at all; PgUp/PgDn
  scroll the transcript instead, so nothing is lost.
  The input is **two horizontal rules bracketing one caret row**, not a
  bordered box. **There is exactly one input, ever**: a clarifying question is
  printed into the transcript and `Shell._ask` blocks on the same box, wired
  through `pipeline.set_ask_handler`. Opening a second prompt mid-run is what
  put two boxes on screen with no way to tell which took the answer.
  The pipeline runs on a **worker thread** so the input stays live while it
  works, which is what finally makes `/stop` typeable mid-run. The renderer
  prints into a buffered `Console` the app draws (`_capture`/`_drain`) rather
  than to the terminal, since anything printed directly lands underneath the
  layout. `_drain` strips rich's trailing newline — splitting on it as-is
  yields a `""` per call and double-spaces the whole transcript.
  `tests/test_tui_shell.py` drives the real app over a pipe input, because a
  full-screen app that has never been run is the failure this guards.
  The rules are drawn one cell short of the width: filling the last column
  leaves the cursor past the edge and wraps a lone `─` onto the next line,
  which pushes the input row down and unpins the box.
  The input box is `prompt_toolkit`, not `console.input`, for one reason — it
  keeps the chrome PINNED and re-renders it on resize. With line-based input
  the box top prints, the user types, and only then can the closing border and
  the hint be drawn, so a hint meant to be read *before* typing appears after.
  The toolbar carries two lines (closing border + hint/counters), which is what
  puts the hint under the box. It falls back to plain `input()` when stdin is
  not a tty, since that is how `--demo` gets verified.
  The wordmark is `PROJECT ATHENA` as Unicode banner text — full blocks for the
  face, box-drawing for the bevel. It is 112 cells on one line, so it stacks
  onto two whenever that would not fit, measured against the real glyph widths
  rather than a guess; `_check_glyphs()` asserts every row of a letter is the
  same width, since a ragged glyph is hard to see in source and obvious on
  screen.
  `_STAGE_NAMES` maps the pipeline's engineering labels to user-facing ones and
  `test_contracts` pins every label to an entry — it has already caught one,
  since `pipeline.py` emits `Re-building geometry` (hyphenated) and the map
  said `Rebuilding`, which shipped as `Re-building ge…`.
  The `+N −M` counter is read off Fusion's timeline length across `state`
  events; the first is the run's baseline and is not counted as added, and
  removals are shown separately because they are the add-in rolling a failed
  script back. Tokens come from `llm.note_usage`, hooked into
  `llm.message_text` — the single funnel both the text and vision paths return
  through — and recorded **before** the empty-content checks, since a call that
  came back useless still spent its tokens.
- `gui_bridge.py` — **the Mac app's way into the pipeline.** JSON Lines: one
  command per line on stdin, one event per line on stdout, stderr for logs. It
  is `tui.Shell` minus the drawing — the same `set_event_sink` /
  `set_ask_handler` hooks, a worker thread per run, one run at a time. See
  **The Mac app** below.
- `projects.py` — what a **project folder** gets. A project in the Mac app is a
  real folder the user picked; after a run the bridge copies the request, the
  summary, the spec-and-plan and the last render into
  `<project>/<run id> <request>/`. The per-run logs deliberately STAY in
  `self_correction_logs/`: `lessons.py` and `ledger.py` read that one tree
  across every run, and relocating logs per project would silently starve
  both. A copy that fails is a `notice`, never an exception, since the run has
  already finished. No model and no Fusion, like `ledger.py`.
- `gui/` — the SwiftUI app (a SwiftPM package; `gui/build-app.sh` wraps it into
  `Athena.app` and compiles `gui/Resources/AppIcon.icon`, an Icon Composer
  file, with `actool`).
- `fusion_addin/ai_CAD_action_runner/` — current Fusion add-in. See `fusion_addin/CLAUDE.md`.
- `fusion_addin/ai_CAD/`, `command_variables.py`, `test_fusion_watch.py` — **legacy**
  `latest_actions.json` protocol, kept only for backward compat. Don't build on it.
- `install_action_runner_addin.py` — installs the current add-in into Fusion
- `tests/` — standalone regression scripts + `run_tests.py`
- `self_correction_logs/{timestamp}/` — per-run logs (spec, plan, design verdict,
  scripts, responses, renders). These are the primary debugging tool: a build
  that goes wrong is almost always readable straight off this trail.
  **`AI_CAD_LOG_DIR` relocates them, and the TEST SUITE sets it itself.** This
  tree is not scratch space: `lessons.py` mines it for standing instructions
  that enter every future run's prompt once a signature appears in two runs,
  and `ledger.py` groups it into the rows meant to settle the model question.
  Several test modules exercise code that writes a run directory and were
  writing into the real record — latent rather than live, since those fixtures
  write no step subdirectories and so taught nothing, which is exactly the kind
  of accident worth closing before a test that logs steps makes it real.
  `tests/_harness.py` points it at a temporary directory before any module
  imports `llm`, and `test_contracts` asserts on `llm.LOG_DIR` itself rather
  than on the variable, because that is what every writer actually reads.
  **`summary.txt` is written on every exit, and used not to be** — which is
  why this file could say in one breath that the logs are the primary debugging
  tool and that *no run has ever written a `summary.txt`*. Both were true and
  they were the same fact: the write sat at the bottom of `run_pipeline`, past
  the materials review, so it happened only on the one path the whole record
  says almost never runs. The runs actually worth reading — cancelled at step
  19, dead on a `PipelineError`, abandoned after an hour — left a numbered pile
  of decision/response pairs with **no verdict on it at all**, and "where did
  this get to, and why did it stop" meant reading the pile backwards.
  `_write_outcome` records how the run ended, the stage it was in when it
  stopped, every build attempt with its steps/scripts/failures — the last
  of these because `ctx.build_outcome` holds only the *latest*, which is what
  the agents need and loses the phase that took three tries — and **what the
  run cost, per agent** (`llm.format_usage_table`: calls, tokens, seconds,
  seconds-per-call, ordered worst-first by seconds because these runs are
  abandoned on wall clock, not on tokens). That last section is why a logged
  run can now say anything at all about the model question; see **The loop has
  to close** above. Best-effort by
  construction, and the exception is re-raised untouched: a run already ending
  badly must not end worse because its epitaph could not be written, and
  swallowing the error to write a file would be a worse bug than the one being
  fixed (the GUI turns that exception into its error banner). Both halves are
  tested.

## The Mac app

`gui/` is the primary front end: a SwiftUI app styled after the Codex app
(monochrome, a plain-text sidebar of designs, runs drawn as cards in a
conversation). It never imports Python. It launches `python gui_bridge.py`
from the project folder and talks JSON Lines; `tui.py` keeps working beside it
over the same hooks.

Five things are load-bearing:

- **Stdout belongs to the protocol.** `llm.console` prints to whatever stdout
  is when it prints, so one stray line would break the app's reader. The
  bridge keeps a private duplicate of the real stdout and points file
  descriptor 1 at stderr *before importing anything that could print*, which
  also catches C extensions and subprocesses. `tests/test_gui_bridge.py` drives
  a print, rich output and a subprocess after the import and requires stdout
  to hold only the one event it sent.
- **One run at a time, refused and never queued.** Fusion has one active
  document. A second `input` while a run holds it gets a `notice`, and the app
  says which design is running.
- **Stop reaches a run waiting on a question.** The worker is blocked in the
  ask handler there, not at a pipeline checkpoint, so `stop` also wakes that
  wait; the pipeline then stops at its next checkpoint.
- **The app computes nothing the terminal computes differently.** Stage
  display names come from `tui._STAGE_NAMES`, and the `+N −M` feature delta is
  computed in the bridge from Fusion's timeline length, exactly as the TUI does.
- **The run's pipeline folder must be the one Fusion's add-in watches.** The
  `ready` event reports the add-in's `project_path.txt` targets and whether this
  folder is among them, because a mismatch otherwise surfaces only as a 90 s
  timeout that reads like a dead add-in.

**On Athena's own kernel the app draws the part itself.** There is no CAD
window to look at, so after every `state` event the bridge asks the kernel
for the design's triangles, moves the file into place whole
(`latest_mesh.json`) and sends a `mesh` event. The app keeps its own copy per
run and shows it as a part that can be turned (`gui/Sources/AthenaApp/
PartView.swift`, SceneKit), from the same direction and in the same colours
as the review pictures: `mesh.colours` in the kernel is the one colour rule
both read. The onboarding's second card asks for Fusion only when Fusion is
the CAD in use.

**The user chooses the CAD, and one function decides whether they may.**
The picker is in the window's top right corner (`CADSwitcher`, in the look of
Codex's "open in" control: the app in use by its icon, the others under a
chevron), in the Design menu and in Settings > CAD; in the terminal it is `/cad`, `/cad athena` and
`/cad fusion`. All of them end at `backend.choose`, which refuses a switch
under a run (a run cannot move between CADs, and the ledger stamps one
configuration), a word that names neither CAD, and Athena's own CAD on a
machine that has none. Three things are load-bearing:

- **The app's picker only ASKS.** The bridge answers a `backend` command
  with a `cad` event (accepted or not), a `notice` when refused, and `ready`
  again. The app moves its picker and remembers the choice only on an
  accepted `cad` event, so a CAD that was refused is not sent again at the
  next launch. `ready` cannot carry that: it says what is in force, not
  whether anything asked.
- **The picker's rows come from the bridge** (`backend.choices()` in the
  `ready` event's `cad.choices`), so the menu, Settings and the terminal
  call each CAD the same thing. Athena's own CAD is listed even when it is
  not on the machine, marked as missing.
- **Each CAD wears an icon** (`CADIcon`). Fusion's is its own app icon,
  found by bundle identifier. Athena's own CAD wears the column mark
  (`AthenaCADGlyph`), which is DRAWN from numbers measured off the supplied
  artwork rather than loaded: the app's bundled pictures exist only inside
  the built `.app`, and the title bar needs the mark when run bare and in
  tests. `CADTests` draws it at the artwork's size and requires 95% shared
  ink with `athena-cad-glyph.png` (it measures 97.7%).
- **With no choice made, `AI_CAD_BACKEND` stands.** The app sends a CAD at
  start-up only when the user has picked one.

The app's own logic is tested without a screen: `gui/Tests` replays
`demo-run.jsonl` — a real bridge session recorded from the scripted demo —
through `AppModel.apply`, the reducer every view reads, and `PartTests` loads a real
kernel mesh, builds the scene and DRAWS it off-screen, asserting on the
pixels (the mug is there, its edges are inked, and it stands on its coaster
rather than under it) and leaving the picture in the temp folder to be looked
at. Run it with `gui/test.sh`. That is `swift test --build-system native`
from `gui/` (the default build system refuses to code-sign the test bundle
over the `com.apple.provenance` attribute macOS puts on the fixture), plus,
on a machine with only the Command Line Tools, the search path for Apple's
Testing framework: without it the tests fail to compile with "no such module
'Testing'". Regenerate `demo-run.jsonl` when the event stream changes shape,
and `part-mesh.json` when the mesh's does.

## The lead agent — the user talks to one agent about the design

`leadAgent` replaced the orchestrator, which could only triage a message to
chat or `start_design`, after which every run started from a blank
`PipelineContext`. The lead plans with the user, looks things up, and starts a
run **from any stage with an instruction**. `LEAD_AGENT.md` is the design note
(the stage map, what `run_pipeline` does between stages, the decisions).

A turn is `handle_input`: the **parametric fast path first** (no model call),
then `lead_turn`. The pieces, each behind its own tests:

- **`_metered_run`** is `run_pipeline`'s setup and teardown, extracted with no
  behaviour change: add-in check, run log, budget meter, clean document, first
  `state` event, outcome + ledger row on every exit. Every entry goes through
  it, because a stage called bare loses the budget **silently**.
- **`session.py` + `get_session`**, keyed by the front end's session id (the
  Mac app sends each design's saved UUID; a caller with none gets one session
  per process). Every run and fast edit writes its own `context.json` as a
  record and never touches it again; the session's latest state — including a
  note or a synced edit made between runs — lives in `sessions/<id>.json`
  (`save_current`). It replaced
  `_last_requirements`, one global the bridge shared across every design.
- **`run_from(session, start, instruction)`** starts at `requirements`,
  `plan`, `geometry`, `review`, `materials` or `research`. `entry_refusal` is
  the harness's prerequisite check, and a refused entry runs nothing. A plan
  written this run or changed since the gate ran on it is **gated before it is
  built** (`ctx.gated`); nothing skips the gate. Every entry that builds opens
  a **fresh document**, for the dirty-document reasons in the next section;
  only `review` and `materials` act on the open part. Instructions reach the
  stage under their own heading, with the user's verbatim words beside them,
  never under the gate's "REJECTED" heading.
- **The document is the source of truth.** `sync_session` runs before the
  lead, bounded by `SYNC_READ_SECONDS` (12) rather than the bridge's 90 s and
  skipped when the add-in's receipt names a dead Fusion process, so a stopped
  add-in costs a chat turn seconds and reads as `unknown`: a parameter changed in Fusion is folded into the stored plan (so a
  rebuild carries it, gated), a hand-made feature is `diverged` and **sticky**
  — a rebuild that would discard it is refused until the user agrees
  (`discard_changes`) — and another document is `foreign`.
- **`lead_turn`** makes at most `MAX_LEAD_STEPS` (3) calls; the cheap tools
  (`note`, `inspect`, `research`) chain, and one run ends the turn. A refused
  run goes back to the lead as a result. **A lead that errors or answers
  unparseably falls back to `run_pipeline` with the user's text as the brief —
  only when that text reads as a request for a part**
  (`reads_as_design_request`: a design verb, a measurement, or an object the
  knowledge describes). "hello" gets a reply saying the turn failed rather than
  an hour-long build. A cancel or a spent budget is raised as it always was.
- **The lead's design block is bounded**: `LEAD_DESIGN_BLOCK_CHARS` (3400),
  every line clipped, no per-step listing — it used to grow from 567 to 1,619
  characters between a 3-step and a 30-step plan. It carries research facts
  WITH their labels (VERIFIED, OBSERVED, and the guesses), checked facts
  first; before this the lead saw research only in the turn it asked.
  `test_lead` fills every field to its worst case (3,138 characters) and fails
  above the budget. Session files are written atomically (temp file +
  `os.replace`), and a corrupt one loads as no session.
- **Ledger rows carry `entry` and `instruction`**, and the grouped comparison
  counts only full runs: a run entered at geometry that "reached geometry" did
  not die there.

Not yet exercised against a live model or a live Fusion: see `LEAD_AGENT.md`.

## Every run starts in a clean document — it never used to, and that was the single most expensive fact about this system

**Nothing ever cleared the Fusion document between runs.** Every design since
June was built into whatever the previous one left behind, and the user
parameters prove it: 3, 3, 3, 4, 4, 4, 4, 6, 7, 8, 13, 15, 17, 21, 22, 23 — a
count that only ever went up, across 58 runs and five weeks.

It is the largest error class in the whole logged history. **74 of the 217
logged Fusion failures are `RuntimeError: 3 : param name is not valid`**, which
is what `userParameters.add()` says when the name is **already taken**. The
message names neither the parameter nor the collision, so there is nothing in
it to act on, and run `20260626_013931` met it **31 times in a row** — the
document already held `width`, `height`, `depth`, and the script was adding
`width`, `height`, `depth`.

The silent half is worse, and `20260728_224517` is the whole failure in one
run. It opened onto a previous run's mug:

- Its parameter step guarded every add with `if itemByName(...) is None`, so
  all nine were skipped and **the plan's numbers never landed** — it planned an
  80 mm body and built on the leftover `body_dia = 87`. That table is what
  every reviewer downstream reads.
- Its revolve set `b.name = 'MugBody'`, which Fusion **silently disambiguated
  to `MugBody (1)`** because the leftover already held that name. The next
  step's `itemByName('MugBody')` therefore **shelled the previous run's body**
  (586.3 → 122.2 cm³) and left the one it had just built solid.
- Its sweep then joined the two into one body, and every measured check in the
  section below — `bbox_fill`, `base_footprint_mm2`, the envelope, genus, the
  overhang — was computed over **a chimera of two runs' geometry**. All of them
  passed it.
- It then lost steps 10–14 to combining a handle that no longer existed
  separately, and was abandoned at step 19 after 89 minutes.

`pipeline.start_in_clean_document()` moves a run into a **new** document when
the open one holds anything. New, never cleared: Fusion's only way to empty a
design is to delete its timeline, and a design tool does not get to destroy
what the user had open — the old document stays open in its own tab, and
`AI_CAD_FRESH_DOCUMENT=0` turns the whole thing off for someone deliberately
building into an assembly. It runs **before** the first `state` event, because
that event is what the GUI records its revert baseline from, so the baseline
has to describe the document the run will actually build in.

Two things worth keeping in mind if you touch it. The add-in exports state from
the design handle it captured **before** the script ran, so the response to the
fresh-document script still describes the *old* document — the caller must
re-read, and does. And a script that could not create the new document is
reported to the user as a warning rather than swallowed, because a silent
failure here looks exactly like a clean sheet, which is the confusion the whole
function exists to remove.

The whole thing is Fusion-side, so `fusion_selftest.py` is where it can
actually be checked: it drives `llm.FRESH_DOCUMENT_SCRIPT` — the shipped
constant, not a copy — through both branches in two scratch documents it
closes again, and asserts the new document is the **active** one, because every
later bridge request re-casts from `app.activeProduct` and a Fusion that
created the document without bringing it forward would build straight back into
the dirty one while reporting a clean sheet. `tests/test_selftest.py` **executes**
that probe against a fake Fusion rather than miming it, which is the lesson
`HELPER_PROBE` records: canned stdout meant the shipped script never ran, and a
scoping bug in it went unnoticed.

**And when it was finally run against a real Fusion, the assertion itself was
wrong — in the direction that reports a working add-in as broken.** The probe
checked the new document was active with `app.activeDocument is dirty`.
Against a live Fusion 2704.1.36 that read `doc.isActive` **True** and
`doc.name` matching `app.activeDocument.name`, while `app.activeDocument is
doc` stayed **False** both before and after an explicit `doc.activate()`.
Fusion's SWIG bindings hand back a fresh Python wrapper object on every
property read, so two references to the same live object compare unequal
under `is` — this is not particular to `Document`; any two Fusion objects
fetched separately are affected the same way. The false-alarm direction is
the one to remember: a check that can never pass reads exactly like a real
defect, and would have sent whoever ran this chasing a bug that was never
there.

**The first fix — compare by `.name` instead — was itself wrong, and stayed
wrong until the SAME probe was finally run all the way through against real
Fusion.** A bare `documents.add()` in isolation "confirmed" `.name` worked,
because the only two documents in that test were the freshly created one and
whatever the user already had open, which is essentially never also called
`Untitled`. The probe's own second branch — create a document, put a
leftover parameter in it, let `FRESH_DOCUMENT_SCRIPT` create a SECOND
document to escape it — puts two FRESH documents side by side, and on this
Fusion build both read back as the literal string `"Untitled"`. Fusion does
not auto-number new documents the way file-manager naming does. A `.name`
comparison between two genuinely different documents then reads "nothing
changed" even though the move worked, which is the false-alarm direction
again, from a different cause. The probe now asks `doc.isActive` — a
property Fusion computes ON the object in hand — which needs no second
reference at all and so cannot be fooled by either quirk.

**And `isActive` was the right comparison and still was not enough, because
the third failure was never a comparison bug at all.** Once branch 1 passed
reliably on `isActive`, branch 2 kept failing intermittently — the identical
script, same machine, seconds apart, sometimes reported the move and
sometimes did not. Instrumenting the *real* probe (not a hand-rolled
approximation) with one extra print at the decision point caught it directly:
`dirty.isActive` itself read correctly every time, both `True` and `False`,
and a standalone two-`documents.add()`-calls test showed both activating
instantly with no delay. So `isActive` was never lying — `documents.add()`
itself is not reliably synchronous. The same call, on the same machine,
sometimes brings the new document forward before the next line runs and
sometimes has not yet, and nothing before this pinned that down because every
earlier test happened to land on the fast path.

`FRESH_DOCUMENT_SCRIPT` no longer trusts `app.documents.add()` unconditionally.
It checks `isActive` immediately and, only if that reads `False`, retries up
to 20 times, calling `adsk.doEvents()` between attempts where that member
exists. **What is proven is narrower than the fix looks**: `isActive` reliably
reports the true state either way, and reporting honestly beats trusting
blindly regardless of the cause — that much is certain. Whether `doEvents()`
is what actually resolves a slow activation is not: no run has been caught
mid-failure with the retry watching it flip from `False` to `True`, so the
retry is the reasonable response to demonstrated non-determinism rather than
a confirmed mechanism. If it never helps in practice, the loop still spins
harmlessly and falls through to the honest report every time — which is the
same outcome as trusting the call outright would have produced, minus the
silent wrong-document build.

The failure is now REPORTED, never swallowed: `"COULD NOT ACTIVATE THE NEW
DOCUMENT"` in the script's own stdout, distinct from `"MOVED TO A NEW
DOCUMENT"`, both kept byte-for-byte for the callers already keyed on them.
`start_in_clean_document` reads the new line and tells the user their run
will build on the old document rather than reporting the clean start it does
not have — until this, that function trusted `status == "success"` alone and
had no way to hear the difference; a genuinely stuck activation would have
silently reproduced the exact `20260728_224517` failure this whole mechanism
exists to prevent, with the run reporting success the entire time. Pinned in
`tests/test_pipeline_flow.py` with a canned response carrying that exact
stdout: the returned note must name the user's leftovers and must NOT say
"Started a new Fusion document", the phrase every genuine success uses.

The retry itself is proven against `_DeferredActivationDoc`, a fake scoped to
exactly the one call `FRESH_DOCUMENT_SCRIPT`'s own loop has to survive —
distinct from `_FakeFusion` above, which drives the two-branch PROBE rather
than the script's retry in isolation. Activation lands after 0 (immediate),
N, or never `adsk.doEvents()` calls; boundary cases pin the bound itself —
the 20th call still lands inside it, a 21st does not — and a Fusion missing
`doEvents` entirely degrades to the same honest report rather than crashing.
All three mutations (drop the retry and report entirely, shrink the bound,
delete `start_in_clean_document`'s new check) fail the suite.

`tests/test_selftest.py` proves both fixes rather than asserting them.
`_FakeFusion` gained two independent flags: `swig_like` (a `_SwigLikeDoc`
that is never `is` any other wrapper of the same document) and `same_name`
(every new document is literally `"Untitled"`, never auto-numbered) — and
the regression coverage drives them **together**, since both are true on the
same real machine. Two companion checks reconstruct the OLD `is`-based and
`.name`-based probes from the current source by string substitution and
confirm each genuinely fails against the fake that reproduces the quirk it
missed, so the test demonstrates why each comparison had to change rather
than merely that it did. The first version of this coverage only exercised
`swig_like`, "confirmed" the `.name` fix, and shipped — which is exactly the
gap that let the second live failure through in the first place.

**The same mistake was live in `fusion_actions.py`'s `combine` action**,
found only because this investigation prompted a search for the pattern
elsewhere: `if target is tool:` guards against combining a body with itself,
and `target`/`tool` are two separate `root.bRepBodies.itemByName(...)` calls
— even for the identical name, two SWIG wrappers, never `is` each other. The
guard read correctly and could never fire, silently permitting the exact
mistake CLAUDE.md already records costing one logged run five steps and three
different Fusion errors. Fixed by comparing the **names**, before either body
is even looked up — `if {target_body} == {tool_body}:` on the rendered
string literals, which needs no live Fusion object at all and is therefore
immune to this whole class of bug. `tests/test_actions.py` proves it the same
way: not a grep for a source pattern (which is exactly what let the original
version ship looking correct), but `exec`-ing the rendered code with no
`root`/`adsk` in scope, so a same-name call must raise before touching Fusion
and a different-name call must reach the first live reference and fail
there instead.

**The rest of the codebase has now been swept, and it is clean.** That note
used to end "has not all been individually verified — grep for ` is `
comparisons that are not `is None` before trusting one", which is a job
nobody was going to do twice. It is a check instead: `test_contracts` walks
the AST of every module, of the add-in, and of **all 29 catalog templates
rendered with the self-test's own slot values** — the templates being the
only place the real bug ever lived, and the one place a module-level AST walk
cannot see, since they are Python inside strings. The sweep finds **zero**.
One comparison is allowlisted by exact text (`expected is not bool`, a type
object, a true CPython singleton with nothing to do with Fusion); a new one
has to be added deliberately. The scanner is itself proved against `combine`'s
own bug put back, because a sweep that cannot find the defect it exists for is
the vacuity this file keeps recording.

Compare by NAME, or by a value Fusion computes ON the object in hand
(`doc.isActive`) — never by identity.

## Nobody is looking at Fusion during a run: macOS throttles it, and a dialog stops it

Seven logged runs ended on `Timed out after 90s waiting for Fusion to respond`,
including two of the three hinge runs, both with Fusion on another Space. The
earlier diagnosis was App Nap, and it was a hypothesis. This is what
measurement found. Two separate causes, one of them now proven and one still
circumstantial, plus a gap in the log that made the second unprovable.

**The add-in's own log says what the bridge could not.** It records when each
script arrives and when it ends. Across all 1527 scripts in every add-in log
on this machine, 1516 took 10 s or less, 3 took 11–20 s, 1 took 21–40 s, **none
took 41–90 s**, and 7 took 118–2950 s. That is two populations rather than one
slow tail, so the fix is not a larger timeout. `RESPONSE_TIMEOUT_SECONDS` is 90
and stays 90: the heaviest deliberate workload measured here (400 holes, then a
fillet on all 812 edges) takes 22 s round trip unthrottled, and a longer wait
only makes a stuck run die later.
**A macro is the one exception, and it is scaled rather than raised.** One
`gear_train` request for six double gears builds 12 gear levels, 7 parts, 6
joints and 5 motion links, each driven through collision checks. It took
103.9 s on 2705.1.15, and `20260924_133808`'s builder died waiting for a
script that was working. `llm.response_timeout` adds `MACRO_PIECE_SECONDS`
(8) for every `── action i/N` piece a script announces. A script with no
pieces still waits exactly 90.

**Cause 1, proven: macOS throttles a Fusion nobody is looking at.** Off-Space,
Fusion's process sits at scheduling priority **4**, macOS's background band,
while every other GUI app on the machine is at 46–61. It stays at 4 while it
computes. Same workload, same process, Fusion 2704.1.53 on Apple silicon:

| condition | in-script | round trip |
|---|---|---|
| priority 4 (off-Space) | **87.2 s**, 91.0 s | 97.0 s, 101.9 s: past the timeout |
| priority 46 | 14.1 s | 22.0 s |
| priority 4, holding an `NSProcessInfo` activity | 14.2 s | 22.1 s |

Wall time equals CPU time in every row, so the thread was never waiting: every
operation just cost six times the CPU. The add-in now holds an activity
(`NSActivityUserInitiated | NSActivityLatencyCritical`, the measured pair) for
each request, from pickup until the response is written (`begin_full_speed` /
`end_full_speed`). The shipped code, lifted from the add-in and run inside the
live Fusion, raised it from 4 to 46 within a second, `pmset -g assertions`
listed the activity only while it was held, and the workload took 13.96 s.
Three things are load-bearing:

- **Per request, never for the add-in's lifetime.** Throttling an idle Fusion
  on a laptop is correct. The activity is for work somebody is waiting on.
- **Released in a `finally`**, so a request that raises cannot leave Fusion
  pinned at full speed.
- **An enhancement, never a dependency**, the bargain `keepawake.py` makes.
  Off macOS, or wherever ctypes cannot reach the Objective-C runtime (Fusion
  bundles no PyObjC), both calls do nothing and the request runs as before.
  `defaults write com.autodesk.fusion360 NSAppSleepDisabled` was not used: it
  needs a Fusion relaunch, it changes the user's app configuration for good,
  and it was never measured. The activity needs neither.

**Throttling does NOT explain the two runs that prompted this.** Run
`20260910_204238`'s geometry was rebuilt from its 11 logged scripts and given
the fillet its step 14 described. It took **0.16 s throttled**. A 6x factor
does not turn that into the 712 s the add-in logged. Divided by six, four of
the seven historical stalls still exceed 90 s (2950, 801, 712 and 548 s). So
most of them were not slow at all: Fusion was stopped.

**Cause 2, circumstantial: a dialog nobody can see.** `ui.messageBox` is modal.
It stops Fusion's main thread until somebody clicks OK, and during a run nobody
is there. Models write it from Fusion's own sample template,
`except: ui.messageBox(traceback.format_exc())`: 63 calls in the 731 logged
scripts, in 9 runs, and **6 of the 7 runs that timed out are among them**. Run
`20260910_192750`'s fatal script was the resend of one ending in exactly that
`except`. Run `204238`'s 12-minute stall ended at 21:14:16, 13 s after the
display woke at 21:14:03, which is when somebody came back to the machine. The
add-in now replaces `adsk.core.UserInterface.messageBox` for the length of each
script, so the message goes to stdout marked
`[messageBox not shown: nobody watches Fusion during a run]`, and restores the
original in a `finally`. Replacing the class attribute covers `ui`,
`app.userInterface` and `Application.get().userInterface`; all three were
checked against the live Fusion and resolved to the replacement.
**The block itself was reproduced live on 2026-09-11**, through the add-in as
it was before this fix, with Fusion's main window off-Space. A two-line script
calling `ui.messageBox` got no response in 60 s. A `get_state` sent behind it
got none in 20 s either: a modal freezes the whole bridge, not one request.
Fusion meanwhile idled at about 2% CPU at priority 4, which is waiting, not
working. Its log showed the script's start line and nothing after it, the same
signature as the historical stalls. The dialog, titled `ai_CAD_action_runner`,
opened on the current Space. It still reached nobody, because a run is exactly
when nobody is at the screen. **Clicking it reproduced run `204238`'s log
exactly:** the queued `get_state` was handled and logged three seconds BEFORE
the stuck script's `execute_script succeeded`, the same inversion that run
logged at 21:14:12 and 21:14:16. The script's own handler dispatches the
queued request from `save_render`'s `adsk.doEvents()` once the dialog is gone.
A slow computation leaves no such inversion; a dialog that sat unclicked does.
**What is not proven:** that either specific historical stall was a
`messageBox`. Both fatal scripts were never logged. Fusion's own dialogs still
block, and nothing here can stop that.

**The script that ended the run is now on record.** Every step was logged after
its response arrived, so the one script that never got a response was the one
the run log never kept. Both stalls above had to be pieced together from
terminal scrollback and the add-in's log. `_execute` now logs the step with
`status: bridge_error` and the script before re-raising; a Stop is not a
`PipelineError` and is not recorded as one. And the timeout message no longer
sends the user to check an add-in that was running fine: it names both
readings, and says to bring Fusion forward to see which.

**Both fixes verified live after install, 2026-09-11**, through the real
request handler with no fix code in the scripts. Fusion was hidden and at
priority 4 when the request arrived. It went to 46, and `pmset` listed the
add-in's `Athena is running a request` activity for exactly the request's
lifetime, released within a second of the response. The 812-edge workload
took 13.87 s in-script, against 87–91 s throttled. A `messageBox` script
returned in 7.3 s with its text in stdout under the marker. The same request
`29efd91a` had sat behind a real dialog for 54 s under the old add-in minutes
earlier; replayed on the new add-in's startup, it came back in 7 s.

Two traps from verifying this, both worth knowing. **The installer copies a
snapshot.** Installed before the fix was written, Stop/Run loaded the old code,
and the first "verification" measured nothing. Grep the installed copy for
the change before trusting a live result. **Hiding Fusion is not the off-Space
condition when a script creates a document.** `documents.add` can bring a
hidden Fusion forward, which unthrottles it with no fix in place. The
verification builds in the active document and raises at the end so the
add-in's own rollback removes it.

`tests/test_unattended_fusion.py` covers all four, with the bridge-failure half
driven through the real `run_builder`. All 11 mutations of these mechanisms fail
it.

## The parametric fast path — the one edit shortcut a text editor cannot have

**Every request this system received was built from nothing, including the
ones that were explicitly edits.** The orchestrator triages *"make it 20 mm
taller"* to `start_design` (its prompt lists exactly that phrasing),
`handle_input` passed the brief and nothing else, `PipelineContext` had no
field that could name a previous run, and `start_in_clean_document` then opened
an **empty** document. So a follow-up re-derived the requirements from one
sentence, re-planned the part, re-passed the design gate and rebuilt it from
scratch — at the 36–61 minutes an iteration this file measures — with no access
to the plan being amended or the operations that failed last time. The previous
part stayed open in its own tab beside a new one that is a *different part*
which happens to be taller. Design is iterative and iteration N+1 did not build
on iteration N, which is the loop-closing failure above seen from the other end.

**The fix was not a faster model, it was noticing what the artifact is.**
Cursor's Fast Apply result is that for an EDIT most of the output is identical
to the input, so you do not regenerate it — *the file you are editing is the
draft*. In a text editor that has to become speculative decoding, because the
artifact is text and the only way to change text is to emit text. A Fusion
design is not text: it is a program with named inputs that Fusion re-executes
on demand, and `format_state_for_prompt` already exports those inputs with
their expressions (`Parameters: body_dia=85 mm, height=95 mm, wall=3.5 mm`).
So the edit is **one parameter assignment and a recompute** — no planner, no
gate, no builder, no agent call anywhere, including the orchestrator's triage.
An hour becomes a second.

`revise.plan_edit` resolves the request against that table and `_stray_qualifier`
decides what it may not touch. Six things are load-bearing, and **every one of
them was found by mutating the module rather than by reasoning about it** —
seven guards passed their tests when deleted outright, which is the vacuity
this file keeps recording:

- **Refusing is the normal outcome and must stay cheap.** `plan_edit` returns a
  `Refusal`, never a guess, and the caller runs the full pipeline. The
  dangerous direction is the same one `research.targets` guards, only worse: a
  false positive silently rewrites a dimension of the user's part, and unlike a
  wasted replan there is **no review stage downstream** to catch it.
- **A new part is not an edit, and telling them apart is the whole risk.**
  "Make a mug 100 mm tall" carries a measurement and a dimension word and
  resolves perfectly against an open mug's `height` — so without a guard the
  fast path RESIZES the part the user had instead of designing the one they
  asked for, and reports success. Two signals: the verb (`design`, `create`,
  `redo`) and the article — *the* mug is the one on screen, *a* mug does not
  exist yet. Each catches cases the other misses, and the verb check was
  vacuous until "design **the** mug 20 mm taller" was added.
- **An unrecognised qualifier refuses.** "Make the base 3 mm thicker" resolved
  to `wall` — the keyword matched, `wall` was the plainest name, and the one
  word saying WHICH feature was meant was never read. The base and the wall are
  different things (`_cavity_findings` exists to tell them apart). A noun after
  a determiner must be a parameter name component, a dimension word, a unit, or
  a name for the whole part; `_part_names` supplies that last one from the spec
  and the body names, without which "make the mug taller" refuses.
- **Substring matching has a floor at both ends** (`_MIN_SUBSTRING_NAME`). A
  design carrying a fillet radius `r` resolves "make it 20 mm talle**r**" onto
  `r` and turns a 2 mm fillet into a 22 mm one. The same hole reappeared in
  `_stray_qualifier`, where the one-character unit `m` made every word
  containing an m "known" — "the mug", "the mount", "the rim" all passed, and
  the guard quietly stopped covering most of what it was for.
- **A derived parameter is never overwritten.** Setting `rimThickness = wall*2`
  to a literal breaks the relationship the plan built, which is the opposite of
  what a parametric edit is for.
- **It is still checked, and it reports a parameter that drives nothing.**
  `design_checks.check_geometry` runs on the result exactly as after a build —
  a fast path that skipped the checks would be the "satisfies the spec and
  still looks machine-made" failure arriving sooner. And a design can carry a
  `height` no feature consumes (`20260728_213222` added five parameters and
  hardcoded every millimetre anyway), so `revise.moved` compares volume and
  says so; `None` rather than False when it cannot be told, the degradation
  rule `_no_progress_scripts` follows.

**The trigger is deterministic and touches nothing**, the discipline
`research.should_research` already follows — it runs on every message including
"hello", so anything it needs is something chat now needs too. Calling
`ensure_fusion_ready()` ahead of it made every chat message raise on a machine
with no add-in running, which is a working configuration for chat and for the
whole suite; `test_image_attach` caught it. The stage is an **enhancement,
never a dependency**: a `PipelineError` out of the bridge falls through to the
full pipeline, which reports the same problem where it is actually fatal.

Two traps worth knowing. **`test_revise`'s unit half passes with the call site
deleted** — the miss this file already records for the settled-row chip at
`_settle` and `format_history` at `run_builder` — so the second half drives the
real `handle_input` with only the Fusion boundary faked and asserts on what
happened: no agent call, one script, and the script being the edit. And
`create_run_log_dir` used a bare `mkdir()` on a timestamp-to-the-second id,
which was safe only while the sole thing making one took 36–61 minutes; two
fast edits in the same second raised `FileExistsError` and took the edit down
with it.

`AI_CAD_FAST_EDIT=0` sends everything through the full pipeline.

## The loop has to close, or none of the design work below runs

**Measured across all 57 logged runs: `analysisAgent` was reached ONCE, the
materials stage never, and no run has ever written a `summary.txt`.** Of the 17
pipeline runs that reached `geometryAgent`, **17 died inside it.** The design
gate runs (it is before the build) and the build runs — and then almost
everything below this line does not.

**That was measured on `meta/llama-3.3-70b-instruct`, and the default has now
changed — on the evidence this file said it would take, which is a real run and
not the bench table.** `model_bench.py` only ever made the cause measurable; the
four runs logged after it landed measure **60–1000 s per agent call**, a 9-step
build taking 36 minutes and a 10-step build 61, every one abandoned by the user
before the inspector. What settled it was `ledger.py`, which is the only thing
here that can compare two configurations at all:

| configuration | runs | reached | completed | working time |
|---|---|---|---|---|
| `nvidia/nemotron-3-super-120b-a12b` +no_think | 2 | materials (materials–finished) | **1** | 11m (9m–13m) |
| `meta/llama-3.3-70b-instruct` no_think=off | 5 | geometry (plan–geometry) | 0 | 60m (35m–89m) |

**Do not read this as the loop being closed.** It is two runs against five, on a
free tier this file measures at a **24x** latency spread on identical work an
hour apart, and `MIN_RUNS_PER_CONFIG` is 2 — the smallest number that can mean
"again", not a number that makes a median trustworthy. One run reaching
`finished` is the first in the project's history and is one run. What it does
settle is the direction, which had been unmeasurable rather than merely
undecided. Keep adding rows: `python ledger.py`.

Everything below still stands, because it is about where the work sits rather
than about which model runs it. `check_geometry`, the envelope check
against built geometry, the contact sheet, the critique loop, `_build_outcome_block`,
the D1/D4/D5/D6 measurements on what Fusion actually made: all of it sits
downstream of the builder calling `done`, and in practice the run is abandoned
before it gets there.

**"Wall-clock time to finish" has three causes, not one, and two of them are
now fixed.** Cost per call × number of calls; the model sets a floor under the
first, and neither of the other two was the model.

**The prompt was doubling in size as the build went on.**
`_format_step_for_history` appended the **entire** Fusion state after every
step, while `CURRENT FUSION STATE` carried the live one anyway. At step 19 of
`20260728_224517` that was **13 151 of the history's 22 944 characters, 57%**,
spent on nineteen near-identical copies of a block the model was also being
shown, most of them stale. That run went from about a minute per call at step 5
to **twelve minutes at step 19**, and was abandoned there. History now carries
`llm.state_digest()` — a line of body names, volumes and counts, which is what
"what changed" actually needs — and every step's entry is roughly **half** the
size, ~25 000 characters saved over 40 steps. Steps recorded without a
digest, and the `pause` step whose `state_text` is the user's *answer* rather
than a state, still render in full.

**What that fix left behind was one 450-char script preview per step, and
`llm.format_history` now compacts those too.** Measured on the current code, a
geometry builder's prompt is **36 949 characters at step 1 and 73 171 at step
40** — the history is 49.5% of it by the cap. The agentic-retrieval literature
handles this with the same move twice over: AgenticRAG's harness watches its
token budget and, at the threshold, drops every tool message not tied to a
reference the model asked to keep; A-RAG's context tracker answers a re-read
with a notice instead of the content. Both keep what is still being cited and
drop the rest, and here the harness knows exactly which steps those are, so it
is a rule rather than a threshold: **a FAILED step keeps its script source at
any age** — that source is what `_retry_block`, `explain_fusion_error` and the
repeat detection all read, and a rebuild must not re-learn the previous
attempt's dead ends — **the last `HISTORY_FULL_STEPS` (8) keep theirs whatever
their status**, and an older step that *succeeded* keeps its thought, result,
output and digest and loses only the source. What a superseded success has to
carry is that it happened and what it left behind; the digest is that. Worth
**10 136 characters at step 40, 14% of the whole prompt** and 29% of
the history.
That window is set from what reads it, not chosen: `_retry_block` escalates at
`STUCK_AFTER_FAILURES` (3) and `_stall_reason` stops at 5, so 8 is past both.
It is also the elide-the-middle rule `TIMELINE_SHOWN` already follows, for that
one's second reason as well — the reranking literature's "lost in the middle"
result is why ListT5 refuses to bury candidates mid-list, and a 40-step history
buries the recent failures, the exact steps `_retry_block` is trying to get
acted on, under thirty stale scripts.
**The trap here is the call site, not the function.** Reverting `run_builder`
back to the inline join passed every unit check written against
`format_history` — the same miss CLAUDE.md already records for the settled-row
chip at `_settle` and for the script panel. `test_context_economy` drives the
**real** `run_builder` with `call_vision_model` mocked (not
`get_agent_decision`, which is itself under test) and asserts against the
prompt that actually goes out. All 15 mutations of these three mechanisms were
confirmed to fail it, and the three that initially did **not** are recorded in
that module.

**And the loop had no idea when to stop making calls.** 7 of the 18 logged
builds ended on 5+ consecutive failed scripts, one spending 19 steps on a
single fillet, and a rebuild then started a fresh 40-step builder regardless —
a worst case of 240 agent calls for one phase. See **Builder reliability**
below: `_stall_reason` and `MAX_PHASE_BUILDER_STEPS` bound the whole phase
rather than each attempt, and a build that has proved it cannot execute now
stops instead of buying more. (Both figures in that sentence used to be
written out and both went stale at the 2026-08-19 raise; the constants are
pinned against the code by `test_contracts` now, for the reason the section
on prompt sizes gives.)

**The two interlock, and the same run shows both.** The dead tail is what
carried `20260728_224517` out to step 19 at all; the bloat is what made step 19
cost twelve minutes. Each fix makes the other worth more, and neither makes a
50–200 s call fast — so the third cause still stands on its own.

That third one is the model, and it is measurable right now. `python
model_bench.py` times the configured models against the contract every agent
depends on:

| model | median per call |
|---|---|
| `meta/llama-3.3-70b-instruct` (the previous default) | **52–212 s**, sometimes 503 `ResourceExhausted` |
| `nvidia/nemotron-3-super-120b-a12b` | 2.7 s |
| `nvidia/llama-3.3-nemotron-super-49b-v1.5` | 2.2 s |

A run makes tens of sequential calls, so at 50–200 s each an observed cube took
**56 minutes** and still did not reach the inspector. Design quality comes from
iterating, and nothing here iterates. Fixing a rubric is worth far less than
making the loop close.

**Every number above this line came from a bench or a stopwatch, because until
now a real run recorded no cost at all — and the decision is supposed to be
settled by a real run.** `llm.tokens_used()` was one integer for the whole run,
shown only in the TUI footer and never written down, so a finished run's
`summary.txt` could say it took 19 steps and 3 failures and not one second or
one token. "The planner alone is 138–700 s a call" and "the builder made forty
calls" are the same entry in that log. Every result in the sources is reported
the other way round — AgenticRAG's Tables 4 and 5 put tokens-per-query and
tool-calls-per-query *beside* the quality number, which is the only reason it
can say a 2.6× token overhead bought a 5.9× recall gain rather than just that
it was expensive. `llm.usage_scope` / `usage_by_agent` / `format_usage_table`
record calls, tokens and seconds per agent, and `_write_outcome` prints the
table into `summary.txt`. **This settles nothing on its own either** — like
`NVIDIA_NO_THINK` and `NVIDIA_REVIEW_MODEL` before it, it makes the answer
reachable and does not report it. What it removes is the reason the answer has
stayed unreachable.
**And it left one gap, which `ledger.py` closes**: a per-agent table in a
gitignored `summary.txt` records what ONE run cost, names no model anywhere,
and cannot be grouped with any other run — so "settle it with a real run" still
meant reading folders side by side. Every run now also appends one row carrying
its outcome, its cost and the configuration it used, and `python ledger.py`
prints the comparison. That still does not report an answer either; what it
removes is the last reason there was no way to reach one. See **Nothing could
be compared across runs** below.
Three things about it are load-bearing. `get_agent_decision` is the **only**
place a scope is opened, and it wraps the repair pass too, because a repair is
a second model call on the same output and filing it elsewhere would credit a
builder's malformed script to nobody. **Wall clock is measured by the scope,
not by `note_usage`**: the calls that take minutes are the ones that 504, get
retried, and return no `usage` at all, so timing the response would report the
one number that is never the slow one — a raised `PipelineError` still records
its seconds. And an unscoped call (from `llm.py`'s own single-agent loop, or
`model_bench`) is filed under `UNATTRIBUTED` rather than dropped, since a cost
table that silently omits calls understates the run, which is the failure the
whole block exists to prevent.

**Don't swap a model in on the strength of that table alone.** `model_bench.py`
proves the *mechanical* contract — a non-empty `message.content` parsing as one
JSON object with the required keys — and nothing about whether the model
reasons well about form. The two fast entries above are reasoning models; the
49B needs a `/no_think` system turn, and with thinking off its design judgement
is untested here.

**And until now the pipeline could not send that system turn at all, so the
whole route out of the bottleneck ended at a switch that did not exist.**
`message_text` told the user to "send a `/no_think` system turn",
`.env.example` said reasoning models "usually need" one, and `model_bench.py
--no-think` graded them that way — while `call_text_model` sent a single user
message and nothing anywhere could add a system role. So the one documented
path from the measured problem (52–212 s a call on the default, 2.2 s on
`nvidia/llama-3.3-nemotron-super-49b-v1.5`) to a fix was: bench the fast model,
watch it pass, configure it, and have every agent read an empty `content` while
the error message repeats advice you cannot take. `NVIDIA_NO_THINK=1` sends it. It was
off by default when it landed, so nothing changed for a model that did not need
one; it defaults **on** now, because the default model is a reasoning model and
the two are one configuration — setting either alone lands on a combination
nothing has run.
`llm.chat_messages()` is the single place that builds a message list, because
the vision path built its own — a reviewer thinking while the builders do not
is a run whose two halves behave differently for no visible reason — and
`model_bench` now imports `llm.NO_THINK_TURN` rather than spelling the string
again, since a bench measuring a different string grades a call the pipeline
never makes. **When it landed this changed no default and settled nothing about
which model is right**; it only made the answer reachable, which the sections
above say it has to be before a real run can judge. That is what then happened:
the ledger rows at the top of this section are of a configuration that needed
this switch to exist, and the default now includes it.

**First `--design` run, 2026-07-28, `meta/llama-3.3-70b-instruct` (the
configured default for both roles):**

| brief | blocking findings | seconds |
|---|---|---|
| a standard coffee mug | **1 — D2** | 138 |
| a cube 20 mm on each side | 0 | 195 |
| a slim vase for single stems | 0 | 700 |

Two things fall out of three calls, and both matter more than the 2/3 score.

**Latency on a real agent prompt is worse than the stub says.** The table above
this one measures a tiny probe at 52–212 s; the *planner's* prompt — the whole
of `DESIGN_KNOWLEDGE` plus the example — measures **138–700 s**, and 700 s is
one call taking twelve minutes. That is the first time the loop-closing problem
has been measured on a prompt the pipeline actually sends, and it is the
strongest evidence yet that the default has to change.

**The mug brief still came back as a transcription, and `_intent_findings`
still caught it.** That D2 is against the example **as rewritten in this
branch** — so the model copies whatever example it is shown, rewriting it does
not stop that, and the string-equality check is what stops it. This is the
first *live* confirmation that the check is load-bearing rather than a guard
against a pattern that had already passed. Do not remove it on the grounds that
the example got better.

**`python model_bench.py --design` answers the half of that which is pure
text.** "Judge it from a real run" was the right instinct and it has never
happened, so the default has stayed where it is and no logged run has reached
the inspector — the condition was unmeetable in practice. But the planner is
text in, text out: `--design` runs the **real** `designPlannerAgent` prompt on
three briefs from different object families and grades each plan with
`design_checks.check_plan`, the same arithmetic the design gate uses. Zero
blocking findings per plan is the only good score, and the codes say *which*
way a model fails — a D2 means it returned the prompt's own example, a D9 that
it invented proportions. No Fusion, no build, no key beyond the one already
configured. It still says nothing about whether the builder writes working
Fusion code, and nothing about whether a plan that passes every check is one
anyone would want; for those, still run the thing. `test_model_contract` drives
the grader against a clean plan, the example, an off-proportion mug and three
kinds of junk, so the tool itself is checked without spending a call.

**And the tool was capping its own candidates, which is why its verdicts read
worse than the models are.** `probe_design` passed `max_tokens=2000` and the
contract probe `max_tokens=400`, while `llm.py` sets **no cap at all** — so both
measured the bench's budget rather than the model. Run 2026-07-29 on
`nvidia/nemotron-3-super-120b-a12b`: the cube brief finished in 7.9 s and graded
clean, while the mug and the vase came back **"not JSON (JSONDecodeError)"**.
Neither was malformed. That model reasons in **prose inside `content`** before
emitting the object, so the two longer briefs stopped at
`finish_reason='length'` after exactly 2000 completion tokens, mid-word
(`"...handle_depth"`), and the parser was handed half an answer. Uncapped, all
three briefs return `finish_reason='stop'` and parse — the mug at **4451**
completion tokens, so 2000 was never going to be enough. The one tool whose
whole purpose is to settle the model decision was therefore **condemning the
fastest candidate on a limit the pipeline does not impose** — and "the bench
says it fails the contract" is
exactly the evidence that would keep the default where it is. Both verdicts now
read `finish_reason` and report `TRUNCATED` separately from a parse failure,
because those two demand opposite responses: one is a budget, the other is a
model. The distinction is tested in both directions — unparseable output from a
model that ran to `finish_reason='stop'` is still a real failure and must not be
excused as truncation.

**Do not read this table's `sec` column as a property of the model.** The same
three briefs on the same model, two runs an hour apart, measured 17.3 / 7.9 /
10.6 s and then 105.2 / 39.4 / 261.7 s — a **24x** spread on the vase with
nothing changed but the queue. That is the free tier behaving as the top of this
file already warns it does, and it means the bench can prove the *contract*
(does the model answer in one parseable JSON object) but cannot rank candidates
by speed from a single run. Any latency claim taken from it needs repeats, and
the failure mode to avoid is the one above in miniature: reading one bad draw as
a fact about the model.

The trap that motivated the tool: a reasoning model returns `content=None` and
puts its answer in `reasoning_content`, so **every agent reads an empty
response** and the run dies looking like an outage. `llm.message_text()` now
names that cause instead of saying "empty response", and
`tests/test_model_contract.py` pins the bench to the *pipeline's own* parser —
it was briefly stricter, and failed a usable 2.2 s model over a "Here is the
JSON:" preamble that `_loads_lenient` strips without complaint.

## The vision model was never benchmarked, and it cost half a run

Every model fix in this file is about `NVIDIA_MODEL` and `NVIDIA_CODE_MODEL`.
`NVIDIA_VISION_MODEL` was never touched, and `model_bench.py` never probed it —
a grep for `vision` in that file returned **nothing**. So the one model default
with no measurement behind it was also the one nobody could measure.

**Run `20260813_233134` is what made that concrete.** It is the furthest any
logged run has reached — past the build, through `analysisAgent` and
`critiqueAgent`, both of which this file elsewhere records as reached once in
58 runs — and its per-agent table says where the time went:

| agent | calls | seconds | s/call |
|---|---|---|---|
| geometryAgent | 40 | 2032 | 50.8 |
| **analysisAgent** | **1** | **1646.8** | **1646.8** |
| **critiqueAgent** | **1** | **1553.3** | **1553.3** |
| designReviewAgent | 3 | 526.6 | 175.5 |
| designPlannerAgent | 3 | 443.7 | 147.9 |

**27 and 26 minutes for ONE call each**, and both emitted `Vision model
unavailable — reviewing from state only`. That is not a slow model, it is the
signature of a call exhausting the client's whole retry budget before giving
up: `llm.py` builds the client with `max_retries=4, timeout=300.0`, so five
attempts × five minutes is **25 minutes of ceiling** on one failing vision
call, after which `call_vision_model` degrades to the fast text path and the
run continues as though nothing happened. Nearly half that run's 117-minute
wall clock — against a 90-minute budget it then blew — was spent on two calls
that were never going to succeed.

The degradation is correct and stays: a dead vision model must not kill a run.
What was missing is that **the cost of degrading is invisible** — the note says
"unavailable", not "this cost you 27 minutes", and nothing in the bench could
have told you beforehand.

`python model_bench.py --vision` closes that. Four things about it:

- **It attaches an image**, because a text-only probe measures the fast path
  and would report a stalling model as healthy — the exact failure it exists
  to catch. Same content-parts shape `call_vision_model` sends.
- **It prefers a REAL render** already on disk (the four-view review sheet
  first, then the ISO render) over a synthesized one, because a vision model's
  latency scales with payload size and a 5 KB stand-in flatters every
  candidate. When it must synthesize, it **says so in the same line as the
  timing**, so the number is not over-trusted.
- **One sample, never `--samples`.** A failing vision call is 25 minutes;
  repeating it turns characterising one bad candidate into most of an hour.
  That is the cost the flag exists to stop the user paying.
- **The same JSON contract as the text probe.** A review's output goes through
  `parse_agent_output` exactly like a builder's, so a vision model that
  answers in prose fails a run and must fail here.

### It has now been run, and the default changed

**2026-08-14, `python model_bench.py --vision --candidates`, a real 473 KB
four-view review sheet attached, one sample each:**

| model | ok | seconds |
|---|---|---|
| `nvidia/nemotron-nano-12b-v2-vl` | yes | **3.8** |
| `nvidia/llama-3.1-nemotron-nano-vl-8b-v1` | yes | 4.6 |
| `meta/llama-3.2-11b-vision-instruct` | yes | 5.4 |
| `google/gemma-4-31b-it` | NO | 1512.3 (timeout) |
| **`meta/llama-3.2-90b-vision-instruct`** (the old default) | **NO** | **1513.3 (timeout)** |
| `microsoft/phi-3-vision-128k-instruct` | NO | 0.5 (404) |
| `google/gemma-3-12b-it` | NO | 0.5 (404) |
| `nvidia/cosmos-reason2-8b` | NO | 2.0 (404) |

**1513.3 s is the same failure `20260813_233134` paid 1646.8 and 1553.3 s for,
reproduced on demand.** That settles the diagnosis above: it is not the free
tier's 24x queue spread, it is that model exhausting `max_retries=4,
timeout=300.0` and never answering. `gemma-4-31b-it` doing the identical thing
is the confirmation — a queue event does not pick the same two models twice.

The default is now `nvidia/nemotron-nano-12b-v2-vl`, in `llm.py`, `.env.example`
and the README. **A 400x change in the cost of a review**, and the first time
this project has changed a model default on a measurement of the role that
model actually performs.

Three things to keep in mind before reading too much into it. This measures the
**mechanical** contract — a non-empty `content` parsing as one JSON object with
the required keys — and says nothing about whether a 12B model *reviews a
render well*; that is the same caveat this file already attaches to the text
bench, and it matters more here, because the whole point of the vision path is
judgement about form. There are two working alternates a few hundred
milliseconds behind it, which is the useful part of the table: somewhere to go
without re-running anything. And **three of the eight returned 404** — listed
in the catalogue, not enabled for this account — which is the failure mode this
file already records twice, arriving again, and the reason the rule below still
stands unchanged.

`VISION_CANDIDATES` is no longer a list of guesses: every name in it was read
back out of `client.models.list()` on a real account, which is the condition
the first version of the list said it was waiting for. Being LISTED is still
not being usable — the three 404s were all listed — so `_listed()` reporting
`NOT LISTED` remains the tolerance and the probe remains what decides.
**Nothing here picks a winner for anyone else**; this project has been burned
twice by swapping in a catalogue name without a way to verify it (a retired
model, an account-not-enabled model), and the rule stands: run the bench on the
account that will use it.

## The run stops itself — every other budget in this system counts steps

**`MAX_PHASE_BUILDER_STEPS` is 90, the builder loop caps at 60, and
`MAX_DESIGN_REVISIONS`, `MAX_REVIEW_ITERATIONS`, `MAX_ACTION_BOUNCES` and
`MAX_RESEARCH_STEPS` all count rounds. Not one of them counts a second**, and
the section above this one is entirely about seconds being what ends these
runs. `llm.format_usage_table` even sorts its rows by them and says why in its
own docstring — *"the record is full of builds abandoned by the user, not
builds that ran out of tokens"* — and then nothing anywhere reads a number back
and decides to stop.

The consequence is worse than a long run. `_write_outcome` fires on
`PipelineCancelled`, on an exception and on success, and **a terminal closed in
frustration is none of the three** — so the runs this file most wants to learn
from are precisely the ones that left no `summary.txt` at all. The most
expensive runs in the record are the ones with no record.

`budget.py` is prime-agent's autonomous limits (`maxTurns`, `maxTokens`,
`timeoutMs`) with its epistemics attached: *reaching a limit does not imply
task success*. That is the distinction `_stall_reason` already draws between
`"cap"` and `"stalled"`, and it is why a spent budget is a **third** outcome
word rather than either of those — `summary.txt` says `ended: budget (...)` and
states outright that the run was stopped, not judged.

Five things are load-bearing, and every one of them fails
`tests/test_budget.py` when reverted (all 15 mutations were confirmed):

- **The check is BEFORE the call, never after.** This is the whole design. A
  call here is a measured 60–1000 s and the planner's own prompt has been
  measured at 138–700, so a ceiling tested after the call returns overshoots by
  up to twelve minutes — spent on the slowest call of the run, which is exactly
  the stretch the user gives up in. It lives in `get_agent_decision` because
  that is the one funnel every agent call in `pipeline.py` passes through, and
  it already opens `llm.usage_scope`, so the meter and the ceiling read the
  same numbers.
- **Time blocked on the user is not spent.** `Spend.paused()` wraps
  `ask_user`, the only place a run waits on a person. A user taking four
  minutes over a clarifying question is engaged, not absent, and charging them
  for thinking would stop a live run mid-answer — the false-positive direction
  this codebase treats as the failure that matters most.
- **Only the ceiling with evidence behind it is on by default.** Wall clock
  defaults to 90 minutes because the record measures 36, 61 and 89, all
  abandoned; **tokens and calls default to unbounded**, because no logged run
  has ever ended for want of either. This is the same objection CLAUDE.md
  already records against `STALL_NO_PROGRESS_SCRIPTS` — a threshold nobody has
  measured stops good runs on a hypothesis. Both are implemented and enforced
  the moment anyone sets them.
- **`BudgetExhausted` subclasses `PipelineCancelled`**, so the two handlers
  that re-raise rather than degrade — *"a stop request is not a vision
  failure"*, *"a stop request is not a research failure"* — treat it correctly
  without being touched. As a plain `Exception`, `stage_research` would
  **swallow it** and the run would carry on spending. `run_pipeline` catches
  the subclass first so the log can still tell the clock from the user.
- **The meter is disarmed in a `finally`.** A leftover clock meters the next
  chat message, and at a 90-minute default an idle session eventually refuses
  to answer at all. Closing that also moved `run_pipeline`'s setup inside the
  `try`, which fixes the last case that wrote no `summary.txt`: a run dying in
  `refresh_state()` or `start_in_clean_document`.

`AI_CAD_MAX_RUN_SECONDS=0` removes the ceiling; `AI_CAD_MAX_RUN_TOKENS` and
`AI_CAD_MAX_RUN_CALLS` add the other two.

### And the two kinds of budget still did not know about each other

Everything above counts SECONDS and everything in **Builder reliability** counts
STEPS, and nothing reconciled the two. Put the constants side by side and they
do not fit:

| | |
|---|---|
| geometry | `MAX_PHASE_BUILDER_STEPS` 90 steps |
| + up to `MAX_ACTION_BOUNCES` replans, each a fresh phase | 90 steps each |
| + materials | 90 steps |
| against | `DEFAULT_RUN_SECONDS` 5400 s |

At the geometryAgent rate the record measures — 40 calls in 2032 s in
`20260813_233134`, **50.8 s a call** — the geometry phase ALONE commits
90 × 50.8 = **4572 s, 85% of the entire run budget**, leaving about fourteen
minutes for research, requirements, planning, the design gate, both reviewers
and the whole materials phase. A single-pass run commits 180 builder steps
against a clock that affords roughly 100.

**`run_actions` changes that arithmetic more than any threshold could, and it
is the third answer this section did not have.** The paragraph below says the
fix is not another raise and that what is wrong is the ORDER of spending; a
budget spent per SCRIPT while the clock is spent per CALL admits a third
move — the same work for fewer calls. Same 90-step cap, same 50.8 s a call:

| actions per call | calls | minutes | share of the run budget |
|---|---|---|---|
| 1 (before) | 90 | 76 | **85%** |
| 2 | 45 | 38 | 42% |
| 3 | 30 | 25 | 28% |
| 5 (`MAX_ACTIONS_PER_TURN`) | 18 | 15 | **17%** |

Read it with the same caution the section below sets. **It buys nothing for a
prose plan**, whose steps are `run_script` and go one at a time exactly as
before, so the 85% row is still what an unmarked plan commits — and every plan
in the logged record before `20260813_233134` was unmarked. What it does is
make the reserve, the step cap and the clock stop contradicting each other for
a plan that IS marked, which is the same condition the recipe trim waits on and
the same one mandatory markers wait on. Nothing here has been measured on a
real run; the table is the two constants and the record's own pace, and a run
that fails four actions out of five in a batch spends five steps and one call
like any other.

So the wall clock always fires first, and — this is the part that matters — it
fires **inside `run_builder`**. `_check_budget` raises `BudgetExhausted` before
the next agent call wherever the run happens to be, and where it happens to be
is the builder, because the builder is where the calls are. The run dies
mid-build with a part sitting in Fusion that **nothing has judged**:
`stage_analysis` and `stage_critique` are downstream of the builder returning,
so a builder that never returns is a run that never reviews. That is this
file's own opening fact — *"analysisAgent was reached ONCE and the materials
stage never"* — seen from the budget's end rather than from the model's.

**The fix is not another raise.** Raising the clock spends more of the user's
evening on the same shape of run; raising the step cap is what was already
tried in 2026-08-19, and this arithmetic is why that raise bought less than it
looked like. What is wrong is the ORDER of spending: the builder is allowed to
spend the reviewers' minutes, and the reviewers are the only participants that
judge whether the design is any good.

`REVIEW_RESERVE_CALLS` is the reserve, and six things are load-bearing:

- **Counted in CALLS, converted with the run's OWN observed
  seconds-per-call**, never stored as seconds. Not a refinement — the only form
  that can work here. This file measures the free tier at a **24x** latency
  spread on identical work an hour apart, so a reserve fixed in seconds is
  wrong by that factor in one direction or the other: too small to cover a
  review on a slow evening, most of the build budget on a fast one. A run that
  reads its own pace is right on both.
- **The pace is the average across every agent, deliberately.** The reviewers
  have usually not run at the moment it is needed — the first build precedes
  the first review by construction — so their own rate is the one number
  reliably missing. The average is dominated by builder calls, which are the
  slowest in a run now that the vision default measures 3.8 s, so it errs
  LARGE. That is the correct direction: over-reserving costs a few builder
  steps on a part the review loop can still ask to be rebuilt, under-reserving
  costs the whole review.
- **Two, and one of them is not what it looks like.** `build_and_review` runs
  `stage_analysis` first and unconditionally, so ONE call is what gets the part
  judged; the loop then breaks before `stage_critique`, because a critique
  steers a rebuild and there is no clock to rebuild in. The second call is
  headroom for the two things that must not be cut off after the verdict is in
  — putting it to the user, and writing it down. A reserve of one would pay for
  the review and then die rendering it, which is the run-with-no-record this
  whole section exists to stop.
- **`"clock"` is a fourth `BuildOutcome` word, not a kind of stall.** This
  build was working; reading it as going in circles tells the user their design
  is impossible when it merely ran late, and reading it as a cap says the plan
  was too long. Its own event kind and its own TUI row for the same reason —
  `build_stalled` renders as *"stopped — going in circles"*, which is precisely
  what this build was not doing.
- **The warning fires one call EARLIER than the stop**, and that is what makes
  it exist at all. `_clock_reason` is tested before the prompt is composed, so
  a warning sharing its exact condition would only ever be built on steps that
  never happen — the vacuity this file keeps recording, and here it would have
  been total rather than partial. `_idle_block`'s `- 1` is the same device.
  What it asks for is a LANDING rather than a different approach: finish what
  is in hand or call `done` naming what is unbuilt, since the summary is what
  reaches the reviewer.
- **Three ways of not knowing, and all three mean "hold nothing back".** An
  unbounded wall clock, no budget armed, no measured pace. Reading any of them
  as "no time left" would stop every build on its first step, which is the
  false-positive direction this module is most careful about.

The trap, the same one this file records for the settled-row chip at `_settle`
and `format_history` at `run_builder`: **every unit check against
`_clock_reason` passes with the call site deleted from `run_builder`.** The
last section of `tests/test_budget.py` drives the real builder loop and asserts
on how the build ENDED. Six mutations were confirmed to fail it.

## A transient gateway failure does not kill a run

Three logged runs died on the gateway, not on the design:
`20260821_121808` on `Connection error.`, `20260917_204626` on `Error code:
503 - Service temporarily overloaded` **26 minutes in**, `20260806_202853` on
`Request timed out.` Each had already been retried by the `openai` client —
`max_retries=4`, with a backoff of **seconds**, which is right for a blip and
wrong for the free tier's actual failure: a gateway overloaded for a minute or
two. Every minute of work before the failure went with it.

`llm.call_with_gateway_retry` is one bounded layer on top, used by
`call_text_model` (and so by every agent call and every repair pass). After the
client's own retries are spent it waits the provider's `gateway_retry_waits` —
**30 s, then 90 s** on the cloud, `AI_CAD_GATEWAY_RETRY_WAITS` to move them
(`"0"`/`"off"` to disable) — and tries again. Five things are load-bearing, and
all 10 mutations of them fail `tests/test_transient_retry.py`:

- **A WHITELIST of transient failures**: HTTP 429/502/503/504 and
  `APIConnectionError`. Everything else raises at once — 400/401/403/422 are
  the request or the key, and a **404 or 410 is a MODEL problem** (see LLM
  provider above) that waiting two minutes cannot change.
- **A TIMEOUT IS NOT RETRIED**, and it is tested first because
  `APITimeoutError` subclasses `APIConnectionError`. A timed-out call has
  already cost up to `timeout × (max_retries + 1)` — the 25-minute ceiling
  `20260813_233134` paid twice — and retrying it buys another 25 on the outcome
  least likely to change.
- **Budget-aware, before the wait.** `pipeline` registers the run's remaining
  wall clock (`budget.remaining`); a retry whose wait the run cannot cover is
  not started and the ORIGINAL error is raised — `budget.py`'s check-before,
  never-after rule applied to the wait. The wait counts as spent: the run is
  working on the gateway's schedule, not blocked on a person, which is the
  distinction `Spend.paused()` draws. It lands inside the caller's
  `usage_scope`, so a retried call is still ONE call's seconds and one call in
  the cost table (only a response that arrived is counted).
- **Cancellable throughout**: the wait sleeps in quarter-second slices through
  `raise_if_cancelled`, so `/stop` ends it at the next poll and `/pause` holds
  it the way it holds everything else.
- **The provider decides.** Local (Ollama) carries no waits: a refused socket
  on localhost is a daemon that is not running, and CLAUDE.md's rule there is
  that a local failure is real. Exhausted retries re-raise exactly what the
  caller saw before this existed, so `call_vision_model`'s degrade and
  `run_pipeline`'s outcome are unchanged.

Every retry puts a note in front of the user (printed when no front end is
listening — `pipeline` emits and never draws). The **vision** call deliberately
does not use this layer: it already degrades to the text path on any failure,
and that path does retry. Not executed against a real overloaded gateway —
the cases drive the real `openai` exception types against a scripted client.

## Lessons across runs — the record was read by people, and only by people

**Nothing in this system has ever survived a run.** Every improvement made off
`self_correction_logs/` was made by a person reading it: `explain_fusion_error`'s
three cases, `_FUSION_PROPERTIES`, `_double_conversions`,
`_list_for_object_collection`, the never-true bottom-face guard, the
`createByReal` sink check. That works, and it runs at the speed of someone
having time to read. Meanwhile **74 of 217 logged Fusion failures are the same
error**, and run N+1 begins knowing exactly as little as run N did — the fifth
build to reach for `face.normal` reaches for it as confidently as the first.
`_retry_block` catches the within-run repeat; nothing catches the across-run one.

`lessons.py` is prime-agent's **continual harness** — durable state that
outlives one session, refined in small evidence-backed steps — with its
mechanism replaced, and the replacement is the point. prime-agent's `/refine`
asks a model to read the trajectory and propose the edits, gated by a second
model. This codebase has watched that arrangement fail three times in the same
shape: the design gate approving 12 of 12 plans on the model that wrote them, a
researcher answering from memory and citing a URL for it, 9 of 12
`design_intent` blocks transcribed from the example. **A model asked "what did
we learn?" will answer whether or not anything was learned**, and a false
lesson is a confident instruction to every future build with no review stage
downstream.

So it is `research.py`'s discipline one tier up: **there the harness fetches
the page and checks the quote against it; here the harness does the reading and
there is no claim to check, because no model is asked.** A lesson is a count
over what the harness itself recorded — Fusion's own error strings and
`check_script`'s own objections — and the evidence is the run ids, carried into
the block.

Six things are load-bearing, and all 22 mutations of them fail
`tests/test_lessons.py`:

- **The bar is two DISTINCT runs, counted per run and never per step.** One
  logged run met `param name is not valid` 31 times and another sent an
  identical `pointOnEdge(0.5)` four times; a step count would promote a single
  bad afternoon into a standing instruction.
- **The signature under-merges on purpose.** Digits collapse (so `3 :` and
  `7 : param name is not valid` are one lesson) and absolute paths are dropped
  (they name a machine), but quoted identifiers are **kept** — `has no
  attribute 'deleteMe'` and `has no attribute 'ShadedWithEdgesVisualStyle'` are
  different mistakes with different answers. Over-merging teaches the wrong
  fix; under-merging just fails to reach the bar.
- **The status test is a WHITELIST**, not a list of statuses to skip. An
  exclusion list mines every status nobody thought to exclude, so a status
  added later starts being read as a failure by a module nobody edited.
- **It teaches what the harness already knows, earlier.** The content is
  `explain_fusion_error` — the same push-knowledge `_retry_block` delivers
  today, except today it arrives *after* the mistake has cost a step.
  CLAUDE.md's argument for push over pull is that the answer is already on disk
  when the error arrives; it is also on disk before it, and two prior runs is
  the reason to believe this build will hit it.
- **Bounded hard, in entries and in characters.** 4 lessons, 1800 characters.
  This sits next to a prompt whose growth is one of the two measured causes of
  runs failing to finish, and a block that grew with the log directory would
  spend that win back. Scoped per agent, the rule `_build_outcome_block`
  already follows.
- **An enhancement, never a dependency.** `self_correction_logs/` is
  gitignored, so **a fresh checkout has no logs and that is the ordinary case**.
  A missing directory, a corrupt `response.json`, an older log layout: each
  ends as a lesson not learned and a prompt unchanged.

Two traps worth knowing, both found by mutation rather than by reasoning. The
first version of the "successful steps teach nothing" section used success
steps with **no error field**, so it passed with the status check deleted
outright — it was asserting that a step with no error yields no lesson, which
is a different and much weaker claim. And the ordering check gave every lesson
the **same count**, which makes `sorted(key=-count)` a no-op that any order
satisfies; it passed with the sort reversed. Both are the vacuity this file
keeps recording, and neither was visible without breaking the code on purpose.

`AI_CAD_LESSONS=0` turns it off.

## Nothing could be compared across runs, which is why the model question never closed

**`_write_outcome` records how ONE run ended. Nothing recorded how RUNS end**,
and its own docstring says why that was right as far as it went: *"Nothing
reads this but a person; it is deliberately plain text for that reason."* So
the record of 58 runs is 58 folders of prose that no tool can group, sort or
difference — and the section above on the loop closing is a list of numbers
counted out of them **by hand**.

That is the whole reason the oldest open decision in this file has stayed open.
This file says the model default has to be settled **by a real run** and not by
`model_bench`; `usage_scope` and `format_usage_table` then made a real run
record what it cost. Both are true and they still do not meet: comparing two
configurations means opening two `summary.txt` files and holding them in your
head, and no run records which models it was even using. **Nothing here has
ever been able to answer "did that change help?"** — not for want of a
measurement, but for want of anywhere the measurements could meet.

`ledger.py` is Meta-Harness's `evolution_summary.jsonl` (Lee et al., 2026) with
its mechanism replaced, the same swap `lessons.py` makes on prime-agent's
`/refine`: **the harness does the reading and no model is asked anything.** One
JSONL row per run — `reached`, `ended`, steps/scripts/failures, seconds,
tokens, calls, and the models and switches THAT run used — appended from inside
`_write_outcome`, which is already the funnel every exit passes through.
`python ledger.py` groups the rows by configuration and prints the comparison.
See `META_HARNESS.md` for the full mapping, **including why the outer search
loop that paper is named after is deliberately NOT built here**: its own
onboarding screens out a domain with no measurable success metric, and by that
test this system does not qualify until runs start finishing.

Six things are load-bearing, and all 24 mutations of them fail
`tests/test_ledger.py`:

- **The configuration is stamped at RECORD time, never at read time.** A reader
  filling a blank config from `llm.MODEL` would relabel every historical row
  with today's setting, and the table would then report that the change made no
  difference — the one conclusion it is structurally incapable of reaching.
  Every unit check written against `ledger.row()` passes with that mutation in,
  because rows built that way already carry the current config; the check that
  catches it writes a row naming a *different* model.
- **A configuration with one run is printed and never ranked.**
  `MIN_RUNS_PER_CONFIG` is 2, `lessons.MIN_RUNS`' number and reasoning — the
  smallest number that can mean "again" — and the evidence is already in this
  file: the same three briefs on the same model, two runs an hour apart,
  measured a **24x** spread with nothing changed but the queue. A table that
  ranks two configurations on one run each ranks the queue. The spread travels
  with the median for the same reason, and an equal-sized test fixture passes
  with the floor deleted, so the fixture is deliberately lopsided.
- **The score is how far the run got**, an ordinal over `STAGES`, because
  nothing completes and a pass/fail column would read 0/58 forever and could
  not tell an improvement from a regression. The median is **`median_low`**: a
  stage index is an ordinal, so the average of two stages is not a stage, and
  an even run count printed `?` in the reached column. Found by rendering the
  table, not by reasoning about it — the lesson the GD&T logo and the settled
  row chip both taught.
- **`ended` is carried verbatim and never collapsed to success/failure**, since
  `budget.py` is explicit that a spent budget is a third outcome word: reaching
  a limit is not a verdict. Folding it into "failed" files every stopped run as
  a bad design.
- **A label names what differs BETWEEN rows, not what a config contains.**
  `describe()` states a configuration completely and is right for one row and
  wrong for a table: `NVIDIA_VISION_MODEL` differs from the base model on every
  configuration *by construction*, so describing each row in full printed the
  same 38-character constant on every line, and `code=`/`review=` then repeated
  the model twice more — the columns the table exists for were pushed off the
  edge. Also found by rendering it. A field the display cannot render still
  splits the group, because `config_key` is the whole dict.
- **Best-effort, and an enhancement rather than a dependency.** A missing file,
  a corrupt line or a row from an older schema each cost one row. **JSONL for
  exactly that reason**: a half-written append costs its own line where a
  truncated array costs every row ever recorded. It is written *after*
  `summary.txt` so a failure in one cannot take the other, and an unwritable
  ledger must not raise out of a run that was already ending badly — both are
  tested.

The trap worth knowing: **every unit check in that module passes with the
`ledger.record(...)` call deleted from `_write_outcome`** — the same miss this
file records for the settled-row chip at `_settle` and `format_history` at
`run_builder`. The last section of `test_ledger.py` drives the real
`_write_outcome` down all four exit paths and asserts on the file it leaves
behind, including that build attempts are summed across *every* attempt rather
than read off the latest.

**The row also carries ADOPTION now, and nothing could answer that before.**
Both savings this system has — the recipe/topic trim and `run_actions` —
arrive only with marked plans, and this file asks for "a second marked run" in
several places while having no column to read one from. Four integers:
`marked` and `plan_steps` are the planner's half (how much of the plan named
an action), `actions` and `batches` the builder's (catalog actions executed,
and turns that ran more than one). `python ledger.py --rows` prints them; a
prose run reads `0/8  0  0` and a marked one `9/9  17  4`.

Three things about it are load-bearing:

- **They are OUTCOME, never configuration**, and `config_key` is the whole
  config dict — so one of them filed there would put a marked run and a prose
  run of the SAME models in different groups, halve the evidence on both sides
  and defeat the comparison. That mutation was MISSED by a fixture that set
  the fields on a finished `Row`, because the config is stamped inside
  `row()`; the check builds both rows through the real constructor now.
- **They are absent from the grouped table on purpose.** That table compares
  configurations, and how much of a plan carried markers is a property of the
  run rather than of the models it used — a column there would average two
  different questions together.
- **A batch counts as ONE turn, counted on its first element.** Every element
  of a batch carries the same `batch_size`, so counting `> 1` counts scripts
  instead of turns and reports a three-action batch as three. That mutation
  fails the suite, as does dropping the counting from `_record_outcome` and
  dropping the wiring from `_write_outcome`.

The planner's half is read off the plan the run ENDED with, which is a stated
limit rather than an oversight: a run that replanned records the last plan's
markers, not each attempt's. A per-plan column is not something a table across
runs could group, and the question these exist to answer — is the planner
marking at all — is answered either way.

`AI_CAD_LEDGER=0` turns it off.

### The numbers this file states about itself are pinned now

Two of them were wrong. This section opened by giving the phase cap as 60 and
the builder loop as 40 while the code held **90** and **60** — both
stale since the 2026-08-19 raise, which this file records **elsewhere in the
same breath**. So one section argued its arithmetic from 60 steps and another
tabulated 90, and which figure a reader took depended on where they opened it.
The prompt sizes were pinned after going stale the same way; the constants
were pinned by nothing.

`test_contracts` derives the list rather than holding one: every ALL-CAPS name
this file writes in backticks that resolves to a NUMBER on one of the eight
modules is checked against every figure stated for it — **21 claims across 16
constants** today. A constant added later is covered the day it is first
mentioned here, which is the property the hand-written lists in this suite
kept failing to have.

**A LEADING UNDERSCORE IS STILL A CONSTANT**, and for a long time it was not
scanned: the pattern required the name to start with `A-Z`, so every private
constant this file quotes a figure for was silently unpinned — the staleness
this section exists to stop, hiding in the scanner rather than in the prose.
Widening it found no drift, which is the good outcome and not a reason it was
safe to leave: the figures in these two sentences were themselves stale by
seven claims and four constants when it was widened, and nothing had noticed.

Only two claim shapes are matched, `` `NAME` is 5 `` and `` `NAME` (5) ``, and
that narrowness is deliberate: this file is full of derived arithmetic
(*"90 × 50.8 = 4572"*), and a scan for any number near a name would report a
correct calculation as a stale constant. Both directions are mutations that
fail — the original drift put back, and the code moving while the prose does
not.

Historical figures are left alone and should be. *"ran the full 40-step cap"*
describes a run that happened under a 40-step cap and is still true; what was
wrong was the present tense. The check cannot tell those apart — it caught
this section's own QUOTATION of the stale sentence, which is why the wrong
figures are described here rather than quoted with the name in backticks.
Read that as the tolerance it is: a claim written in the pinned shape is
asserted to be current, so a historical one has to be written some other way.

## The benchmark had no held-out set, and everything had been tuned against it

`model_bench.py --design` is the one scored benchmark in this repo, and
**everything about it has been tuned against its three briefs**. This file
records that the mug brief came back as a verbatim transcription of
`EXAMPLE_PLAN`, that the example was then rewritten, and that `_intent_findings`
exists because of what those briefs returned. That is legitimate work on a
search set, and it is also exactly how a search set stops measuring anything: a
clean score on it now says the tuning landed, which is a different claim from
the planner having improved.

Meta-Harness's answer is validation-only search plus one explicit finalisation,
and its own suite asserts the discipline mechanically rather than trusting it.
`--design --final` is that, **additively** — the three existing briefs stay the
search set and an ordinary `--design` run is unchanged, while `--final` also
grades three held-out briefs nothing has been tuned against. They are chosen
from `FAMILIES` entries the search set does not reach, so they exercise
different check paths: a pen cup (a vessel with a wall range and no handle), a
coaster (stands without being a vessel at all) and an enclosure (the one family
whose interior height the table deliberately does not pin).

Two traps, both the vacuity this file keeps recording. Asserting on
`DESIGN_BRIEFS` passes with the held-out set wired into the default path, so
the check drives the real `run_design_bench` with `probe_design` replaced and
asserts on the briefs that actually reached it. And asserting that
`probe_design`'s parameter defaults to `None` says nothing about what `None`
resolves to — it passed with the default rewritten to `DESIGN_BRIEFS +
HELD_OUT_BRIEFS`, because the fake reimplemented the resolution. The real
`probe_design` is now driven against a client that refuses every call, purely
to see which briefs it walks.

## Research — the only source of numbers that describes THIS object

Every dimension in this system used to come from one of four places, and none
of them was the object itself: a number the user gave, a number their
constraint forces, the typical range for the family in `design_knowledge`, or a
derivation from a number already in hand. That builds a *standard* coffee mug
and cannot build *that* vase, or a bracket for a Raspberry Pi 5 — 85 x 56 mm,
holes 58 x 49 mm apart, numbers no design rule derives. The alternative was a
model big enough to have memorised them, which is both the expensive answer and
the stale one.

**The browser is not the feature; the check is.** An agent asked to research
dimensions answers from memory unless something stops it, and a remembered
number carrying a URL is *worse* than an admitted guess, because everything
downstream then treats it as looked up — the same failure this file already
records for the design gate, where 12 of 12 plans were approved by a reviewer
running the same weights that wrote them. So `research.py` is `design_checks.py`
one stage earlier and for a different claim: the harness fetches the pages
itself, the agent must answer with a `source` and a verbatim `quote`, and
`verify()` checks the quote is in the fetched text and the number is in the
quote (units converted, so "8.5 cm" supports 85 mm). VERIFIED outranks the
family table and never outranks the user; RECALLED / MISQUOTED / UNSUPPORTED
travel on in those words, and every receiving prompt is told to treat them as
guesses. `summary.txt` records the verdict per fact, so a wrong dimension is
traceable to the sentence it came from.

A real quote cited against the wrong URL is **re-attributed, not failed** — an
agent copying a URL out of a prompt drops a query string often enough that
failing on the citation alone would reject genuine reading, and the number is
evidence either way. What must not survive is a citation nobody can follow, so
the corrected source is written back with a note.

Six things are load-bearing:

- **The trigger is deterministic and costs nothing.** `should_research` reads
  the brief for a link, a proper noun, or **an object the knowledge has no
  entry for**, with no LLM call, because asking a model "is there anything to
  research here?" spends 60-1000 s to answer "no" on most runs.
  **The third of those was missing for a long time, and it is the one that
  matters most**: the first two fire only when the user names something
  specific, so *"design a tape dispenser"* — no link, no product name, and no
  row anywhere in `design_knowledge` — reached the planner with nothing to
  reason from and got a mechanism that could not work. See **A grip is not a
  loop** below for that run. `KNOWN_OBJECTS` is the vocabulary the knowledge
  covers and its ABSENCE is the signal, so a new object costs one research
  stage rather than a plan built on invented numbers.
  Researching a brief the tables DO describe is not merely wasteful, it is
  harmful — it imports one particular product's numbers into a design that
  should not have them — which is why the third trigger is scoped to what the
  knowledge cannot describe rather than to "generic" briefs at large, and why
  `researchAgent` is told which of the two jobs it has (**THE TWO JOBS**): a
  named product wants that product's specification, an object class wants what
  such a thing normally measures.
- **The false-positive direction is the one that matters**, so every brief in
  the logged record is driven through `targets()` demanding silence — the same
  discipline `test_design_checks` applies to the design rules. Two of the rules
  that keep it quiet were **found by mutation, not by reasoning**: emptying the
  stoplist and disabling the measurement pattern both left every test passing.
  The stoplist turned out to matter for **uppercase units** (`20 MM` is shaped
  exactly like `IKEA`) and not for the case its comment claimed; the
  measurement pattern was **unreachable** and is gone, since a token starting
  with a digit already fails every name test. A third, `_capitals_mean_
  something`, exists because no stoplist of common nouns is ever finished —
  "Design A Standard Coffee Mug" is a title-cased generic brief, and the share
  of capitalised words is what separates it from a brief naming a product.
  If you touch the trigger, mutate it and watch the tests fail.
- **The stage costs ONE agent call in the normal case.** A link in the brief is
  fetched *before* the researcher's first turn, so that turn already has the
  page. Capped at `MAX_RESEARCH_STEPS` (4) — every other budget in this file
  exists because a loop that cannot stop is what kills these runs, and this one
  sits in front of every other stage, where the user waits with nothing yet on
  screen.
- **The pages never leave the stage.** ~8 KB of page text per source enters
  exactly one prompt; a few hundred characters of checked facts go downstream.
  Carrying the pages instead would undo the context-economy work this file
  spends a section on. `test_contracts` pins that `page_block` has one call
  site and that the rendered block does not contain the page.
- **Fetched text is untrusted data**, framed as such where it appears, and the
  quote check is what bounds it: an injected instruction can at most become a
  quoted claim attributed to the page it came from. The fetcher also refuses
  loopback / link-local / RFC1918 addresses **on every redirect hop**, not just
  the URL the agent gave — an agent following a search result is not the same
  trust boundary as a person clicking a link. A DNS failure is not treated as a
  refusal when a proxy is configured, because there DNS is the proxy's job.
- **Nothing here may fail a run.** Research is an enhancement over a pipeline
  that worked without it, so `stage_research` swallows everything but a
  `PipelineCancelled`: no network, a dead link, a PDF, a page of JavaScript, a
  malformed agent answer all end with a note and a run continuing on the
  dimension tables. `test_contracts` asserts the shape of that except clause,
  because narrowing it is the natural-looking edit that breaks the contract.

**The researcher also SEES the product photo, and the rule that makes that
safe is that a picture proves provenance and never scale.** When a page names
its own image (`og:image`, schema.org `image`, the widest `srcset` candidate)
the harness fetches it, re-encodes it through Pillow — a `Content-Type` is a
claim, decoding is the proof — downscales it, and attaches it to the
researcher's call. Claims read off it are `OBSERVED`, a status that is
deliberately **not** a tier of `VERIFIED`: a quote is checked character by
character and nothing equivalent exists for an image, so inventing a weaker
check that still returned VERIFIED would dissolve the one distinction this
module exists to hold. What the harness *can* prove is that the picture was
fetched in this run, and `OBSERVED` asserts that and no more. The rule that
follows is enforced, not merely asked for: **a fact citing the photo and
carrying a `value_mm` is rejected** (`UNSUPPORTED`), because a photograph has
no scale in it and a size taken from one is a guess wearing the authority of a
fetched image. `OBSERVED` is also excluded from `unverified()` — filing it with
the guesses would tell every later stage to discount the object's actual form,
which is the whole reason the photo was fetched.

**The fetched photo then becomes `ctx.reference_image` when the user attached
none — and only when it came off a page the USER linked** (see **One run,
thirteen causes**: a page the harness searched for is a picture of what the
part goes round, not of the part). That is where it earns its keep for free: `ctx.ref_photo()` is already
wired to the planner, the design gate and the materials stage, and composited
into the reviewers' contact sheet as the `WANTED` cell — the cell that was
empty on every "copy this one" request until now. **The user's own photo is
never overwritten**, and that is not politeness: the two are different claims,
one a statement of what they want and one evidence about what the linked object
looks like. `ctx.photo_is_researched` tells the prompts which they hold, via
`_photo_origin` — four prompts asserted "the user attached the photo", which
stopped being true the moment this landed, and that is exactly the class of
false claim `test_contracts` exists to catch. Off with
`AI_CAD_RESEARCH_IMAGES=0`, and off by itself without Pillow.

One Python trap, since it cost an import-time crash: `PipelineContext.research`
shadows the `research` module **inside its own annotation**. In a class body the
assignment executes before the annotation is evaluated, so `research:
research.Research` looks the name up after it has been bound to `None`. Hence
the `from research import Research` alongside the module import.

### The trigger could notice an object and never a NUMBER

Everything above is the harness NOTICING, and it has to stay: `20260821_121808`'s
planner did not know it was missing the tape roll's dimensions — it invented a
mechanism that could not physically work — so a trigger that fired only when an
agent asked for research would have researched nothing at all on the run that
motivated the whole `_unfamiliar` mechanism. This project has measured that
shape twice more: a builder re-sent an identical `pointOnEdge(0.5)` **four
times** without doubting it, and Autodesk's own tips.md concedes a model does
not reliably ask, which is why **PULL** was added *beside* `explain_fusion_error`
rather than instead of it. A pull path only helps an agent that knows it is
unsure, and the logged failures are the opposite.

What the deterministic trigger structurally cannot produce is a **question**. It
reads the brief's head noun and sends the researcher after what such an object
generally measures, before any stage knows which figure the design will need. So
research answered one question — *what is this object* — asked before anybody
knew what they needed, and:

- **`fact.field` is a free-form string that nothing structural reads.** Outside
  `researchAgent`'s own prompt it is consumed in exactly two places, `render()`
  and the `summary.txt` writer. `design_checks.py` reads a research fact
  nowhere. So a VERIFIED `material: stoneware` and a VERIFIED
  `outer_diameter: 85 mm` weigh identically to the harness.
- **`has_reference_evidence()` counts only that SOMETHING was verified**, not
  what — it gates the `replica` fidelity softening on research having happened.
- **Provenance is checked character by character and RELEVANCE is not checked at
  all**, because until a stage could name the fact it was missing there was
  nothing to compare the returned facts against.

`FUNCTIONAL_FIT` had already noticed the hole from the other side. It tells the
planner in capitals that it does not get to invent the article's size and to
"SAY SO AND ASK FOR THEM RATHER THAN ROUNDING" — and the only thing a planner
could do was `pause`, which asks the **user** for a published standard they are
no likelier to know than the model is.

`research` is a tool on `requirementsAgent` and `designPlannerAgent`:
`{"tool": "research", "question": "..."}`, answered by `stage_requested_research`
through the same `_run_research` loop, with the same `verify()` behind it. Job C
in the researcher's prompt, and the question is told to outrank anything the
harness guessed from the brief.

Eight things are load-bearing, and all 15 mutations of them fail
`tests/test_research.py`:

- **The deterministic trigger is UNCHANGED and still primary.** This is added
  beside it. An ordinary brief still costs no agent call to be told there is
  nothing to look up, and an unfamiliar object is still researched whether or
  not anyone asks.
- **The answer reaches the asking stage through `_research_block(ctx)` and
  through nothing else.** `build_prompt` is a closure over the same context and
  every stage that can ask already renders that block, so re-calling it picks
  the new facts up. A second accumulator beside `qa` would have been a parallel
  path only two stages take, where the one that exists is read by every stage
  downstream as well.
- **A request that found NOTHING is recorded and rendered.** Without it the
  agent sees a research block identical to the one it saw before it asked —
  which reads exactly like never having asked — so it asks again and the budget
  goes on learning the same absence twice. It is also the only way a later stage
  can tell a number nobody looked up from one that was looked up and could not
  be found, which is a much better reason to treat a dimension as provisional.
- **`MAX_RESEARCH_REQUESTS` is 2 and REFUSES past the cap**, the rule
  `lookup_api` already follows: a cap that still answers describes nothing. Two,
  because one figure is rarely alone (a roll has a diameter, a width and a core)
  and a stage that has asked twice and still cannot plan will not be rescued by
  a third. The refusal names what to do instead, since nothing changes if the
  agent simply asks again.
- **The slot is counted BEFORE the pass runs.** Counting on success would let a
  dead network buy unlimited attempts at the one thing this budget bounds.
- **Merged, never assigned.** A narrow later answer is no grounds for discarding
  an earlier verified one, and `subject`/`summary` are filled rather than
  overwritten — a request for one bore diameter must not rename the object.
  `skipped` is deliberately not carried across: `render` prints it as the reason
  THE research stage found nothing, so a request that skipped would announce
  that the verified facts already on the record were never found.
- **Nothing here may fail a run**, and a cancel is not a research failure — the
  same two contracts `stage_research` already holds, on a path that now runs
  from inside two other stages.
- **`Targets.__bool__` includes the question, and the CALLER reads truthiness.**
  A request is the case where the three brief-derived fields are routinely all
  empty — a stage asks precisely because the brief said nothing and the tables
  said nothing — so the question is the only thing making the object non-empty.
  Those two halves are one mechanism: mutating either alone fails the suite,
  and mutating both together is an equivalent mutation, recorded in that module
  so nobody re-tests it.

Two traps, both the vacuity this file keeps recording. **Every check written
against the helpers passes with `ctx=ctx` deleted from the call site** — the
miss recorded for the settled-row chip at `_settle` and `format_history` at
`run_builder` — so every case drives the real `stage_plan` and the real
`stage_requirements`, and both call sites are separate mutations. And the
truthiness check first used the brief *"Design a tape dispenser"*, on which
`_unfamiliar` fires and makes the target truthy on its own, so it passed with
`question` dropped from `__bool__`; it takes a brief the tables DO cover, which
is the case the whole path exists for.

**What this does NOT do.** It does not make the returned facts checkable for
relevance — the request gives the answer something to be judged against, and
nothing yet performs that judgement. And no logged run has ever emitted a
request, so the pull path is a hypothesis in the same sense mandatory markers
are: cheap and additive, and not a reason to loosen the deterministic trigger
later on the grounds that the tool exists.

### The choice between `research` and `pause` was a rule only the model reads

`requirementsAgent`'s own prompt already draws the line — "RESEARCH when the
missing value is a FACT ABOUT THE WORLD ... PAUSE when a missing value changes
the SHAPE ... and you cannot infer it safely" — and `FUNCTIONAL_FIT` states the
failure mode outright: told to "SAY SO AND ASK FOR THEM RATHER THAN ROUNDING"
when an article's size is missing, the only tool a planner had was `pause`,
which puts a published standard to a user no more likely to know it than the
model is. That is prose, and this file's own standing lesson is that a rule
only a model reads is a rule nothing enforces — `20260821_121808`'s planner
never asked at all, which is the same gap from the other side.

`research.pause_is_researchable(question)` is the harness's own check on top
of the prompt, and `run_stage_with_pause` calls it on every `pause` a stage
with a `research` tool emits: a question naming a world-fact marker
("standard", "dimensions of", "published", ...) with no ask-the-user marker
("would you like", "should it", "which one", ...) is answered through
`stage_requested_research` instead of `ask_user`, exactly as if the agent had
chosen `research` itself. Three things are load-bearing:

- **Biased hard toward leaving a pause alone.** A false positive spends a slot
  of `MAX_RESEARCH_REQUESTS` on a question research cannot answer while
  leaving the user unasked; a false negative just asks the user something
  research could have answered, which is this system's behaviour up to now
  and costs nothing new. So an ask-the-user marker always wins over a
  world-fact one in the same sentence, and everything else is left as a real
  pause.
- **Gated on research budget, not just on the marker.** Once
  `MAX_RESEARCH_REQUESTS` is spent, redirecting would only ever produce a
  REFUSED outcome and never reach the user — so past the cap the identical
  question goes to them exactly as it always did, rather than the run
  spending its whole `MAX_PAUSE_ROUNDS` bouncing a question research can no
  longer touch.
- **Silent for a stage with no `research` tool.** Only `requirementsAgent` and
  `designPlannerAgent` carry one in `AGENT_TOOL_SPECS`, which is exactly the
  set of call sites that pass `ctx=ctx` to `run_stage_with_pause` — a reviewer,
  the inspector and the critic pass no `ctx` and their pauses are untouched.

`tests/test_research.py` drives the real `stage_plan` rather than the
classifier alone: a `pause` naming a world fact reaches `researchAgent` with
`ask_user` never called, the same question falls through to `ask_user` once
the budget is spent, a genuine preference ("would you like...") is never
redirected even with budget to spend, and a stage with no `ctx` asks the user
regardless of the question — the same "drive the real call site" discipline
this file records for the settled-row chip at `_settle`.

**And a `pause` left standing was invisible to the run log, which is exactly
where debugging this needs it most.** `run_pipeline`'s `log` closure writes a
step once an agent's turn is OVER — fine for research, a builder call, or a
resolved pause, all of which finish in seconds. A `pause` is the one turn that
can block on a HUMAN for however long that takes, and a run cancelled while
one sat open (`20260905_193239`, "Design a lemon squeezer.", `ended:
cancelled` at the plan stage) left no record of the question at all: the
researched fact that preceded it showed up in the log (0/1 verified — a
recalled, unsourced "55 mm" for a lemon's diameter), and the pause that
followed it did not, because `ask_user` blocks before `log` is ever called.
`run_stage_with_pause` now logs the pause as `{"pending": true}` the instant
before it calls `ask_user`, not after — so the exact question survives a
cancel, and the eventual resolved decision still gets its own normal log entry
on top of it. `tests/test_research.py` asserts the ORDER (the log call
precedes the block on the user) rather than only that both eventually happen,
the same trap this file records for `_clock_reason`'s one-call-earlier
warning.

### A `findings` guess was reachable with nothing ever attempted, and it always was

That lemon-squeezer run's `0/1 verified` line was not one unlucky draw.
Auditing every `researchAgent` step ever logged (`tool_counts` over every
`decision.json` in `self_correction_logs/`) found **5 research turns across
every run on record, and 0 of them ever called `fetch` or `search`.** Every
one went straight to `findings` on its first turn; the two that carried a fact
at all reported the same unsourced, unquoted "55 mm" guess.

The prompt already says the honest-guess fallback exists for a lookup that
came back empty — *"if you know something and cannot find it on a page, you
may still report it... with no source and no quote, so it is honestly marked
RECALLED"* — which is right for a search that failed and wrong for a search
that never happened. Nothing distinguished the two, so the VERIFIED/RECALLED
split this whole module exists for was never actually being exercised: the
fallback was reachable on turn one, and every real run took it.

`_run_research` now refuses a `findings` call carrying an unsourced fact
(`_unsourced_facts`, the same tolerance `research.verify` already gives a
malformed entry — not a dict, or a dict with no `source`) unless this pass has
already tried at least one `fetch` or `search`. Three things are load-bearing:

- **Refused, not failed.** The refusal is rendered into the very next prompt
  under its own heading, framed as the HARNESS speaking rather than folded
  into `_qa_block` — that heading says "FROM THE USER" and this isn't one —
  and it costs one turn out of `MAX_RESEARCH_STEPS` (4), the same budget every
  other loop in this stage already spends against.
- **Exempt on the LAST turn.** The prompt already tells the agent a `fetch` or
  `search` now would be thrown away, so refusing there would demand an
  attempt nothing downstream could use — the same one-call-earlier reasoning
  `_clock_reason`'s warning already follows. An unsourced guess on the final
  turn is accepted exactly as before.
- **A search that comes back empty still counts as an attempt.** The gate
  checks whether `fetch` or `search` was ever CALLED this pass, not whether
  either found anything — an object with genuinely nothing published about it
  should reach an honest RECALLED guess in two turns, not be bounced forever
  chasing a page that does not exist.

`tests/test_research.py` drives the real `stage_requested_research` end to
end: an unsourced guess on turn one is refused and the same object's fact
comes back genuinely VERIFIED once the agent actually fetches a page, and the
identical unsourced guess on the run's last turn is accepted rather than
refused into a dead loop.

## The reference photo had no way in, and everything built on it ran empty

**`run_pipeline` has taken a `reference_image` since the reference photo
landed. Nothing ever passed one.** `handle_input(user_input, history)` called
`run_pipeline(brief)`, full stop — so on the request the whole feature exists
for, "make me this," there was never a picture in the run. `llm.REFERENCE_PATH`
named the file it belonged in and was written by nothing;
`tests/test_review_sheet.py` was the only reader of the constant in the repo.

That is not one dormant parameter, it is five mechanisms this file already
describes as load-bearing, all reachable only by calling `run_pipeline` from
Python: `requirementsAgent`'s "treat it as the primary visual description",
`ctx.ref_photo()` feeding the planner and the design gate — *"the two stages
that decide and vet the form"* — `_photo_origin`'s claim that the user attached
it, and the `WANTED` cell of the reviewers' contact sheet, which this file
already records as *"the cell that was empty on every 'copy this one' request
until now"*. The research stage's fetched photo, which fills `reference_image`
when the user attached none, was in practice the **only** thing that ever
filled it — so `photo_is_researched` was true whenever a photo existed at all.

`/image` is the missing half. `pipeline.handle_input` takes a
`reference_image` and forwards it; both front ends hold a `tui.Attachment` and
hand it over on every run.

Five things are worth knowing before touching it.

- **The dialog is an enhancement, never a dependency** — the bargain
  `prompt_toolkit` and Pillow already make here. `filepicker.backends()` is
  empty when there is no desktop session to draw on, which over SSH is *normal*
  rather than broken, so `/image <path>` works with no dialog anywhere in the
  picture and every failure ends by saying so. Native backends first
  (`osascript`, `OpenFileDialog`, `zenity`, `kdialog`) and **`tkinter` last,
  which is about threading rather than looks**: the three native ones are
  separate processes, while tkinter builds a GUI toolkit inside this
  interpreter and on macOS may only be driven from the main thread — and the
  Shell opens the dialog on a worker.
- **On a worker thread, because this app owns the whole screen.** The dialog
  blocks for as long as the user browses; inline, that freezes the transcript,
  the clock and the live stage row behind a window they may take a minute over,
  which reads as the app having hung. The cost is a race the guard closes:
  `submit` refuses to start a run while `picking` is set, because a run that
  read `attachment.path` a second early would build without the photo the user
  was in the middle of attaching — and nothing downstream can tell that from no
  photo at all.
- **An extension is a claim; decoding is the proof.** `research.fetch_image`
  says this about bytes off the internet and a file off the disk is the same
  problem one step closer — a `.png` that is a screenshot of a spreadsheet, a
  HEIC with the wrong suffix, 40 MB from a phone. `attach()` sniffs the magic
  bytes, re-encodes through Pillow and downscales to the same `IMAGE_MAX_EDGE`
  the fetched photo uses. Without Pillow the file is passed through as it is,
  which is tested **with the import blocked** rather than left to a machine that
  happens not to have it.
- **The vision call hardcoded `data:image/png;base64,` for every image**, and
  was right only by accident: everything that had ever reached it was written
  by the add-in or re-encoded by Pillow, and both produce PNG. The first photo
  a user picks off their own disk is the first one that is not — a phone photo
  is a JPEG. `llm.image_data_url` reads the type off the bytes.
- **The photo stays attached across runs**, because a follow-up ("make it
  taller") is about the same object and silently dropping the reference there
  changes what the run is working from. `run_pipeline` already says in the
  transcript that it is using it, which is what makes that safe to leave on;
  `/image clear` detaches, and a **cancelled dialog changes nothing**, so
  dismissing it is not a way to lose the photo you already had.

Two traps found while testing this, both the vacuity this file keeps recording.
The check that the vision call no longer hardcodes PNG was a substring test
over the function's source — which is satisfied by the **comment** explaining
why the old prefix was wrong, and passed with the bug put straight back; it now
reads the string literals out of the AST. And in `test_tui_shell`, two
`/image` cases opened with a `lambda s: True` predicate, which is not a wait:
the command was sent before the app was reading, never ran, and the check for
`/image clear` **passed on the state the shell starts in**. The stale script
thread then sat in its wait until the timeout and sent its text into the *next*
drive's pipe, which is what made a later case attach a photo it never asked
for. One drive now, every step waiting on something that is false at t=0.

## The models can run on this machine, and a provider is not a model name

`/local` switches every text role to `qwen2.5-coder:7b` served by Ollama;
`/cloud` switches back. **There is no Ollama code anywhere**, and that is the
point rather than a technicality: this file's standing rule is to keep
everything provider-agnostic through the `openai` client in `llm.py`, Ollama
serves an OpenAI-compatible `/v1`, and so a provider is four model names, a
base URL, a key and a retry budget. Every path below `llm._get_client()` is
untouched — the same `chat.completions.create`, the same `chat_messages`, the
same `message_text`, the same `parse_agent_output`. What would break the rule
is a second SDK or a branch in the call path, and there is neither.

**Why it is `/cloud` and `/local` and not `/model <name>`.** The thing that
moves is not a name. It is the base URL, the key rule, the retry budget, the
`/no_think` system turn and whether a vision model exists at all — and this
file's own worked example of that is `NVIDIA_MODEL` and `NVIDIA_NO_THINK`,
which "are one configuration and changing one without the other lands on a
combination nothing has run". `qwen2.5-coder:7b` is not a reasoning model and
never saw Qwen3's `/no_think` convention, so leaving that switch on would send
a stray slash command as a system turn on every call of the run. The provider
is a frozen dataclass and `use_provider` is the only way to apply one, so half
a switch is not expressible.

Six things are load-bearing, and all 18 mutations of them fail
`tests/test_providers.py`:

- **`pipeline` no longer COPIES the model names, and that copy was the bug.**
  `MODEL = llm.MODEL` and its three siblings were read once at import, so
  `/local` would rebind `llm.MODEL` while `model_for` kept routing every agent
  to a cloud model there was no longer a client for. It is exactly the drift
  `model_for`'s own docstring already records — the routing rule written out
  twice and the copies disagreeing — one level up. The routing reads through
  `llm` at call time and `test_contracts` pins that no module-level copy comes
  back, because every sentinel check in that file passes with the copy in place:
  the copy shadows the thing the sentinels patch.
- **A provider that HAS no vision model is not a vision model that failed, and
  the two must not cost the same.** `VISION_MODEL` is `None` locally and
  `call_vision_model` takes the text path immediately. Attempting it instead is
  the bill `20260813_233134` paid twice — 1646.8 s and 1553.3 s, 51% of that
  run's model time, for two reviews that came back text-only anyway, because a
  dead vision model exhausts the whole client retry budget before degrading.
  The note says which of the two happened, since "unavailable" reads as an
  outage a user might wait out.
- **The retry budget belongs to the provider.** `max_retries=4, timeout=300.0`
  is tuned for a shared gateway this file measures at a 24x latency spread. On
  localhost a failure is a real failure — the daemon is down, the model is not
  pulled, the machine is out of memory — and four retries at five minutes each
  is twenty minutes of nothing, the same shape as the vision bill above.
- **The timeout is measured, not copied.** On an M-series Mac (6.4 GB resident,
  100% GPU) the model prefills at roughly **100 tokens/s**: a cold
  10,484-token builder prompt took **81.1 s**, 6,800 new tokens on an
  already-warm prefix took **70.7 s**, and the same prefix with a short new
  suffix took **0.5 s**. Ollama reuses the KV-cache prefix, so what is paid for
  is NEW tokens — which makes the context-economy work above (`_trim_recipes`,
  `format_history`'s elided scripts) worth MORE here than on the cloud, not
  less. 600 s is a ceiling over the worst cold case, not an expectation.
- **The context ceiling fits, with less room than the cloud has.** Ollama
  0.32.9 loads this model at its full **32,768** (`ollama ps` reports the
  figure it chose), so nothing is silently truncated — worth re-checking on any
  other machine, because an older Ollama defaults to **4,096** and a truncated
  prompt reads as a model that has stopped following its instructions rather
  than as a configuration error. Measured at 3.74 chars/token on this
  tokenizer, the builder's prompt is ~9.9k tokens at step 1 and ~19.6k at step
  40: about 1.7x headroom in the worst measured case.
- **Local is probed and cloud is not.** The two ordinary local failures — the
  daemon is not running, the model is not pulled — are cheap to detect over a
  loopback socket and each has an exact one-line fix, so the switch is REFUSED
  and the line printed. That is deliberately not the bargain `/image` and
  `/awake` make: a missing file picker costs a dialog, a missing model host
  costs the run forty calls in, wearing the same error text as the gateway
  outage the top of this file says not to treat as a bug. Cloud is not probed
  because it is a RESTORE of the configuration the process has been running
  under, and because this file already records that being listed is not being
  usable — three of the eight models probed on 2026-08-14 were listed and
  returned 404. The hint is keyed on a `cli` field the provider DECLARES, not
  on its base URL matching a constant: the port is overridable, and a
  URL-keyed hint goes quiet for an Ollama host on any other port, which is how
  the test caught it.

**A switch is refused while a run is working**, and that is not politeness. The
models are read per call, so switching under a live run moves it between hosts
mid-stage — and `ledger.row` stamps ONE configuration at the end, so whichever
was in force last would be recorded as the configuration that produced the
whole run. A row naming a model half the run never used is worse than no row.

**The ledger records the provider, and old rows are recovered rather than
inferred.** Two hosts can serve the same model NAME, so grouping on the names
alone is correct only for as long as nobody's catalogue collides — a property
of somebody else's naming rather than of this code. `config_now` therefore
stamps `provider`, and `normalised()` fills a MISSING one from the frozen
constant `PRE_PROVIDER`. That is the narrow exception to this file's "never
fill a blank at read time" rule and the distinction is the danger the rule
names: what must not happen is a reader filling a field from `llm.MODEL`,
because that tracks TODAY'S setting and would relabel history with it. A frozen
constant cannot, and before this landed there was exactly one host a run could
have used. Without the recovery the two runs that settled the current model
default would sit in a different group from every future cloud run, halving the
evidence on both sides of a table whose floor for ranking anything is 2.

### What it is measured to do, and what that does not say

`python model_bench.py --local` runs the same probes against Ollama, because
the switch is one object: pointing `llm` at the local provider before anything
reads `llm.MODEL` is the whole implementation of the flag.

| | |
|---|---|
| the mechanical contract | passes, **2.2–4.3 s** median |
| `--design`, the real planner prompt on 3 briefs | **1 of 3 clean** — two returned **D2** |

**Both of those D2s are the prompt's own worked example, transcribed.** That is
the failure this file already devotes a section to: 6 of 12 logged plans
returned `EXAMPLE_PLAN` verbatim, `_intent_findings` exists because of it, and
this file says the string-equality check is load-bearing and must not be
removed on the grounds that the example got better. A 7B model reproduces it on
two briefs of three, which is the strongest confirmation yet that the check is
carrying real weight — and the reason not to read "passes the contract in 2.2 s"
as "can plan a part". The contract is mechanical. Nothing here has measured
whether this model designs well, and no local run has reached the ledger.

**Do not read the speed as a reason to move the default.** The rule this file
sets everywhere else applies unchanged: the default is settled by real runs in
`ledger.py`, not by a bench, and `MIN_RUNS_PER_CONFIG` is 2. `/local` is a
switch, not a recommendation. What it removes is the requirement to have a
working NVIDIA key and a network to run this at all.

## Design quality (the thing this system is actually for)

Generated CAD fails in a specific way: it satisfies the spec and still looks
machine-made. Four mechanisms exist to prevent that; if you change one, know
what it was load-bearing for.

- **`agents/design_knowledge.py`** — one place for the numbers (ergonomic
  clearances, typical dimensions per object family, process rules, edge
  treatment, the D1–D9 defect rubric). Agents compose it into their prompts.
  Without it, an LLM invents dimensions that are plausible and wrong.
  `FAMILIES` is the checkable subset of the object table **as data**, because
  prose only a model ever reads is a rule nothing enforces. It is a second copy
  of numbers that exist as prose, so `test_knowledge_consistency` parses the
  table and asserts they match — and where they disagree the **prose wins**,
  for the same reason the table beats the general rules.
- **`design_checks.py`** — those rules as arithmetic the harness performs
  itself. `check_plan()` runs at the design gate on the planner's own numbers
  **and on whether its `design_intent` prose was written at all** (see below);
  `check_geometry()` runs after a build on what Fusion reports. A **blocking**
  finding is merged into the review's issues and the harness refuses to record
  a pass while it stands (`stage_design_gate`, `stage_analysis`) — that is what
  separates it from the prompt text that came before, which a reviewer could
  and did weigh away. It matters that the plan side exists at all: the gate is
  the only review that can redesign rather than patch, and it used to judge a
  plan's numbers entirely by reading them, on the *same model that wrote them*.
  The blocking set is deliberately small and the margins wide — a false
  positive reports a fault in a correct part, and nothing here can permanently
  block a build (both loops are capped and fall through to the user), so the
  worst case for a wrong finding is a wasted replan.
  **The whole of it could be switched off by one field arriving in the wrong
  shape, and nothing said so.** `check_plan` opened with
  `if not isinstance(intent, dict): return findings`, so a `design_intent`
  emitted as a *string* — which nothing rejected at the time, because
  `AGENT_TOOL_SPECS` then required only that the field be **present**
  (it checks the type now; see **The agent boundary checks shape** below) —
  returned a clean sheet for every check
  in the file. Not a narrow loss: a plan carrying a 0.3 mm wall, a 12 mm handle
  opening, no hollowing step for a vessel, no finishing step and no envelope
  came back with **zero of its five blocking findings**, and the only thing
  downstream of that is the reviewer this file records as having passed 12 of
  12 logged plans. Nothing about `parameters`, `steps` or the spec ever needed
  the intent to be well-formed, and `check_geometry` has always handled the
  same shape by normalising it (`intent if isinstance(intent, dict) else {}`)
  rather than giving up — so this was an oversight on one side of a pair, not a
  decision. The malformed intent is now itself a blocking D9 naming the type it
  got, and every check that does not depend on it still runs. One finding, not
  six: the four empty-prose notes and the missing-envelope FAIL are suppressed
  in that case, because they are symptoms of it and would bury the fix.
  The trap worth knowing about is how this survived: `test_design_checks`
  already drove `{"design_intent": "not a dict"}` through `check_plan` — and
  asserted only that it *returned a list*. It passed for as long as the
  function returned nothing at all. A degradation test has to assert what still
  works, not merely that nothing raised.
- **The fix above covered `design_checks.py`. It never reached `pipeline.py`,
  which reads the same field first and crashed the whole run on it.**
  `stage_design_gate`'s first line inside the loop is
  `_plan_substance(ctx.plan)`, keying a plan by its buildable substance so a
  replan that changed nothing gets caught before `check_plan` is even called.
  `_plan_substance` normalised with `intent = plan.get("design_intent") or
  {}`, which only replaces a FALSY value — a non-empty **string**, the exact
  shape the sibling fix exists to turn into a blocking D9 rather than a dead
  run, passed straight through, and `intent.get("envelope_mm")` two lines
  later raised `AttributeError`. Not a wasted replan: an uncaught exception
  out of `run_pipeline`, on the one shape the earlier fix was written to
  handle gracefully. Fixed the same way `check_geometry` already normalises:
  `intent if isinstance(intent, dict) else {}`.
  **The plan's other two required fields had the identical gap, in both
  directions, and neither had ever been touched.** `parameters` is documented
  as a list of `{name, value_mm}` objects; a plan emitting it as a dict
  (`{"wall": 0.1, "handle_opening": 5}`) does not crash `_parameters()` —
  iterating a dict yields its KEYS, plain strings, which `isinstance(param,
  dict)` filters out — but it silently drops every parameter, and with it the
  checks that read them: a 0.1 mm wall and a 5 mm handle opening, both
  blocking floor violations, came back clean. The identical silent-clean-sheet
  failure the `design_intent` fix exists to prevent, on a field the fix never
  reached — so `_parameters_shape_findings` reports it the way
  `_unmeasurable_findings` reports an unmeasurable body field: **advisory**,
  because there is no logged run of this shape and a blocking finding with no
  observed case is a replan spent on a hypothesis (same reasoning as
  `_spec_conflict_findings`). `steps` failed the opposite way: documented as a
  list of per-step strings, a plan emitting the whole thing as one block of
  prose was iterated CHARACTER BY CHARACTER — each one-character string still
  passes `isinstance(s, str)` — and rejoined with a newline between every
  character. Every keyword this file matches ("shell", "fillet", a Ø figure)
  is more than one character long, so a plan that genuinely hollows and
  finishes the part came back **FAILING** D1 and D4 — a fault reported in
  correct work, the one failure this module's own docstring says it is most
  careful about. Fixed by using the string directly instead of iterating it.
  All three share one root cause, and for a long time it went unaddressed
  while each symptom was patched where it surfaced: `AGENT_TOOL_SPECS` checked
  that `design_intent`, `parameters` and `steps` were *present*, never their
  *shape*, so only `check_plan`'s own call sites were ever hardened — one
  field at a time, after each had cost a run. **That is now fixed at the
  boundary itself** (see **The agent boundary checks shape** below), and the
  normalisations here stay: they are the second line, and a plan can still be
  constructed by a test or an older log that never crossed it.
  `tests/test_design_gate.py` now drives a non-dict `design_intent` through
  `_plan_substance` directly (the sibling fix's own test never touched this
  function, which is how it went unnoticed). `tests/test_design_checks.py`
  adds the dict-shaped `parameters` and the string-shaped `steps` case to the
  existing "malformed input degrades instead of raising" section — plus a raw
  `int` for `parameters`, which surfaced a second bug while writing the first:
  `_parameters()` did `for param in (plan or {}).get("parameters") or []`,
  and a non-list, non-falsy value (`42`) is not iterable at all, so
  `TypeError` propagated through `check_plan` before the advisory finding
  could ever fire. `_parameters()` now checks `isinstance(raw, list)` before
  iterating, the same guard `_steps_text` uses.
- **`design_intent`** — the planner must commit to archetype, stance, key move,
  finishing and `envelope_mm`, which makes the design *checkable* downstream
  instead of implicit in a list of steps. `envelope_mm` is the one part that is
  checked **arithmetically**: `_envelope_check()` measures the built bounding
  box against it and hands the reviewer the comparison, because "is H/Ø really
  1.12" is the judgement a language model does least reliably. It catches a
  part built at the wrong scale and, more usefully, a swapped axis — the same
  numbers in the wrong order, which a bounding box alone does not reveal.
  Silent when no envelope is declared, so older plans degrade rather than fail.
  **The four PROSE fields are now checked too, and that is what closed the
  largest hole in the system.** `envelope_mm` was the only measured field, so
  for the object the planner's own worked example depicts, the whole mechanism
  was satisfiable by transcription — and it was. Of the 12 logged runs that
  produced a `design_intent`, **9 contained no design**: 6 returned the example
  from `designPlannerAgent`'s prompt back verbatim (every "standard coffee mug"
  run since the example was written, em-dashes and all, numbers swapped to
  match the spec) and 3 answered `"key_move": "None, as it's a simple cube"`.
  **The design gate approved all 12.** Everything below this line — the
  builder, the inspector, the critic, `_envelope_check`, the contact sheet —
  then faithfully built, measured and reviewed a transcription, which is
  precisely the "satisfies the spec and still looks machine-made" failure the
  rest of this section exists to prevent. `_intent_findings` blocks both:
  transcription by string equality against `designPlannerAgent.EXAMPLE_PLAN`
  (which `design_checks` **imports**, and the prompt **renders**, so a checker
  screening for last month's example is impossible), abdication by a regex
  anchored at the field's start. Neither is a matter of taste, which is why
  both can block. Deliberately narrow: exact match after digits normalise to
  `#`, because all six real cases were exact and a similarity threshold would
  endanger every mug intent that arrives at this vocabulary honestly — the
  three logged water-bottle plans are the regression proof that it reads
  design rather than mug-shaped text.
- **The design gate** (`designReviewAgent`, before any Fusion work) — the only
  review that can still redesign rather than patch, because it runs before the
  build. Bounded by `MAX_DESIGN_REVISIONS` and by `_plan_substance`. **Its
  model half rejected nothing for 12 straight verdicts** — 11 with zero issues
  and near-identical wording ("The plan appears to be well-structured and
  follows the design intent"). That is not a reason to delete it, but it is
  the reason every claim about the gate having teeth has to name a
  `design_checks` finding rather than the reviewer. It has since rejected once,
  and that run diverged rather than converging; see **The gate's first
  rejection did not converge** below.
  **Do not "save" the reviewer call on a round the arithmetic already blocks.**
  It looks free, and the argument for it is airtight up to the point where it
  stops being about the right thing: `passed` is `verdict["pass"] and not
  issues`, `issues` already contains `measured`, so with a blocking finding
  standing the round ends in rework whatever the reviewer says — its **verdict**
  provably cannot change the outcome, at 138–700 s a call. But the verdict is
  not what the round spends. The **issue list** is, and it feeds the replan;
  the reviewer is the only participant that can name a defect no arithmetic
  reaches. `test_pipeline_flow`'s own fixture is the counter-example: a plan
  whose step 2 extrudes a straight cylinder while its intent promises a taper
  is blocked by `check_plan` for the *missing shell* and not for the cylinder,
  so dropping the reviewer from that round has the planner fix the shell, keep
  the cylinder, and need another round to hear about it — a planner call and a
  reviewer call spent to save one. This was implemented, measured against that
  fixture, and backed out; the comment in `stage_design_gate` is what remains
  of it.
- **`_brief_block`** — the user's own words go to **every** stage. The brief
  used to reach `requirementsAgent` and stop there, becoming a spec
  (`part` / `process` / `dimensions_mm` / `features` / `constraints` /
  `assumptions`) that carries the numbers and drops the reason for them.
  "Design a standard coffee mug" survives as `part: "Standard coffee mug"`;
  "a mug my father can hold, he has arthritis" has no field to land in — and
  the one number that follows from it, the handle opening, then gets picked off
  the typical-dimensions table like any other. Exactly the loss the reference
  photo had before `ctx.ref_photo()`. **The spec stays authoritative for WHAT
  to build and the block says so**, because a brief is ambiguous by nature and
  `requirementsAgent` resolves it once with the user available to answer; an
  agent re-deriving dimensions from raw text would reopen a closed question.
  Unlike the photo it goes to the builders too — that exclusion is about an
  attached *image* forcing the vision model off `NVIDIA_CODE_MODEL`, and text
  costs nothing.
- **`_build_outcome_block`** — how the last build ended, for whoever acts next.
  `run_builder` computed this and returned a string **all three call sites
  threw away**, so a build that ran out of steps half-done was indistinguishable
  from one that finished: the inspector judged a truncated part as a finished
  attempt and reported unbuilt features as design faults, and the critic
  proposed fixes without knowing which operations had already failed every time
  they were tried. It reaches both reviewers and — the case that matters most —
  the **next build attempt**, because `run_builder` starts every call with an
  empty step list, so a rebuild otherwise re-learns the previous attempt's dead
  ends from scratch. Errors are reported as **recurring**, not "unresolved":
  telling the two apart would need per-script operation tracking, and
  overclaiming would steer the critic away from a fix that does work. Silent
  when a build finished cleanly, and phase-scoped, so the materials builder is
  never handed the geometry build's revolve errors.
- **`_approved_plan_block`** — the critic proposed fixes to a plan it had never
  been shown. `critiqueAgent`'s own prompt says it receives *"the spec/plan the
  build was meant to satisfy"*, and it did not: `_intent_block` carries the
  requirements and `design_intent`, and the plan's `parameters` and `steps`
  stopped at the builder. So the one agent whose entire output is instructions
  **for** the builder was writing them blind to the plan the builder is holding
  at the same time — and its proposals arrive next to that plan under
  *"FIX EXACTLY THESE"*, with nothing to say which wins where they disagree.
  It now gets the steps and the parameter names, and is told to cite the step
  number a fix belongs to, reuse the existing parameter names, and say outright
  when a fix contradicts a step — an unflagged contradiction leaves the builder
  to pick one at random. Geometry only: the materials plan is three fields that
  `_intent_block` already carries in full. This is also the shape `test_contracts`
  guards — a prompt asserting something about the harness that is not true —
  and the cheap correction was to make the claim true rather than delete it.
- **`_gate_history_block`** — the design gate was **the only stateless
  participant in its own loop**. `designPlannerAgent` is handed "DESIGN REVIEW
  REJECTED YOUR PREVIOUS PLAN — FIX THESE" plus the plan it wrote;
  `designReviewAgent` then saw the replan with no record that it had ever
  spoken, so it could not tell a plan that fixed what it asked for from one
  that ignored it and changed something else. With only `MAX_DESIGN_REVISIONS`
  replans, a fresh objection each round exhausts the budget without the design
  converging, which is why the block also tells it that a settled objection is
  settled and a new one needs to be a real defect. **Its first version caused
  the divergence it was written to prevent**, by handing the harness's own
  measurements back as the reviewer's objections and asking it to verify them;
  see **The gate's first rejection did not converge** below.
- **`_plan_substance` — the gate used to pay for a replan that changed nothing.**
  A rejection sends the plan back, and nothing checked whether what came back
  differed. `20260729_154924` ("a standard coffee mug with a handle") spent
  **54 minutes and six agent calls** on three plans that were the same plan.
  The gate was right both rounds and named the same two findings — a taper
  stated as 4° beside Ø85 → Ø60 over H100, which is 7.1°, and an intent
  transcribed from `EXAMPLE_PLAN`. Round two answered by adding the clause
  "with the handle positioned to balance the mug". Round three answered by
  changing "4 deg" to **"3.5 deg"** — *away* from 7.1, toward the example's 3.
  Across all three, **every parameter and every step was byte-identical.** The
  planner was editing the thing being criticised, which is the prose, and the
  measurement runs on the numbers; so the same arithmetic returned the same
  findings and a further round could not have done otherwise. The gate now keys
  each plan by its buildable substance — `parameters`, `steps`, and
  `envelope_mm` because the built part is measured against it — and stops when
  one repeats, handing the findings to the builder exactly as the revision cap
  already does. The four PROSE fields are **excluded on purpose**: rewriting
  them is the behaviour being detected, and including them makes the guard
  blind to it (confirmed — the test fails when they are added). A set rather
  than "the last plan", so an A → B → A oscillation stops too.
  Worth knowing if you touch `tests/test_design_gate.py`: its fake planner
  returned one plan forever, so three pre-existing cases were *relying* on the
  identical replan to reach the revision cap. They now script materially
  distinct replans via `vary()`, because a fake that repeats itself would test
  the stop while claiming to test the cap.
- **`_spec_conflict_findings`** — a plan parameter contradicting the spec
  dimension of the same name. Nothing in `check_plan` had ever compared a plan
  against the **spec**; every other check measures it against the knowledge,
  and `_envelope_findings` reads the spec only to decide whether to *soften* a
  family-range finding. Unlike everything else here this is a **gap, not a
  regression** — driving it over all 19 logged (spec, plan) pairs returns
  **zero** — which is exactly why it is advisory. The blocking tier is for
  defects with a run behind them; blocking on a hypothesis just spends a
  replan. Matched on the exact name after case and separators are stripped, and
  deliberately not loosened: spec and plan names genuinely differ in the logs
  (`body_diameter` vs `body_dia`, `wall_thickness` vs `wall`), so token-subset
  matching is the obvious repair — and it also matches a spec's `diameter`
  against a plan's `hole_diameter`, reporting `20260726_230418`'s Ø67.5 vase as
  contradicting its own Ø4 holes. That false positive is pinned as a test, and
  it fails when the loose match is put in.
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
- **`top_opening_mm2`** — `bbox_fill` proves a cavity *exists*, not that it is
  *open*, and the two weigh the same. A Ø85 × 95 mug with a 3.5 wall fills
  **0.148** of its box open and **0.173** sealed, against a 0.55 threshold, so
  the hollow check passes a shelled-but-lidded canister exactly as it passes a
  correct mug. An observed render was precisely that. A sealed vessel is worse
  than a solid one: it holds nothing and cannot be made, since powder, resin
  and support have no way out. The discriminator is topology, not size — an
  open rim is an annulus (outer loop + inner loop), a lid is a disc with one
  loop — so the add-in measures the hole in the highest planar face. `0.0`
  means measured-and-sealed; `None` means could-not-tell and stays silent,
  with D0 reporting that separately.
  The cause is one line: `fc.add(body)` instead of `fc.add(top)` shells with no
  face removed. Both cheatsheets now show that WRONG/RIGHT pair.
  **And for a long time the number itself was printed to nobody.** The add-in
  measured it, `design_checks` read it, and `format_state_for_prompt` — whose
  own comment says a field the reviewers are told to read and the state never
  prints "is a measurement that reaches nobody" — rendered `bbox_fill`,
  `base_footprint_mm2`, `through_holes` and `max_overhang_deg`, and not this
  one. So the builder got the state back straight after its own shell with no
  sign that it had sealed the vessel, at the one moment the fix is a single
  line and nothing is built on top of it yet; and the inspector, which falls
  back to state-only review whenever the vision call degrades, had nothing
  either. The blocking D4 finding did still fire — but only for a resolved
  **vessel** family, so an unresolved or non-vessel part was sealed silently.
  The state now prints `top opening N mm²` or `TOP SEALED`, `None` stays
  silent (could-not-measure is not measured-and-sealed; D0 says so separately),
  and both builder and inspector state-field lists name it.
  **And the check that was supposed to stop this recurring was a
  HAND-WRITTEN list of seven field names, against the thirteen `_body_info`
  actually emits** — so `top_opening_mm2`, `disjoint_lumps`, `is_solid`,
  `face_count` and `edge_count` were all outside it, and the very field this
  paragraph is about would have gone unnoticed a second time. That is the
  action-id list going stale, in the one place where staleness costs a
  measurement rather than a paragraph. The keys are DERIVED from the add-in
  now and only the RENDERING is written out, so a field added to `_body_info`
  fails `test_contracts` until somebody decides what it looks like in the
  prompt — which is exactly the decision that was skipped.
  **Extended to the other three collections**, because `_body_info` is not
  where the next gap turned up: `_joint_info` had exported `is_suppressed`
  since assemblies landed with nothing reading it (see **A suppressed joint
  is a joint to every check** below). One collection swept and three not is
  the hand-written list again, one level up. The key scan reads **three**
  forms, because these build their dicts three ways — a literal, an
  `info["x"] = ...` assignment, and a `(key, attr)` loop over pairs. A scan
  reading only the first comes back EMPTY for all three and every check below
  it passes vacuously; one reading only the first two silently drops
  `occurrence_one` and `occurrence_two`, which is half of what a joint IS.
  Both are mutations that fail.
  Two tiers, and the split is the point rather than an exemption.
  A MEASUREMENT is a field some check or rubric acts on, and one nothing
  reads is this gap again; DESCRIPTION (`name`, `volume_cm3`, `is_solid`,
  `bounding_box_mm`, `edge_count`) earns its place by orienting whoever reads
  the state and needs no actor. `edge_count` is the honest case that forced
  the distinction — it is exported, printed, and read by nobody downstream,
  since `_genus` counts the edges itself. Naming the two sets separately is
  what stops "nothing reads this" being answered by widening a disjunction
  until it always passes, and the mutation proving that is the one worth
  keeping: putting `top_opening_mm2` into the descriptive set STILL fails,
  because whether a field is printed is asserted independently of whether
  anything acts on it. The absent/`None` half is swept per field too, so a
  formatter that starts reading a missing base as 0 mm² is caught the same
  way — the D0 rule applied to the formatter rather than to a check.
- **`bbox_fill` and `base_footprint_mm2`** in the body state — a bounding box
  cannot tell a mug from a cone (both Ø60×100). Fill ratio catches "you
  revolved a triangle" and "this was never hollowed"; footprint catches "it
  balances on a point". These make stance and shape *measurable*, so review
  does not depend on a weak vision model noticing.
- **`FUNCTIONAL_FIT` and `_cavity_findings` — every mechanism above this line
  measures the OUTSIDE of the part, and a reported mug came back with the right
  diameter, the right height, the right handle and a cavity too shallow to
  drink from.** It reads correctly from every angle that does not look into it,
  and every measured check passes it: the envelope is right, `bbox_fill` for a
  30 mm cavity in a 95 tall mug is **0.44** against the 0.55 that blocks a
  solid, `top_opening_mm2` is genuinely open, `base_footprint_mm2` stands, the
  genus is 1. D4 asked "was this hollowed at all", which a dish satisfies.
  The cause is upstream of the checks: **no logged plan has ever said how deep
  its cavity goes.** `design_knowledge` gave dimensions for the body and none
  for the inside, so the planner wrote "shell it, wall 3.5" and the one number
  that decides whether a vessel works was left to whatever the build produced —
  with nothing to compare against afterwards. So the fix is the plan saying it:
  `FUNCTIONAL_FIT` derives `inner_dia`/`floor`/`cavity_depth`/`capacity_ml` in
  that order and gives the capacity floors, `designPlannerAgent` must state the
  cavity in the step that makes it, and `EXAMPLE_PLAN` carries a `cavity_depth`
  whose 368 ml is checked in `test_knowledge_consistency` against the frustum
  its own Ø78 → Ø65 taper builds.
  **The blocking check is the solid left underneath, and its threshold is set
  from the capacity rather than from tidiness.** On the Ø85 × 95 mug: a 25 mm
  base leaves 334 ml, which is a heavy mug and a correct one, so nothing may be
  said about it; the line lands at a 38 mm floor / 272 ml
  (`FLOOR_HEIGHT_FRACTION`, double the 0.2 the prose asks for), and the
  observed defect at 143 ml sits far past it. Scoped to the vessel families
  whose height the table pins — an enclosure states a wall and no height
  because its interior is set by what goes in it, and a lid with a 5 mm recess
  in a 10 mm shell would trip any floor ratio.
  The capacity comparison is **advisory and one-sided**, because π/4 × d² × h
  is an upper bound on any interior that tapers or necks: coming out *above* a
  stated capacity is ordinary (the example's own taper takes 437 to 368), while
  coming out far below it is a claim no shape delivers. A two-sided band
  reports a necked vase as defective — that is pinned as a test.
  On the built side `_cavity_volume_findings` compares the part's volume with
  the one the plan's own interior implies, since `bbox_fill` measures against a
  constant and cannot see a half-depth cavity. Advisory, and silent until the
  hollowing has actually run — a base body is *supposed* to weigh that at step
  2, and the builder reads these findings mid-build.

**A measured finding must be worded for the agent that receives it.** The same
`design_checks` output reaches a reviewer, which records verdicts, a builder,
which writes scripts, and a planner, which rewrites the plan — and only the
first of the three can "report an issue" or "pass". They all used to get the
reviewer's wording, so the builder in the run above carried a `FAIL D5` and a
−92% envelope for nineteen steps under an instruction it had no tool to obey.
`render(..., audience=)`, `_BLOCKING_ACTION` and `_NOTE_ACTION` now split all
three, and an unknown audience raises rather than defaulting — checked against
**both** tables, so an audience added to one and forgotten in the other raises
instead of reaching a prompt half-worded for somebody else. (The planner did not
merely get the wrong wording; it got **nothing** — see **The gate's first
rejection did not converge** below.)

The builder's wording is the harder half, because **it reads these mid-build,
where several findings are the correct state of a correct part**: there is no
fillet until the finishing pass, no cavity until the shell, and a swept handle
is its own body until the join. So the builder is told what the measurement
means at *its* position in the plan — a step still ahead of it clears itself, a
step already run that did not take must be fixed first. The envelope split is
numeric for the same reason: being *under* the declared box mid-build is normal
(a mug without its handle is ~26% narrow), so only a deviation past
`SCALE_ERROR_FACTOR` — which no unbuilt feature can explain — stops the build.
Getting this wrong would have reported a fault in correct work, which is the
mistake this codebase has now made six times by trusting a general rule over the
specific case.

**The envelope tolerance is asymmetric, and one number was hiding the whole
defect class it exists to catch.** `ENVELOPE_TOLERANCE` was ±10% either way,
justified as *"fillets, chamfers and the planner's own rounding all move the
box a little"* — and for the OVER direction that premise is false. A fillet and
a chamfer only remove material, so neither can grow a bounding box, and
`envelope_mm` is defined as the finished part **including every protruding
feature**. The whole 10% budget was therefore spent on a case that does not
exist, while 10% of a mug's height is **9.7 mm**: five times the entire R2
fillet it was supposedly allowing for. A mug whose handle stood 7.2 mm above
its own rim was handed to the reviewer and the builder as *"Within tolerance on
every axis — the part is the size and orientation the intent commits to. Do not
raise size as an issue."*

**The 2% is measured, not chosen.** Replaying every logged build's successful
steps against its own declared envelope gives 306 axis measurements, 164 of
them over, and the distribution has one clean gap in it: the only overshoot
below **+6.3%** anywhere in the record is `20260803_005214` at **+0.3 mm**, the
planner rounding its own figure. Everything from +6.3% up is a known defect —
the three mug handles proud of their rims, the two sweeps built on the wrong
plane, the 200 mm "20 mm cube", the basketball at 749 mm. Nothing lands
between, so 2% sits in that gap with ~3x clearance on both sides and moves
**seven** real defects out of "within tolerance", including the +10.0% the old
`abs(delta) > 0.10` let through on the boundary itself.
`ENVELOPE_OVER_FLOOR_MM` (1.0) sits under it because 2% of a 20 mm cube is
0.4 mm, finer than the planner states its own envelopes to.

**The builder's marching orders now differ by DIRECTION, not only by degree** —
the same split `render(..., audience=)` already makes, one level down. For as
long as one tolerance covered both, a builder whose part was too big read
*"carry on if the missing size is a feature still ahead of you"*, which is not
merely unhelpful there but backwards. Being over does not clear itself, so it
now says so, and names the two causes with runs behind them (a section diameter
passed to `addByCenterRadius`; a swept path whose ends sit too near the
envelope) plus the one innocent case: every body in the document is measured
here, so a scratch body about to be cut away is legitimately oversized. A gross
overshoot still takes the scale-error branch first, since naming the unit
mistake is the more useful reading at a factor of four.

Three review flaws worth not reintroducing: the design gate must never approve
while listing issues (`stage_design_gate` enforces this in code, because the
prompt alone did not hold); unresolved gate findings are never dropped — the
planner writes them into the plan in one last pass, and what the arithmetic
still blocks is carried to the builder via `ctx.design_notes` (see **One run,
thirteen causes** below for why they stopped going to the builder as prose);
and **a reviewer's verdict is not
the last word on anything the harness can measure** — `designReviewAgent`
defaults to the same `NVIDIA_MODEL` as the planner whose numbers it is judging,
so it shares that model's blind spots by construction. A measurement does not,
which is the only reason the gate can now catch what it approves.

**`NVIDIA_REVIEW_MODEL` makes that default changeable, and until now it was
not.** The routing existed for the builders (`NVIDIA_CODE_MODEL`) and for
vision, and the one role with measured evidence of a problem — 12 of 12 logged
verdicts passed, 11 with zero issues and near-identical wording — had no switch
at all, so "the reviewer shares the planner's blind spots" was a diagnosis with
no available treatment. `REVIEW_AGENTS` routes the design gate, the inspector
and the critic through it; it defaults to `NVIDIA_MODEL`, so nothing changes
until it is set. Two limits, both worth stating before anyone reads a result
into it. It only reaches **text** calls, so with a render attached the
inspector and critic use `NVIDIA_VISION_MODEL` and ignore it entirely — the
stage it actually governs is `designReviewAgent`, which is text-only and is
also the one the 12/12 record is about. And **this settles nothing on its
own**: like `NVIDIA_NO_THINK` before it, it makes an experiment reachable and
does not report its result. The arithmetic in `design_checks` is still what
blocks a bad plan today, and that is unchanged either way.

**The inspector is now told to cite evidence per issue**, which is the half of
the same problem that lives in the prompt rather than the routing. Its examples
already carried evidence — a volume, a bounding box, an absence from the
timeline — but only as a pattern to imitate, and an issue with no measurement
in it cannot be told apart from one the reviewer never actually checked. It is
also told that "could not measure X" is a real answer and not to fail a part
for a check it was unable to run, which is `design_checks`' own D0 rule
(a check that *could not run* is reported rather than passing silently) applied
to the reviewer's own claims. **Deliberately prompt-only.** The enforcement
half — an advisory finding when a failing verdict cites nothing — was not
built, because this file's rule for a new check is that a defective input comes
back blocking *and* a correct one comes back silent, and there is no way to
establish the false-positive rate on real verdicts without a live run. It stays
PROMPTED until there is.

## Every check in this file asks whether the part is CORRECT. None of them ever asked whether it was worth making

Everything above this line is a floor, and the floor is high: proportion bands
per family, hand clearances, a wall that prints, a cavity you can actually
drink out of, an edge that is not sharp, a taper that was really built. A part
clearing all of it is **correct**. Correct is also exactly where every logged
run stopped — 58 runs of objects that are recognisably the thing that was asked
for and that nobody would look at twice. The user's own words for the one that
prompted this: *"the output is technically fine, but it's not the best"*.

**Nothing in the knowledge ever asked for more, so nothing in the plans ever
offered more.** `design_intent.key_move` comes closest and asks for the
ORGANISING idea — the taper, the single continuous curve — which is about the
form holding together rather than about anything having been thought about. A
plain shelled cylinder with an unbroken taper is a perfectly good key_move and
a completely generic mug. The other three prose fields are worse: `archetype`,
`stance` and `finishing` can each be answered correctly by describing the
generic member of the family, and every one of the 37 logged plans did.

**So the smallest possible addition: one more field.**
`design_intent.signature` names the ONE considered detail that makes this
object better than the generic one — a recessed foot ring, a thumb rest, a
grip band, a cut-down front — and `agents/design_knowledge.py`'s
`SIGNATURE_MOVES` is the knowledge that answers the question, per family, as
the KIND of move rather than a menu. That library exists because the previous
state of affairs was an LLM being asked for taste with nothing to reason from,
which is the same failure `PROPORTION_LIBRARY` was written to fix for
dimensions.

Four things are checked and all 18 mutations of them fail
`tests/test_design_checks.py`:

- **Missing, a mood, or a refusal — each blocks.** These are instruction
  following rather than judgement, which is why they can block a field with no
  runs behind it: the prompt states all three, and "ergonomic and refined"
  names no feature, commits to no size, and can be pasted onto any object ever
  made. The number is what carries the weight — *a signature is a feature with
  a size on it*, and the size is what proves it was decided for this part
  rather than admired in the abstract.
- **A signature no step builds blocks too, and that is the one worth having.**
  The sentence goes in the intent, the number goes into nobody's step, the
  builder builds the generic object, and **every measured check downstream
  passes it** — because all of them measure whether the part is correct, and it
  is. This is not hypothetical in its built form: `_form_findings` exists
  because three logged vessel plans promised a taper "unbroken from rim to
  foot" and all three built a straight cylinder.
- **Two independent signals, and BOTH have to be absent before it speaks.**
  The words, matched on a shared four-character prefix, and the numbers,
  matched exactly. Either alone fires on ordinary coincidence in the other
  direction — every vessel plan says "rim" somewhere, and 2 and 12 turn up in
  every parameter list. `_SIGNATURE_STOP` is what makes the word half mean
  anything: without the measurement vocabulary in it, "8 flutes 1.5 **deep**"
  matched the shell step's "the inside runs 91.5 **deep**" and the check went
  quiet on a plan that cuts no flutes at all. A word two texts share because
  both state a size is not two texts describing the same feature. The stoplist
  is otherwise kept SHORT and every noun that could name a part of an object
  stays out of it, however common — `rim`, `foot`, `edge`, `face`, `base`,
  `handle` — because a word struck off is a chance to report a plan that
  builds exactly what it promised.
- **The built side is `_articulation_findings`, and it is ADVISORY.** A
  signature is by definition a feature, and every feature of that kind adds
  faces, so a finished part sitting at or under `PRIMITIVE_FACES` did not get
  one: you cannot put a foot ring on a three-face cylinder. That much is
  certain. What is not is the one shape it would be wrong about — a signature
  that is purely a silhouette move ("the waist narrows to Ø68") adds no face —
  and no logged run has produced this defect at all, since no plan ever carried
  a signature. The blocking tier is for defects with a run behind them, the
  rule `_spec_conflict_findings` already follows. Gated on the finishing pass
  having RUN, because a builder reads these mid-build and a base solid is
  supposed to be three faces at step 2.

**Measured before shipping, and that is what settled the blocking tier.** No
logged plan carries a signature, so the unbuilt condition was driven over the
four prose fields that do exist — each of them a planner's own description of
the part its own steps build, so a finding on one is the check misfiring on
real prose. **148 field/plan pairs across the whole record, 0 fired.**

**And the built side has a number of its own, which is the clearest single
statement of the problem in this file.** Of the 80 logged states whose timeline
already carries a fillet or a chamfer — parts that had reached their finishing
pass — **41 sit at or under `PRIMITIVE_FACES`**, one run holding at 4 faces for
eleven consecutive steps. Half the finished geometry in the entire record never
got past the cylinder or the block it was revolved or extruded from, and every
one of those parts passed every check in `design_checks.py`.

Three traps, and two were found by mutation rather than by reasoning.
`_shares_a_word` was first written as "does either word start with the other",
which reads as though it covers `flute`/`fluted`/`flutes` and does not —
**`fluted` and `flutes` are the same word and neither is a prefix of the
other**, so the rule was replaced by a shared-prefix length. The four-character
floor is load-bearing at the other end too: at three, `cap` merges with
`capacity`, and nothing in the tests distinguished 3 from 4 until a case was
written for it. And the abdication branch could be **deleted outright** with
every test still passing, because a bare `"None"` has no digit in it either and
the number check below caught every case while reporting the wrong reason —
the fix is a case that abdicates *and* carries a number.

One interaction worth knowing about, because it is the first time a prose field
has ever been checked. `_plan_substance` deliberately excludes the prose from
its key, since rewriting prose is what a planner does INSTEAD of redesigning.
`signature` is now in it anyway, for `envelope_mm`'s reason rather than as an
exception: it is a field the harness MEASURES. The argument in that function's
own docstring — *a further round cannot do what the previous one failed to do,
because the same arithmetic runs on the same numbers* — held for every check
that existed when it was written, and stops holding for a plan that answers a
missing-signature block by naming a detail its steps already build. Excluding
it would stop the gate on the round the planner got it right.

**What this does not do**, and the honest limit is the same one this file
records for the inspector: it raises the floor by forcing every design to
commit to one differentiator and to actually build it. It cannot tell whether
the differentiator was worth choosing. That judgement needs a working vision
review, and `analysisAgent` and `critiqueAgent` have between them run on two
builds in the whole record — so the aesthetic half is still bottlenecked on the
loop closing, not on anything in `design_checks.py`.

## Every check measured the part that got built. Nothing asked whether it was the part that was ASKED for

`requirementsAgent` produces a six-field spec — `part`, `process`,
`dimensions_mm`, `features`, `constraints`, `assumptions` — and its own
contract says `features` carries *"each hole, slot, pocket, boss, fillet,
chamfer, wall, with its size and position in mm"*. That is the structured list
of everything the user asked for beyond how big the thing is.

**`design_checks.py` read two of those six fields.** `part`, to resolve the
family, and `dimensions_mm`, in `_spec_conflict_findings`. A grep for
`"features"` in that file returned **nothing**, and so did `"constraints"`.

So a brief saying *"a mug with two Ø5 drainage holes in the base"* became a
spec entry naming them, the planner could drop them, and **every measured check
in this file passes the result** — it is hollow, it stands, it is in
proportion, its wall prints, its handle joins and bites, its cavity holds
enough, its edges are broken, its silhouette was really built, its signature is
dimensioned and in the steps. The part is flawless and it is not the object
that was requested. The only thing between that and a delivered part was
`designReviewAgent`, which this file records as having approved 12 of 12 logged
plans, 11 with zero issues and near-identical wording.

**And the same hole was open one level up, in the knowledge.**
`PROPORTION_LIBRARY` ends with a paragraph in capitals — *"DEFINING FEATURES
ARE NOT OPTIONAL. Each family has features without which the object is not that
object: a mug has a handle and a flat base, a vase has an opening, a bracket has
mounting holes, a lid has a lip. If the brief names the object, those features
are required even when the brief never lists them — and if the brief names one
explicitly, dropping it is a build failure, not a simplification."* Nothing read
it. By this file's own standing verdict that is a rule nothing enforces, and it
is the same sentence `FAMILIES` exists to answer for dimensions: *"a rule only a
model ever reads is a rule nothing enforces."* A mug plan with no handle step
was a correctly-proportioned, correctly-walled, correctly-filleted, hollow,
upright cylinder that passed everything.

`_dropped_requirement_findings` and `_family_feature_findings` close both, and
`Family.features` is the checkable form of that paragraph in the same way
`FAMILIES`' ranges are the checkable form of the table above it.

### What makes it safe, which is the whole of the work

Nine things are load-bearing, and all 13 mutations of them fail
`tests/test_design_checks.py` and `tests/test_knowledge_consistency.py`:

- **TWO INDEPENDENT SIGNALS, AND BOTH HAVE TO BE ABSENT** — the rule
  `_signature_findings` already uses, for its reason. The entry's words, matched
  on a shared four-character prefix, and the entry's numbers, matched exactly.
  Either alone fires on ordinary coincidence in the other direction: every plan
  states sizes, so a shared 5 or 30 means nothing by itself, and a plan that
  says "hole" about a different hole is not building this one. Only a plan
  mentioning neither has dropped the requirement.
- **AN ENTRY IS JUDGED ONLY WHEN IT BOTH NAMES SOMETHING AND SIZES IT**, and
  that bar is where the safety comes from rather than being a convenience. It
  is also exactly what the spec's own contract asks for. An entry stating
  neither is a spec problem and this is not the check for it.
- **`constraints` WAS TRIED AND IS NOT READ.** A constraint is a freeform
  sentence and the useful ones are COMPARATIVE. The very first spec this was
  driven against said *"must hold at least 350 ml"*, and `EXAMPLE_PLAN` — the
  artifact this file holds up as correct, whose step 2 states 368 ml — was
  reported for dropping it, because 368 is not 350 and the plan never writes the
  word "hold". The non-comparative ones break the same way: a constraint naming
  a 20 mm shaft is satisfied by a Ø20.4 bore, since `ASSEMBLY_FIT` puts 0.2 of
  clearance per side on it, so **the number that satisfies the constraint is
  deliberately not the number the constraint states**. Number equality cannot
  decide either, and this was caught in the first smoke test rather than by
  reasoning about it. `features` has none of that shape. Write the constraints
  half when something can read an inequality, not before.
- **A COUNT IS NOT A DIMENSION.** `{"type": "drainage hole", "diameter_mm": 5,
  "count": 2}` states a 2, and so does every plan of two or more steps once the
  rim is filleted R2 — so a quantity read as a size makes the number signal
  match on nothing at all. **The check was silent on the very first defect it
  was pointed at**, and only because of that. `_COUNT_KEYS` excludes them.
- **A STEP'S OWN ORDINAL IS NOT ONE EITHER.** `_STEP_ORDINAL` strips it before
  the plan's numbers are harvested; without that, a nine-step plan states 1
  through 9 before it has said anything at all, and every small dimension in
  every spec matched.
- **WORDS COME FROM THE SPEC'S STRING VALUES, NEVER ITS KEYS.**
  `diameter_mm` and `positions_mm` are this system's own schema, so matching a
  plan against a key name is matching it against `agents/requirementsAgent.py` —
  the plan would have to have adopted the spec's field names to score. The first
  test written for this was **vacuous** and passed with the mutation in, because
  every word in those two keys is in the stoplist already; the case that catches
  it needs a key whose word is not stopped (`spacing_mm`) and which the plan
  happens to use.
- **THE PLAN'S VOCABULARY IS ITS STEPS AND PARAMETERS, NEVER ITS INTENT PROSE.**
  A promise written in the intent that no step builds is the failure this file
  records three times over — three vessel plans said the taper ran unbroken from
  rim to foot and every one built a straight cylinder. Parameters count beside
  the steps because a plan declaring `handle_span` has decided there is a
  handle whatever its prose says.
- **AN EXPLICIT NEGATION SILENCES THE FAMILY CHECK.** "A handleless mug" is a
  real object and a real request, and reporting it is a fault found in correct
  work. `_negated` reads the whole spec — the part line, the constraints and the
  assumptions — for the suffix form, the bare negative and the preposition. The
  synonym lists are deliberately WIDE (a plan saying "grip", "loop" or "ear"
  anywhere is taken to have a handle) because going quiet costs a finding and
  firing wrongly costs a correct plan a round.
- **`Family.features` CARRIES ONLY WHAT THE PROSE ALREADY STATES**, and
  `test_knowledge_consistency` holds every entry to a word the prose uses for
  that family, either in its own row or in the DEFINING FEATURES sentence. Two
  entries: the mug's handle, and the phone stand's slot — the only dimension in
  that row describing what the object is FOR. The redundant ones are left out
  ("a vase has an opening" is already D4 from two directions, and a second
  finding for one root cause buries the fix), and so are the families whose
  defining features the prose names but `FAMILIES` has no entry for: bracket,
  lid, wall hook. The phone stand's front lip is deliberately absent too — a
  stand without one is still a stand, and encoding it would be the invented
  general rule this table exists to avoid, which has lost all seven times it has
  been tried here.

### The tier, and why it is not blocking

**ADVISORY, and the tier is set by what is MEASURED rather than by what is
certain.** The rule is instruction-following, not judgement — the spec is stated
to be authoritative for WHAT to build, `_brief_block` tells every stage so, and
`designPlannerAgent` is now told outright that every listed feature must appear
in a step and that the harness checks it. That is precisely the argument that
lets `_signature_findings` block a field with no runs behind it.

What is missing is the other half of that argument. **That check was driven over
148 field/plan pairs from the real record and fired on none**, and no equivalent
replay could be made here: `self_correction_logs/` is gitignored and absent from
this checkout, which is the ordinary case for a fresh clone. So the DETECTOR's
false-positive rate is unknown, and a blocking finding on an unmeasured detector
is the replan-spent-on-a-hypothesis this file refuses everywhere else. **Replay
both checks over a real record and promote them if they come back silent.**

What stands in its place is weaker and should be read as such: every corner of
every family range in `test_design_checks`' existing sweep, driven through both
checks with a plan that builds what its family requires, comes back silent.

### The fixtures were resting on an incorrect plan

`test_design_checks`' shared `plan()` helper defaults to a "Coffee mug"
archetype, and `DEFAULT_STEPS` had **no handle step in it**. Its own comment
says everything the helper returns has to be a correct plan, *"so a check firing
on it is the check being wrong"* — and by `PROPORTION_LIBRARY`'s own sentence a
mug plan without a handle is not correct. Three assertions demanding total
silence on "a correct mug" had been resting on that, and the new check fired on
all three the day it landed. `DEFAULT_STEPS` builds the handle now, stated in
PROSE rather than in coordinates so `_handle_geometry` still finds no arc to
judge — otherwise the attachment, opening and reach checks would put their
findings into every case in the module.

That change then exposed a second, sharper one. The `A GRIP IS NOT A LOOP`
cases — is a thumb recess a loop, is a grip hole one — inherited
`DEFAULT_STEPS`, so once it said "handle" their assertions were really about
the steps and would have passed whatever the archetype said. They take
`NO_HANDLE_STEPS` now, which is silent on the question, so the archetype is
what they actually test. Both directions of that section were affected: the
false-positive half started failing, and the **positive** half (a grip hole
still blocks) would have started passing vacuously.

### What this does not do

It reads the features the spec LISTS and the ones the family cannot be without.
A feature the user asked for that `requirementsAgent` never put in the array is
invisible to it, and so is one the plan builds under a name sharing no word with
the spec's. **The built side cannot help either**: this is not a defect any
number the bridge exports can see — a mug with the drainage holes and one
without have the same envelope, the same fill, the same footprint and the same
stance, and the genus differs only when the missing feature happens to be a
hole. The check has to be on the plan, at the gate, which is also where it costs
no agent call and no build step.

### ENRICHING THE SPEC WAS MEASURED AND NOT BUILT

The obvious next move is upstream: `requirementsAgent`'s contract describes
`features` as *"each hole, slot, pocket, boss, fillet, chamfer, wall"* — things
the BRIEF names — and never mentions the features the OBJECT requires, while
`PROPORTION_LIBRARY` states in capitals that those are required whether the
brief lists them or not. So teach the requirements stage to enumerate them, and
this check gets more to enforce. Two measurements say don't.

**The contract is already being ignored, in the right direction.** Across 47
logged specs the entries are not machined features at all — they are the
object's PARTS: `{"type": "handle", "span_mm": 50, "depth_mm": 35}`,
`{"type": "neck", ...}`, `{"type": "base", ...}`, `{"type": "opening", ...}`.
The agent is doing the useful thing on 39 of 47 without being asked to.

**And where it is not, the enrichment changes nothing.** Eight specs come back
with `features: []`. Three are correct (two cubes and a modify request — a cube
has no parts). The other five are a water bottle, two mugs, a Coca-Cola bottle
and a vase. Replaying `_dropped_requirement_findings` over those five real
plans with the missing part ADDED to the spec by hand: **all five stay silent,
and all five are right to.** Four plans name the part outright. The fifth — the
vase, given an `opening` — is silent on BOTH signals: `_shares_a_word` matches
`opening` against the shell step's *"open cavity"* on their shared four-letter
prefix, and 42.5 is in the plan as `neck_diameter`.

That is the two-independent-signals rule working exactly as designed, and the
consequence is that a richer spec buys this check nothing on any run in the
record. **The thin spec did not cost anything measurable — the planner built
the parts anyway.** It is therefore also not the explanation for the flat plan
length recorded above; that remains unexplained.

Reopen this only with a logged run where a plan genuinely DROPS a part the spec
never listed. Enumerating parts into the spec on the strength of the contract's
wording alone would be a change with no observed defect behind it, which is the
replan-spent-on-a-hypothesis this file refuses everywhere else.

## The plan is the decomposition of the job, and it was rendered as a paragraph

`_plan_block` hands the builder the approved plan as one flat numbered list,
every turn, unchanged from the first call to the ninetieth. That list IS the
decomposition — it is the whole of what the planner broke the job into — and
nothing tracked a single step of it:

- **The builder had to work out where it was from its own history**, which is
  exactly what `format_history` compacts: an older step that succeeded keeps
  its thought, result and digest and **loses its script source**. So the record
  of what has been built gets thinner as the build gets longer, at precisely
  the point the plan gets harder to hold.
- **`_pieces_block` is the nearest thing that existed and it is about BODIES**,
  and only renders for a plan that makes more than one solid. The median logged
  plan makes exactly one, so on an ordinary run nothing at all said which steps
  were done. A fillet, a pocket, a foot recess and a chamfer make no body.
- **A step nobody ever reached was invisible.** `_build_outcome_block` speaks
  for a build that was capped, stalled or stopped on the clock, and returns
  `""` for one that declared itself `done` — so a build that skipped its
  finishing pass and called `done` looked, to every reader downstream, exactly
  like a clean finish.

That last one is the loss that matters, because **a plan's last steps are its
finishing pass and its one considered detail** — the two things `design_checks`
spends most of its blocking tier asking for — and a part missing them measures
perfectly correct on every number the bridge exports.

`plan_step` is the mechanism. Every `run_script`, `run_action` and `run_actions`
may carry `"plan_step": N`, the numbered step of the approved plan that call is
building. The plan then renders back as a **tick list** — `[x]` built, `[!]`
tried and still failing, `[ ]` not reached — and a step nothing ever claimed is
reported to both reviewers and to the next build attempt through
`_build_outcome_block`, which already reaches all three.

Seven things are load-bearing, and **all 13 mutations of them fail
`tests/test_actions.py`, `tests/test_pipeline_flow.py`, `tests/test_ledger.py`
and `tests/test_contracts.py`**:

- **READ FROM WHAT THE BUILDER SAID, NEVER INFERRED.** The obvious
  implementation matches each script against the step's prose, and that is the
  vocabulary guess that had just cost this project a reverted check — a plan
  stating `widest_diameter` read as a plan with no belly in it. A wrong ✓ is
  worse than no ✓: it tells the builder it has already built something it has
  not. **One narrow inference was added later and it reads MARKERS, not
  prose**: an unlabelled catalog action ticks the first unclaimed step whose
  own marker is that action, and only when the step's quoted body names
  include the body the action works on. See **One run, thirteen causes** for
  the run a missing tick cost an hour.
- **NO LABELS MEANS NO CLAIM.** `_unbuilt_plan_steps` returns `[]` when nothing
  was labelled, because with no labels there is no evidence either way — and
  reading that as "it built none of them" would report every build in this
  project's history as having skipped its entire plan. The mutation that drops
  this fails the suite.
- **`[!]` IS NOT `[ ]`.** A step tried and still failing is a different thing
  from one nothing has reached, and the flat list could show neither. It also
  still counts as reached, so it is not reported twice.
- **THE OPTIONAL FIELD IS TYPED, AND IT IS THE FIRST NUMERIC ONE IN EITHER
  TABLE.** That makes `_shape_violations`' bool guard live for the first time —
  its own comment said *"nothing here wants a number yet, but the asymmetry is
  the kind that gets noticed only after it ships"*. `True` is not step 1.
- **EVERY WAY A SCRIPT CAN BE SENT CARRIES IT.** `run_script`, `run_action` and
  each element of a `run_actions` batch. Driving only `run_script` MISSED the
  other two call sites entirely — both mutations passed until a case existed
  for each, which is the assert-the-call-site trap this file keeps recording,
  met three times over inside one mechanism.
- **`_build_outcome_block`'s SILENCE CONDITION HAD TO CHANGE**, and that is the
  case the whole thing exists for: a `done` that never reached the last steps
  of its plan has no cap, no stall, no clock, no recurring error and no failing
  last script, so every other test in that function reads it as a clean finish.
- **AN OPTIONAL FIELD NO PROMPT NAMES CAN NEVER BE SENT.** `test_contracts`
  derives this from `AGENT_OPTIONAL_FIELDS` rather than listing it, so a field
  added later is covered the day it lands: the harness accepting a field and
  the model never being told it exists is a mechanism that is inert by
  construction.

**MEASURED, AND THE MEASUREMENT IS SMALLER THAN THE MECHANISM.** No logged run
has ever sent a `plan_step`, so what the record can answer is only how often a
plan step went unbuilt — matched by operation keyword, which is the guess the
shipped code refuses to make, so read it as background rather than as this
check's output. Of the 8 builds that called `done`, **1 would have reported an
unreached step** (`20260803_005214`, its finishing pass — and that builder had
already named it in its own summary, which is the behaviour being asked for).
Of the 26 that died, 15 would, and those are already covered by the cap/stall/
clock branches. So **the reporting half is a small addition and is honest about
it**; what is unmeasurable from this record is the tick list itself, since no
run has had one.

That makes it a hypothesis in the same sense mandatory markers are, and it is
held to the same rule: **adoption is recorded**. `BuildOutcome.labelled_scripts`
counts them against `scripts_run`, `ledger.Row.labelled` carries it per run, and
`python ledger.py --rows` prints it beside the marker columns — so "is this
being used at all" is answerable before its silence is read as anything.

### And the rule about where a step ENDS contradicted the worked example

`designPlannerAgent` read *"Keep every step ATOMIC and verifiable (one feature
per step)"*, while `EXAMPLE_PLAN`'s own step 1 deliberately does THREE things —
declares seven parameters, sketches the half-profile and revolves it. That is
not sloppiness in the example: this file records that a step which only creates
parameters buys nothing, that `20260728_213222` spent one of five steps on it
and then hardcoded every millimetre anyway, and that `geometryAgent` was changed
to fold parameters into the base body's own script. So the rule and the artifact
6 of 12 logged plans transcribe VERBATIM said opposite things, and the example
is the one that gets copied.

Now that the builder ticks steps, a step has a concrete meaning it did not have
before: **one thing the builder can build and check in one go, and the unit a
reviewer can be told was never reached.** The rule says that, and then says both
directions, because they pull opposite ways — parameters ride with the first
solid they dimension (do not split what cannot be checked apart), and each piece
and each listed feature gets its own step (do not merge what the build will do
separately). A step carrying three features is **one tick for three decisions**:
a builder that gets two done and moves on leaves the third unbuilt with the box
ticked.

And the length of a plan follows the object rather than a habit — the measured
gap this leaves open, below. `test_knowledge_consistency` pins the example
against the rule in both directions, and pins that the tick list the prompt
promises actually exists in `AGENT_OPTIONAL_FIELDS`; all five mutations fail.

**What this does NOT do.** It does not make the planner write a longer or better
plan — it removes a contradiction and tells it what a step is, which is prompt
work with nothing enforcing it. The measured gap is unchanged and is worth
stating plainly: across 44 logged plans the **designed** content is a median of
**2 non-skeleton steps** (32% have ≤1), plan length is 3–12 with a median of 6
whatever the object is, and it correlates with the spec's feature count at only
**0.34** — a cube gets 3 steps and a Coca-Cola contour bottle got 4. Nothing
here changes that, and nothing here can see a step that should have been in the
plan and was not.

## A vase came out a lens, and the action's own description is what asked for it — 20260906_014421

`20260906_014421` is one of the four runs in this project's history to reach
`finished`, and it is worth reading as the current ceiling on output quality
rather than as a bug. Its `archetype` reads *"a hollow vessel with a flared
belly and a narrow neck"*, and what it built is a **symmetric lens on a stem**:
10 faces, 133 cm³, standing, hollow, inside every band.

**Every measured check in `design_checks.py` passed it, and every one was right
to.** That is the point rather than an oversight: each of them asks whether the
part is CORRECT, and it is. `_form_findings` is the built-side sibling and could
not speak — it separates a taper from a cylinder, and needs the base body still
bare under `PRIMITIVE_FACES`, by which time this one was shelled. And once a
vessel is hollow, **a lens and a vase have the same bounding box, the same
`base_footprint_mm2`, the same `top_opening_mm2` and the same genus.** No number
the bridge exports separates them.

**Nor is the plan under-specified, which is the trap here.** It states
`widest_diameter = 85` as a parameter, says in its own stance *"widest diameter
85 mm at mid-height"*, and its step states the bulge — `21.25 mm outward`. The
belly has a size and a position. The plan is internally complete.

### What was actually wrong: the catalog told it to

`revolve_curved_profile`'s planner note read, verbatim:

> Reach for this whenever the side is not a straight line: a waist that narrows
> to hand width and flares again, **a shoulder that swells before the neck, a
> belly.**

A shoulder that swells before the neck is TWO bows. A belly beside a neck is
two. And **this action builds exactly one**, whose fullest point is at exactly
mid-height — that is not a style, it is the template:
`addByThreePoints(p3d(foot_r, 0), p3d(mid_r + bulge, -h / 2.0), p3d(rim_r, -h))`,
with the spline variant deviating on a half sine that peaks in the same place.
So the description listed, as reasons to reach for it, three shapes it cannot
make. A vase's belly does not sit at half its height either — which is exactly
why a symmetric single arc reads as a lens rather than as a vase.

Worse, asking for those **does not fail**. There is no slot for a second bow and
none for where the bow goes, so the action quietly builds the one symmetric arc
it can and reports success — the silent-wrong-success shape this file keeps
paying for, arriving through a description rather than through a template.

The note now leads with the limitation, names the two shapes it cannot place (a
second bow, and a low one), says outright that asking anyway builds the arc it
can rather than failing, and routes everything else to `revolve_outline` — which
already describes itself as *"THE ACTION FOR A SILHOUETTE THAT IS BOTH STEPPED
AND CURVED"* and was sitting in the same catalog the whole time.

**Pinned against the template, not asserted.** `test_actions` reads the arc's
middle argument out of the rendered source and requires it to be at half the
height, so a template that moved the apex would leave the note claiming
something false and turn the suite red. That is the same "two independent
statements of one fact" idiom `test_knowledge_consistency` uses for the family
table. All three mutations fail the suite: the old note put back, the apex moved
off mid-height, and the routing to `revolve_outline` deleted.

### The same audit found `loft` denying what it builds

Auditing the other body-makers the same way — does the note promise what the
template makes — turned up one more, and it is the same defect read backwards.
`loft`'s planner note said:

> Use when a revolve cannot describe it and **a straight taper is not enough**.

A two-circle loft is a straight taper. The template settles it without needing
Fusion: it asserts its own volume against the conical frustum those three
numbers describe — `V = π/3 · h · (r1² + r1·r2 + r2²)` — and **raises when the
body is not that shape**, so the side is ruled by the action's own contract.
The one thing the note named as the reason to reach for it is the one thing it
cannot do, and a planner that took the advice would get a straight taper
silently, with the template confirming it.

What `loft` actually has that `revolve_profile` does not is `base_z_mm`: it
builds the frustum BETWEEN TWO HEIGHTS, so it is the action for a piece that
stacks — a neck standing on a body, a flared foot under one. The note now says
that, says the side is straight, carries `ATTACHMENT`'s overlap rule (a piece
that merely touches leaves two bodies, at the action most likely to stack one),
and routes a non-straight side to `revolve_curved_profile` or `revolve_outline`.

Pinned the same way: `test_actions` reads the frustum formula and the raise out
of the rendered template, so the note cannot claim a shape the code denies. All
three mutations fail the suite.

**The general lesson is worth more than either fix.** An action's `planner_note`
is the only thing standing between a planner and a shape it cannot make, and
both of these were wrong in the same direction — promising more than the
template builds, with no failure when the promise was taken up. Neither could be
found by running anything, because both actions BUILD CLEANLY; they were found by
reading each note against its own template. Audit a new action that way before
shipping it, and note that the template's own outcome assertion is usually the
proof: `loft` says what it is in the formula it checks itself against.

### A check was built for this, measured, and REVERTED — read this before building it again

The obvious mechanism is a `check_plan` finding: a part of the silhouette the
intent NAMES that no step or parameter gives a size. `SKETCH_CRAFT` already
argues for it and is knowledge only, which by this file's standing verdict makes
it a rule nothing enforces. It was written, replayed over all 80 logged plans (74
name no landmark, 6 name one), and came back **2 fire, 4 silent** — the two being
the lens-vase's two plan attempts, on `belly`. That reads exactly like the
standard this file sets: the defect caught, every correct plan silent.

**It was wrong, and it took driving a constructed case to see it.** The vase
never writes the word *belly* in a step — it writes `widest_diameter`. So the
check was firing on a VOCABULARY MISMATCH and not on a missing dimension, which
is the false-positive class this module guards hardest against, dressed up as
the one true positive in the record. Adding the clause that fixes it — a stated
`bulge` is the bow's magnitude, so a plan reading *"a waisted body"* whose step
says only `bulge -8 mm` must stay silent — then makes the vase silent too, and
the check has **no observed positive left anywhere in the record**.

Three things worth keeping from it:

- **A landmark can be dimensioned under another name.** `widest_diameter` is a
  belly, `base_diameter` is a foot. Any check matching a plan's prose against a
  fixed vocabulary of body-part nouns will report plans that used the other word,
  and the record shows the other word is the common one.
- **The measurement looked right and was not.** 2 fire / 4 silent over the whole
  record is the shape of a good result, and the two firings agreed with the one
  part anybody had complained about. What exposed it was constructing a case the
  record does not contain (a waist stated only as a bulge) and asking why it
  fired — not the replay, which confirmed the wrong thing confidently.
- **The defect here is a JUDGEMENT, not an omission.** A symmetric arc with equal
  foot and neck diameters and its widest point at half the height is a lens. Every
  number needed to say so is in the plan; what is missing is the taste to reject
  it. That is the *worth making* problem this file already has a section on, and
  it is bottlenecked on a working vision review rather than on arithmetic.

## The knowledge demonstrated the thing it blocks a plan for

`SIGNATURE_MOVES` says in capitals that **A SIGNATURE IS A FEATURE WITH NUMBERS
ON IT, not an adjective**, and `_signature_findings` **blocks** a signature with
no digit in it. Directly under that sentence sat the worked list, thirty-one
moves across ten families — and **22 of the 31 carried no dimension at all**:

    a recessed foot ring so it sits on a rim, not a full face
    a flattened thumb rest on the top of the handle
    a pouring lip cut into one side
    a dished top face for the thumb
    a patterned vent field on one face

Every one of those is a signature this system would reject before the build
starts, and the rejection costs a full design-gate round at the 138–700 s a
planner call this file measures. It is the `EXAMPLE_PLAN` failure again — the
artifact the planner copies failing the checker that judges its output — and it
matters for the same measured reason: **6 of 12 logged plans returned
`EXAMPLE_PLAN`'s prose verbatim.** A menu of undimensioned phrases beside a
blocking rule teaches the rejection, whatever the sentence above it says.

All 31 carry a size now, and **eleven of them state it as a FRACTION of a
dimension the planner has not chosen yet** — `Ø0.65 x body`, `R0.25 x width`,
`0.7 x height`, `0.4 x the bore`. That is the resolution of the tension the
change creates: dimensioning the examples makes them more pasteable, and the
section's own first line is *"the KIND of move, never a menu to copy"*. A
relative figure clears the block and still cannot be pasted, because it has to
be resolved against the part actually being designed — which is what
`DESIGN_DERIVATION` asks of every other number in a plan.

**The test that was there asserted the RULE and never the demonstration.**
`test_knowledge_consistency` checked `"FEATURE WITH NUMBERS ON IT" in
SIGNATURE_MOVES` — true the whole time. Every worked move is now extracted and
driven through the harness's own `_HAS_NUMBER` and `_ABDICATION` screens rather
than a regex written in the test, so the list and the checker cannot drift the
way `EXAMPLE_PLAN` and its checker are deliberately kept as one object. The
extractor asserts it found at least 28 moves across the ten families, since an
extractor that stops finding them asserts nothing.

### Two of them could not be built either

Auditing the same 31 against `fusion_actions.planner_view()` found the defect
this section already records once — CLAUDE.md's own words: *"SIGNATURE_MOVES had
exactly that problem — it used a fluted grip band as its worked example of a
good signature while the catalog's only pattern was rectangular"*, and
*"knowledge that asks a planner for something nothing can make is worse than
silence"*.

- **Vase, "one asymmetric swell ... on one side only".** Every body-maker that
  can make a vase is a solid of REVOLUTION and therefore symmetric by
  construction, and `loft` blends two ROUND sections, so nothing in the catalog
  can put a bulge on one side of one. Now a single flute run alone, which
  `flute_band` builds at `count` 1 and which serves the same idea — the
  silhouette changing as you walk past.
- **Pen cup, "a top face angled 10 deg".** No action cuts on a slant, and the
  only construction plane either cheatsheet teaches is `setByOffset`, so an
  inclined cut is reachable by neither an action nor a taught recipe. Now a
  flared rim, which `revolve_outline` states as stations.

The rest were checked and stand: the mug's thumb rest is a `cut_pocket` from
above, its foot recess a round `face_pocket` on the bottom face, the bowl's
pouring lip a notch cut down through the rim, the coaster's radial flutes a
`slot_cut` under `pattern_circular`, the knob's collar step a raised `groove` —
which the catalog's `groove` entry names in those words.

The phrase-to-action mapping is pinned in the test, following the precedent of
the profile-first section rather than trying to be exhaustive: an exhaustive
clause-by-clause table would be a hand-maintained judgement, which is the kind
that goes stale silently.

## The spec is not the user, and reading it as the user disarmed D9 on every run there has ever been

`_dims_pinned` decides whether the family proportion band may BLOCK. Its
docstring gives the right reason — *"PROPORTION_LIBRARY is explicit that 'a
dimension the user gave always wins' ... without this, asking for a 200 mm tall
mug would be refused by the harness on the user's own instruction"* — and then
answered a completely different question:

```python
    for key in _DIM_KEYS:
        ...
        if any(_number(v) for v in values):
            return True
```

**Any number, anywhere, under any dimension key.** And
`requirementsAgent`'s contract makes `dimensions_mm` **mandatory** and tells it
to fill the numbers in from the same family table this check measures against,
recording each one under `assumptions`. So on every real run the spec carried
numbers, this always said yes, and **the one blocking check on the part's
overall proportion was a note — always.**

Driven against a realistic mug spec whose only number is a wall thickness its
own `assumptions` says it invented, a **300 × 300 × 95** envelope — H/Ø 0.32
against a Coffee mug band of 0.95–1.31 — came back as:

    NOTE  D9  ... The Coffee mug entry allows 0.95–1.31, and the brief pins
              the size, so this is the user's call.

Two defects in one line. The check is off, and the sentence is **false**: the
brief pinned nothing, and that claim went to the reviewer, the planner and the
builder. That is the class `test_contracts` exists for — a claim about the
system that is not true — arriving from inside a measurement rather than from a
prompt, where nothing was looking for it.

`design_coverage` scores D9 MEASURED and proves it blocking by calling
`check_plan(plan)` **with no spec at all**, which is the one case a run never
produces. The proof and the runtime never met.

### Two narrowings, and they are independent

- **A PER-FEATURE SIZE PINS NOTHING.** A wall thickness, a fillet radius, a hole
  diameter constrain no overall proportion, so none of them can make one the
  user's call. True whether or not a brief is available, so it always applies.
- **AND THE USER HAS TO HAVE ASKED.** `check_plan` takes the brief now and
  `stage_design_gate` passes `ctx.brief`; a measurement in the user's own words,
  or a plain size word ("a big mug", "a slim vase", "a tiny espresso cup"), is
  what makes the size theirs. Otherwise the spec is the pipeline overruling the
  pipeline, on numbers an agent read out of the table the band comes from.

**The soft direction is the safe one here and the design leans that way
deliberately.** A wrongly-softened finding costs a catch; a wrongly-blocking one
refuses a part the user asked for by name, which is the failure this file guards
hardest against. So the size-word list is generous, and **`brief=None` keeps the
old reading exactly** — a caller that cannot say which it is starts blocking
nothing it did not block before.

`_dims_pinned` returns the REASON rather than a bool, and the finding renders
it, so it can no longer say the brief did something the spec did.

**And the scorecard now drives the shape a run produces.** `design_coverage`'s
D9 proof called `check_plan(plan)` with no spec and no brief — which happens on
no run, since `stage_design_gate` always has `ctx.requirements` and
`requirementsAgent`'s contract makes `dimensions_mm` mandatory. It is an
INTERSECTION of two cases now, the device D4 already uses for its two
independent halves: a spec whose only number is a wall thickness with no brief,
and overall dimensions with a brief that never mentions size. With `|` instead,
removing either narrowing leaves the other supplying the D9 and the proof
passes vacuously — confirmed by putting each back.

The trap, the same one this file records for the settled-row chip at `_settle`:
**every unit check for this passes with `ctx.brief` dropped from the call
site.** `test_design_gate` drives the real gate both ways — a 300 mm mug on a
brief that never mentions size must be blocked, and the same plan on "a really
big mug" must come back a note that one gate call settles. All 5 mutations fail
the suite.

## Eleven of the 28 objects the knowledge claims to know had no check on them at all

`describes()` and `resolve_family()` answer two different questions and the
combination had a hole in it that nobody had looked at. Measured:

| | |
|---|---|
| words in `KNOWN_OBJECTS` | 28 |
| resolving to a `Family` | 17 |
| **resolving to nothing** | **11** — wall hook, hook, drawer pull, pull, bracket, case, washer, spacer, gear, hinge, lid |

For every one of those, `describes()` says **yes** — so `research._unfamiliar`
does not fire and **no research runs** — while `resolve_family` says **no**, so
the D9 proportion band, the D6 stance floor, the D4 hollow check, the D8 wall
band, the cavity arithmetic and the defining-feature check are all skipped.
*"Design a wall hook"* reached the builder with no arithmetic floor under it
and nothing had looked the object up either. A third of the vocabulary this
file claims to describe was in that state.

`FAMILIES`' own comment is still right about why: *"an entry whose dimensions
are relational rather than absolute (L-bracket, washer, gear) belongs in the
prose alone — inventing a band for it would be exactly the made-up rule this
file keeps having to delete."* A washer's OD is twice its ID at any size. But
**a dimension is not the only thing an entry can carry**, and `Family.features`
had just been added. `DEFINING FEATURES ARE NOT OPTIONAL` already names a
feature for most of them, and a feature is checkable while claiming no number
at all.

Eight entries, declaring `features` and nothing else — Wall hook, Drawer pull,
L-bracket, Washer/spacer, Spur gear, Hinge, Lid, and Bin. A washer with no
bore, a gear with no teeth, a bracket with no mounting holes and a lid with no
lip are now reportable, and **how big any of them should be is still not
something this table says**. `test_knowledge_consistency` holds every one to a
word the prose uses for that family, so the tier cannot quietly acquire a
dimension.

**`Bin` is the one that was a plain contradiction.** `DESIGN_DEFECTS`' own D4
line reads *"A vessel — mug, cup, bottle, vase, bowl, box, bin"*, and `bin` was
the only word in that list the table could not resolve — so D4, the check that
sentence defines, was silent on every bin anyone ever asked for. It claims
`vessel` and `stands` and no dimension.

Four things came out of doing it, and three were only visible once the entries
existed:

- **A family that endorses no shape must not silence the checks that judge
  one.** `_envelope_findings` did `return findings` the moment any family
  resolved, so adding a feature-only entry switched the accidental-cube note
  off for that object with nothing saying so. It falls through now unless the
  family actually states a range, which is what the cube rule is supposed to
  yield to.
- **Two prose rows state a Ø that names a FEATURE, not the part** — "grip Ø12–16"
  on a drawer pull, "pin Ø3–5" on a hinge. The prose-vs-data comparison would
  have demanded those become the family's own diameter, which would have been
  wrong; it is now scoped to families that declare a dimension.
- **`_signature_findings` blocks on every plan whatever its family**, so a
  family the moves list does not reach is a plan asked for a design with
  nothing to reason from — the exact argument `test_knowledge_consistency`
  already makes for that check. Eight new rows of moves, and **the new
  screen written one commit earlier caught two of them with no dimension on
  the way in.**
- **That "every family has a move" check was a SUBSTRING test** and passed when
  the `Lid` heading was renamed to `Lid_gone`, which still contains it. It
  matches a heading at the start of a line now, accepting either the full name
  or its first half, since the list writes "Tumbler / cup" in full and shortens
  "Enclosure / box" to "Enclosure". Found by mutating, not by reading.

Bare **`pull`** is deliberately still unresolved: `\bpull\b` matches "a cable
pull-through", and a wrong resolution reports a fault in a correct part, which
is the one failure this table must not have. `describes()` still covers it, so
nothing researches it either — that one stays as it was.

The cost is **+2139 characters on `DESIGN_KNOWLEDGE`** (36,665 → 38,804), which
is the planner's and the gate's payload and is sent once or twice a run, not
the 42 KB builder sheet that gets resent forty times.

## The planner was rejected by arithmetic it was never given

Reported as the design agent making a lot of mistakes the design check catches.
Every blocking finding `check_plan` can produce was enumerated and matched
against the planner's whole context — its own `INSTRUCTIONS` plus the 38 KB of
`DESIGN_KNOWLEDGE` — and on paper the coverage is broad: the opening floor, the
wall floor, the member section, the cavity floor, the finishing pass, the
transcription and abdication screens, the unknown action, the signature's three
rules are all stated somewhere a planner reads.

**So it was measured instead of reasoned about**, by writing plans the way a
model following this prompt writes them and running the shipped
`check_plan` over them. Two causes account for almost all of it, and neither is
a gap in the rules — both are a rule the planner is given in a form it cannot
compute with.

### The envelope of an attached piece was taught as spot examples, and one of them was wrong

`_self_consistency_findings`, `_handle_reach_findings` and
`_attachment_findings` are the densest cluster of blocking checks in the gate,
and they all rest on one fact: **a swept path is a CENTRELINE, so the solid
stands half a section off it in every direction** — outward past the bulge,
upward past the top end, inward past each attachment. The prompt stated that
fact three times, in three different paragraphs, each as a remedy after a
fault rather than as the construction, and never once as the chain that gets
from the two numbers a planner actually chooses (the clear depth and the
section) to the four it has to declare.

The measurements, on the dominant object class:

| | clean |
|---|---|
| 288 mugs, envelope derived the way the prompt's illustration reads | **0** |
| 48 mugs already obeying `ATTACHMENT`'s span rule, top end and width free | **8** |
| 624 mugs built by the construction block now in the prompt | **624** |

The first row is the sharp one, and it is not a straw man: **the prompt's own
worked line was wrong.** *"For a Ø85 mug 95 tall with a handle sticking out 30,
that is `{"width": 115, ...}`"* — where the plan's own `handle_depth` parameter
is defined two screens earlier as the CLEAR GAP the fingers pass through. A
Ø11 bar then adds its whole diameter, not half of it, and the gate reports the
part needs **126**. So the one illustration a planner reaches for taught, to
the millimetre, the defect the check exists to report.

The fix is a closed form — `ends apart = 2 x (d + s/2)`, `clear opening = ends
apart - s`, `upper end <= envelope height - s/2`, `envelope width = standoff +
s/2 + body_dia/2`, which is `body_dia + d + s` on a straight side — with the
worked case beside it and the wrong 115 kept as the named wrong answer.

**Pinned by DRIVING it, never by grepping for its words**, the device
`sweep_recipe()` already uses one file over and for the same reason: a
paragraph that merely mentions half a section satisfies any substring test
while teaching the wrong number. `test_knowledge_consistency` builds a mug
from those formulas, runs the real `check_plan`, and requires no blocking
finding — then stops the width at the gap and requires the width finding back,
so the check cannot go quiet on a gate that stopped measuring.

### The class band and the family band disagree, and the check blocks on the family band

`PROPORTION` prints four general H/Ø bands and says the family table is
authoritative where it lists the object. `PROPORTION_LIBRARY` then prints Ø and
H per family and **never prints the ratio** — which is the one proportion
number a plan is rejected for. A planner had to reconstruct it, and for four
of the six families that is not a lookup: five entries need the CORNERS of two
independent ranges (shortest over widest to tallest over narrowest, which
nothing says), and `Vase` states no Ø at all — its row says *"widest Ø =
0.35–0.5 x H"*, which has to be INVERTED to become 2.00–2.86.

Meanwhile the class bands sitting directly above are wider **in both
directions**, and the knowledge's own guard clause covers only one of them:
*"a part inside its family's range is CORRECT even if it sits outside the
class range"*. The converse is what actually happens and it is a rejection.
Measured against the shipped gate:

| | class band | family band, +`RATIO_MARGIN` | |
|---|---|---|---|
| Vase | 2.0–4.5 | 1.70–3.29 | a vase at the class band's own **4.5 blocks** |
| Tumbler / cup | 1.0–2.0 | 1.06–2.30 | a tumbler at its own **1.0 blocks** |
| Bottle | 2.0–4.5 | 2.27–4.79 | |
| Pen cup | 1.0–2.0 | 0.85–1.81 | |

Four of the six families that carry a band have a class band reaching outside
it. *"A slim vase for single stems"* is one of `model_bench.py --design`'s own
held-out briefs, and sized at the class band it is refused.

`design_knowledge.PROPORTION_BANDS` prints the band per family, **rendered from
`FAMILIES` rather than typed**, so the number a planner is shown is
arithmetically the number it is judged by whatever anyone edits — the bargain
`fusion_actions.planner_view()` already makes, and the answer to the
two-copies-of-one-number problem this file records for the prose table. The
gate reviewer gets it too: it is the stage that judges proportion and it
defaults to the same weights as the planner, so it was weighing a ratio it
could not read either. The `RATIO_MARGIN` on top is deliberately NOT restated
— importing `design_checks` here is a cycle, and quoting the number is a third
copy of a threshold.

Three things about the pinning. Every family's printed band is compared against
`Family.ratio_band()`, so a renderer that stops quoting the table turns the
suite red. The CALL SITES are asserted separately, because every one of those
comparisons passes with the block composed into nothing — the miss this file
records for the settled-row chip at `_settle`. And the claim PROPORTION now
makes about its own class bands ("4 of the 6") is RECOMPUTED from `FAMILIES`
and `RATIO_MARGIN` rather than believed.

All six mutations of this work fail `tests/test_knowledge_consistency.py`: the
old 115 put back, the worked numbers moved, the block dropped from either
bundle, the renderer no longer quoting `FAMILIES`, and the converse warning
deleted from `PROPORTION`.

**The cost is 4,600 characters on the planner and 1,900 on the gate**, both
sent once or twice a run rather than on the 67 KB builder sheet resent up to
`MAX_PHASE_BUILDER_STEPS` times.

**What this does NOT do.** It removes two causes of a REPLAN; it says nothing
about whether the plans that now pass are plans anyone wants. And the
measurement is of plans written here to the prompt's own instructions, not of
logged runs — `self_correction_logs/` is gitignored and absent from a fresh
checkout, so the usual replay could not be made. Replay both against a real
record when one exists.

## The gate's first rejection did not converge

For twelve verdicts the design gate approved everything, so **nothing
downstream of "rejected" had ever run.** `20260729_154924` is the first logged
run this gate rejected, and it shows what was waiting there: **three plans,
five agent calls, no Fusion work at all**, abandoned before the third review
returned. The three plans had *identical* parameters and steps; the only edits
between them were `design_intent` prose and, on the third, `"4 deg"` to
`"3.5 deg"` in a `stance` whose real taper was 7.1°.

At the measured 138–700 s a planner call this is the same failure as a runaway
build, one stage earlier and cheaper to miss: **an unconverging gate spends the
user's whole patience before Fusion is touched once.** Three causes, and they
are worth telling apart because two of them were self-inflicted. The first was
answered by `_plan_substance` (above), which stops paying for a replan that
moved nothing. The other two are below.

**The planner was the only agent in the system that never saw the arithmetic,
and it is the only one that can act on a finding about a plan.** The reviewer
gets `check_plan`'s output through `_plan_check_block`; the builder gets
`check_geometry`'s through `_geometry_check_block`. The planner got the
reviewer's *paraphrase* of it, via `feedback=issues` — and a paraphrase drops
the number. The D9 finding read *"at 4° the foot would be Ø71.0"*; what reached
the planner was *"Inconsistent taper in design intent and parameters"*, so it
changed 4° to 3.5° and was rejected again. Across the **19 logged plans that
reached the gate the harness computed 23 non-blocking findings and the planner
saw none of them** — 14 self-consistency notes, 7 handle-opening mismatches, 2
missing finishing passes, every one naming the number to change.
`stage_plan(..., findings=)` renders them with `audience="planner"`: a third
`_BLOCKING_ACTION` entry for the same reason the builder needed the second, and
a `_NOTE_ACTION` split beside it, because a reviewer *weighs* a note while a
planner can simply fix one — and "weigh this" is an invitation to shrug that
those 14 unfixed notes are the record of. The blocking findings do reach it
twice, once here intact and once inside `feedback`; that is the bargain
`_merge_measured`'s own docstring already makes, and losing the text that names
the number costs a round at 138–700 s.

**A measurement could add an issue and never withdraw one.** `_merge_measured`
runs one way only, so a measured finding the reviewer copied into its own issue
list **outlived the measurement that produced it**. Round 1 measured D2 (the
intent was the worked example verbatim — correctly caught). Round 2 the planner
rewrote the prose, D2 stopped firing, and the reviewer re-raised it anyway,
twice, failing a plan that no longer had the defect and carrying a false claim
into `ctx.design_notes` — a statement about the part the builder was about to
make. `_drop_settled` retracts it, by exact string equality against text the
harness itself generated, so it can only ever drop the harness's own words and
never a reviewer's own judgement that resembles one. A paraphrase still gets
through; the prompt half below is what addresses that.

**Withdrawing an issue forced the approval rule to run both ways, and the
observed shape is the one that needed it.** `passed` was
`verdict["pass"] and not issues` — the "approve-with-issues is rework" rule,
which reads the reviewer's flag. But the reviewer in `20260729_154924`
*rejected*, and a rejection resting entirely on a finding the arithmetic has
since cleared leaves a round with nothing standing and no way to say so:
`feedback=[]` renders as **nothing**, so the planner is sent back to redo a
plan the harness has just cleared with no reason given, and the gate can return
a failed verdict carrying no issues at all. So `passed` is now
`not issues and (verdict["pass"] or raised)` — a rejection whose every stated
reason has been withdrawn is not a rejection. **Narrow on purpose, and the
narrowness is what needed pinning**: it requires the reviewer to have `raised`
something that is now gone, so a bare `pass: false` with no issues — a
different defect, and one no logged run has shown — still replans exactly as
before. `passed = not issues` alone also fixes the observed case and quietly
turns that one into an approval; it passed every check here until the
bare-rejection case was written, which is this file's own false-positive
failure caught by mutation rather than by reasoning. A live blocking finding
can never be withdrawn, since `settled` excludes everything in `measured`.

**And `_gate_history_block` caused that, by asking the reviewer a question it
had no evidence to answer.** Because `_merge_measured` prepends the measured
findings, they came back the next round *attributed to the reviewer*, under
"you rejected it for exactly these reasons … check it was fixed". The reviewer
cannot check that one: `designPlannerAgent.EXAMPLE_PLAN` is not in its prompt,
so "is this intent the example verbatim" is not decidable from anything it can
see. Asked anyway, it guessed conservatively. The block now keeps the two lists
apart — the reviewer re-judges only its **own** objections, and each past
measured finding is reported with the verdict the arithmetic reached *this*
round (`STILL FIRING` / `RESOLVED`), because that verdict is a fact and the
reviewer's opinion of it is not evidence either way.

**The trap, and it caught three of these on the way in.** Every unit check
written against `_drop_settled` and `_gate_history_block` **passes with the
call sites deleted from `stage_design_gate`** — the same miss this file records
for the settled-row chip at `_settle` and `format_history` at `run_builder`.
Dropping the `_drop_settled` call, emptying `settled`, and never recording
`previous_measured` were all missed by the function-level half and all caught
only once `tests/test_design_gate.py` drove the **real** gate through the shape
of the run: round 1 the transcription fires and the reviewer copies it into its
issues verbatim, round 2 the planner has genuinely fixed it and the reviewer
re-raises it anyway. All 15 mutations of these mechanisms fail that module.
**Script that second round as a rejection, not an approval** — `pass: true`
plus a stale issue is the easy half, and it is satisfied by code that still
reads the flag; `pass: false` is what the run actually did and what exposes the
`passed` rule above.

## The action catalog — the builder stops writing code

`fusion_actions.py` is the list of operations this system can perform. Each
carries typed slots and a template; the builder names an action and fills the
slots, and the harness renders it. **The whole point is that the error classes
below stop being expressible rather than merely detectable** — units,
`ObjectCollection` construction, face picking by min/max and profile closure
live in the template, once, where the test suite drives them through
`check_script` and `fusion_selftest.py` can execute them for real.

The evidence for doing this is the strongest in the file: 17 of the 17 logged
geometry builds died inside `geometryAgent`, and the failures are API mechanics
rather than design reasoning — `poly(s, [(mm(87/2), 0), ...])` (a 8.7 mm mug
reported as success), `createInput([body], False)` (sent first-try in **both**
logged mug builds), `e.pointOnEdge(0.5)`, and a face comparison that can never
be true and so "succeeded" having done nothing.

- **Two views, and the split is deliberate.** `planner_view()` is what exists
  and what each action does; `builder_view()` adds every slot. Slot detail in
  the planner's prompt would be the prompt bloat this file already records as
  one of the two measured causes of runs failing to finish, and the planner is
  deciding form, not API.
- **A plan step names its action as `[action_id]`, and that is what makes the
  gate able to check it.** `_action_findings` blocks a plan naming an action
  that does not exist — arithmetic, at the gate, costing no agent call and no
  build step. Catching it in the builder instead costs a bounce at 60–1000 s a
  call. **Scoped to steps that carry a marker**, because every plan in the
  logged history predates the catalog and blocking those would stop the system
  dead on its own record; it tightens by itself as the planner adopts markers.
- **Steps stay STRINGS.** Making them objects would break `_steps_text`,
  `_plan_substance`, `_self_consistency_findings` and every keyword check that
  reads a step's prose (D1 looks for "fillet", D4 for "shell"), for no gain.
- **`unknown_action` bounces to the PLANNER, and there is no free-form escape
  hatch.** The builder cannot invent an action and must not improvise around a
  missing one — improvising is exactly the free-form generation the catalog
  removes. Only the planner can choose a different operation, so the build ends
  and `_build_geometry_with_replan` replans, re-gates and rebuilds, bounded by
  `MAX_ACTION_BOUNCES`. The gate re-runs each round because a replan is a new
  plan. `build_and_review` hands the bounce straight back rather than reviewing:
  critiquing an unbuildable part is worse than useless, since the critique's
  audience is the builder and no instruction to the builder can conjure an
  action.
- **Slot rendering is a security property, not a nicety.** Names are `repr`'d,
  never spliced. A body name carrying a quote and a statement would otherwise
  terminate the literal and become executable — handing free-form Python back
  through the side door and defeating the entire mechanism. Tested in both
  directions, because refusing `Mug Body` or `Body-2` would push the builder
  back to writing code.
- **A mistyped action id is answered locally; only a genuinely absent operation
  bounces.** The planner is not involved in a typo. Slot errors are answered
  the same way and cost no Fusion round-trip, which is the point of the engine.
- **The catalog defines what the system can build.** Seeding it thinly makes
  the machine reliable and narrow, and that trade is the reason the bounce path
  exists at all: it is how you find out which action to write next. It now
  holds forty-one: `user_parameters`, `revolve_profile`,
  `revolve_curved_profile`, `extrude_rectangle`, `extrude_polygon`,
  `shell_body`, `sweep_handle`, `fillet_edges`, `chamfer_edges`, `hole`,
  `cut_pocket`, `slot_cut`, `groove`, `flute_band`, `clear_void`,
  `counterbore`, `combine`, `pattern_rectangular`, `loft`,
  `make_component`, `unfile_component`, `joint`, `joint_limit`, `pin_socket`,
  `extrude_outline`, `revolve_outline`, `extrude_ellipse`, `face_pocket`,
  `emboss_text`, `pattern_circular`, `perforate_surface`, `radial_ribs`,
  `angled_cut`, `rod`, `hinge`, `delete_bodies`, `spur_gear`, `motion_link`,
  `gear_train`, `stack_gear`, `assemble_gears`.
  **This list is checked against `fusion_actions.ids()` by
  `test_contracts`**, because it went stale twice — once at six actions and
  once at thirteen — and both times the prose was the only record of what the
  system could build, so nothing noticed.
- **`revolve_curved_profile` is the only action that can build a CURVE.**
  Until it landed the whole buildable vocabulary was straight-sided —
  `revolve_profile` renders a four-point frustum and `loft` blends two circles
  into a straight cone — while `SIGNATURE_MOVES` asked every plan for a waist,
  a shoulder or a swell. It revolves an arc silhouette, or a fitted spline
  through nine stations. `bulge_mm` is `coord` rather than `mm` because a waist
  IS a negative bulge and `mm` refuses anything `<= 0`. A bulge under 0.1 mm is
  REFUSED rather than built: three collinear points are a degenerate arc, and
  the straight body it would produce is the one shape this action must never
  make. Its outcome is checked against the ANALYTIC FRUSTUM the same three
  numbers would have produced, and the SIGN of the difference must match the
  sign of the bulge — because a curve that came out straight builds cleanly,
  has the right bounding box and lands `bbox_fill` on the frustum value, so
  every measured check downstream passes it.
- **`groove` turns a RING, and the body count is what proves it worked.** A
  revolved ring at a stated height, cut in or raised out; two calls at one
  centre are a lip-and-groove joint, which is the move `SIGNATURE_MOVES` names
  for the Enclosure family and nothing could build. `center_z_mm` is `coord`
  rather than `mm` because a collar ring sits at the foot and `mm` refuses
  anything `<= 0`. Its outcome check is `root.bRepBodies.count`, checked
  BEFORE the post-cut volume: a groove deeper than the wall severs a shelled
  vessel into two loose rings, the volume drop that comes with it looks
  entirely healthy, and by then `body` no longer names the thing that was
  measured. That is `shell_body`'s own signature arriving through a different
  action.
- **`flute_band` is the move the knowledge asks four families for and nothing
  could build.** `SIGNATURE_MOVES` wants a fluted or knurled grip band on a
  Tumbler (8–12 flutes, ~1.5 deep), vertical flutes on a Vase, a faceted band
  on a Bottle, a knurl on a cap — every one of them N copies around an axis,
  against a catalog whose only pattern was RECTANGULAR. So the section above on
  the signature could ask every plan to commit to a considered detail while the
  detail it uses as its own worked example was unbuildable through an action.
  It cuts flutes in or raises ribs out between two heights, and it takes
  `surface_dia_mm` for the reason `groove`, `sweep_handle` and `clear_void` all
  do: a tapered body has a different diameter at every height, and reading the
  bounding box gives the widest.
  **It places its own flutes rather than asking Fusion to pattern them**, and
  that is deliberate rather than incidental: `pattern_rectangular` records this
  installation returning **6 elements for a 2×1 request**, reproduced with no
  project code in the way, so the one repetition primitive the catalog has is
  known-unreliable here. A loop that positions each circle itself cannot be off
  by a factor nobody controls.
  Four outcome guards, and the interesting ones are the two the VOLUME cannot
  see — the shape this file keeps meeting. A cut is *supposed* to remove
  material, so "it removed some" says nothing about whether it removed the
  right thing: a band cut past the wall severs the body (**count**) or opens
  the cavity to the outside (**genus**, the rule `cut_pocket` and `clear_void`
  already carry — a blind cut must not change the topology), and both read
  perfectly healthy as a volume drop. The third is upstream of the solve and is
  the one with no downstream detector at all: **overlapping flutes MERGE into
  fewer profiles**, so a part asked for twelve comes out with six, the volume
  still moves, the body count still holds, and every measured check passes it.
  Fusion answers that exactly (`sk.profiles.count`), so it is asked before
  anything is built. A raise deeper than the flute's own diameter is REFUSED
  rather than built, because its inner edge would leave the surface behind —
  `groove`'s logged floating-band failure, caught before the solve instead of
  after it.
- **The builder is shown an INDEX plus slots only for what its plan names.**
  `builder_view(focus)` renders every action's one-line purpose and the full
  slot list only for the ids the plan's own `[marker]`s name; `focus_from_plan`
  reads them and `_builder_instructions` splices the result in at
  `CATALOG_MARK`. An empty focus renders everything, which is what a plan
  written in plain prose gets — and that is the ordinary case, not a fallback.
  The index is never dropped: an action the builder cannot see would be
  bounced as `unknown_action` when the catalog can in fact build it.

### `run_script` is the ordinary path, and the prompt used to say otherwise

`geometryAgent` said **"PREFER run_action OVER run_script, ALWAYS"**, and
`unknown_action` was described as the answer to *any* operation the catalog
lacks. Neither could be obeyed. **The catalog held six actions and a CHAMFER
was not one of them** — while a chamfer is the single most-requested operation
in the whole logged record, **32 steps against 29 for a fillet** — and neither
was a hole or a cut. `EXAMPLE_PLAN`'s own step 4 chamfers the base, and
`PROCESS_RULES` *requires* a chamfer rather than a fillet on the underside of a
printed part, since a bottom fillet needs support and a 45° chamfer does not.

So the two ways out of that were not equal. **Making markers mandatory at the
gate would have rejected the system's own worked example**, and every mug plan,
on the most-requested operation there is; and taking `unknown_action` at its
word would have bounced every chamfer back to the planner and ended every
build. The prompt is what changed instead: `run_action` is the better path for
the operations it covers, `run_script` is the ordinary one, and a plan whose
steps are plain prose is not defective. `unknown_action` is now for an
operation this system cannot perform **at all**, where a different operation is
needed rather than different code.

**The three named there are now in the catalog** — `chamfer_edges`, `hole` and
`cut_pocket`, taking it from six actions to nine. `chamfer_edges` is the one
that had to exist, and it defaults to `where="bottom"` rather than mirroring
`fillet_edges`' `all`: the reason to reach for a chamfer over a fillet is the
underside, so an `all` default would chamfer a mug's rim, which is the edge
`PROCESS_RULES` asks to be filleted. The two cutting actions needed a new slot
kind — **`coord`, a signed length** — because `mm` refuses anything `<= 0`,
which is right for a wall thickness and wrong for a position: a hole at `x=0`
is on the axis and one at `x=-15` is on the other side, and no action could
express a position at all before it.

**Both cutting templates set their depth with the sketch PLANE rather than a
negative extrude**, and that is the whole reliability argument for having them
in a template. A pocket is measured down from the top face while an extrude on
a standard plane runs up, so the direction is the ambiguity — the same class
that put `sweep_handle`'s path below the origin and its section on the wrong
plane. Offsetting the sketch to `top − depth` and cutting upward through the
top means the extrude only ever runs one way. `hole` reads its own through
distance off the body's bounding box instead of the cheatsheet's fixed 200 mm,
which is not through for a body that does not start at `z=0`; and both raise
when the volume did not move, because a cut that removes nothing is this
project's most expensive shape — a script that "succeeded" having done nothing.

**Marking a plan now PAYS, which it never did before.** A marker used to be
pure cost to the planner — it bought a gate check and nothing else. It now also
decides how much of this agent's prompt is about operations the build will never
perform: a fully-marked plan sends 27,879 characters where a prose one sends
42,405, a **34%** cut, and the saving grows with the catalog. That is a reason
for the planner to adopt them without anything being made mandatory.

**Mandatory markers are still NOT switched on, and the catalog widening is not
by itself the reason to.** The stated condition was that the catalog be able to
express a whole plan; that is now met — chamfer, hole and cut were the named
minimum, and `counterbore`, `combine`, `pattern_rectangular` and `loft` close
the rest, so a mug, a bracket and an enclosure are all expressible.

**The adoption figures this section used to rest on are now OUT OF DATE, and
the mechanism worked the first time it was exercised.** For a long time this
file said *"no plan has emitted a marker (0 of 32) and no builder has ever
called `run_action` (0 of 261 logged tool calls)"*, correctly noting that the
catalog landed 2026-08-06 and the last logged geometry build was 2026-08-04, so
no build on record had ever run with it present. `20260813_233134` is the first
that did, and it is 3 for 3:

| | this run |
|---|---|
| plans carrying markers | **3 of 3**, on **every step** (8/8, 9/9, 9/9) |
| distinct action ids named | 8 of 13 |
| builder `run_action` calls | **17 of 40** steps |
| `_trim_recipes` fired | yes — 31,963 chars against 42,866 for a prose plan |

So `focus_from_plan` read the markers off `1. [shell_body] Shell 'MugBody'...`
without trouble, the self-activating trim did the **25%** cut it was written
for (~109,000 tokens saved across the run's 40 builder calls), and the builder
used the actions. None of that had ever been observed before. The planner was
never the obstacle it looked like — it simply had not been asked since the
catalog existed.

**What the run also shows is that adoption is not the same as reliability**,
and this is the more important half. `shell_body` was called **thirteen times**
and reported `shelled 'MugBody' wall 4.0 mm, volume now 25446.9 mm3` — the same
number — every time, because the template was removing the wrong face and
nothing compared the result with anything. See **The shell action removed the
side of every vessel** below. A marker adopted onto a broken template is worse
than no marker, because `run_action` is the path the builder is told to trust.

Mandatory markers still wait, but the argument has changed: it is no longer
"the planner has never produced one" (it has), it is that ONE run is one run —
`MIN_RUNS_PER_CONFIG` is 2 for the reason this file gives everywhere else — and
the catalog's own templates have just been shown to need execution against real
Fusion before they can be trusted. Get a second marked run, and get
`fusion_selftest.py` executing every action's *outcome* rather than only its
syntax, before blocking a plan for lacking one.

## The builder spent one model call per Fusion operation, and that is what ends these runs

Every other budget in this file bounds WORK — steps, replans, review rounds,
research turns. The thing that actually runs out is **agent calls**, and
`run_builder` was structurally committed to the worst possible exchange rate:

| | |
|---|---|
| builder calls in `20260813_233134` | **40 of the run's 48** |
| measured seconds per builder call | **50.8** |
| calls `DEFAULT_RUN_SECONDS` affords, whole run | **~106** |
| a Fusion bridge round trip (`POLL_SECONDS`) | **0.5 s — under 2% of a call** |

So the loop was paying a 50.8-second model call to be told the next step of a
sequence **the plan had already decided**, and then spending half a second
performing it. The catalog made each of those steps a named operation with
typed slots and a template that verifies its own outcome; nothing made them
cheaper to ask for.

`run_actions` takes a LIST. One model call, several catalog actions, run in the
order given. Seven things are load-bearing, and all 7 mutations of them fail
`tests/test_actions.py`:

- **The phase budget is spent per SCRIPT, never per turn.** `run_builder`'s
  loop counted iterations, and leaving it that way would silently multiply
  `MAX_PHASE_BUILDER_STEPS` by `MAX_ACTIONS_PER_TURN` — five times the Fusion
  work the phase was ever allowed, bought by a change that was supposed to buy
  model calls. `spent` counts scripts sent, so batching changes what a call
  gets you and never what the phase may do.
- **ACTIONS only, never `run_script`.** A raw script carries no outcome guard,
  so a batch mixing the two would have no honest place to stop — the harness
  cannot tell a script that built the wrong thing from one that worked. Every
  template checks its own result and raises, which is the entire reason a
  batch can be stopped at the right element.
- **It stops at the first action that did not do what it said, and keeps
  everything before it.** Each action is a separate bridge request rather than
  one concatenated script, and that is deliberate: the add-in rolls back a
  failed script WHOLE (`_rollback_script_changes`), so a concatenated batch
  would discard the good work ahead of the failure and re-do it next call.
- **Every action is rendered before any is run.** Rendering is pure templating
  over the slots and cannot depend on an earlier action having run, so a bad
  slot in element 3 is caught with Fusion untouched — the preflight bargain
  `check_script` already makes. It also keeps the record in order: recording
  "action 3 was wrong" after 1 and 2 had executed reads backwards to every
  guard downstream.
- **A batch too long for the remaining budget is REFUSED, not truncated.**
  Running the first two of a three-action batch and saying nothing builds a
  part the agent never asked for — the silent-wrong-success shape this file
  keeps paying for, from `shell_body`'s thirteen cheerful failures to
  `pattern_rectangular`'s 6-for-2.
- **`MAX_ACTIONS_PER_TURN` is 5 and has no run behind it.** Stated plainly
  because this file's own rule is that an unmeasured threshold is a
  hypothesis: what bounds the risk here is not the number but the templates'
  outcome guards, and **setting it to 1 reproduces the previous behaviour
  exactly**. Read it as a ceiling on how far ahead of the state the builder
  may run, not as a claim about the right amount.
- **Every executed action appends its own ordinary `run_script` step.** That
  is what keeps `_retry_block`, `_stall_reason`, `_no_progress_scripts` and
  `_state_block` reading exactly what they read before — one entry per script
  sent, batched or not. A failing batch costs one step and one failure, the
  same as a failing single action, so no streak counter moves differently.
- **Each of those steps says WHERE IN THE BATCH it was**, and without it the
  prompt's promise that the builder is *"told exactly which one failed"* was
  not kept. Every element records an ordinary `run_script` step carrying the
  TURN's thought, so a batch that stopped at element 2 of 4 read in the history
  exactly like one that ran all four and had the last one fail — and the
  builder would then reason about three operations it had not performed. The
  position goes in the THOUGHT, because that is a field
  `_format_step_for_history` already renders for every step; it must not go in
  the error, which is also `_condense_error`'s repeat signature and would then
  pick up a counter that changes each time the same failure recurs, defeating
  the repeat detection. Asserted on the prompt the NEXT call receives — the
  step dicts alone would pass with the history renderer never showing a thought
  at all — including that the element which never ran is never mentioned.

The execute path was lifted into a closure (`_execute`) **unchanged** before
any of this was added, and the whole suite was run on that refactor alone
before the batch branch existed — the one way to know a behaviour-preserving
refactor preserved behaviour.

**One thing the refactor did NOT preserve, found by re-reading it rather than
by a test.** Lifting the render out of the loop into `_render_action` left it
logging `{"tool", "action"}` where the single-action path had logged its whole
decision — so a rejected slot wrote a run-log entry naming the action and
nothing about the arguments that were wrong. `self_correction_logs/` is this
project's primary debugging tool and a slot failure is diagnosed from exactly
two things: what the agent was trying to do, and what it actually sent. Both
are back, and pinned by driving the real builder and reading the log calls,
which is also the first time the log's own content has been asserted at all.

**What this does not do.** It does not make a call cheaper, and it does not
help a plan written in prose: a prose plan has no markers, so its steps are
`run_script` and go one at a time exactly as before. The saving arrives with
marker adoption, the same condition the recipe trim is on — which is now
worth having twice over, since a marked plan buys both a smaller prompt and
fewer calls. `materialsAgent` does not have the tool: it has no catalog.

## Four actions reported success without reading anything back

`run_actions` stops a batch at the first action that "did not do what it
said", and that guarantee is worth exactly as much as the templates' own
guards. So the first thing to do after shipping it was to check the claim, and
it was false for four of the twenty-nine. Each is the shape this file calls
the most expensive in the system — **a step that reports success having done
nothing** — and each had a fix already written for a sibling that never
reached it:

| | what it printed | what it never checked |
|---|---|---|
| `chamfer_edges` | `chamfered N edges at D mm` | that N was not **zero**, and that anything was cut |
| `combine` | `join done: bodies now N` | that N went **down** |
| `loft` | `Neck volume 65973.4 mm3` | anything at all — 0 raises in the whole template |
| `user_parameters` | `wall = 3.5 mm` | that the write **took** |

- **`chamfer_edges` is the one that matters most, because it is the more
  requested of a pair whose other half was fixed.** `fillet_edges` carries an
  empty-selection guard and a face-count guard, both added because *"a reported
  mug came back with square corners"* — and the logged record holds **32
  chamfer steps against 29 fillets**. Worse, `where` defaults to `"bottom"`
  here rather than `"all"`, so an empty selection is the LIKELY case rather
  than the unlucky one: a body whose lowest edges do not match picks nothing,
  chamfers nothing, and prints a cheerful count of zero. The volume cannot be
  the test — a chamfer removes material on a convex edge and adds it on a
  concave one — and the face count can, exactly as for the fillet.
- **`combine` printed the body count and compared it with nothing**, which is
  precisely the measurement that decides whether a boolean worked. A join
  between two solids that do not share a volume leaves BOTH bodies and the
  target's volume unmoved; this file already states that outright (*"`combine`
  on two disjoint solids leaves two bodies as well"*), and the template
  reported it as a successful join. `after == before - 1` is exact for a join,
  since the tool is consumed. A cut or an intersect consumes the tool either
  way, so the count says nothing there and the target's own VOLUME is the
  test — re-looked-up **by name**, because a cut can sever the target and the
  handle taken before it stops naming the thing that was measured, which is the
  ordering `groove` already learned the hard way. The message names the cause
  and says outright that re-running will not help: a boolean cannot fuse what
  does not overlap, which is the wrong advice `_body_count_findings` used to
  give for the same defect.
- **`loft` was the only template in the catalog with no `raise` anywhere.** Two
  circles on parallel planes are a CONICAL FRUSTUM, so what it must weigh is
  closed-form from the three numbers already in hand — the same assertion
  `extrude_outline` and `revolve_outline` already make. Its own first comment
  warns that *"both on one plane lofts to nothing"* and nothing checked.
  **The tolerance is 5%, not the 1% `extrude_outline` uses**, and the asymmetry
  is deliberate: that identity is exact by construction, while this one assumes
  Fusion's two-profile loft is RULED — almost certainly true and **not executed
  from here**. Every failure it catches is off by tens of percent or by orders
  of magnitude, so a wide band loses nothing and cannot stop a correct build.
  If a live run reports a near-miss, the loft is not ruled and that NUMBER is
  what to revisit, not the check.
- **`user_parameters` printed the plan's number whether or not it landed**, and
  `20260728_224517` is the run where exactly that happened: every add was
  skipped by an `if itemByName(...) is None` guard and the state went on
  reporting the previous design's values — the table every reviewer downstream
  reads. Assigning rather than adding fixed that half; nothing checked that the
  assignment took. A parameter that is driven by an expression, locked, or
  written in a unit Fusion rejects keeps its old value and raises nothing. It
  reads every value back and compares.

**The standing check is catalog-wide**, because the next action is the one
nobody will remember to look at. `test_actions` renders all 29 with the
self-test's own slot values and requires a `raise` below the last mutating
call. It is a LINE-ORDER heuristic and is written as one: it cannot tell a good
guard from a weak one — the four checks beside it do that for the four above —
but it catches the shape that has now cost this project four separate silent
successes, and it is proved against a synthetic guardless template, because a
sweep that cannot find the defect it exists for is the vacuity this file keeps
recording.

**Its mutator set is deliberately WIDE, and widening it is what found the one
exemption.** A narrow set is how this check would quietly tune itself to pass:
any real mutation it does not know about moves the "last work" line earlier,
and a guard sitting ABOVE the real work then counts as sitting below it. Taken
from four names to ten — the sketch constructors, `addNewComponent`,
`copyToComponent`, `deleteMe` — it reports `unfile_component`, whose last call
is a `deleteMe`. That one is correct and the exemption is stated with its
reason: it DOES raise when the bodies did not come back to the root, and then
removes the empty part as a tidy-up whose failure is a NOTE **on purpose**,
because by then the bodies are already where the caller needed them and
raising would turn a completed repair into a dead build. The exemption is
pinned so it cannot start covering a real gap — deleting that action's actual
outcome guard fails the suite. All six mutations of this work fail it —
`chamfer_edges`' two guards, `combine`'s count comparison, `loft`'s volume
assertion, `user_parameters`' read-back, and `unfile_component`'s own outcome
guard, which the exemption must not excuse.

**Neither self-test group needed changing, and one of them gets stronger.**
The `loft` group builds a Ø60→Ø30 neck from z=0 and a 70×70×8 base from z=0, so
they genuinely overlap; the stacked-vessel group starts its neck at 195 on a
body ending at 199.3 for the same reason, which this file already explains as
`ATTACHMENT`'s own rule. Both previously rested on the group's final body
count. The join now catches a disjoint pair **in the action**, naming the
cause, rather than leaving it to a count at the end of the group.

## The catalog was finally run against real Fusion, and six actions did not work — 2026-09-03

This file says, in eight separate places, that something "has NOT been executed
against real Fusion" and to run `python fusion_selftest.py` with Fusion open
before citing it as working. That was done, against **Fusion 2704.1.53**, and
the standing warning was right: **28 checks failed**, and six of them were
defects in shipped actions rather than in the fixtures. Five of the six could
not have been found any other way — every one is a Fusion API behaviour that no
amount of source reading reaches, and each had passed `check_script`, rendered
cleanly, and satisfied its stubs in `test_actions`.

It now stands at **192 checks passing and 3 failing**: no API key configured,
and `pattern_rectangular`'s 6-elements-for-a-2×1-request, which is this
installation's own quirk and which the action correctly refuses rather than
compensating for.

### The one that had to be cleared first, and the wrong diagnosis it got

The run opened with `arc_poly`, `round_poly`, `round_loop` and `mirror_poly`
missing from the script namespace — a third of the catalog dead — while the
add-in file on disk defined all four. All three installed copies were
byte-for-byte the checkout's (sha256 verified from inside Fusion, against the
file the running module reported as its own `__file__`), and the running module
simply did not have them: `hasattr(m, "_arc_poly")` came back **False** while
`b"_arc_poly" in open(m.__file__, "rb").read()` came back **True**. That is the
reload gotcha in `fusion_addin/CLAUDE.md`, met for the second time.

**And the self-test told the user to do the thing that would not have fixed
it.** Its INFO line read *"the installed add-in is out of date — run: python
install_action_runner_addin.py"* and its footer led with the same. Reinstalling
would have rewritten correct files and changed nothing; run from a worktree it
would also have silently repointed Fusion at that worktree, which is the hazard
the top of this file warns about. `llm.stale_addin_note` had this right and
explains at length why — *"LEADS WITH THE RELOAD, NOT THE REINSTALL"* — and the
self-test, which is the tool a person actually runs, contradicted it. Both
places now say **RUNNING** rather than "installed" and lead with Stop/Run.
`test_selftest` pins the ordering by INDEX (`out.index("Stop") <
out.index("install_action_runner_addin.py")`), not by presence: the old footer
mentioned both, so a presence check passes on either wording.

### The six

- **`face_pocket` could not cut ANY face of ANY body.** `root.sketches.add(face)`
  comes back with the face's own boundary already **auto-projected** into it —
  four `isReference` curves on a rectangular face, and `profiles.count` is
  already 1 before the pocket is drawn. Drawing the pocket inside makes **two**
  profiles (measured: 2000 mm² of surrounding face, 400 mm² of pocket), and
  `profile_of` then refuses to guess — which is exactly right, and is why the
  action raised on all six directions. The projected curves are deleted before
  anything is drawn; the sketch then closes into the one profile the action
  meant. **The third of the self-test's three faces was not what it looked like,
  and a live probe on 2026-09-10 found it.** The front and right pockets cut at
  100% and 100%; the underside recess reported 99%, which this paragraph put
  down to the corner rounding. The 99% is the rounding — but the recess was cut
  into the WRONG FACE. The action picked faces by the raw plane normal, and an
  extruded block's bottom face reports its plane's normal UP with
  `isParamReversed` set, so the only face whose raw normal read down was the
  front pocket's lower wall, which looks UP into the pocket. The recess was
  sketched on that and cut a 60 × 30 cavity sealed inside the block: 99% of the
  volume, holes 0 → 0, one body, and the real underside still at its full
  6000 mm². See **What run 2's build met: a plate with no bottom** for the fix,
  and the shell-count guard that now refuses a sealed void.
- **`emboss_text` refused every label it was ever given.** A `SketchText` makes
  **no profiles at all** — after `texts.add` the sketch reports `profiles=0` and
  four curves, which are the boundary box of the multi-line placement rather
  than the letters. So the template's *"one region per closed letter loop"* was
  simply wrong about this API, `sk.profiles` came back empty, and the guard
  fired with *"produced no profile to build from"* on a string that renders
  perfectly well. The `SketchText` object ITSELF is what
  `extrudeFeatures.createInput` takes. Verified both ways: engrave 19200.0 →
  19177.5 mm³, raise 19177.5 → 19192.9 mm³, one body.
- **`joint` died on its first call, every time.** `ConstructionPointInput.
  setByPoint` takes a raw `Point3D` and a **parametric** design refuses the add
  outright — `3 : Environment is not supported` — in the ROOT component as well
  as in a sub-component, and activating the occurrence first does not help. A
  **sketch point** is accepted everywhere and keeps the height it is given (a
  point placed on the part's own xY plane at z came back with exactly that world
  z), and makes the same `JointGeometry`.
- **...and then Fusion refused the joint for a second reason.** `joints.add`
  moves the FIRST geometry to meet the second and rejects the whole thing when
  that part is grounded: *"First component to move is grounded, it can not
  move."* Exactly one part of an assembly is grounded by design — that is what
  `make_component`'s `grounded` slot is for — so naming the grounded part first
  is the ORDINARY case and not a mistake to report back. The geometries are
  ordered by which part is fixed. Neither part moves either way, since both
  points are put at the same world position, so the swap costs nothing. Two
  grounded parts is a real error and says so. The group now reports 0 loose
  bodies, 2 parts, 2 bodies inside them and **1 joint** — the four counts it has
  always declared.
- **`unfile_component` left TWO of every body.** Removing the now-empty
  occurrence deletes the **timeline feature** that filed the bodies, so the
  originals come back beside the copies just moved out: root went `['Panel']` →
  `['Panel', 'Panel']`. Every guard in the template had already passed, because
  all of them run BEFORE the part is removed — the shape this file keeps
  recording, a step reporting success having built the wrong thing. The bodies
  that arrive are marked first (read off the root, never assumed from `names`,
  since Fusion disambiguates a name that is already taken), and after the part
  is removed the marker says which is which: where the original came back the
  marked copy is surplus, where it did not the marked copy takes the name. A
  reconciliation that cannot finish is reported rather than shrugged off.
- **`groove` on a tapered surface gave Fusion's message, not its own.** A ring
  stated at a diameter the body does not have at that height turns air from end
  to end, and Fusion rejects the cut outright — *"No target body found to cut or
  intersect!"*, naming neither the ring nor the height nor the diameter. The
  volume guard at the bottom of that template, written for this exact case,
  never ran. Fusion's refusal is caught and answered in the action's own terms.

### The seventh was the fixture, and it is the reason the sixth was found

The self-test's own tapered-shoulder group stated `surface_dia_bottom_mm 55.2`
and `surface_dia_top_mm 50.4` for a ring centred at z=55, 6 tall. The silhouette
runs r=30 at z=40 to r=18 at z=70, so the ring's edges at 52 and 58 sit at Ø50.4
and Ø45.6 — the fixture's numbers are the diameters one whole ring-width lower.
The cutter therefore stood entirely clear of the material. Corrected, the groove
builds (188872.6 → 187557.8 mm³). Worth knowing because the fixture was wrong in
the direction that looks like a working action: had it been wrong the other way
the ring would have cut, and nothing would have been learned.

### What is now proven, and what still is not

**Proven live**, and every one of these was carrying a "has not been executed"
note before: all three loop helpers close into exactly one profile from exactly
the curve count they promise, and `ArcLoop`'s area reads **1995.0 mm²** against
the 1500 its four corners enclose — the assertion that separates an arc from its
own chord, which every count-based check passes either way. `extrude_outline`,
`revolve_outline` (straight, stepped, curved and per-corner-rounded),
`extrude_ellipse`, `face_pocket`, `emboss_text`, `pattern_circular`,
`flute_band` on a taper, `groove` on a slope, the assembly group and the
unfile-and-edit group all build and leave the body, part and joint counts they
declare.

**Still not proven.** `pattern_rectangular` is unchanged and still returns 6
elements for a 2×1 request; the action refuses it and names `copyToComponent`
plus a `moveFeatures` translation as the way round, and this file's standing
refusal to compensate for it stands. The **state export** was NOT re-measured:
the running module predates it, so `open_ends`, `curves`, `profile_areas_mm2`,
`tangent_edges`, `base_span_mm`, `disjoint_lumps` and `is_rolled_back` still
have no reading off a real `get_state` — **stop and re-run the add-in in Fusion
and run the self-test again before citing any of those.** And the six fixes are
proven for the geometry each self-test group builds; they are not a claim about
every shape those actions can be asked for.

Every one of the six fixes was mutation-checked: put back the way it was, each
turns its test module red.

## The cheatsheet is most of the builder's prompt, and only a third of it could be cut

`geometryAgent`'s system prompt is the biggest recurring cost in the system —
the whole of it is resent on every one of up to `MAX_PHASE_BUILDER_STEPS`
calls — and it is the single biggest obstacle to running this on a small local
model, which is the stated goal. **The numbers this section used to open with
are stale and are recorded here rather than overwritten**, because the way they
went stale is the point:

| | when `_trim_recipes` landed | measured 2026-09-10 |
|---|---|---|
| the cheatsheet | 42,405 | **69,924** |
| the whole builder prompt, prose plan | 42,405 | **103,176** (re-measured 2026-10-02) |
| fully marked | 27,879 (**34%** off) | 82,856 (re-measured 2026-10-02, after `face_pocket`'s `through` slot and the gear actions) |
| the share no rule could cut | about a third | **49.3%** |

Nothing regressed and nothing was mismeasured. The sheet simply grew by half
again — ATTACHMENT, the filing one-way door, the sketch loop helpers, face
picking — and **every one of those sections was placed outside a `<<recipe:>>`
region on purpose**, by the rule three bullets down. So the trimmable share
fell from about two thirds to under a third while the total rose, and the
saving the mechanism was built for quietly shrank. That is the same silent
staleness the action-id list hit twice; the difference is that the id list is
pinned by `test_contracts` and this was pinned by nothing. **It is pinned
now**: that module re-measures the three figures in the table above and fails
when the file is more than 5% out, carrying the new number in the message so
refreshing it is a copy-paste. Bounded rather than exact on purpose — exact
would turn every paragraph added to a prompt into a red suite, taxing the
ordinary edit to catch the rare drift, while 5% still catches the 50% growth
that actually happened. The pattern match is asserted separately, because a
reworded table would otherwise make all three checks vacuous rather than red.

It was also, when it landed, doing **100%** of the work: no plan had ever
carried a marker and no builder had ever called `run_action`, so every real
build wrote raw scripts out of those recipes. Deleting them outright would
have removed the only guidance the path every logged build actually takes has,
on the strength of a mechanism no run had exercised — the "spend the budget on
a hypothesis" failure this file records against `STALL_NO_PROGRESS_SCRIPTS` and
against mandatory markers.

So `_trim_recipes` drops a worked recipe **only when every action it duplicates
is one this plan named**. Four things are load-bearing:

- **A prose plan is byte-for-byte as well served as before.** That is the
  ordinary case, not a fallback, and it is what makes the change safe to ship
  before any run has used a marker.
- **A region covering several actions needs all of them marked.** Marking
  `combine` alone must not delete the EXTRUDE recipe sharing its region — the
  builder is still about to hand-write that one. `any` instead of `all` was
  MISSED by every test until a plan marking exactly one of a pair was written.
- **The fundamentals are never inside a RECIPE region**: units and the injected
  helpers, SKETCHES, 2-D GEOMETRY, CLOSED PROFILES, PICKING A FACE BY WHICH WAY
  IT LOOKS, REFERENCE / INSPECT, the threads advice, DESIGN STATE, STRATEGY.
  `run_script` remains the ordinary path and those are what it needs whatever
  it builds. Read that as *whatever it builds* — a section needed only by
  builds of one KIND is a `<<topic:>>` region instead, and applying this rule
  to those is what took the un-cuttable share to 68%. See below.
- **The sentinels never reach the model.** `<<recipe:ids>>` / `<</recipe>>` and
  `<<topic:name>>` / `<</topic>>` are prompt-source bookkeeping, stripped
  whether or not the region is dropped, and `INSTRUCTIONS` still contains
  everything so `test_cheatsheet`'s assertions read the full sheet unchanged.

Measured end to end when it landed: 42,405 characters for a prose plan, 36,343
with one action marked, 30,679 with five, **27,879 fully marked — 34%**. Not
the 90% a naive reading of "the cheatsheet is 92%" suggests, because a third of
the sheet was fundamentals that are never cut. That third is now 68%, which is
what the next section is about.

### The fundamentals rule was right and became the whole cost

**"Fundamentals are never inside a region" is a rule about `run_script`, and it
was applied to sections that are not fundamentals for every build.** Three of
them, 8,152 characters, in every builder call ever made:

| | | about |
|---|---|---|
| JOINING ONE FORM TO ANOTHER | 3,451 | attachments |
| SEVERAL PARTS ARE SEVERAL PARTS | 3,168 | assemblies |
| A CUT HAS TO LEAVE SOMETHING BEHIND | 1,533 | cuts |

A mug that is revolved, shelled and filleted **never files a part**, and 3,168
characters on components, joints, participant bodies and clearance ladders
reached its builder on all forty calls. That is not a fundamental it might need
whatever it builds; it is a fundamental for a class of build this one is not.

`<<topic:name>>` is the second region kind, and **the quantifier is the
opposite of a recipe's**, which is why the two cannot share a sentinel: a
recipe goes when EVERY action it duplicates is marked (the catalog now does
that work), a topic goes when NONE of its actions is marked (the plan does no
work of that kind). Six things are load-bearing, and all 9 mutations of them
fail `tests/test_actions.py` and `tests/test_contracts.py` — each of the three
drop conditions removed in turn, an unknown topic deleted rather than kept, the
call site dropping the prose argument, the markers left in `_plan_prose`, the
topic regions never substituted at all, a sentinel removed from the sheet, and
a trigger action renamed out from under its topic:

- **A topic needs THREE conditions before it is dropped**, and each closes a
  different way of being wrong. The plan must carry markers at all — with an
  empty focus the whole sheet is rendered, exactly as before, which is the
  invariant the recipe half already rests on. No marked action may belong to
  the topic. And no step's PROSE may name the operation either.
- **The prose test is what makes this safe at PARTIAL adoption**, and it is
  the one with a run behind it. A plan that marks its revolve and then says
  "sweep the handle onto the body" in words is about to hand-write an
  attachment, and dropping JOINING there would remove the fix for **the
  most-reported defect in this project's history** — three separate user
  reports of the handle not meeting the body. The markers alone say that plan
  attaches nothing.
- **Both tests err toward KEEPING, so the vocabularies are deliberately
  loose.** A match on either one keeps the section, so `hole` matching inside
  `whole` costs nothing and the word nobody thought of costs the section.
  Widen them, never prune them.
- **`_plan_prose` STRIPS the `[action]` markers, or the two tests are one
  test.** `2. [sweep_handle] x` contains the string "handle", so leaving the
  markers in makes the prose test fire wherever the marker test already does —
  and the marker test can then be deleted outright with everything still
  green. That mutation was MISSED until the markers were stripped, and the two
  behaviour cases that were supposed to catch it had to stop describing what
  they build and use neutral step text. No behaviour check can see this on its
  own, since the bug only ever keeps MORE, so it is asserted on the helper.
- **An unknown topic name KEEPS its section.** A sentinel added to a prompt
  with no entry in `_TOPICS` must fail loud in `test_contracts`, never quietly
  delete a section nobody meant to make conditional. The reverse drift is the
  dangerous one and is pinned too: an action renamed out of a trigger set
  makes the section droppable for exactly the plans that need it, silently,
  because dropping is what this mechanism does.
  **`Action.tags` is the second statement of that, and until it was used for
  this it had NO READER anywhere** — 29 actions carrying a classification that
  looked meaningful and did nothing. It says what the trigger sets say,
  arrived at separately, so a new cutting action tagged `cut` and forgotten in
  `_TOPICS`, or an action renamed in one place and not the other, both fail
  the suite. CONTAINMENT rather than equality, and one-directional on purpose:
  the trigger sets are deliberately WIDER, because both topic tests err toward
  keeping — `cutting` holds `shell_body` and `emboss_text`, tagged `hollow`
  and `finish`, which remove material all the same. What must never happen is
  the reverse.
- **The un-cuttable share is now BOUNDED.** `test_actions` fails when more than
  52% of the sheet sits in no region at all — 49.3% today. That is the check
  that was missing while the number went from a third to 68%, and it is what
  forces the next fundamentals section to be a decision: wrap it in a topic, or
  raise the bound on purpose and say why.

Measured end to end, same three-action mug plan: **62,189 → 55,570 characters,
10.6%**, and the un-cuttable share **68.0% → 56.1%** (both figures as measured
that day; the sheet has grown since and the table above carries the current
ones). A prose plan is unchanged at 90,345 and a fully-marked one at 70,025,
because a plan that marks every action in the catalog genuinely does need all
three sections. The saving is
biggest exactly where it should be — a simple part, marked — and it compounds:
6,619 characters across a 90-step phase is about 160,000 tokens a run.

**What this does NOT do.** It cuts the prompt, not the number of calls, and the
number of calls is what ends these runs — `run_builder` still makes exactly one
model call per Fusion operation. `instructions.py`, the single-agent
cheatsheet, carries **no regions at all** and is not trimmed, correctly: that
loop has no plan and so no focus to trim against.

**The trap here is the call site, again.** Every check written against
`_builder_instructions`, `builder_view` and `focus_from_plan` passes with
`run_builder` reverted to plain `_instructions(agent_name)` — the same miss this
file records for the settled-row chip at `_settle` and `format_history` at
`run_builder`. `test_actions` drives the **real** `run_builder` with
`call_vision_model` mocked and asserts on the prompt that actually goes out.
Eight mutations of these mechanisms were run; three initially passed and each
was a real gap in the test, not in the code.

**Two defects in `sweep_handle` were fixed on the way past, because a reachable
broken template is a defect whichever way that decision goes.** It sketched its
path with POSITIVE sketch-Y on xZ, where the cheatsheet states in capitals —
and every logged vessel confirms — that sketch-Y runs downward, so the handle
was built below the origin, under the body it was meant to join. And it
sketched the section on `xYConstructionPlane`, which is neither on the path nor
across it: the "floating hook" the cheatsheet's own SWEEP recipe uses
`setByDistanceOnPath` to avoid. Neither could be executed from here — that
needs `fusion_selftest.py` and a live Fusion — so what `test_actions` pins is
that the template agrees with the convention the cheatsheet documents, since
the two disagreeing is how both got in.

**The old adoption figures — 0 markers of 32 plans, 0 `run_action` calls of 261
— are SUPERSEDED, and the way they were superseded is the point.** They were
never evidence that either agent rejected the catalog: it landed 2026-08-06
13:48 and the last logged *geometry* build was `20260804_120111`, two days
earlier, so no build on record had ever run with it present. An earlier commit
read those zeros as the planner ignoring an instruction, and that was an
overclaim. The first run that did have it — `20260813_233134` — marked **every
step of all three plans** and called `run_action` **17 times in 40 steps**. Do
not cite the zeros; they measured a gap in the record, not a behaviour.

## Contact is not connection, and the surface has an angle

Reported as *"the handle either doesn't meet the body of the mug, or the handle
goes through"*, and correctly as *"it's not just an issue with mug handles,
it's more global"*. Those are not two bugs and they are not about mugs. They
are one mistake — **aiming an attachment at a SURFACE, which has no thickness,
instead of at an OVERLAP** — and the two halves are the same plan seen from its
two ends.

**Everything below this line was executed against Fusion 2704.1.53**, and the
run corrected three claims that had been reasoned out and were wrong. Read the
corrections as the point of the section, not as footnotes: two of them were the
load-bearing justification for mechanisms that had already shipped.

### What the geometry actually is

A swept handle does not end at its centreline. The solid ends on a **DISC
perpendicular to the path's tangent**, so its deepest edge sits
`section/2 · tilt` further into the wall than the centreline does, where
`tilt = sqrt(1 - (n·t)²)` for the wall's outward normal `n` and the path's unit
tangent `t`. On an ordinary mug handle that term is worth about **1.1 mm**,
which is enough to invert the verdict on any end within a millimetre of the
surface. `design_checks._cap_bite` computes it; `fusion_actions.sweep_handle`
computes the same quantity from the other side.

Measured, one scratch document per sample — a Ø11 bar swept onto a Ø85
cylinder, ends at z=20 and z=80, bulging to x=80:

| centreline at r | 43.0 | 43.4 | 43.5 | 43.6 | 43.8 | 44.0 |
|---|---|---|---|---|---|---|
| `_cap_bite` | +1.14 | +0.08 | +0.07 | −0.05 | −0.28 | −0.51 |
| Fusion bodies | 1 | 1 | 1 | **2** | **2** | **2** |

**The sign of the arithmetic and Fusion's own fuse/no-fuse boundary agree to
0.05 mm.** That is the only reason any of this is arithmetic rather than a
guess, and it is what the whole section rests on.

### The three corrections

**1. A join that fuses nothing leaves TWO BODIES, not one body in two lumps.**
This was the stated justification for exporting `disjoint_lumps`, and it is
false. A sweep-with-join whose ends stop short leaves a second body with the
target's volume unmoved; `combine` on two disjoint solids leaves two bodies as
well. So `_body_count_findings` is what catches that case — and its advice was
actively wrong for it, telling the builder to *"combine them afterwards"* when
a boolean cannot fuse what does not overlap and would leave two bodies again.
It now names the cause. `disjoint_lumps` is kept for the reason
`_literal_in_typed_slot` is kept: the claim is certain, the false-positive rate
is zero by construction, and a check that never fires costs nothing — but it is
no longer described as what guards this.

**2. A centreline parked exactly ON the surface FUSES.** The first version of
`_attachment_findings` blocked it on the grounds that "a surface has no
thickness to hit". At r=42.5 on a Ø85 cylinder Fusion fuses and the body gains
10,427.7 mm³, because the tube's end cap reaches 1.1 mm further in. That was a
**false positive on correct work**, which is the failure this file guards
hardest against, and it shipped in the first cut of this change. The check
compares the cap's bite now, not the centreline, and `ATTACH_MIN_BITE_MM` (0.5)
is the sliver band ABOVE the measured zero rather than a margin around it.

**3. The body count does not catch the reported defect either — one end can
fuse while the other hangs in mid-air.** This is the sharpest result of the
run. Building `EXAMPLE_PLAN`'s mug both ways and intersecting the handle with
the body to see *where* they actually share material:

| | shared lumps | where |
|---|---|---|
| ends at r=35.9 / r=40.0 (corrected) | **2** | z 13.8–24.4 (135.4 mm³) and z 76.2–87.0 (143.5 mm³) |
| ends both at r=40.0 (as it was) | **1** | z 76.5–87.1 (144.7 mm³) only |

Both report **one body** and **one lump**. The old form's lower end shares
*nothing* — it is the handle that does not meet the mug, and neither the body
count nor the lump count can see it, because the top end fuses and carries the
whole handle. **`_attachment_findings` is the only thing in the system that
catches it**, which is the argument for having it at the gate rather than
downstream.

### The scale of it in the record

Every logged mug tapers — `_form_findings` blocks a straight-sided revolve on a
plan that declared a taper — so the wall is at a different radius at every
height, and every logged plan states both handle ends at ONE radius anyway.
Across the 25 logged plans that state a handle path, 50 attachment ends:

| | ends |
|---|---|
| never reach the wall at all (D5, blocking) | **29** |
| reach PAST the inner surface (D4, blocking) | **10** |
| bite under half a millimetre (advisory) | 1 |
| sound | 10 |

Every one of the 25 plans has at least one bad end and seven have one of each —
literally "the handle misses, or the handle goes through", in the same plan.
That is the defect rate of the plans, not the error rate of the check.

**The worked example carried it, which is why every plan has it.**
`designPlannerAgent.EXAMPLE_PLAN` — the artifact six logged plans transcribed
verbatim — put its arc at `(40,0,20)` to `(40,0,81)` on a Ø85→Ø72 body and
asserted in its own step 3 that *"both ends sit inside the wall so the join
takes"*. The wall is at r=37.4 at z=20. It now reads `(35.9,0,20)` through
`(80,0,50.5)` to `(40,0,81)` — **two different radii, each 1.5 mm inside the
wall at its own height** — and the table above is the proof that the change is
real geometry rather than a tidier number.

### The concept, which is what actually shipped

`design_knowledge.ATTACHMENT` states it once for every agent that decides a
design, in the vocabulary of any attachment rather than of handles: a lug, a
boss, a rib, a spout, a foot, a bracket arm. Two solids that do not share a
volume are two solids. So the piece runs INTO the body by 0.4–0.6 of the wall,
never measured off the arriving piece (half a Ø12 bar is 6 mm; a mug wall is
3.5), and the radius it is measured from is `r(z) = r_foot + (r_rim - r_foot)
z / height`, evaluated **per attachment**. Then two strategies, and the plan
says which:

- **A. LAND ON THE SURFACE** — compute `r(z)` at each end, sink it in, and aim
  along the wall's normal rather than straight in (`dx = embed / cos α`).
- **B. OVERLAP AND TRIM** — run the piece deliberately too far in, join it, and
  **re-cut the space that had to stay clear**. This is the general answer and
  needs no taper arithmetic at all. `clear_void` is that operation, and what
  makes it something a plan can commit to **in advance** is that on geometry
  which landed correctly it removes **nothing**: measured, Fusion raises on a
  cut that meets no material, the template catches it and reports *"the void
  was already clear"*, and that is a PASS.

Both cheatsheets carry it as a fundamentals section (`JOINING ONE FORM TO
ANOTHER`), outside any `<<recipe:>>` region, because `run_script` is the
ordinary path. **That was written before it was true of both**: for a long
time the section existed only in `geometryAgent`, and the single-agent sheet
had the arithmetic folded inside its SWEEP recipe, where a build attaching a
lug or a boss never read it. It is in both now and `test_cheatsheet` pins it —
see **The two cheatsheets had drifted** below.

### Two more things the live run taught

**A shell offsets along the surface NORMAL, so a tapered vessel's interior is
`r(z) - wall / cos α`, not `r(z) - wall`.** On the example mug that is 3.5082
against 3.5, and the 0.008 mm is not academic: cutting the cavity at the naive
figure shaved **168.77 mm³** off the wall and `clear_void` reported it as an
intrusion, while the normal-offset figure found nothing to cut. Any code that
derives an interior radius from a tapered exterior needs the `sec α`.

**`groove` had the identical defect and the self-test found it.** It read
`r_surface` off the BOUNDING BOX — the widest section — and its own comment
claimed the error was in the safe direction. That is true of a cut and false of
a raise: on a Ø70-rim / Ø62-foot tumbler the box reads r=35 while the surface
at z=12 is at r=31.4, so the raised band landed 2.6 mm clear of the material
and left a floating ring (**bodies 1 → 2**, caught by its own guard). It now
takes `surface_dia_mm` — the diameter at the ring's own height — exactly as
`sweep_handle` and `clear_void` do. That is the same concept found in a third
place by running it, and it is the reason to believe the concept generalises
rather than the handle being a special case.

### It happened again, and the check was silent — 20260825_203551

Reported again as *"the handle doesn't fully meet the body"*, on a run whose
design gate returned **zero findings**. Two separate causes, and the first is
the one worth remembering.

**The plan stated its path in the parameter names it had just been asked to
declare, and `_POINT` needed numerals.**

    start point at (handle_sweep_radius,0,handle_attach_low_z), mid point at
    (handle_sweep_radius+10,0,(handle_attach_low_z+handle_attach_high_z)/2)

That is the FULLEST form this file asks a planner for — three points, every
number traceable to a declared parameter — and it matched nothing, so
`_handle_geometry` returned None and every handle check went quiet. The arc's
ends sit at **r=85.5 against a wall at r=45**: forty millimetres of thin air,
and the gate passed it. `handle_sweep_radius` was the planner's own name for
the BULGE (45 + 35 + 6 = 85.5, correctly derived) used for the ends as well.
The section was written `a circle of diameter handle_section` — no Ø anywhere
— so that failed too. This is the same trap `_section_from_parameter` already
records, one field over: **the plan is asked to name its parameters and then
penalised for using them.** A later commit had already noticed it in passing
(the note above `_MEMBER_NOUNS`) and worked around it by reading the parameter
table instead of fixing the parse.

`_points_in` resolves names and arithmetic against the plan's OWN table
through `ast`, never `eval`, and never invents: a name the plan did not
declare makes the coordinate unreadable and the point is dropped, exactly as
before. `_section_plain` reads the Ø-less form. **Both are scoped to the step
that sweeps**, and that scoping is load-bearing in both directions — resolving
names made every point in the plan readable, including the REVOLVE step's own
half-profile, which sorts ahead of the handle's arc and is what `points[:3]`
would otherwise read as the handle; and a bare "diameter X" matches the foot
recess and the body just as happily as the bar.

Replayed over all 60 logged plans: **8 handles that never parsed now do, 7
plans gain findings, 0 lose any.** Every new finding was checked by hand — two
handles 5–6 mm clear of the body, two envelopes that forgot the handle, one
per-end pair that still misses its own taper — and all seven are real.

### A join can be real and still read as a gap

The second cause is that the action BUILT it, and everything passed. The
builder ignored the plan's bad coordinates and called `sweep_handle` with
`attach_dia_mm: 90` — correct — and got one body, genus 1, a real shared
volume. The render still shows the handle meeting the mug along a crease
rather than growing out of it.

The arc is the reason. `handle_span 50` over `handle_depth 35` on a Ø12 bar is
a **236°** arc: its end caps lean 2.82 mm, the tilt eats the whole allowance,
and the solver lands on its floor at **0.60 mm** of overlap.
`design_knowledge.ATTACHMENT` asks for 0.4–0.6 of the wall — 1.6–2.4 mm here —
so the action was delivering a quarter of what the knowledge states, and
nothing said so. Measured on Fusion 2704.1.53, contact patch per end:

| | embed | cap tilt | arc | contact |
|---|---|---|---|---|
| span 50, depth 35 (the run) | 0.60 | 0.469 | 236° | **110 mm³** |
| span 76, depth 35 | 2.00 | 0.123 | 194° | **216 mm³** |

Half the contact, for a handle that met every other check. The action now
reports it and names the span that squares the cap up — `2 × (depth +
section/2 + 0.4 × wall)`, which is where sagitta equals half-chord — and the
`clear_void` alternative, which has no tilt term at all. Taking the advice was
verified end to end: span 76 doubles the shared volume, **235.6 → 432.7 mm³**
over both ends, and silences the report.

**Reported, never refused, and that is the whole judgement here.** A closed arc
is what HUMAN_FACTORS' own minimum produces — ≥45 mm of span over ≥25 mm of
depth is past a semicircle once half a section is added — so raising would be
the guard that no correct mug can satisfy, which is precisely the failure the
tilt rule replaced. A closed arc cannot be landed deeply by strategy A at all;
that is the case strategy B exists for, and it is now said where the builder
reads it.

### A warning is not a mechanism — 20260825_231559

Third report of *"the handle doesn't fully meet the body"*, and this time the
system had already worked it out. The action printed, twice, in these words:

    SHALLOW JOIN: 1.13 mm of overlap where 1.60 mm (0.4 x wall) is what a join
    wants ... The handle will meet the body along a crease rather than growing
    out of it. Either widen the span to about 85 mm ... or run the ends
    deliberately deep and call `clear_void` afterwards.

and the builder went straight on to the next step. **The diagnosis was right,
the remedy was right, and nothing was obliged to act on either.** That is the
lesson: an advisory that is ignored is indistinguishable from no check at all,
and this one had been made advisory deliberately.

**The cause is the arc's SHAPE, not where its ends are put.** A swept end stops
on a disc square to the PATH, so the further the arc is from a semicircle the
harder that disc leans, and the lean digs past the centreline out of the same
wall the overlap needs. This plan stated both ends 0.5 x wall inside the
surface — exactly what `ATTACHMENT` asks — and still got 1.13 mm, because its
62 mm span over a 35 mm reach on a Ø12 bar leans 1.87 of the 4 mm wall. No
attachment radius fixes that.

    span (between attachment centres)  ~=  2 x (clear depth + half the section)

is where sagitta equals half-chord, the lean vanishes, and the whole embed is
available. A handle 35 deep on a Ø12 bar wants ~82 mm between its ends, not
50 — **and that makes the OPENING bigger, never smaller**, so nothing
ergonomic is traded for it. `design_knowledge.ATTACHMENT` now states the
overlap as the DEEPEST POINT rather than the centreline, and states that a
loop's span and its depth are one decision.

Three things changed, and the order matters:

- **`sweep_handle` REFUSES** an arc that cannot bury 0.4 x wall of centreline,
  instead of reporting it. It names the span that squares the caps up, the
  shorter reach that shortens that span, and `attach_mode='overlap_trim'`.
- **`attach_mode='overlap_trim'` makes strategy B something the ACTION can
  do.** Before it, the only answers to a closed arc were "build a crease" or
  "refuse", and the first is what shipped three times. It drives both ends a
  whole wall THROUGH the surface — the join cannot miss, the lean stops
  mattering because the leaning cut face finishes inside the material and is
  removed — and says outright that `clear_void` must follow. Measured on the
  failing run's own geometry: **821 mm³ of shared material against `land`'s
  246**, with `clear_void` taking back the 63 mm³ that reached into the cavity.
- **The gate blocks it too**, on the same arithmetic (`_reachable_embed`), so
  it is caught before any build spends a step on it.

**`EXAMPLE_PLAN` carried this one as well** — the third defect found in the
artifact six logged plans transcribed. Its 61 mm span left 1.47 mm of embed
and, with the lean, **0.25–0.34 mm of wall** between the handle joint and the
cavity. At the corrected 77 mm span that is **1.25–1.29 mm**, roughly four
times as much, for the same 35 mm depth and the same Ø11 bar. The contact
patch grows 279 → 311 mm³, but the remaining wall is the number that matters.

**The breach guard is gone, and its absence is a result.** With the cap
budgeted at 0.75 x wall and anything under 0.4 x wall of centreline refused,
the cap edge is arithmetically incapable of reaching the wall — driven over
every (wall, section, lean) combination, the worst surviving cap edge is
exactly 0.75. The old guard could no longer fire, and a branch no test can
fail on is worse than no branch. `test_actions` pins the invariant instead, so
if either constant moves the check comes back with evidence rather than by
assumption.

Replayed over all 63 logged plans: **6 gain the new finding, 0 lose any**, and
each was checked by hand — four handles whose arcs cannot bury their ends, and
the two rounds of the run that prompted this.

## Everything this system could build was ONE BODY

Every action above this line evolves a single solid in the root component, and
`combine` — a boolean — was the only sense in which two things could be
related. So a whole class of object was not merely hard to build here, it was
**inexpressible**: a box with a lid that opens, a hinged case, a knob on a
shaft, two halves that screw together, anything with a moving part. A lid
modelled as part of its box cannot be opened, printed or assembled, however
correct its shape.

**The defect has no witness anywhere else in this system, which is the whole
argument for the work.** Two parts hinged together and one lump with a line
modelled on it are the same bodies in the same places: `bbox_fill`,
`base_footprint_mm2`, `base_span_mm`, `top_opening_mm2`, `through_holes`,
`disjoint_lumps` and the envelope are all computed per body and read
identically for both. A lid that cannot open passes every check in
`design_checks.py`.

### The precondition, which is most of the risk

**`export_design_state` walked `root.bRepBodies` and nothing else.** The first
body moved into a component would have vanished from the state — and with it
every measured check named above. Not one would have FAILED; they would all
have gone quiet, which is the silently-inert failure this file already records
twice (a stale add-in making D4 and D6 inert; a string `design_intent`
returning a clean sheet from every check in `check_plan`). **Shipping the
assembly actions without the export would have been strictly worse than
shipping nothing.**

The export now walks `root.allOccurrences` after the root's own bodies, tags
each body with the part it belongs to, and adds `components` and `joints`.
Three things are load-bearing:

- **Proxies, not native bodies.** `occurrence.bRepBodies` reports geometry
  through the occurrence's transform; `occurrence.component.bRepBodies` would
  report every part sitting at the origin on top of each other. Every measured
  check reads a bounding box, so a part moved 50 mm up has to measure as 50 mm
  up.
- **`allOccurrences` is flat and recursive**, so a part nested in a
  sub-assembly is reported once rather than missed, and a component instanced
  twice yields its bodies twice — correct, because two instances are two
  physical parts.
- **A design with no components reads exactly as it always did.** `components`
  and `joints` come back `[]`, `component` is `None` on every body, and
  `format_state_for_prompt` prints nothing new. That is every logged run in
  the record.

Joint motion is read as an **integer** and mapped, never by member name: this
add-in's log carries 41 failures of a documented `VisualStyles` member that was
simply absent on that build, which is why `_enum` exists. An unknown integer
degrades to `"type_7"` rather than to a wrong word.

### The actions

Five new ones, and the shape of the addition matters as much as the count:
**not one existing template changed.** Every action still builds into `root`,
still finds bodies by `root.bRepBodies`, and still reports what it always did.
A part becomes a part *afterwards*, by being moved — which is why
`make_component` takes bodies rather than every body-maker taking a component.

| | |
|---|---|
| `make_component` | built bodies become a named PART, optionally positioned and grounded |
| `joint` | two parts, and what one may DO relative to the other |
| `pin_socket` | the printed-assembly join: a pin, a matching socket, a real clearance |
| `extrude_polygon` | a regular N-gon prism — the catalog had no faceted body at all |
| `slot_cut` | an obround slot, the join that can be ADJUSTED after it is made |

`extrude_rectangle` also gained `base_z_mm`, which `revolve_profile` and `loft`
already had. Without it two rectangular parts both extruded from the origin and
occupied each other, so an assembly of blocks — a box and its lid — could not
be expressed at all. At `base_z_mm == 0` the template sketches on
`xYConstructionPlane` exactly as before, byte for byte: the offset branch is
only reached when a caller asks for one, so the path that has executed against
real Fusion is not rerouted for the benefit of a slot it does not use.

**Two real defects were found writing this, and both are about multiple
bodies:**

- **A cut or join extrude consumes every body it passes through** unless its
  participants are named. Harmless for as long as a design was one evolving
  solid; destructive the moment it is two. In `pin_socket` it is the whole
  action's correctness — the pin stands in exactly the space the socket is
  bored out of, so an unscoped JOIN fuses the two halves of a two-piece
  assembly into one body and reports a healthy volume gain. `slot_cut` and
  both `pin_socket` extrudes set `participantBodies`.
- **`make_component` cannot trust `moveToComponent`.** It returns a Boolean
  nothing reads, and a call that quietly did nothing leaves the bodies in the
  root, the component empty, and every later `joint` referring to a part with
  no geometry — an assembly that looks built and is not. It checks the root
  count dropped by exactly the number asked for AND that the component holds
  something, and raises otherwise. This is `shell_body`'s thirteen cheerful
  successes arriving through a different action.

**`joint` states the assembly rather than rearranging it**, and that is the
subtlest thing here. A construction point added to a component is in the
COMPONENT's coordinates, and a joint ALIGNS the two geometries it is given — so
a joint stated in world coordinates and added naively silently drags one part
onto the other, leaving a complete, valid, jointed assembly with a part in the
wrong place. Every measurement of the bodies still reads healthy, because the
geometry is untouched and only its position is wrong. The template converts the
origin into each part's own space and then **checks that neither part moved**.

The offset in `make_component` is the one call Fusion's parametric mode can
refuse outright, so **the ordinary path never makes it** — `dx or dy or dz`
guards it, every body-maker already takes coordinates, and when an offset *is*
asked for the result is verified against the geometry rather than assumed from
the call not raising. That is the lesson `documents.add()` taught, where the
call returned happily and the document had not activated yet.

### The knowledge and the checks

`design_knowledge.ASSEMBLY_FIT` states the concept once: a part is one piece
that leaves the machine on its own, a joint is what it may do, exactly one part
is grounded, and a clearance is a real dimension with a ladder behind it
(0.1 press / 0.2 slip / 0.35 free, **per side**, never as a diameter). It is
composed into the reviewer rubric as well as the planner knowledge — the narrow
exception `MEMBER_STRENGTH` already makes, for its reason: the gate is the
stage that judges whether a design works, and an assembly is the case where
"one body" is the defect.

**Every new check is ADVISORY, and by this file's own tiering rule it has to
be.** No logged run has ever built an assembly, so there is no observed case
behind any of them, and a blocking finding with no run behind it spends a
replan on a hypothesis — the argument `_spec_conflict_findings` and
`_articulation_findings` already make.

- **`_assembly_findings`** is scoped to plans whose steps NAME
  `[make_component]` or `[joint]`, the discipline `_action_findings` already
  follows. A check triggered on prose — "hinge", "lid", "two parts" — would be
  reading intent out of vocabulary hundreds of single-part plans use, with no
  way to measure the false-positive rate because the record contains no
  assembly to measure against. A marker is a plan stating outright that it
  intends a part; if the state then holds none, the two disagree, and that is a
  fact rather than an inference. Silent when `components` is absent entirely —
  an older add-in cannot answer, and reading "could not tell" as "there are
  none" is what turns a check into a false alarm.
- **`_clearance_findings`** speaks only in the TOO-TIGHT direction, and that is
  what makes it safe rather than what makes it weak. A clearance of zero is
  unambiguous: the faces are nominally the same size and the pieces weld. The
  other end has no such reading — a 30 mm "clearance" is almost certainly a
  finger gap wearing a fit word, and `HUMAN_FACTORS` sizes those at ≥ 25 mm
  against ASSEMBLY_FIT's 0.2, two orders of magnitude apart under the same
  word. `_FIT_NOT` is what keeps `handle_clearance` out of it.
  It reads the parameter table **raw** rather than through `_parameters()`,
  which is the one place in that file this is right: that helper yields only
  POSITIVE numbers, correct for every other caller and fatal here, since zero
  is precisely the value being caught. Going through it made the check silent
  on the exact defect it was written for.

### A suppressed joint is a joint to every check, and the assembly is frozen

Sweeping the state export for fields nothing reads — the `top_opening_mm2`
shape — turned up three in the assembly half, and they are three different
answers.

**`is_suppressed` was the gap.** `_assembly_findings` reports a plan that
names `[joint]` and built none; a design holding ONE joint with Fusion's
suppression flag set passes that branch, and every other measurement here
passes it too, because the bodies are exactly the shapes they were asked to
be. The parts are filed, the joint exists, and nothing may move. It is the
one field that decides whether an assembly is an assembly, and it had been
exported and printed since assemblies landed with no check reading it.

Certain rather than heuristic — Fusion states suppression outright, so there
is no threshold and no inference — and **advisory anyway**, because the tier
is set by the record and no logged run has ever built an assembly. Named
only when EVERY joint is suppressed: a mechanism may legitimately carry a
switched-off joint beside working ones (an alternate constraint, a joint kept
for a variant), and reporting that is a fault found in an assembly that moves
perfectly well. All five mutations fail `tests/test_design_checks.py`,
including the one that matters most — firing when ANY joint is suppressed —
and the two that read an absent or `None` flag as suppressed, which would
report every assembly built through an older bridge as frozen.

**`origin_mm` is the opposite finding, and the comment was the defect.**
`_component_info` said in its own words that *"two components both reporting
the origin is the signature of an assembly that was created and never
positioned"*. That is backwards for the way this system builds: **eleven
catalog actions place their own geometry by a z coordinate**, and
`make_component`'s offset call is guarded by `dx or dy or dz` because
Fusion's parametric mode can refuse it outright — so the ORDINARY, CORRECT
path files parts that are already in the right place and leaves every
occurrence transform at the identity. A check written on that signature
reports a fault in every correct assembly this system can make, which is the
failure this file guards hardest against. The comment is corrected and a
false-positive case pins it, so the check it invited cannot be added by
someone reading the old sentence.

**`edge_count` is the third, and it is genuinely description.** Exported,
printed, read by nobody, because `_genus` counts the edges itself. That is
what forced the measurement/description split below.

### A rolled-back feature is in the timeline and on no body

The fourth collection, and the last one the sweep reached. `is_rolled_back`
has been exported since the timeline was and was printed nowhere. Fusion
applies a feature only while the timeline marker sits **past** it, so an entry
behind the marker is listed and touches nothing — and the state said
`Fillet1(FilletFeature)` about a part that is sharp on every edge.

**Two timeline readers took the entry as proof the feature was built.**
`_finishing_ran` gates the blocking D1 and `_hollowed` gates every cavity
check, and both asked only *"is there a fillet anywhere in this timeline"*. A
rolled-back fillet therefore made a BLOCKING check go quiet on a part that
genuinely lacks the feature — a false negative, which is the quiet direction
rather than the loud one, and still a check reading its evidence wrongly.
`_applied()` is the filter, used by both.

**Only an explicit `True` counts.** An add-in too old to export the flag sends
it absent, and reading absent as rolled back reports every part built through
an older bridge as unfinished — the direction that actually costs a correct
build. Both mutations fail.

Nothing in this system moves the marker — a grep across the catalog, both
cheatsheets and the add-in finds one occurrence, the export itself — so this
is silent on every run the system drives for itself. It speaks for a document
the user had rolled back, which `AI_CAD_FRESH_DOCUMENT=0` allows a run to
build into.

**And the two exports disagreed about the flag's type.** `_joint_info` wraps
`isSuppressed` in `bool()` and `_timeline_info` did not, while every reader
tests by identity against `True` — so a truthy non-bool out of SWIG would be
read as applied by one caller and rolled back by another. Wrapped now. Worth
knowing because until a case distinguished them, `is not True` and a plain
`not` were EQUIVALENT MUTANTS: the mutation ran, nothing failed, and the
reason was that no value in the fixtures could tell the two spellings apart.
The case that separates them pins which way an unrecognised value falls.

### The two lists named the same part differently

Found in the same sweep, in `format_state_for_prompt` rather than in a check.
The Parts list was labelled by `component_name` and the Joints list states
its ends as `occurrence_one`/`occurrence_two`, which are occurrence names —
so two adjacent lists named the same part `LidUnit` and `LidUnit:1`, and a
reader could not match a joint's end to the part it moves. Worse for the case
the export is explicit about: **a component instanced twice is two physical
parts** and printed the SAME label twice, while the joints told them apart.
Both the state text and `_assembly_findings`' empty-part sentence now name
the occurrence.

The fixture is why this survived. `GOOD_PARTS` carries no `name` key at all,
so the fallback fires and the check passes whichever field is read — the
vacuity this file keeps recording. The case that catches it is a component
instanced twice with one instance empty, where naming the component cannot
say which.

**And the Joints list was nested inside `if components:`**, so a state
carrying joints and no components dropped every one of them in silence. The
joints are the half of an assembly no measurement of the bodies can recover,
which is the entire argument for exporting them; five checks fail when it is
re-nested.

### What is NOT true of this yet

**SUPERSEDED — every assembly action has now been executed, and two of them
were broken.** See **The catalog was finally run against real Fusion** above:
`joint` died on its first call in a parametric design and again on the grounded
part, and `unfile_component` left two of every body. What this paragraph said
when it was written was that no assembly action had run against real Fusion,
and it was exactly right to insist on it. What was proven WITHOUT Fusion is
still worth stating, because it is what a session with no Fusion can reach:
all 23 templates render, parse, and pass `check_script`; the
arithmetic and every outcome guard are executed against stubs in
`test_actions`; and 35 mutations of the new mechanisms were confirmed to fail
the suite — including four that were MISSED on the first pass and are recorded
in that module (a grep for the joint's move-check that its own explanatory
COMMENT satisfied, a fake that read a block's landing off the arguments rather
than off the plane the template chose, a `make_component` fixture answering
`itemByName` from the request itself so a missing body could never be reported,
and a tier check whose single case never reached three of the four branches it
claimed to cover).

`fusion_selftest.py` carries the group that would prove the rest — two parts,
pinned together and hinged, declaring **0 loose bodies, 2 parts, 2 bodies
inside those parts, 1 joint**. Those four counts are asserted together on
purpose: 0 root bodies is what a finished assembly looks like AND what a group
that built nothing looks like, and each of the other three rules out a
different silent failure (0/2/0/1 is two empty parts hinged to each other,
2/0/0/0 is `make_component` reporting success while moving nothing). Every
group that declares no assembly now asserts it has **zero** components, so an
action that quietly created one is caught in a group that never mentions them.
**Run `python fusion_selftest.py` with Fusion open before citing any of this as
working.**

The usual measurement this file demands of a new check — replay it over the
logged record and report the false-positive count — **could not be made**:
`self_correction_logs/` is gitignored and absent from the checkout this was
written in. What stands in its place is weaker and should be read as such: the
new checks are silent across every corner of every family range in
`test_design_checks`' existing false-positive sweep, and silent on plans whose
prose is full of hinges and lids. Replay them over a real record before
promoting any of this to blocking.

### Filing a part is a ONE-WAY DOOR, and the error says the opposite

Found by auditing what had just been shipped rather than by a run, and it is
the defect the assembly work introduced. **15 of the 23 actions find their
body with `root.bRepBodies`**, and `make_component` moves it out — so once a
part is filed, every one of them answers `no body named 'Lid'`.

That message is **false**. The body is in the design; it is no longer in the
root. And the obvious reading of it is the destructive one: a builder told a
body does not exist builds it again, which leaves a duplicate beside the
original rather than fixing anything.

**It bites exactly where it costs most.** `build_and_review` runs analysis,
then critique, then **rebuilds on the same document** — so every rebuild of a
design that has filed its parts meets this, and the review loop is the
mechanism this file's whole budget architecture exists to protect. A critique
saying "make the lid thicker" was unactionable by construction.

Three answers, at three different costs, and the order is deliberate:

- **The error tells the truth, for no agent call.** `explain_fusion_error`
  reads the state — which now carries each body's `component` — and answers
  with where the body actually is, that a second body of the same name is a
  duplicate rather than a fix, the way back, and what *is* loose in the root
  so the next step has somewhere to go. Answered from the STATE rather than by
  parsing the message, which is what makes it general: `pin_socket` and
  `combine` word their failures completely differently and both get it, as
  will any action written later. This is the push-knowledge bargain
  `param name is not valid` already makes — the answer is on disk before the
  error arrives.
  **Scoped to a body LOOKUP failure**, and that scoping is load-bearing: a
  fillet that fails on a filed body for a radius reason names that body too,
  and without the scope the harness answers "THE BODY EXISTS" to a builder
  whose problem is the radius. Every check written against the diagnosis
  passes with the scope deleted, because the obvious negative case (`Bad index
  parameter`) names no body at all; the case that catches it is a real failure
  *on* a filed body.
- **`unfile_component` is the way back**, and the inverse of `make_component`.
  **The Fusion API for it is not known here**: `moveToComponent` is documented
  as taking an Occurrence and the root is a Component, so the obvious spelling
  may simply be refused. Both plausible routes are tried and the result is
  **counted** — a part reported as dissolved whose bodies are still inside it
  sends the next step straight back to the error that started this. When
  neither route works it says so and names what to do instead (build the
  replacement as new bodies and file a new part), rather than reporting a move
  that did not happen. A part that could not be *deleted* afterwards is a NOTE
  and not a failure: the bodies are back in the root, which is what the caller
  needed.
- **`_filing_order_findings` catches it at the GATE**, where it costs no agent
  call and no build step — a plan whose step 6 fillets a body its step 4 filed
  has written a step that cannot run, and that is arithmetic over the markers
  rather than an inference. The root-scoped action list is **derived from the
  catalog** rather than written out, so an action added later is covered the
  day it lands and a renamed one cannot leave a stale name behind. An
  `[unfile_component]` step clears the record **wholesale** rather than for
  the names it mentions: an unfile step names the PART, a plan's steps are
  prose, and there is no reliable way to tell which quoted word is a part and
  which is one of its bodies — clearing everything can only make the check
  quieter, which is the right direction to be wrong in.
  **TWO BRANCHES, TWO TIERS, and the split is the tiering.** The NAMED branch
  BLOCKS: the step quotes a body a specific earlier step filed, so there is no
  inference in it — the plan itself says which body and which step, and an
  `[unfile_component]` clears the record wholesale. Replayed over 125 logged
  plans it fires **16 times across 4 runs** and every one is a step that
  cannot run. The INFERRED branch — a geometry step after filing that names no
  body still in the root — stays ADVISORY, because it reasons from an ABSENCE
  and that has a measured false positive: `20260911_131053`'s step 8 cuts a
  pocket in `'LipBlank'`, which IS still in the root, and names it without
  quotes. 7 findings over 3 runs, 1 of them wrong.
  **Promoted 2026-09-12, on the condition this entry itself used to state.** It
  read *"the tier is set by the record and no logged run has ever built an
  assembly"* — and that stopped being true: PR #177 finished two hinged boxes,
  and `20260912_133121` then built a plan this check had **already diagnosed as
  unbuildable at step 10**, because the finding was advisory and
  `MAX_DESIGN_REVISIONS` was already spent. That is the whole argument, and it
  is the answer to "why does the build not get further" for an assembly.
  **Blocking cannot dead-end a build here**: at the revision cap
  `stage_design_gate` falls through with the findings handed to the builder,
  so the worst case is the rounds it already spends.

Both cheatsheets carry it as a fundamentals section, outside any `<<recipe:>>`
region, because `run_script` is the ordinary path and a rebuild is exactly
when a builder writing by hand meets this.

`fusion_selftest.py` gains the group that would prove the remedy: build a
body, file it, unfile it, **and then fillet it** — expecting **1 loose body
and no parts**. The fillet is the point. An unfile that "worked" while leaving
the bodies inside the component reports success and is only caught by the next
step failing, so the group ends with the operation that needs the body to be
genuinely reachable rather than merely reported as such. **That group has not
been run.**

### The per-part budget was measured and NOT built

The obvious next worry after the actions landed was that `MAX_PHASE_BUILDER_STEPS`
is a per-PHASE budget while an assembly is several parts, so the step cap
should scale with the part count. **The arithmetic says otherwise, and it says
so decisively:**

| | |
|---|---|
| `MAX_PHASE_BUILDER_STEPS` | 90 |
| one geometry phase at the record's 50.8 s/call | 4572 s — **85%** of the run budget |
| steps `DEFAULT_RUN_SECONDS` actually affords, whole run | **106** |
| assembly overhead, 2 parts (2 files + 1 joint) | 3 steps, **2.8%** |
| assembly overhead, 3 parts | 5 steps, **4.7%** |

Two things follow. **The step cap is not the binding constraint and has not
been for a long time** — the clock affords 106 steps for the entire run and
geometry alone is allowed 90, so the wall clock fires first whether the design
has one part or three. Scaling the cap per part would change nothing at all.
And **the per-part overhead is noise**: one `make_component` per part plus a
joint between them is 3–5 steps against a 90-step phase. An assembly is not
3x the work; it is the same bodies plus a handful of filing steps.

So the thing that actually needed fixing was never the SIZE of the budget, it
was what the run is left holding when the clock fires — and that is the
one-way-door problem above, not a number. A build stopped mid-assembly leaves
some bodies filed and some loose; before the state export those parts were
invisible, and before the truthful error the next step could not tell a filed
body from a missing one. Both are now reported.

Whether the clock itself needs raising for a multi-part design is a question
for real runs. Raising it here would be a threshold with no observed case
behind it, which is the objection this file already records against
`STALL_NO_PROGRESS_SCRIPTS` and against mandatory markers.

Two further limits worth knowing. `joint` covers rigid, revolute, slider,
cylindrical and ball — `planar` and `pin_slot` take two direction arguments
each and were left out to keep the new API surface small; add them when
something needs one. And `make_component` reaches bodies in the ROOT only, so
`pin_socket` and every other feature has to run BEFORE the parts are filed —
which is the order the cheatsheets now teach, and the reason they teach it.

## A cut has to leave something behind — 20260826_161310

Reported as the handle finally being right and *"the base of the mug removed as
a result"*. `clear_void` was called with `from_z_mm: 0` on a shelled Ø85 × 95
mug, cut from the very bottom, and took the 4 mm floor away with the handle's
overshoot. It printed **"19882.7 mm3 was sticking into it"** — the floor,
described as an intrusion — and reported success.

**The global fault is that every cut in the catalog asserted it removed
SOMETHING, and only `counterbore` ever asserted anything about what SURVIVED.**
That gap is silent by construction, because the two witnesses anyone would
reach for both read healthy on a cut that ate the part:

- the **body count** does not change — a mug whose floor is gone is still one
  body, it is a tube;
- the **volume** is *supposed* to drop, which is the entire point of a cut.

So the failure has no signature in either. Driven against Fusion 2704.1.53 it
turned out not to be one action's bug at all:

| | what it did | what it reported |
|---|---|---|
| `clear_void` `from_z_mm=0` on a shelled mug | genus **1 → 2**, floor gone, `base_footprint` 5674 → 1018 mm² | "19882.7 mm3 was sticking into it" |
| `cut_pocket` depth 13 into a 12 mm plate | genus **0 → 1**, cut clean through | "92% of the pocket removed" |

The second was found by looking for the same shape elsewhere, not by a report.

**What separates them is topology, and that is the fix.** A blind cut — a
pocket, a recess, re-cutting a void — must not change how many holes go
through the part; a through cut must add one. It is a COUNT, so there is no
threshold to argue over, and it says the one thing the volume cannot: whether
the part gained a hole nobody asked for. `fusion_actions.GENUS_FN` inlines the
add-in's own Euler–Poincaré arithmetic (the templates are standalone and have
nowhere to import from), and `test_actions` compares the two formulas as ASTs
so they cannot drift. `clear_void` and `cut_pocket` now refuse an increase;
`hole` refuses the absence of one, which catches a drill that stopped short or
clipped an edge and took a notch.

`clear_void` also gets the specific guard, because the general one fires after
the damage: **`from_z_mm` at or below the body's own lowest point is refused**
before anything is cut, read off the bounding box rather than taken from the
caller, and the floor left under the void is printed either way. All four
verified live: the reported call is refused with the exact reason, the same
void stated from the top of the floor builds and correctly reports nothing
intruded, the 13 mm pocket is refused, and the 5 mm pocket and the through
hole still build.

### The downstream check that was measured and NOT shipped

Nothing in `design_checks` noticed the genus going 1 → 2 either, and the
obvious fix is to compare the built genus against the loops the plan
describes. **Measured over the record, it does not work.** The permissive
form — genus above loops plus hole-ish steps — fires on **0 of 14** runs
*including the broken one*, so it would have caught nothing. The tight form —
a vessel gaining any hole beyond its handle — fires on **2 of 14**: the broken
run, and `20260819_185559`, a water bottle whose step 7 deliberately cuts a
through-hole in its lid. That is a fault reported in correct work at a 50%
rate, which is the failure this file guards hardest against.

The honest conclusion is that "is this hole meant to be here" is not decidable
from the state: a vessel may legitimately be drilled, and the genus does not
say WHERE the hole is. The action is the right place, it acts before the
geometry is damaged rather than after, and it is where the fix went. Do not
add the downstream version without a way to tell a lid's hole from a missing
floor.

### Status against real Fusion

`python fusion_selftest.py`, 2026-09-03, Fusion 2704.1.53 — **all 29 catalog
actions execute**, 192 checks pass, and the only failure that is about this
code is `pattern_rectangular`, the pre-existing quirk this file already
documents (6 elements for a 2×1 request) and deliberately refuses to fudge.
Six actions had to be fixed to get there and one self-test fixture was wrong;
see **The catalog was finally run against real Fusion** above. (The figures
this paragraph used to give — sixteen of seventeen actions — were a smaller
catalog's and are left here only as the shape of the earlier run.)

**Both of the groups that had never run have now run and both pass** — `a
fluted band` (the `flute_band` action) and `a stacked vessel`
(`revolve_profile`'s `base_z_mm`), on Fusion 2704.1.53, 2026-09-03. See **The
catalog was finally run against real Fusion** above for the whole run.

**`flute_band` HAS now been executed**, on both its straight and its tapered
path, and both build and leave 1 body. The two things this paragraph said to
watch for both held: the extrude's **ObjectCollection of profiles** — the one
API shape no executed template already demonstrated — is accepted, and
`sk.profiles.count` does equal the number of circles drawn, so the merged-flute
guard does not fire on a band that is fine. Its arithmetic was already executed
against a stub in `test_actions` (where the cutter axis lands for a cut and for
a raise, the spacing, the merged-profile refusal, and all three outcome
guards); what the live run adds is the half that stub could never reach,
whether Fusion builds what the template describes.

**What was NOT exercised, and why.** The installed add-in points at the main
checkout, and re-running the installer from a worktree repoints Fusion at that
worktree — the hazard this file warns about, and it needs a Stop/Run in
Fusion's own Add-Ins panel afterwards. So the run above drove the LIVE bridge
with the client's paths aimed at the directory the installed add-in watches,
which executes every template and every probe unchanged but leaves the add-in's
own state export on the old code. `disjoint_lumps` therefore does not yet
appear in a real `get_state`. The shipped `_lump_count` was lifted out of the
add-in source by AST and executed against a live Fusion body on its own — 1 for
a solid, `None` for an object without the collection — so the function is
proved and only its wiring into the exported state is not. Reinstall and
re-run the add-in before citing that field from a real run.

All 13 mutations of this work fail the suite, including four that were MISSED on
the first pass: the perpendicular embed (invisible on a mug's 4° taper, so it is
driven on a steep cone where `sec α` is 1.118), the solved embed, the void's own
taper (asserted from the PROFILE it draws, since `r_bot` survives in the
rendering when the slot is ignored), and both `check_plan` / `check_geometry`
call sites, which every function-level assertion passed without.

### Two traps, and both were live

**A test that demanded the defect.** `test_cheatsheet` asserted the SWEEP
recipe's two arc ends sat at the SAME x — "the same depth in the wall" — which
is right only for a cylinder. Every vessel here tapers, so the assertion
required the recipe to teach one radius for two different walls. It now parses
the wall radius the recipe states per height (`r(12) = 36.82`) and checks the
DEPTH is equal while the x differs. The neighbouring profile check had the same
shape: `max(ys) == 0` on every `poly` is right for a body revolve and wrong for
a **cavity cut**, which legitimately starts at the top of the floor — it is
`<= 0` now.

**A parser that could not read the fix.** `_handle_geometry` found the ends as
"the unique pair of points differing on exactly one axis" — which is only true
when both ends are at the same radius, i.e. only for the defect. A correctly
stated handle differs on two axes and parsed as **nothing**, so the instruction
to state each end properly would have switched off the opening floor, the width
check and the vertical reach. `_ends_by_bulge` identifies the middle by what a
handle IS — strictly past both ends on the standoff axis, strictly between them
along the span — with the tiebreak that both ENDS land on the same wall, so the
pairing whose standoff values are closest is the arc. `_arc_reach` was
generalised to the circumcentre through three points for the same reason.
`HandlePath` carries `attach_lo` and `attach_hi`: **two** numbers, because the
wall has two radii.

## Every solid started as a sketch, and the sketch vocabulary was the narrowest thing in the system

Measured across the whole repo before this landed: **`poly()` — the one
profile-drawing helper — drew straight LINES only**, and no helper anywhere
could build a closed loop containing an arc. The builder's fundamentals taught
three 2-D primitives (a circle, a two-point rectangle, a line); arcs, sketch
fillets and splines were taught **only inside
`<<recipe:revolve_curved_profile,extrude_rectangle>>`**, which
`pipeline._trim_recipes` DELETES when a plan marks both — from the plan most
likely to need them, while that function's own docstring listed sketch
fundamentals among what is never cut. Of the catalog's actions, fourteen drew
a sketch, and between them they could express a rectangle, a regular N-gon, a
circle, an obround slot, one three-point arc and one fitted spline. **There
was no action for an arbitrary outline at all.** Every sketch was placed on an
origin plane or a Z-offset plane, so **a hole in the SIDE of a part was not
expressible**. `sketchEllipses`, `sketchTexts`, `sketch.project`,
`sketch.offset`, `geometricConstraints`, `sketchDimensions` and
`isFullyConstrained` had **zero occurrences** in the repo. And both cheatsheets
documented `profile_of(sketch, i=0)` — the parameter is `index` and the default
is `-1`, so a model writing `profile_of(sk, i=0)` got a `TypeError`.

### Three loop helpers, injected beside `poly()`

`arc_poly` takes the same point list where a point written `(x, y, bulge)`
CURVES the edge leaving it; `round_poly` rounds every corner into the profile;
`mirror_poly` states half a symmetric outline and draws the whole loop. Six
things are load-bearing:

- **The bulge is the SAGITTA in mm, positive to the LEFT of travel** — the same
  word and the same sign convention `revolve_curved_profile` already uses for a
  silhouette. A point with no bulge joins to the next with a line, so a list of
  plain pairs draws exactly what `poly()` draws and the helper is a superset
  rather than an alternative.
- **`poly()`'s refusals are FACTORED, not copied.** `_loop_points_problem` and
  `_crossing_problem` are shared, so the four helpers cannot drift on the two
  failures that build successfully and silently wrong.
- **`arc_poly` runs the crossing test over its arcs SAMPLED into 16 chords
  each**, and that is a detector rather than a proof — stated as such in its
  own docstring. What it catches is the case chords alone cannot: an arc swung
  across the shape whose points are in a perfectly good order. `profile_of`'s
  "closed into N profiles" refusal remains the backstop, and the mutation that
  drops the sampling fails the suite.
- **`round_poly` computes tangent arcs; it does not chase
  `sketchArcs.addFillet`.** `extrude_rectangle` does it the second way, has to
  re-read the line collection after every corner because `addFillet` TRIMS what
  it joins, and its loop can come up short and leave a part-rounded outline
  reporting success. An arc computed from the two edge directions cannot. It
  refuses a radius two neighbouring corners cannot share and NAMES the largest
  that fits, and it leaves a near-collinear vertex alone rather than drawing a
  degenerate arc there.
- **The corner's SIGN is the whole thing.** A corner rounded the wrong way is a
  BITE out of the part where a round was asked for, and it builds and reports
  success. The mutation that flips it fails the suite.
- **`mirror_poly` carries a bulge through the reflection UNCHANGED**, and that
  is not an omission: mirroring swaps left for right and the return leg is
  travelled backwards, so the two flips cancel. Negating it makes the two arcs
  bow the same way and the "symmetric" outline comes out a comma. Both ENDS of
  the half must sit ON the mirror line — that is where the reflected half joins
  back on, and a gap there is a loop that never closes.

**This is plane geometry, so it needed no live Fusion to prove**, unlike
`_is_planar` or `_base_span_mm`: every guard runs over the `(x, y)` mm pairs
the caller passed and raises before a single Fusion call. All 7 mutations fail
`tests/test_addin_helpers.py`.

### Six actions, and what each one made expressible

The catalog goes from 23 to 29.

| | |
|---|---|
| `extrude_outline` | any closed outline of straight edges and arcs, with an optional uniform corner radius |
| `revolve_outline` | a silhouette with STEPS in it — a bottle with a shoulder and a neck, a stepped shaft |
| `extrude_ellipse` | an oval; `sketchEllipses` had zero occurrences in this repo |
| `face_pocket` | a pocket or a round hole in a picked FACE — a side, an end, the underside |
| `emboss_text` | a label engraved into a face or raised proud of one |
| `pattern_circular` | N copies about an axis, asserting the EXACT count |

Five things are worth knowing before touching them:

- **`extrude_outline` and `revolve_outline` assert an EXACT volume, and that is
  what makes an arbitrary shape safe rather than merely possible.** An extrude
  is the outline's own area times the height and a revolved straight segment is
  a conical frustum, both closed-form — so the template computes what the shape
  must weigh and refuses anything else. A profile drawn at a tenth scale, a
  mirrored outline, a height in centimetres all build cleanly and report
  success, and every one fails that comparison. The area arithmetic is shoelace
  PLUS each arc's circular segment, signed by which side of its own edge the
  bulge falls on; ignoring the arc term under-states the tab in the fixture by
  186.5 mm² and fails nine checks.
- **`face_pocket` MEASURES which way is into the body.** Fusion chooses a
  sketch's own axes on a face, so the sign of the extrude is read back through
  `modelToSketchSpace` from a world point one depth below the surface. A
  guessed sign cuts outward into air, which removes nothing and reports
  success — and the mutation that hardcodes `+depth` was MISSED until the test
  compared the two sketch orientations rather than merely asserting the step
  built. The face itself is picked by which way it LOOKS, never by an extreme
  coordinate: that is the tie that shelled thirteen mugs down their own side.
  The rectangle's corners are placed on the FACE'S two world axes, so its
  orientation is a fact about the face rather than about whatever axes Fusion
  chose.
- **`emboss_text` is the first slot whose value may legally contain a quote,
  and that broke the template.** `repr("it's 350 ml")` is DOUBLE-quoted, which
  terminates any double-quoted f-string it is dropped into — so a label with an
  apostrophe was a `SyntaxError` before Fusion ever saw the script. The value
  is bound to `label` once and every message reads the variable. `test_actions`
  drives this GENERICALLY over the catalog rather than over the one action that
  has a text slot today, because the next action with a label will meet it.
- **`pattern_circular` asserts `after == before + count - 1`, never
  `after > before`.** This installation's RECTANGULAR pattern returns 6
  elements for a 2×1 request, reproduced with no project code in the way, and
  the weaker guard reads 6 as a success. The error says outright NOT to
  compensate by asking for a different number — that is the fudge this file
  already refuses once.
- **Two new slot kinds.** `points` is an outline (`x,y; x,y; ...`, a third
  number bulging the edge leaving that point) and `text` is a label a person
  reads. Both still render as Python LITERALS, never spliced, so the template
  engine is not a way to get free-form code back in through the side door.

### The sketch state was five fields, and none of them said whether it CLOSED

`name`, `plane`, `profile_count`, `curve_count`, `is_visible`. **A profile
count is downstream of closure and answers a different question**: a sketch
with a gap AND a stray circle in it still reports a profile, and a
deliberately open sweep path reports none while being perfectly correct. And
`8 curves` is the same number for a closed octagon and for eight loose lines.

Three fields now, and one walk that was missing:

- **`open_ends`** — how many points are the end of an ODD number of curves.
  Zero is a sketch whose open curves all meet end to end. It is the measured
  twin of the preflight's `_open_sketch_loop`, and it works where that one
  cannot: on coordinates that are not literals, and on geometry a previous
  step left behind. `None` rather than 0 whenever it cannot be told, the rule
  `_base_footprint_mm2` already follows — a read that silently failed must not
  report a broken sketch as a closed one. A curve with no ends (a circle)
  contributes nothing, and Fusion is not consistent about whether that access
  RETURNS None or RAISES, so both are handled; reading a raise as
  "unmeasurable" answers `None` for every sketch containing a circle, and that
  mutation was MISSED until a fixture raised rather than returned.
- **`curves`** — the breakdown by kind, because the total says nothing about
  which shapes the sketch can possibly make. Read with `getattr` per
  collection: this add-in's own log carries 99 failures of `adsk` members that
  were also documented, so a collection missing on some build costs that one
  line rather than the whole state.
- **`profile_areas_mm2`** — a profile COUNT says a region exists and nothing
  about WHICH one, and a loop that closed the wrong way reads identically.
  Bounded at 6 entries (the count stays exact) because a text sketch has one
  region per closed letter loop, and an uncapped list is dozens of numbers in
  a prompt whose growth this file measures as one of two causes of runs
  failing to finish.

**And the export now walks `allOccurrences`, as the bodies already did.** A
sketch inside a component was invisible to the state entirely, so a build that
filed its parts lost its sketches with them and the count silently DROPPED
rather than failing — the same shape as the body export before it was fixed.

All 9 mutations fail `tests/test_addin_helpers.py`, including the two missed
on the first pass (the raising circle above, and a degree test written as
"exactly two", which reports two closed loops meeting at a vertex as broken).
Both cheatsheets document the fields, and `test_contracts` pins that the
formatter RENDERS each of them — a field the state prints and no prompt
explains is a measurement that reaches nobody, which is this file's own
verdict on `top_opening_mm2`.

### "Bad index parameter" on a PROFILE said nothing about the sketch

It is the same word a body lookup gets: an index, no sketch, and nothing about
the gap. `explain_fusion_error` now answers it from the state — `open_ends` is
on disk before the error arrives, so this costs no agent call, the push bargain
`param name is not valid` already makes. It tells the two failures apart,
because they have different fixes: a sketch with loose ends needs an ENDPOINT
corrected, and one whose curves all meet and still close into nothing encloses
no area, where chasing an endpoint that is already right is wasted.

**Scoped to a profile lookup**, the lesson the filed-body diagnosis records:
a design that happens to hold an empty sketch fails at plenty of other things,
and answering all of them with "your sketch does not close" tells a builder
whose problem is something else to go and fix a sketch that is fine. A sketch
that HAS a profile is never named even when it carries loose ends — a closed
circle beside an open sweep path is exactly that, and the mutation reporting
every sketch was MISSED until that case was in the fixture.

### The preflight had no sketch-topology check at all

`check_script` could reject a nested unit conversion, a property called as a
method, a list where an `ObjectCollection` belongs and a member this Fusion
does not have — and said **nothing about whether the curves a script draws
actually close**. A hand-written `addByTwoPoints` chain with one endpoint a
millimetre out passed preflight and died in Fusion with
`RuntimeError: 3 : Bad index parameter`, which names neither the sketch nor
the gap. Three checks now, and the scoping is the whole of the argument:

- **`_open_sketch_loop` judges a sketch only when the script ASKS IT FOR A
  PROFILE.** An open chain is not by itself a mistake — a sweep PATH is
  deliberately open and the cheatsheet's own SWEEP recipe draws one — but an
  open loop yields zero profiles, so a `profile_of(s)` or `s.profiles` in the
  same script makes the failure certain. Four more ways it stays quiet, each a
  case genuinely undecidable from the source: a coordinate that is not a
  literal `p3d`, any other curve on that sketch, a loop helper on it, and
  **a point of ODD degree is what is reported, never a count of regions** —
  two separate closed loops are a washer, and two loops meeting at a vertex
  put four curve-ends on one point. The `!= 2` form of that test was MISSED
  until the touching-loops case was written.
- **`_raw_fillet_radius` rejects a bare number as a sketch fillet radius.**
  `addFillet` reads it in internal centimetres, like `createByReal` and unlike
  `val_mm`, so the millimetre figure builds a corner ten times too big and
  Fusion reports success — the claim `_raw_dimension_values` already makes for
  `createByReal`. Scoped to the LAST of the five positional arguments: the
  first four are two lines and two points, and flagging every argument reported
  four defects for one call and rejected `addFillet(l1, p1, l2, p2, mm(6))`,
  which is the RIGHT form.
- **`_list_for_collection_add` rejects a list into `sketchFittedSplines.add`,**
  which is the one curve constructor in the sketch API taking a collection
  rather than points, and answers a list with the same SWIG overload dump
  `createInput` gives. Scoped to that one member and to literals, exactly as
  `_list_for_object_collection` is scoped to `createInput`.

**Measured before shipping: 82 known-good scripts, 0 rejected** — every catalog
template (through the self-test groups, which render all 29 with real slot
values), every code block in both cheatsheets, and `FRESH_DOCUMENT_SCRIPT`.
That sweep is a standing check rather than a one-off, with a floor on the
corpus size, because an extractor that stops finding scripts asserts nothing.
All 10 mutations fail `tests/test_preflight.py`, including the two that were
missed on the first pass.

One branch was DELETED rather than tested: the topology scan used to skip a
method call named `poly`, and no such method exists — the loop helpers are bare
names and are handled where bare names are. A branch no test can fail on is
worse than no branch, which is the rule this file already applies to the
`0 <= span_top` floor and the sweep breach guard.

### The state carried `sketches` and nothing had ever read them

`_sketch_debris_findings` reports sketches sitting in the document with no
profile and loose ends — loops that never closed, so whatever they were drawn
for was not built from them.

**Filed under D0, and the choice is deliberate rather than a shrug.** Every
D1–D9 code is a verdict on the PART's form; an abandoned sketch is a fact
about the DOCUMENT, and the part beside it may be perfect. D0 is this file's
own code for a finding that is not a verdict on the shape, `design_coverage`
does not score it, and filing this under D1 or D9 would label it a defect of
the geometry it is not about.

Three things are load-bearing, and all 6 mutations fail
`tests/test_design_checks.py`:

- **The floor is two.** `check_geometry` runs MID-BUILD as well as after it,
  so ONE open sketch is the step the builder may be part way through, and
  reporting it is a fault found in work that is going fine. Two is the
  smallest number that means "again" — `lessons.MIN_RUNS`' number and its
  reasoning.
- **Advisory, and it has to be.** The record is gitignored and absent from
  this checkout, so no false-positive rate has been measured, and the
  blocking tier is for defects with a run behind them.
- **Silent without `open_ends`, STRUCTURALLY rather than by a guard.** An
  early return was written here first and removed: the filter wants the field
  ABOVE ZERO, so an older bridge yields nothing to report without anything
  testing for it, and a branch no test can fail on is worse than no branch.

**SKETCH CHURN WAS MEASURED AND NOT BUILT**, and the reasoning is in the
function's own docstring so nobody adds it on a hunch. Every ratio that
suggests itself has a correct build inside it: sketches per body flags a mug
at 5:1, repeated identical profile areas flags two Ø6 holes, and sketches per
timeline entry cannot separate a reworked profile from a part with several
features. A threshold nobody has measured stops good runs on a hypothesis,
which is this file's standing objection to `STALL_NO_PROGRESS_SCRIPTS`.

### `SKETCH_CRAFT` — the profile-first doctrine, as knowledge

`design_knowledge` sized voids, walls, members, clearances and envelopes, and
said nothing about the OUTLINE every one of those solids starts as. So a plan
could say "extrude the bracket body" and leave the form itself to whoever
wrote the code, with no measurement downstream able to tell the shape that was
meant from the one that got built.

`SKETCH_CRAFT` states it once: the outline carries the form and belongs in the
plan in numbers; a radius that belongs to the form is drawn INTO the profile
rather than added on afterwards (with the edge-breaking case pointed at
EDGE_TREATMENT, so the two rules cannot be read as contradicting each other); a
symmetric outline is stated once; a stepped silhouette is a list of stations; an
irregular outline is out of reach for being unstated rather than for being
irregular; and a cut does not have to come down from the top.

**Composed into the planner's knowledge and NOT into the reviewer's rubric.**
The profile is what the planner decides, and what a reviewer acts on is the
built form rather than how the outline was stated. `MEMBER_STRENGTH` is the
narrow exception to that bundle's rule because a logged reviewer demonstrably
got the lever backwards; nothing here has an observed case, so it stays out.
`designPlannerAgent` is separately TOLD to state the outline — every check
against the knowledge passes with that instruction deleted — and given the
four cases rather than an exhortation. `test_knowledge_consistency` pins that
every shape the doctrine asks for is one the catalog can actually build: asking
a planner for something nothing can make is worse than silence, which is the
problem `SIGNATURE_MOVES` had when its worked example was a fluted band and
the only pattern in the catalog was rectangular.

### The self-test's sketch group, and the failure a count cannot see

`fusion_selftest.py` gains a group that draws all three loop helpers plus a
deliberately multi-profile sketch in one scratch document. Each helper must
close into **exactly one profile with zero loose ends, from the number of
curves it should draw** — and `ArcLoop`'s **area** is asserted at 1995.0 mm²
against the 1500 its four corners enclose alone.

That last one is the point. **An arc that came out as its own CHORD closes
just as cleanly**: same curve count, same profile count, no loose ends, and
every count reads healthy. It is the shell bug's shape arriving through a
sketch, and only the area tells the two apart. `tests/test_selftest.py` proves
it with a `split` flavour where exactly that happens, and a `looseends`
flavour carrying two separate defects — a loop with a gap, and a rounding that
came up short and left four curves where eight were asked for, healthy on
closure so that the curve-count assertion is the one being tested rather than
the previous line's failure bleeding into it. All 5 mutations fail that
module, three of which were MISSED until those flavours existed.

**That group has NOT been run against real Fusion.**

### What is NOT proven

**SUPERSEDED — all of it has now been executed, and two of the six actions
were broken.** This paragraph said to run `emboss_text` FIRST because
`sketchTexts` is the most version-sensitive surface in the catalog, and that
was the right call: it turned out a `SketchText` makes no profiles at all, so
the action refused every label it was ever given. `face_pocket` was worse — a
sketch on a face arrives with the face's own outline projected into it, so the
pocket was never the only region and the action could not cut any face of any
body. Both are fixed and verified; see **The catalog was finally run against
real Fusion** above. The loop helpers themselves all pass live, including the
area assertion that separates an arc from its own chord. What was proven
WITHOUT Fusion is still worth recording, because it is what a session with no
Fusion can reach: every template renders, parses and passes `check_script`; the
arithmetic and every refusal branch are EXECUTED against stubs in
`tests/test_actions.py`; the three loop helpers are executed against a fake in
`tests/test_addin_helpers.py`; and 31 mutations of the new mechanisms were
confirmed to fail the suite, including two that were MISSED on the first pass
and are recorded above.

One mutation was found to be EQUIVALENT rather than missed, and is recorded so
nobody re-tests it: picking the face by `maxPoint · n` instead of by the
centre. A planar face has zero extent along its own normal and all six
directions are world axes, so its min, max and centre agree there. The centre
form is written because it stays correct if a face at an angle is ever allowed,
not because any case can tell the three apart.

## A specific object could not be built here, and six mechanisms each held one end of that

Asked how to make "a realistic glass Coke bottle with all the details and
curves", the honest answer was that the catalog splits in two and a contour
bottle falls in the gap. **Everything that made a SHAPE was limited to one
curve, and everything that made a DETAIL assumed a flat face or a constant
diameter.** Mapping the real object's features against the catalog: three were
inexpressible (the contour silhouette, the side logo, a tangent shoulder
blend), two were approximate (the flutes, the lip bead), three worked.

Two further things were not about the catalog at all. Every rule in
`design_knowledge` is written to design an ORIGINAL member of a family, so the
knowledge argued the planner out of the very features a replica is about. And
`research.py` — the one stage that exists to describe a specific real object —
could report the object's height and never its shape.

The six sections below are those six ends. They are in the order the work went
in, which is also the order of leverage.

### `revolve_outline` refused a bulge in its own first line

`revolve_profile` is one straight frustum, `revolve_curved_profile` is one
single curve from foot to rim, and `loft` is two circles with a ruled side. So
the buildable silhouette vocabulary was: straight, ONE curve, or a faceted
polyline. **A silhouette that is both stepped AND curved — heel, swelling
belly, waist, shoulder, straight neck, lip — was not expressible at all**,
which is most real vessels and is exactly what a contour bottle is.

The galling part was that `arc_poly` and `round_poly` were already injected
helpers, already tested, and `extrude_outline` already used both. The EXTRUSION
side got arbitrary curved outlines; the REVOLVE side, which is what a vessel
is, never did.

**That refusal was never a fact about what Fusion can revolve.** It was that a
frustum sum says nothing about an arc, so a curved silhouette could not be
CHECKED — and this catalog does not ship a body-maker that cannot assert its
own outcome, because a revolve that came out mirrored, collapsed to its chord
or drawn at a tenth scale builds cleanly and reports success.

**Green's theorem closes it.** The first moment of the enclosed area about the
axis is the contour integral of x²/2 dy, so V = π·|∮ x² dy| — and that integral
is elementary for both edge kinds `arc_poly` draws:

    straight   (y₁-y₀)(x₀² + x₀x₁ + x₁²)/3        — the frustum formula, unchanged
    arc        R[cx² sin t + cx·R(t + sin2t/2) + R²(sin t − sin³t/3)]

`REVOLVE_VOLUME_FN` is that, verified against a cylinder, a cone, a frustum, a
sphere and a torus to 1e-6 relative — the torus being the one that checks the
arc term ON ITS OWN, since Pappus gives its volume independently of all of this
— and against a dense numerical integration of a real contour-bottle profile
that shares none of its arithmetic.

Five things are load-bearing, and all 18 mutations of them fail the suite:

- **The bulge is signed OUTWARD and passes to `arc_poly` UNTOUCHED**, which
  looks like a bug and is the fix. `arc_poly`'s bulge is signed to the LEFT of
  travel and this template mirrors the height axis; travelling toward a higher
  station means travelling in −y, whose left normal is +x — straight out from
  the axis. "Left of travel" and "outward" are the same direction for every run
  this action draws, so negating the bulge to correct for the mirror is what
  would put every curve on the wrong side. Same word and same sign as
  `revolve_curved_profile`, deliberately.
- **Three refusals for cases the plan's own numbers cannot show.** A bulge on a
  horizontal step, where the run is purely radial and there is no outward for
  the sign to mean. A bulge on the LAST station, where what leaves is the axis
  return rather than any silhouette. And a bulge swinging the curve PAST the
  axis between two perfectly good stations — measured on the LOOP by
  `_loop_min_x`, because no station is where that happens: x = cx + R·cos t is
  smallest at t = π, so the arc dips below its own endpoints only when the
  sweep actually crosses that angle.
- **`corner_r_mm` is the other half of a form that flows**, and it is a radius
  drawn INTO the profile where it survives every later operation, rather than
  chased with a finishing fillet on a body that by then has a shell and a
  cavity in it — `SKETCH_CRAFT`'s own rule, applied to a solid of revolution.
- **It CANNOT be a single shared radius, and that is why `round_poly` grew a
  per-corner form.** The loop closes by returning down the axis, so two of its
  corners are the return path rather than any part of the silhouette: rounding
  them draws a shape the plan never asked for, and an arc at r=0 crosses the
  axis and revolves into a solid that passes through itself. The per-corner
  form is worth having anyway — one number cannot state a heel R3 under a
  shoulder R8.
- **`round_loop` is the geometry and `round_poly` is now the drawing of it.**
  That split is what keeps the volume an IDENTITY rather than a band: the
  template measures the rounded loop that actually gets drawn. `extrude_outline`
  takes the other bargain (exact when sharp, bounded when rounded) because it
  cannot see the rounded loop, and there was no reason to inherit that here.

Corner radii and per-run bulges together are REFUSED, the rule
`extrude_outline` already sets: a corner radius is a tangent arc computed from
the two STRAIGHT edges meeting at the corner, so there is no defined answer for
a corner where one of those edges is itself an arc.

**One mutation was MISSED and is worth recording**: the negative-per-corner-
radius case asserted only that a ValueError naming "point 1" came out, and
without the guard a negative radius trims the corner backwards until the
outline crosses itself, so `arc_poly` refuses it two steps later with a message
that ALSO names point 1. It passed with the guard deleted outright until it
asserted on "is negative".

**Executed against real Fusion 2704.1.53, and both groups pass** — a contour
bottle whose silhouette is stepped and curved, and a revolve whose corners are
rounded, each leaving the one body it declares. The failure that was watched
for did not occur: a curve that came out as its own CHORD builds cleanly,
stands the right height and has a plausible bounding box, and only the volume
assertion tells the two apart, so that assertion is the reason this can be
cited at all.

### A band cutter at one radius is the right depth in exactly one place

`groove` and `flute_band` each took a single `surface_dia_mm` and built a
CYLINDRICAL cutter from it. On a straight side that is right. On anything that
tapers, waists or flares it is right at one height and wrong everywhere else,
and **both directions of wrong are silent**: a cut fades off the surface at one
end and reaches through the wall at the other, a raise lands clear of the
material and leaves a floating band. The volume moves either way and the body
count holds.

`groove` already had half of this in its own comment — reading the diameter off
the bounding box cost a self-test failure the first time it ran against real
Fusion, because the widest section is not the section the ring lands on. The
slot it grew then fixed the ring's CENTRE. **A ring is narrow but not flat**: on
a shoulder sloping at 45° a 6 mm ring crosses 6 mm of radius, so one diameter
is still one diameter. A BAND is worse again — over a contour bottle's fluted
height the radius moves by more than twice a 1.5 mm flute's depth.

Both actions take `surface_dia_bottom_mm` and `surface_dia_top_mm`, the
diameters at the band's two ends. Giving one without the other is refused, and
so is giving them alongside `surface_dia_mm` — a plan saying in one breath that
the surface does change across the band and that it does not.

- **`groove` draws a TRAPEZOID.** With one diameter its four corners collapse
  back onto the rectangle this action has always drawn, so the path that has
  executed against real Fusion is not rerouted for a slope it does not have —
  the bargain `extrude_rectangle`'s `base_z_mm` already makes.
- **`flute_band` needs a cutter that MOVES**, which a straight extrude cannot
  give it, so the tapered path lofts an OBLIQUE CYLINDER per flute. One loft
  per flute because a loft pairs sections, and each end is its own
  single-circle sketch because `sk.profiles` is not ordered by the order the
  circles were drawn — pairing profile i of one sketch with profile i of
  another would cross the lofts silently. The one-diameter path still goes
  through the single straight extrude, unchanged.
- **Overlap is answered by ARITHMETIC on the tapered path**, since with one
  circle per sketch every profile count is 1 and Fusion has nothing to say. It
  is exact rather than heuristic: n equal circles centred on a circle of radius
  r sit 2r·sin(π/n) apart along the chord, the nearest pair is always adjacent,
  and they overlap exactly when that falls under the flute diameter. The
  straight branch keeps Fusion's own `sk.profiles.count`, which is the stronger
  check where it is available.

All 14 mutations fail the suite. **Two were MISSED first time and both were the
CHECK being vacuous rather than the code being wrong**: "stating both edges puts
two different radii into the profile" read variable NAMES out of the rendering,
so a template that computed both edges and then collapsed them to their mean
passed it — identical names, rectangle drawn. Both groove checks execute the
template and read the profile's own corner coordinates now.

**Neither tapered path has been executed against real Fusion.** Two self-test
groups carry them: a fluted band following a taper, and a groove turned on a
sloping shoulder.

### A crease and a blend were the same edge to every number this system had

A shoulder that flows into a neck and one that meets it in a hard ring have the
**same face count, the same edge count, the same bounding box, the same
`bbox_fill` and the same genus**. So a plan that stated a blended silhouette and
got a sharp step passed every measured check there was, and the only reader who
could have caught it is a vision review this project has reached twice in its
whole logged history.

Fusion states tangency outright, per edge, so this needs no inference from
surface normals. `_tangent_edges` counts the edges whose two faces meet
tangentially, read with `getattr` over both spellings and answering **None**
when neither is there — the D0 rule, because a property that silently failed
must not report a part as having no blends anywhere. The state prints it, and
both builder cheatsheets and the inspector's field table name it: a field the
reviewers are told to read and the state never prints is the `top_opening_mm2`
gap, and a field the state prints and no prompt explains is the same gap from
the other side.

`_continuity_findings` reports a part whose plan promised a blend and which has
NO tangent edge anywhere on it — every junction a hard ring, which is what a
form assembled out of stacked pieces is.

**The trigger vocabulary is deliberately much narrower than
`_SHAPED_SILHOUETTE`'s, and getting that wrong would have reported a fault in
correct work.** A taper is not a promise of tangency: a straight frustum has no
tangent edge on it and is exactly right. Worse, the logged phrase is *"the taper
runs unbroken from rim to foot"*, which three vessel plans used and which means
the taper is not INTERRUPTED — nothing whatever about the rim being tangent to
the top face. Reading either "taper" or "unbroken" as a promise here fires on
every one of them, and both are pinned as cases that must stay silent.

**A face count gates it**, the line `_articulation_findings` already draws: a
bare primitive has nothing to blend, so a base solid at step 2 is skipped and
the check cannot report a blend a later step has not reached yet. That is the
mid-build false positive that would matter most, since a builder reads these
while the part is half made.

**Advisory**, per this file's tiering rule: no logged run has ever built a
blended silhouette, because until `revolve_outline` grew corner radii nothing
could.

13 mutations fail the suite. Two were MISSED. The could-not-measure case
rendered as `NO TANGENT EDGES` and the shared None-sweep's phrase was
lowercase, so a None printing as a claim about the part went unnoticed — this
field has TWO renderings and that sweep can only name one phrase per field, so
it has its own check. And "a base solid is silent" was written as "no D2 here",
which `_articulation_findings` also files: it passed or failed on a check that
was not the one under test.

### `fidelity` — every rule in the knowledge is written for an ORIGINAL object

`PROPORTION_LIBRARY`'s bands, the derivations, EARN EVERY FEATURE, and
SIGNATURE_MOVES' *"ONE SIGNATURE, NOT FIVE"* are all right for "design a good
mug" and all wrong for "make me a Coca-Cola bottle". **That is not a design
decision at any point**: it is a specific artifact whose proportions are facts
about it rather than choices the planner gets to make, and whose details are
numerous on purpose. A contour bottle has a heel, a belly, a waist, a shoulder,
a neck, a lip bead and ten flutes; a plan that drops nine of them to leave one
considered detail has not built the object that was asked for. **Asked for a
replica, the knowledge argued the planner out of the very features the request
was about.**

`design_intent.fidelity` is one of two words. `original` is everything this
system has ever done and is what a MISSING field means — reading an absent
value as `replica` would switch the family bands off for the whole logged
record at once. `replica` reproduces the reference's features, as many as it
takes, and takes its dimensions from the reference rather than from the table.

**THE SOFTENING IS EVIDENCED, NOT DECLARED, and that is the whole of the
design.** `replica` relaxes the family proportion bands, so a mode a plan could
simply assert would be a free escape from every proportion rule in
`design_checks` — declare it and a 400 mm mug stops being a finding. Nothing
about the WORD is evidence. What is evidence is that the harness fetched
something: a research fact it checked against the page text itself, a
photograph it downloaded and decoded in this run, or an image the user
attached. `ctx.has_reference_evidence()` reports what the RUN holds and
`check_plan` takes it as `evidenced`, so a plan declaring `replica` into an
empty run buys nothing — **which means there is no incentive to declare it
falsely and no need to block it.** That is `research.py`'s discipline one tier
up, and it is why RECALLED is deliberately not among the statuses that count: a
remembered number wearing a URL is worse than an admitted guess, and counting
it would make the escape purchasable with a sentence.

An unrecognised value BLOCKS, on instruction-following grounds rather than
judgement — the footing `_signature_findings` already stands on. Downstream
cannot tell which set of rules to judge the plan by, and guessing is how a plan
ends up measured against rules nobody chose.

**`fidelity` joins `_plan_substance`'s key, and it is the sharpest case for
that key yet.** It does not merely add a finding, it decides WHICH RULES the
plan is judged by, so a replan whose only change is original → replica
genuinely can do what the last round could not. Excluding it would stop the
gate on exactly the round the planner got it right.

12 mutations fail the suite. Two were MISSED — nothing checked that `fidelity`
was in the substance key, and nothing checked that the knowledge states the
exception where the REVIEWER reads it rather than only in the planner's prompt.
A third turned out to be an EQUIVALENT mutation and is recorded so nobody
re-tests it: the knowledge names `original` twice, so removing one occurrence
changes nothing and the check is right to pass.

### Research could say how tall an object is, never what shape it is

Every fact this module could carry was a SCALAR — `value_mm`, one number. So
the one stage that exists to describe a specific real object could answer "how
tall is that bottle" and never "what SHAPE is it", which for a contour bottle,
a curved vase or a shaped handle is most of what the object actually is. The
stages downstream got a height and a diameter and no description of the form,
and then designed the form from the family table like any other run.

`Fact.profile_mm` is the silhouette as (radius, height) stations in mm, shaped
exactly like `revolve_outline`'s own `stations_mm` slot — a profile that
reaches the planner in a form it cannot pass on reaches nobody.

**WHAT IS CHECKED IS THE SCALE, AND SAYING SO IS HALF THE WORK.** Checking every
station against the quote was written first and is not a bar any real profile
can clear, for a reason that has nothing to do with honesty: a page states an
object's height and its widest diameter and never the height its belly happens
to sit at. Demanding all of them files every profile ever read as UNSUPPORTED —
a check that is broken rather than strict. So the two ends are checked, which
are also the half that MATTERS: a silhouette at the wrong scale is this
project's most expensive shape, and those two numbers are exactly what catch
it. The shape between them is the researcher's reading of a drawing, and
`_profile_line` says so **in the same string as the stations**, so a VERIFIED
profile cannot be read as a checked silhouette and the caveat cannot be
separated from the numbers it applies to.

**THE WIDTH IS READ AS A DIAMETER AND ONLY AS A DIAMETER.** Accepting a bare
radius match as well was written first and is wrong in the one direction that
costs: a profile that put the page's stated DIAMETER in as a radius — the
ordinary way to misread "63.5 mm across the belly" — then verifies against the
very number it misread and builds a bottle twice as wide, cleanly. That is the
silent factor of two this project has already paid for twice. A page that
genuinely states a radius is the cost, and it is the SAFE cost: UNSUPPORTED,
travelling on as a guess rather than as a false verification.

A profile sourced to a PHOTOGRAPH is rejected for the reason a `value_mm` off
one already is — a picture has no scale in it, and a table of numbers taken
from one is a table of guesses wearing the authority of a fetched image. A
shape described in WORDS off the same photo is still OBSERVED, which is the
distinction that had to survive: the photo is fetched precisely so the form can
be described.

A malformed profile is REPORTED rather than dropped — it is the researcher
having tried to answer the most valuable question there is and got the shape
wrong, and discarding it silently looks exactly like never having been asked.
An unverified one still travels, under the heading that says in capitals it is
a guess: it is the only description of the object's form anyone has. Bounded at
`PROFILE_MAX_STATIONS` (12), like everything else that reaches a prompt here.

13 mutations fail the suite.

### Shading is exactly what hides an outline

Every cell of the review sheet is a shaded viewport capture, and the judgement
this project keeps failing to make — is the silhouette the one the plan
committed to — is a judgement about that OUTLINE. A grey solid on a grey sky,
lit from one side, reads as a soft blob. A vision model handed a flat black
shape on white is being asked a far easier question than one handed the same
shape shaded, and this is the review path that has run twice in the whole
logged history.

So one cell has the silhouette in it and nothing else. `_silhouette` flattens
the FRONT view — the profile — to black on white, and `_sheet_cells` puts an
`OUTLINE` cell after the four shaded views and before `WANTED`.

**THE BACKGROUND IS MODELLED PER ROW**, which is what makes Fusion's default
gradient sky come out as background rather than as part of the object. A single
sampled colour works on a flat background and turns the bottom half of a
graduated one into solid black: **measured, it calls 83% of a gradient frame
"part"**, against 0.05% of the frame differing between a gradient and a flat sky
under the per-row model. The estimate squashes each border strip to one column
and stretches it back — Pillow's own resampling rather than a per-pixel loop
over a quarter of a million pixels. Its limit is stated rather than hidden: a
part running off the side of the frame contaminates its own background estimate
on those rows, which is what the coverage guard is for.

**That guard is the D0 rule applied to a picture.** Outside
`_SILHOUETTE_COVERAGE` the extraction did not work — nothing found means the
part is off frame or the same colour as the sky, almost everything found means
the background model failed — and a black rectangle presented to a reviewer as
the part's outline is worse than no cell, so the cell is DROPPED. Wide on
purpose: it only ever rejects the plainly broken.

The inspector is told what the cell is, and the half that matters is what it is
NOT: **it carries no surface detail at all by construction**, so a reviewer
reading a missing fillet or a missing label off it would report a defect in a
correct part.

`_sheet_cells` is split out so the tests read the cell LABELS. The existing
reference-photo check rested on "the sheet grew a row, so the cell must be in
it", which stopped being true the moment the row had space — exactly what
happened when OUTLINE landed — and never said WHICH cell had been added either
way.

10 mutations fail the suite. One was MISSED: both degenerate frames in the
guard's own test come out at ZERO coverage, so a band that had lost its upper
bound still caught them. There is a 94%-coverage case now.

### What this does NOT reach, and should not be claimed to

- **Real helical threads** are still out, for the reason `design_knowledge`
  already gives. A crown-cap bead is a `groove` raise; a screw finish is not.
- **Text on a curved surface.** `emboss_text` sketches on an XY-offset plane
  and cuts down, so it is a TOP-FACE label. A logo on the side of a bottle
  needs a wrap, and `sketchTexts` is already the most version-sensitive surface
  in the catalog — probe it against a live Fusion before writing that.
- **`face_pocket` still cannot touch a revolved side**, because its faces are
  the six axis-aligned planar ones and a solid of revolution has none there.
  A HOLE through one is now `perforate_surface` and a rib or groove on one is
  `radial_ribs` — see **Three capabilities the catalog did not have** below.
  **Both have now been executed against real Fusion 2704.1.53** and built
  clean on the first run; see **The three built clean, and refreshing the API
  probe found something else** under that section.
- **Glass** is an appearance. This system builds solids.
- **All six have now been executed against real Fusion 2704.1.53** and the
  self-test groups that prove the buildable half all pass. Two of them needed
  fixing first — the tapered `groove` gave Fusion's own opaque refusal rather
  than its diagnosis, and `emboss_text` refused every label — see **The catalog
  was finally run against real Fusion** above. What is still unmeasured is
  whether a plan reaching for any of this produces a part anyone wants; that
  needs a run, not a self-test.

## Three capabilities the catalog did not have, and one plane they all needed

Three of this file's own "what this does NOT reach" admissions were the same
shape: a feature that is perfectly ordinary on a real object and that no action
could express, because **every sketch in Fusion is planar and the only vertical
plane this catalog can name is `xZ`.**

| | what it could not do | the admission |
|---|---|---|
| `perforate_surface` | a hole in a ROUND side | *"`face_pocket` still cannot touch a revolved side"* |
| `radial_ribs` | a rib that NARROWS toward one end | `flute_band` runs flutes of constant section |
| `angled_cut` | a face on a SLANT | *"no action cuts on a slant, and the only construction plane either cheatsheet teaches is `setByOffset`"* |

The first and the third were named outright; the second is the gap left when
`SIGNATURE_MOVES`' vase entry — *"one asymmetric swell on one side only"* — was
replaced by a single flute because nothing could converge anything.

**SUPERSEDED — all three have now been executed against real Fusion 2704.1.53,
2026-09-08, and all three built clean on the first live run.** This paragraph
said none of them had ever touched real Fusion, that the session which wrote
them had none, and that the record's own base rate — 6 of 29 actions broken
the first time anything was actually run — meant expecting a fix. None was
needed here: `perforate_surface`, `radial_ribs` and `angled_cut` each passed
their self-test group — a perforated bowl, a ribbed boss, and a block trimmed
on a slant — with no change to any of the three templates. See **The three
built clean, and refreshing the API probe found something else** below for the
full run and for what DID turn up, one level over. What follows in this
section is still accurate as the arithmetic that was proven without Fusion
before this ran; read it as the state of the reasoning going in, not as a
standing claim that nothing has changed since.

### The construction, which is the same one three times

A sketch is planar, so a feature at azimuth 0 can be drawn in `xZ` and a
feature at any other azimuth cannot be drawn at all. Every one of these three
therefore builds **one** solid in the `xZ` meridian, patterns it about Z, and
subtracts or joins the lot with a single `combine`. That is not a convenience:
it is the only route from the plane the catalog can name to the position the
feature actually occupies, and it is why the exact-count check on the pattern
is load-bearing rather than decorative — `pattern_rectangular` records this
installation returning **6 elements for a 2x1 request**, so a ring of six
drilled where eight were planned is a live outcome here.

Seven things are load-bearing, and all **50 mutations** of them fail
`tests/test_actions.py`:

- **THE FEATURE IS AIMED ALONG THE SURFACE NORMAL, and the normal is derived
  rather than guessed.** Both surface actions take the body's outer diameter at
  the band's two ends, exactly as `flute_band` does and for the reason that
  action learned by failing against real Fusion: the bounding box gives the
  WIDEST section, which on any tapered body is not the section the feature
  lands on. From the two diameters the silhouette runs `(dr, dz)` in the
  meridian, so the outward normal is `(dz, -dr)` normalised — radial on a
  straight side, tilted on a dome. A hole drilled radially into a dome enters
  at a slant, breaks out as an oval and can miss the wall entirely.
- **THE GENUS IS THE PER-HOLE CHECK, and it is the only one there is.** A vent
  field where one hole stopped inside the wall still removes material, still
  leaves one body and still prints a healthy volume drop; what it does not do
  is add a passage. The exact rule is `delta == holes - opened`, where `opened`
  is the drop in SHELL count: a through hole adds one handle each, *unless* it
  is the one that first opens a sealed cavity to the outside, which merges two
  shells instead. Without that subtraction every vented sealed box would be
  reported one hole short — and with the naive `delta == holes`, every one of
  them would fail.
- **LOFTED BETWEEN TWO PARALLEL OUTLINES, never extruded symmetrically.** A
  symmetric extrude would need to know whether Fusion reads its distance as the
  half-thickness or the whole, and a rib half as thick as it was asked for
  builds cleanly and reports success. Two planes stated as `+/-` the same
  number are the same shape with nothing to get wrong — and because the two
  offsets are equal and opposite, **which way `setByOffset` measures does not
  matter either**, which removes the second unknown. `radial_ribs` then reads
  the built rib's own Y extent back and refuses a rib that did not come out the
  thickness asked for.
- **WORLD POINTS CONVERTED ONTO THE SKETCH, never written in the sketch's own
  axes.** `sk.modelToSketchSpace(...)` is `face_pocket`'s move and it is right
  whatever axes Fusion chose — which matters most on `xZ`, where sketch-Y runs
  DOWNWARD in the model and the obvious spelling builds the feature under the
  body. `revolve_profile` and `sweep_handle` each shipped with exactly that
  defect.
- **THE FEET OF A RAISED RIB ARE BURIED.** `ATTACHMENT`'s rule, applied one
  action further on: two solids that merely touch along a face are two solids,
  and the join leaves both and reports success. The stated band is a straight
  cone through two points and the real surface may bow between them, so a foot
  placed exactly ON it is the one place a rib can fail to fuse at all. The same
  reasoning puts a 1 mm standoff outside the surface on every hole cutter.
- **AN UNREADABLE SHELL COUNT DEGRADES, IT DOES NOT CRASH.** `GENUS_FN` guards
  that same access and falls back rather than raising, because a member
  documented on one Fusion build is missing on another — this add-in's own log
  carries 41 failures of exactly that shape. A bare read in the template would
  kill the action at the point where every other check in it goes quiet. What
  cannot be stated without the shell counts is the EXACT delta, so it is not
  stated: the field still has to open SOME passage, and `delta == holes` is
  not demanded, because demanding it there would fail every vented sealed box.
- **`angled_cut` READS THE BUILT FACE'S OWN NORMAL BACK.** The plane, the loft
  and the boolean each have a way of landing somewhere other than where the
  arithmetic says, and every one of them leaves a part that lost material and
  is still one body. What none of them leaves is a flat face within half a
  degree of the angle asked for. **A 0 degree cut is REFUSED for that reason
  alone**: at 0 the guard's target normal is `(0, 0, 1)`, which any flat top
  the body already had would satisfy, so the check would pass whether or not
  the cut did anything — the branch-no-test-can-fail-on rule applied to a
  guard rather than to a branch.

### What is proven, and what is not

**Proven without Fusion**: all 32 templates render, parse and pass
`check_script`; the arithmetic and every refusal branch of the three new ones
are EXECUTED against stubs in `tests/test_actions.py`, with the path lines, the
rib outlines and the wedge outline captured and asserted against the geometry
the caller asked for rather than against the comment claiming it; and 50
mutations were confirmed to turn that module red. Two of those were MISSED on
the first pass and are worth recording, since both were the CHECK being vacuous
rather than the code being wrong. The stub's `Sketches.add` ignored which plane
it was handed, so **`angled_cut` sketching everything on `xZ` — which builds
the wedge across the block instead of along it for a tilt about X — passed**;
the offsets are recorded as `(plane, distance)` pairs now and the base plane is
asserted. And the first spacing cases were written just inside the arithmetic
bound, so they passed on the guard's arithmetic rather than on the guard; each
now has a case either side of the exact threshold.

**SUPERSEDED — the composition has now run, and it held.** This paragraph
predicted that `perforate_surface` composing `sweep_handle`'s path idiom
(`createPath` + `setByDistanceOnPath` + `modelToSketchSpace`) with
`pattern_circular`'s, on top of a multi-tool `combine`, was the untested part —
each piece had executed live on its own and no two of them had executed
together, against a record whose base rate for a first live run is 6 of 29
actions broken. The composition built clean: 16 holes across 2 rings on a
tapered bowl, every one reading through on the genus check, one body, no
loose cutters. See **The three built clean, and refreshing the API probe
found something else** below for the numbers. The base-rate caution stands as
a general rule for the next untested composition — it simply did not fire on
this one.

**No replay measurement was possible.** `self_correction_logs/` is gitignored
and absent from this checkout, which is the ordinary case for a fresh clone, so
none of the usual "driven over the logged record, N false positives" numbers
exists for any of this. Nothing here ships a `design_checks` finding, so
nothing here is at the blocking tier either — the guards are all inside the
templates, where a wrong one costs a step and cannot silently pass a wrong
part.

### The three built clean, and refreshing the API probe found something else

`python fusion_selftest.py`, 2026-09-08, **Fusion 2704.1.53** — the add-in
stopped and re-run from Utilities > Add-Ins right before, from the main
checkout rather than a worktree, per the installer's own warning. All three
self-test groups passed on the first run, no template changed:

- **`perforate_surface`** — *"a perforated bowl: holes drilled through a round
  side"*: `revolve_profile` -> `shell_body` -> `perforate_surface` (16 holes,
  2 rings, through the wall on a 16.7° taper). Left 1 body, and the genus
  check the action stands on — every hole actually broke into the cavity
  rather than stopping short or missing the wall — held.
- **`radial_ribs`** — *"a ribbed boss: fins that fade out, then a band of
  grooves"*: `revolve_profile` -> `radial_ribs` (raise, 6 ribs fading to
  nothing at the top) -> `radial_ribs` (cut, 8 grooves on the plain shoulder
  above them). Left 1 body: every raised rib's foot fused rather than merely
  touching, and the grooves opened no passage into the boss.
- **`angled_cut`** — *"a block trimmed on a slant: a leaning top, then a
  wedged foot"*: `extrude_rectangle` -> `angled_cut` (12°, tilt about y, keep
  below) -> `angled_cut` (15°, tilt about x, keep above). Left 1 body — the
  two cuts, on different tilt axes and non-overlapping bands of the block, did
  not sever it — and each built face read back within the guard's 0.5° of the
  angle asked for.

None of that needed a fix. `tests/test_actions.py`'s existing 50 mutations for
these three, all against stubs, stand as written; nothing here changed their
arithmetic.

**Refreshing `fusion_api_surface.json` is what turned up the rest, and neither
finding is about these three actions.** The stored table had been read from
Fusion 2704.1.36 — a build behind the one now running — so
`python fusion_api_probe.py` was re-run first (1920 classes, 2680
property-only members, unchanged from the older build's own counts, which is
why the self-test's staleness check had nothing else to say once it was
refreshed). That table is gitignored and describes this machine, not this PR,
but `llm.check_script` reads it straight off disk, so a fuller table meant a
fuller preflight for `python tests/run_tests.py`, and two things it had never
been complete enough to catch on this machine came up red:

- **`emboss_text`'s `setAsMultiLine(...)` passed `characterSpacing` as a bare
  `0.0`, and `characterSpacing` is Fusion's internal centimetres like every
  other raw length slot in this API** — the same defect class
  `_raw_fillet_radius` and `_raw_dimension_values` already exist for,
  unrelated to PR #163 and present since `emboss_text` landed. Harmless at
  this specific value (0 cm is 0 mm regardless of which unit a literal zero is
  read as), which is exactly why nothing had ever reported it: Fusion builds
  a label with no extra letter-spacing either way, so no logged run's geometry
  was ever wrong from this. `_literal_in_typed_slot` refuses on the SHAPE of
  the code, not the value, and it could not refuse before because no
  sufficiently complete surface table had ever been on disk when
  `test_actions`' preflight sweep ran. Fixed to `mm(0.0)`, matching every
  other length slot in the catalog. Verified against real Fusion:
  `fusion_selftest.py`'s *"a label: engraved into a plate, then one raised on
  it"* group builds both directions clean with the fix in place, exactly as
  it did before — this was never a geometry bug, only a preflight one.
- **`tests/test_preflight.py`'s own "a list into some other add() says
  nothing" case used a fabricated receiver, `c.someCollection.add([1, 2])`,
  to prove `_list_for_collection_add` is scoped to `sketchFittedSplines.add`
  and nothing wider.** That fixture was silent for a reason that had nothing
  to do with the scoping it was testing: `_unknown_member_names` degrades to
  silence with **no** generated surface table on disk, which is the ordinary
  state for this suite on a fresh checkout — so the fake member name was
  simply never checked against anything. The moment a real table exists (an
  ordinary thing to have, on a machine that has just run
  `fusion_api_probe.py` against live Fusion to verify a PR), the same
  fabricated name is correctly refused as *"not a member of ANYTHING in this
  Fusion's API"* — a defect in the fixture, not in `_list_for_collection_add`,
  whose own scoping this file records as unchanged. Fixed to a real member —
  `adsk.core.ObjectCollection.create()` then `.add([1, 2])` — which still
  differs from `sketchFittedSplines.add` and so still proves the same scoping,
  without depending on whether a live surface table happens to be present.

**Two other results reproduced and were left alone, because neither is about
this PR.** `pattern_rectangular` still returns 6 elements for a 2x1 request on
this installation — the same number this file has recorded since the quirk was
first found, unrelated to any of the three new actions and, per this file's
standing rule, not to be compensated for. And `NVIDIA_VISION_MODEL` failed the
self-test's provider check because the model named in this machine's own
`.env` is not currently listed on this account's catalogue — a local,
gitignored configuration fact, not a Fusion result and not touched here.

**`tests/test_selftest.py`'s own derived-body-count cross-check needed no
change.** `perforate_surface`, `radial_ribs` and `angled_cut` all evolve an
existing body in place — no new solid, no consumed tool, no filed part — so
they fall through to that module's `_NEUTRAL` catch-all exactly as
`shell_body` and `fillet_edges` already do, and the model's own body-count
arithmetic agreed with all three groups' declared counts before anything here
was touched.

After both fixes: `python tests/run_tests.py` — **29/29 modules, 5669
assertions, all passed** — `ruff check . --select F,E9 --exclude fusion_addin`
clean, and the add-in's own file still parses as valid Python. The only
`fusion_selftest.py` failures left are the two named above, both pre-existing
and both outside Fusion's own build.

### Growing the catalog truncated the one message that says what went wrong

Adding three actions broke a check nobody would have predicted, and the defect
was real rather than a fixture: **`_condense_error` truncates from the FRONT**,
because a Fusion traceback carries its meaning at the end — and the message the
harness itself writes for a mistyped action id carries its meaning at the
front. That message appended every id in the catalog, so at 32 actions it
reached 642 characters against a 600-character preview and the builder was
handed:

    ...(truncated)  mean `shell_body`? The actions are: user_parameters, ...

The sentence saying what was wrong with its call, and the suggestion naming the
action it meant, both cut off; the list kept in full — and the list is the one
part the builder already has, since `builder_view` renders the whole index into
every builder prompt and this file is explicit that the index is never dropped.
The message states the diagnosis and points at that index now, at 248
characters.

Worth knowing for the next action added: the check that caught it reads the
REAL prompt, which is why it caught it at all, but it caught it only through
what happened to be cut. `test_pipeline_flow` now asserts the PROPERTY — the
message stays under `llm.ERROR_PREVIEW_CHARS` and names at most a couple of
ids — so this cannot come back one action at a time. Both halves fail when the
old listing message is put back.

### The limits, stated rather than discovered later

- **Azimuths are EVENLY SPACED, because the pattern is what places them.**
  A ring is `count` holes round the full turn and rings stack up the band; a
  staggered grille — alternate rings offset half a pitch — is not expressible,
  because the seed feature can only be drawn at azimuth 0.
- **`angled_cut` tilts about X or about Y**, not about an arbitrary azimuth,
  for the same reason: the wedge is sketched in a meridian plane and there are
  only two the catalog can name.
- **Both surface actions read the band as a straight CONE** through the two
  stated diameters. A surface that bows between them is approximated, which the
  1 mm standoff and the buried feet exist to absorb; a strongly curved band
  wants to be stated as several shorter ones.
- **`perforate_surface` bounds the field at 128 holes** and `radial_ribs` at
  64 ribs. Each is its own solid, its own pattern and its own solve, so a plan
  asking for hundreds spends the build's remaining clock inside one script.

## Nothing anywhere told the planner how to TAKE A SHAPE APART

Every action in the catalog makes one simple thing: a solid of revolution, a
prism from an outline, a hole, a pocket, a ring, a band of flutes. So a form
that is none of them is built by decomposing it — the void modelled as its own
solid and cut away, a wedge subtracted to leave an inclined face, two
primitives overlapped and joined, a hard feature made while the geometry is
still simple and put on afterwards. **Not one sentence of that existed
anywhere in the knowledge, in either cheatsheet, or in the planner's prompt.**

The knowledge was complete about everything except this. `SKETCH_CRAFT` says
the outline carries the form and how to state one. `FUNCTIONAL_FIT` sizes what
goes inside. `ATTACHMENT` says how two solids meet. `ASSEMBLY_FIT` says what a
part is. `SIGNATURE_MOVES` asks for one considered detail — and states
outright that it must NOT add a second part, correctly, because that is an
archetype decision. Between them they describe how to design **one evolving
solid very well**, and they say nothing at all about a form that is several
solids, or about what to do when the shape you want is not the shape any
action makes.

The consequence is the failure this file already records twice from the other
end. `20260821_121808` — *"I asked for a tape holder and it wasn't even
functional"* — invented a mechanism that could not physically work and built a
solid block with a hole in it, and **every measured check passed the result**.
`ONE BODY` records the same thing structurally: two parts hinged together and
one lump with a line modelled on it are the same bodies in the same places, so
`bbox_fill`, `base_footprint_mm2`, `base_span_mm`, `top_opening_mm2`,
`through_holes`, `disjoint_lumps` and the envelope all read identically. **A
lid that cannot open passes every check in `design_checks.py`.** Nothing
downstream can catch an object that was never taken apart, which means the
plan is the only place the decomposition can happen — and the planner had
nothing to reason from.

`CONSTRUCTION_STRATEGY` is that knowledge. Six named moves, each mapped to
actions that exist:

| | |
|---|---|
| SUBTRACT THE NEGATIVE | model the void as a solid and cut it — `extrude_outline`/`revolve_outline` + `combine`, or `clear_void` |
| BUILD THE COMPLEMENT | nothing cuts on a slant, so an inclined face is a WEDGE you subtract |
| DECOMPOSE AND UNION | two overlapping primitives joined beat one clever profile |
| MAKE THE HARD FEATURE SEPARATELY | `sweep_handle`'s move, and it is not special to handles |
| MAKE ONE AND REPEAT IT | `pattern_circular` / `pattern_rectangular` / `flute_band` |
| KEEP FACES FINDABLE | radii into the profile, features before the shell, edges last, parts filed last of all |

Five things are load-bearing:

- **Every action it names is checked against `fusion_actions.ids()`**, the bar
  `SIGNATURE_MOVES` and `SKETCH_CRAFT` are already held to, for its reason:
  knowledge that asks a planner for something nothing can make is worse than
  silence, because it produces a plan the builder bounces. `SIGNATURE_MOVES`
  had exactly that problem, twice.
- **It is in `DESIGN_KNOWLEDGE` and deliberately NOT in
  `DESIGN_REVIEW_RUBRIC`.** A reviewer acts on the built form; it does not
  choose how the form gets made. `MEMBER_STRENGTH` is the standing exception
  to that bundle's rule and it had a logged reviewer getting the lever
  backwards behind it — nothing here has an observed case, so it stays out.
  5,268 characters on a payload sent once or twice a run, not on the 66 KB
  builder sheet resent up to `MAX_PHASE_BUILDER_STEPS` times.
- **The planner is separately TOLD to name the pieces.** Every check against
  the knowledge passes with the instruction deleted, which is the trap the
  profile-first section already records — so `designPlannerAgent` carries the
  four questions and the "a piece that moves is its own part" rule in its own
  words, and `test_knowledge_consistency` drives both.
- **A piece that moves, comes off, or is a different material is its own
  part.** That is the one claim in the whole block that no measurement
  downstream can check for itself, per `ONE BODY` above, which is precisely
  why it has to be stated where the decision is made.
- **It does not loosen `SIGNATURE_MOVES`' rule against adding a second part.**
  A signature refines the object being built; a second part is an archetype
  decision that belongs to the brief. This block is about the brief ALREADY
  asking for a mechanism, and says so.

### And the builder's escalation ladder had no rung for it either

Both rungs of `_retry_block` were about the API — *"you are guessing at the
API"*, *"the problem is the API call itself, not the values"* — and neither
had a rung saying the OPERATION may be the wrong one for the shape. So a
builder three failures into a cut nothing in the catalog can make was told to
re-read the cheatsheet and copy its form exactly, **for an operation no form
of which exists**. That is the shape of every logged dead tail here: 19 steps
on one fillet, 15 on one cut, and 5+ consecutive failures ending seven of the
eighteen logged geometry builds.

`_STRATEGY_LADDER` is `CONSTRUCTION_STRATEGY`'s four questions compressed —
what is the VOID, what is the COMPLEMENT, which two SIMPLE solids is this the
union of, is it TOO LATE (build it before the shell) — appended to both rungs.
**PUSH knowledge, never standing advice**: it arrives with the error, costs no
agent call, and a build that never gets stuck never pays for it. That is the
bargain `explain_fusion_error` already makes.

The trap, and it is the one this file keeps recording: **every unit check
against `_retry_block` passes with the call deleted from `run_builder`.**
`test_retry_escalation` now drives the real builder through a run of failing
scripts and asserts on the prompt that actually goes out, including that the
build's FIRST prompt does not carry it. All four mutations fail the suite.

### `_body_order_findings` — the check that only bites on a complex plan

A nine-step mug plan evolves ONE solid and cannot get this wrong. A plan that
takes a hard form apart the way the block above asks carries five or six named
bodies, and the step that fillets `'BracketArm'` when every earlier step
called it `'Arm'` is a step that cannot run. Fusion answers `no body named X`,
whose obvious reading is that the body was never built — so the builder's
usual recovery is to build a second one beside the original. That is the same
false lesson `_filing_order_findings` heads off, arriving from the other
direction: there the body exists and is out of reach, here it never existed
under that name at all. Caught at the gate, where it costs no agent call and
no build step.

Six things keep it quiet, and two of them were found by mutation rather than
by reasoning:

- **It reads the WHOLE PLAN, not only the steps before this one.** What is
  reported is a name the plan uses EXACTLY ONCE, in a step that only ever
  operates on a body that already exists. Reading only the earlier steps was
  written first and reported a plan that joins two solids and names the result
  — a fault raised against correct work. The cost is that a step ordered
  before the one that makes its body is missed, and that is the right way
  round.
- **A step that makes a body is never judged as a consumer**, because the
  makers take a name slot too — the name of the solid they are about to
  create. **That clause is only load-bearing on a step naming BOTH**, which is
  exactly what batching a marked plan encourages, and the single-maker case
  written first was VACUOUS: a pure maker is not in the consumer set either,
  so the mutation that deletes the clause still passed it.
- **A word the catalog itself uses as a slot value is not a body** — `'Front'`,
  `'Top'`, `'Join'`, `'Z'`. `_slot_value_words` reads the enum choices out of
  the catalog, so a choice added later is covered the day it lands. Without it
  a perfectly ordinary `[face_pocket]` step, which quotes the face it lands
  on, reports the face as a missing body.
- **Only a capitalised token counts.** Body names in this system's own plans,
  catalog and self-test are CamelCase, so a plan naming a body `'base'` is
  missed rather than misreported. **The first fixture for this was vacuous
  too**: it quoted a word the previous step also used in prose, so it passed
  whatever the capitalisation rule did.
- **`sweep_handle` is the one hand-written entry in `_body_making_actions`.**
  It is tagged `handle` rather than `body` — for what it is FOR, not for what
  it makes — and without it every swept handle's own name is reported as a
  body the plan never made.
- **Scoped to marked steps**, the discipline `_action_findings` and
  `_filing_order_findings` already follow, and an unmarked step's text still
  introduces every name in it.

**ADVISORY.** The claim itself is certain — an action cannot find a body the
plan has never named — but this module's tier is set by the RECORD, and
`self_correction_logs/` is gitignored and absent from a fresh checkout, so no
false-positive rate has been measured over real plans. Replay it over a real
record and promote it if it comes back silent, the argument
`_dropped_requirement_findings` already makes. All 8 mutations fail
`tests/test_design_checks.py`.

### And the builder was never told what the finished build contains

`_plan_block` hands the builder the intent, the parameters and a flat list of
steps. For a mug that is plenty — one solid evolves from step 1 to the end,
and the state shows it. For a plan that takes a hard form apart it is not:
five or six named solids, thirty steps, and **no statement anywhere of the
inventory**. A piece silently never built is the one failure nothing
downstream can catch, for the reason `ONE BODY` gives — an object that was
never taken apart measures exactly like one that was, same bodies in the same
places, same `bbox_fill`, same `base_footprint_mm2`, same envelope.

`_pieces_block` is that inventory, derived by `design_checks.plan_bodies` from
the plan's own marked maker steps, so it costs no agent call and invents
nothing. It lists each solid the plan makes and whether the document holds it
right now. Four things are load-bearing:

- **Only for a plan that makes MORE THAN ONE solid.** Every logged plan in
  this project's history makes exactly one, so on all of them this would be
  noise — on a prompt resent up to `MAX_PHASE_BUILDER_STEPS` times, whose
  growth this file measures as one of the two causes of runs failing to
  finish. A single-body plan renders nothing at all.
- **It is an INVENTORY, not a finding, and it says so.** The builder reads
  this mid-build, where a piece whose step is still ahead is the correct state
  of a correct build — the trap `render(..., audience="builder")` was written
  for, and getting it wrong reports a fault in work that is going fine.
- **Absent has TWO innocent readings and both are named.** A piece can be
  absent because its step has not run, and equally because a join or a cut
  CONSUMED it — a wedge subtracted to leave an inclined face is *supposed* to
  disappear. Naming only the first teaches the builder to rebuild a piece it
  correctly used up. That mutation fails the suite.
- **What it asks for is a LANDING**, the device `_clock_block` already uses:
  before `done`, every name is either in the document or named in the summary
  as a piece that could not be built. The summary reaches the reviewer and the
  silence does not.

`plan_bodies` reads the same convention `_body_order_findings` does, out of
the same prose and through the same four rules, because the two disagreeing
about what a body name is would put a name in one and not the other. Its
order is the BUILD order rather than a set — that is what makes the list
readable beside the plan, and the `sorted()` mutation fails the suite. The
call site is proved by driving the real `run_builder` and reading the prompt
that goes out: all four mutations fail `tests/test_actions.py`, and deleting
the call site alone fails seven checks.

### `_mechanism_findings` — the user asked for something that moves, and the plan makes one lump

This file says twice, from two directions, that **a lid which cannot open
passes every check in `design_checks.py`** — the bodies are in the same places,
so `bbox_fill`, `base_footprint_mm2`, `base_span_mm`, `top_opening_mm2`,
`through_holes`, `disjoint_lumps` and the envelope all read identically for a
hinged assembly and for one solid with a line modelled on it. It says the plan
is therefore the only place that decision can be caught. **Nothing looked.**

`20260821_121808` is the logged case — *"I asked for a tape holder and it
wasn't even functional"*. The plan cut a Ø25.6 spindle bore straight through a
solid block, and every measured check passed the result.

**The two vocabularies point in opposite directions, and that is the whole
safety argument.** `_MOVING_PARTS` is what makes the check FIRE and is
NARROW — every entry has to mean relative motion or separability and nothing
else. `handle`, `grip` and `lid` are absent: the first two do not move, `grip`
alone is the word that cost 22 of the record's 43 blocking D3 findings, and a
lid is an object somebody can ask for on its own that `FAMILIES` has an entry
for. `_DECOMPOSED` is what SILENCES it and is WIDE — a plan that has thought
about a second piece at all (a component, a joint, a separate body, a mating
clearance) is left alone, because a word too many there costs a catch and a
word too few costs a correct plan a round at 138–700 s a planner call.

**It reads the PLAN as well as the request, and the logged run is why.**
*"Design a tape dispenser with a modern, sleek, and sculptural aesthetic"*
contains no motion word at all; the plan that followed it said `spindle bore`.
A plan naming a spindle, an axle or a gear has asserted a rotating article
itself, and building it as one lump is the same contradiction
`_self_consistency_findings` reports one field over. That widens the loud
side, which is why the vocabulary stays tight — **`bearing` was taken back
out**, because "bearing surface" and "load-bearing" are ordinary prose for a
face that does not move.

**TOKENS, NEVER SUBSTRINGS, and it bit immediately.** `_DECOMPOSED` carries
`pin`, and *s-**pin**-dle* contains it — so the one logged run this check
exists for **silenced itself on the very word that should have fired it**.
`_says` anchors at a word boundary, and only at the START, so `assembl`
reaches assembly and assemblies. That is the rule `_member_findings` already
records for `post` inside `position` and `rod` inside `product`, met again.

**ADVISORY**, by this module's tiering rule: the record holds exactly one run
of this shape, `self_correction_logs/` is absent from a fresh checkout, and a
blocking finding whose detector has never been replayed over real plans spends
a replan on a hypothesis.

Two traps, and both were caught by mutation rather than by reasoning. The
spec-reading case was written against **one** of the spec's three fields, so
the mutation that stops reading `part` passed it — there is a case per field
now. And every unit check passes with `brief` dropped at the `check_plan` call
site, so that is asserted separately. All 10 mutations fail
`tests/test_design_checks.py`.

### The planner was told markers cost nothing, and for a long plan that is false

`designPlannerAgent` read, verbatim: *"Leaving EVERY bracket off costs
nothing — a step in plain prose is built by hand, which is how every step in
this system's history has been built."* True for the six-to-nine-step plans
the record is made of, and **false for the twenty- or thirty-step plan a
genuinely complex object needs**, which is exactly the case this whole section
is about.

`run_actions` batches up to `MAX_ACTIONS_PER_TURN` marked actions into ONE
model call and an unmarked step costs one call apiece; `_trim_recipes` and the
topic regions drop the parts of a 66 KB sheet the plan will never use. This
file's own table gives the arithmetic — 90 prose steps is 76 minutes and 85%
of the run budget, the same 90 batched at five to a call is 15 minutes and
17%. So the prompt was telling the planner that the one thing making a long
plan affordable was worth nothing, on the runs where it is worth the most.
That is the class `test_contracts`' `FALSE_CLAIMS` blocklist exists for — a
prompt asserting something about the harness that is not true — and it is in
that list now.

The replacement keeps markers optional, because mandatory markers are still
deliberately off and an INVENTED marker still costs a whole replan. What it
adds is the reason to reach for them: **free on a short plan, and on a long
one the difference between a run that reaches the end and one the clock stops
mid-build — and a build stopped mid-build is reviewed by nobody, since every
reviewer runs after the builder returns.**

The figure in it is PINNED against `MAX_ACTIONS_PER_TURN`, the idiom this
suite already applies to the constants CLAUDE.md quotes. A number written into
a prompt goes stale silently, and this file already records a builder told the
catalog *"covers six operations"* after it had thirteen. All three mutations
fail `tests/test_contracts.py`.

## The first assembly anyone asked for — 20260910_130331, "a small hinged box with a lid that opens"

`CONSTRUCTION_STRATEGY` and `_STRATEGY_LADDER` landed 2026-09-05 and no run had
ever exercised either on an object that needed taking apart: every plan in the
record (80 of them, median 6 steps, range 3–12) is a vessel, a cube, a coaster
or a lemon squeezer, and **none had ever named `[make_component]` or
`[joint]`**. So this run was chosen to be the first, on the configuration the
ledger already favours (`nvidia/nemotron-3-super-120b-a12b` +no_think), with
the brief answered — when `requirementsAgent` paused for a size — as a user
would: 80 × 60 × 45 mm, earrings and small jewellery, 3D printed.

**The planner DID reach for the decomposition vocabulary**, which is the half
of the question that had never been measured: its first plan filed a box and a
lid as two components, joined them revolute, and bounded the joint at 120°.
Three plans later it had built something else entirely, and every step of how
it got there is a mechanism in this repo telling it something false or telling
it nothing. Five causes, each found in the run's own log and each fixed at the
root rather than at a threshold.

### A joint builds no material, and the catalog said it was the hinge

`joint`'s planner note read *"a revolute joint is a hinge"*. Its template adds
two construction points and a Fusion joint and **no body**. The first plan took
the note at its word: a box, a flat lid, a revolute joint — and no knuckle, no
pin, no socket. The design gate's model half rejected it for exactly that
(*"No hinge geometry is present"*), and **`check_plan` returned one advisory
note about an empty `archetype` and nothing else.** This is the defect class
this file already records for `revolve_curved_profile` and `loft` — a note
promising more than its template builds, with no failure when the promise is
taken up — found on the assembly side for the first time. The note and
`ASSEMBLY_FIT` now say a joint is the MOTION and the hinge is geometry with its
own steps, and `test_actions` pins the note against the template the way loft's
is pinned against its frustum formula: while the template adds no body, the
note may not claim one.

### The planner's numbered order contradicted CONSTRUCTION_STRATEGY, and the gate enforced the wrong one

`designPlannerAgent`'s MODELING ORDER — the list it is told to "follow" — ended
at *"FINISHING — fillets and chamfers LAST"* and never mentioned filing a part.
`CONSTRUCTION_STRATEGY` says *"file parts LAST OF ALL"*, because
`make_component` moves a body out of the root where every fillet looks. The
first plan followed the numbered list: filed at steps 6–7, filleted at 10 — a
step that cannot run. Worse, `_step_findings`' D1 note read the literal last
line of a plan, so a CORRECTLY ordered assembly plan (fillet, then file, joint,
limit) was told to move its finishing after the filing, and since a replan now
sees the gate's notes with the instruction to fix rather than weigh them, that
advice would have been acted on. The order now carries a step 7 for assembly
after finishing, and the note skips trailing steps that move no material —
**derived from the catalog** (assembly-tagged actions whose templates call no
feature collection), because the tag alone would include `pin_socket`, which
extrudes a pin and bores a socket and so still has to come before the fillet.
Prose steps are read too, and only ever to make the note quieter; a prose step
that names a component and CUTS still counts as geometry. 5 mutations fail
`test_design_checks`, including that last one, which was missed on the first
pass.

### Three agents reached for a printed living hinge, because nothing said how a printed hinge is made

`requirementsAgent` chose *"a living hinge ... 0.8 mm (minimum printable)"*,
the gate's first rejection offered it back as one of two fixes, and the replan
fused the lid to the box on a 0.8 mm web — rejected the next round as a lid
printed over air, and answered in the third plan by adding a print
orientation to the stance while every step stayed the same design.
`PROCESS_RULES`, which `requirementsAgent` reads, had no word about hinges; it
now says a printed hinge is knuckles and a pin, and **invents no number** —
pin Ø3–5 is the Hinge row's, 0.35 per side is `ASSEMBLY_FIT`'s free fit "for a
hinge pin", and 3 : 2 knuckles is `SIGNATURE_MOVES`' hinge move.
`test_knowledge_consistency` holds each to the figure it repeats; all 4
mutations fail.

### And nothing in the catalog could lie on its side

Asking for knuckles and a pin is knowledge that asks a planner for something
nothing can make, which this file calls worse than silence — **every
body-maker sketched on xY and ran up Z, or revolved about Z**. `rod` is a
cylinder along X, Y or Z from a stated start point, as a new body, a join or a
cut: a hinge pin, a knuckle, an axle, a dowel, a bore through a side. It
MEASURES the two things the catalog has paid for assuming — which side of the
base plane an offset lands on (it rebuilds the plane on the side that holds the
start point) and which way +axis runs along the sketch (`face_pocket`'s
live-verified idiom) — and checks its own length, direction, section, name and
body count. 14 mutations fail `test_actions`; the stub models an offset normal
pointing the other way, a Fusion that extrudes backwards, and a thinner
section than asked for, since a template guard no test can trip is a branch no
test can fail on.

### `combine` had no way to name its result, and plans always give it one

Found in the record rather than this run, and it is decomposition's own
failure: **13 of the 21 `[combine]` steps in the logged record** write "join
'Base' and 'Cup' into one body 'BaseCup'", 9 of those names are used by a later
step, and the template left the survivor called 'Base'. `20260905_205055`
batched that combine with a `clear_void` on 'BaseCup', died on `no body named
'BaseCup'`, and spent its next step hand-writing a rename; `20260827_133857`
and `20260818_183101` hand-renamed too. `result_name` renames the survivor and
reads the name back, refusing a name another body holds before assigning it,
since Fusion disambiguates silently. The stacked-vessel self-test group now
names its result and SHELLS it under that name, so a rename that only printed
success fails the group. 5 mutations fail `test_actions`.

### What the run showed and this did not fix

- **The gate's model half did all the catching.** Two rejections, both real,
  both beyond any arithmetic here — this file records 12 of 12 approvals
  before the first rejection, and on the first assembly it found the missing
  hinge and the overhang. What that says about the reviewer is one run; what
  it says about `check_plan` is sharper: on a hinged box it has nothing to
  measure.
- **Every assembly check is scoped to marked steps, and the first assembly plan
  carried no markers.** Eleven steps of prose, where every plan from
  `20260821_121808` onward had marked every step. `_filing_order_findings`,
  `_body_order_findings` and `_assembly_findings` were therefore silent on the
  file-then-fillet ordering they exist to catch. Not changed: reading
  "Make component: convert 'X'" out of prose is the vocabulary guess this file
  has reverted before, and one unmarked plan is one plan.
- **`_mechanism_findings` was silenced by the word "hinge" on a plan that
  unions every piece into one body.** Plans 2 and 3 join base, lid and web into
  'Box'; the brief asks for a lid that opens; `_DECOMPOSED` carries "hinge"
  and "clearance", both in the plan. That is the wide-on-purpose silencing
  vocabulary working as designed — a living hinge IS one body — so the fix
  went upstream into the knowledge instead of into the detector.

### What the build then did, and what measured none of it

The gate's third rejection hit `MAX_DESIGN_REVISIONS` (2) and the builder built
the last plan: a shelled base, a flat lid, a 0.8 mm web, unioned into one 'Box'.
The plan was prose, and the builder prompt said — falsely since `20260821_121808`
— that *"No plan in this system's logged history has ever written one"* marker,
so it hand-wrote every operation the catalog covers. Two of those scripts
reported success having built the wrong thing:

- **The union fused nothing.** The plan gave the web no Y, so it was built
  down the MIDDLE of the box, and at z 43.1–43.9 it sat 0.1 mm above a base
  ending at 43.0 — touching only the lid. The script printed `Bodies after
  union: 2 | Box | Base (1)`: the base alone had been renamed 'Box' and the lid
  and web had become a second body that Fusion silently named 'Base (1)'.
  `combine`'s count guard refuses exactly that.
- **The fillet collapsed the part.** An R2 fillet on EVERY edge of a
  2 mm-walled shell took 'Box' from 43 mm tall to **3.303 mm** and from 31.9
  to 9.86 cm³, and printed `Fillet applied to Box`.

**`check_geometry` on the final state returns 0 findings.** The floating lid
held the combined bounding box at 45.2 mm, so the envelope matched; and the
word "lid" silenced `_body_count_findings`, the one BLOCKING check that counts
bodies — although the plan's own step 8 says *"combine 'Base', 'Lid', and
'Hinge' into one body 'Box'"*. Replayed over the whole record, 5 of the 15
multi-body plan-states were exempted by that vocabulary; the 2 whose steps
union into one body are both real defects (this run and `20260905_205055`),
and the 3 water bottles keep their lid as a separate solid. The exemption now
stops at a plan that unions into one body, **advisory** because a mechanism
whose parts are each built by joining sub-pieces "into one body" would read
identically and be right. The stale claim is in `FALSE_CLAIMS`, and the
builder is now told to use a covering action on an unmarked step.

The build then stalled on its LAST step, a 0.5 mm bottom chamfer, and that is
**the first time `_STRATEGY_LADDER` ever reached a live builder** — the prompt
was reconstructed from the log and carries it. It did not help, and could not:
`chamfer_edges` had said *"The distance is probably larger than an adjacent
face — reduce it, or narrow `where`"*, and the escalation above the ladder said
*"the problem is the API call itself, not the values"*, then asked four
questions about taking a SHAPE apart. The builder re-sent the identical call
twice, both refused, and the stall guard ended a build whose every other step
had run. A failing script that calls `filletFeatures` or `chamferFeatures` now
gets the size-or-edges ladder the builder's own rules 7 and 10 already state,
with the rule-10 exit; every other failure keeps the strategy ladder. 5
mutations fail `test_retry_escalation`, which drives the real `run_builder`.

Cost, from `summary.txt`: 26 calls, 735,291 tokens, 2763 s working, ended
cancelled at geometry. `designPlannerAgent` averaged **496 s a call** — three
plans took 25 minutes of a run whose whole build took 14.

### EXECUTED AGAINST REAL FUSION — 2704.1.53, 2026-09-10

`python fusion_selftest.py`, with the add-in installed from this checkout and
loaded at Fusion's start. Every group passes except the 2 checks
`pattern_rectangular` has always failed here (6 elements for a 2×1 request),
and the two new groups pass on their first live run:

- *"a hinge: a knuckle along an edge, a bore through it, a pin in it"* —
  `rod` as a join, a cut and a new body, each `rod built`, and the group left
  the **2 bodies** it declares: the leaf with its bored knuckle, and a pin
  standing free in the bore at 0.35 per side.
- *"a stacked vessel: a body, a neck standing on it, joined"* — `combine` with
  `result_name: 'Vessel'`, then `shell_body` on 'Vessel', leaving **1 body**:
  the renamed body is reachable by the next action, not merely reported.

A discarded attempt at run 2, `20260910_151012`, is in the record: it was
launched a moment before the builder-prompt fix landed, so its configuration
was ambiguous, and it was stopped at the requirements stage.

### Run 2 — the same brief on the fixed code, 20260910_151335

Launched on `d11dbc1` with every fix above except the three this run then
prompted. `requirementsAgent` did not pause this time and chose 60 × 60 × 40
itself, so the size differs from run 1; the brief is identical.

**The spec changed where the knowledge changed.** Run 1's spec had
`features: []` and *"a living hinge ... 0.8 mm (minimum printable)"*. Run 2's
lists `hinge_knuckle` (3, 10 long), `hinge_pin` (Ø4 × 30) and `lid_lip` 1.5,
with the constraint *"pin clearance 0.35 mm per side in knuckles"* and the
assumption *"3 on one side, 2 on the other"* — every figure the new
`PROCESS_RULES` sentence states. That also arms a check run 1 left idle:
`_dropped_requirement_findings` now has a hinge to hold the plan to.

**The plan stopped being flat.** Three plans, and against the record's median
of 6 steps and maximum of 12:

| | steps | marked | gate arithmetic | gate verdict |
|---|---|---|---|---|
| plan 1 | 17 | 17/17 | `[join]` invented (BLOCK), two phantom bodies, geometry after finishing | 6 issues |
| plan 2 | 25 | 25/25 | nothing, on run 2's code — see below | 5 issues |
| plan 3 | 30 | 30/30 | nothing, on run 2's code — see below | 1 issue, built |

All three reach for `[rod]` for the knuckles and the pin, file three parts
after the geometry, joint them rigid and revolute, and bound the hinge at
0–110°. Run 1's first plan, on the same brief, was 11 steps and marked none.
`_body_order_findings` fired live for the first time, on plan 1's
`pattern_rectangular` steps writing into 'BodyKnuckles' and 'LidKnuckles',
which nothing makes — correctly.

**Three defects no measurement caught, each fixed at its source:**

- **The knuckle was drawn at its bore.** Every plan sized the knuckle at Ø4.7 —
  the hole a Ø4 pin needs at 0.35 per side — as a solid rod. Plans 1 and 2 had
  no bore at all; plan 3 cut one at the pin's own Ø4, leaving a 0.35 mm wall
  and a pin that welds. The reviewer caught the missing hole in plan 2; nothing
  arithmetic did. `PROCESS_RULES` now says a knuckle is a boss round the pin at
  the boss rule's OD = 2 × its bore, joined to its part with the bore cut
  through it, and `rod`'s note says a knuckle is two rods, a join at the OD and
  a cut at the bore. Pinned to the boss rule the knowledge already states; 3
  mutations fail. Landed after run 2 loaded its prompts.
- **`[hole]` was asked to bore sideways.** Plan 3 bored its X-axis knuckles
  with five `[hole]` steps *"through the axis of 'Knuckle1_Body'"*. The template
  sketches on xY and drills along Z — across a knuckle lying on its side. The
  note never said which way it runs. It now says so and routes a bore along X
  or Y to `[rod]` cut, pinned against the template; 2 mutations fail.
- **Finishing after filing, and the reviewer asked for it.** Plan 2 cut a
  pocket and filleted "the body and lid" after filing all three parts at steps
  18–20, and `_filing_order_findings` returned nothing — it read quoted names
  only. The reviewer then told the planner to *"remove the fillet commands from
  steps 4 and 6 and keep only the final filleting step 25"*, and plan 3 did:
  its only fillet is step 30, after filing at 24–26. **The model half of the
  gate gets the filing order backwards**, which is exactly why this has to be
  arithmetic. A root-scoped geometry step after `make_component` that names no
  body still in the root is now reported. Replayed over the record's 85 plans
  it fires on run 2's plans 2 and 3 — three real steps — and nothing else.
  Advisory, since only two assembly plans exist. 5 mutations fail, and the
  `joint_limit` one was MISSED first: the test's joint_limit step quoted a
  joint name and so passed on the unfiled-name exemption rather than the guard.

### What run 2's build met: a plate with no bottom

The builder took the 30-step plan as catalog actions from its first step —
parameters, the body block, its shell, and the lid extruded at z 38–40 through
`base_z_mm`, all four clean. Step 5, `shell_body` on the lid with `open_face:
bottom`, answered *"'LidBlock' has no flat 'bottom' face to remove"*. The
builder re-sent the identical action twice more, both refused as repeats, and
the stall guard ended the build at 9 steps; the inspector then reported the
lid sealed and the knuckles and pin never built — true, and all downstream of
that one refusal. So none of the plan's six `[rod]` steps ran in the pipeline
(the self-test had already run `rod` live, above). Cost, from `summary.txt`: 18
calls, 487,444 tokens, 1596.8 s of model time, ended cancelled at geometry.

**A plane's own normal is not the way a face looks**, and it took a live probe
to say so rather than a guess. Two 60 × 60 × 2 plates in a scratch document on
Fusion 2704.1.53, one sketched on xY and one off a z = 38 offset plane:

| face | plane `normal.z` | `isParamReversed` | evaluator normal z |
|---|---|---|---|
| top | +1 | False | +1 |
| bottom | **+1** | **True** | **−1** |

The same on both plates. An extrude's bottom face lies on its sketch plane and
keeps that plane's normal, pointing UP, with the face's parameterisation
reversed — and the add-in's own state export had flipped it all along
(`_overhang`), while `shell_body`, `face_pocket` and `angled_cut` read it raw
and both cheatsheets taught the raw pick as RIGHT. `top` worked by luck: both
caps then read +Z and the highest one is the top. All five now use the
outward normal (plane normal, negated where `isParamReversed`), which the table
shows is exactly Fusion's own evaluator normal. The stubs model a reversed
face; each cheatsheet's taught `looks()` is executed on one rather than grepped
for; 5 mutations fail.

### EXECUTED AGAINST REAL FUSION — 2704.1.53, 2026-09-10, on the final templates

`python fusion_selftest.py` after every fix in this section: every group passes
except the 2 checks `pattern_rectangular` has always failed on this
installation. Three of the groups are this work's, and each is the case that
used to fail:

| group | declares | result |
|---|---|---|
| a lid plate extruded at `base_z_mm` 38, shelled from below — run 2's own failure | 1 body | pass |
| a hinge: knuckle joined, bore cut, pin free in it — `rod` | 2 bodies | pass |
| a stacked vessel, joined, renamed, then shelled under the new name — `result_name` | 1 body | pass |

**And the Case group's underside recess, measured directly** in a scratch
document, because the self-test only counts bodies. With the outward-normal
pick, the real bottom face at z = 0 reads **4221.5 mm²** — 6000 less the
recess's 1778.5 — the recess floor at z = 4 faces down, and the shell count is
1. Under the old pick the same face read **6000.0** after the "99%" pocket.
The volume removed was **7114.2 mm³ both times**, which is the whole reason
nothing had ever noticed: the one number every cut guard reads is identical for
a recess on the underside and a cavity sealed inside the part.

### Run 3 — the same brief on the final code, 20260910_181603

Launched on `3d1673c`, with every fix above except the three this run then
prompted. `requirementsAgent` paused, and got run 1's answer word for word;
it had asked for INTERNAL dimensions, so the box came out 84 × 64 × 49 outside.
The spec carried `hinge_pin` Ø4 × 84 and knuckles 10 long, "per hinge rule".

**The knowledge was in the prompt and was not followed.** Every sentence this
work added reached `designPlannerAgent` — "A HINGE ON A PRINTED PART",
"OD = 2 × its bore", "A knuckle is TWO rods", "A JOINT MAKES NOTHING YOU CAN
PRINT", "7. ASSEMBLY" — in a 102,798-character prompt. Plan 1 still drew each
knuckle at the BORE (`hole_dia`) as a solid rod, ran it along Y while the pin
ran along X, and tried to "insert" the pin with a `combine`. Plan 2 dropped the
knuckles and bored a Ø4 pin through a 2 mm wall. Across run 2's three plans and
run 3's, the knuckle came out wrong five times and two different ways. A
detector was considered and not built: each wrong knuckle was wrong in its own
vocabulary, and a check keyed to one of them is the vocabulary guess this file
has reverted before. What did reach the plans is the order (plan 1 filleted at
step 13 and filed at 14) and the marking (17/17, 15/15).

**Two of the gate's own findings were false, and one of them blocked.**

- `_OPENING_PARAM` matched the bare word `finger`. Plan 1's signature was a
  thumb notch — `finger_notch_radius` 2, `finger_notch_depth` 5 — and both came
  back BLOCKING D3 against the 25 mm floor for an opening fingers pass
  THROUGH. Replayed over the record, the pattern matched 8 parameters: 6 real
  openings, all at or above the floor, and these two — the only blocking
  firings in the record, both wrong. The reviewer then repeated it as an
  instruction, *"increase ... finger_notch_depth to at least 25 mm"*, a 25 mm
  notch in a 2 mm lid, and plan 2 dropped the notch. A finger word now counts
  only with an opening noun attached (`finger_gap`, `finger_loop`, ...), the
  narrowing **A grip is not a loop** records for `grip`. 2 mutations fail.
- `_body_order_findings` read a `combine` step's RESULT — *"Join 'LidKnuckle'
  into 'Lid' → body 'LidWithKnuckle'"* — as a body no step makes, which
  `result_name` makes backwards. Fixing that exposed the same shape older in the
  record: `20260820_170655` wrote *"-> hollow bottle 'Bottle'"* in both its
  plans. A name after an arrow is now the step's result whatever words sit
  between; after "as" the form stays tight, since "as well as 'Lid'" is not a
  result. The check went from 4 firings in 88 plans, 2 of them false, to 2 —
  run 2's real phantom knuckles. 4 mutations fail.

**And one it missed.** Plan 2 jointed at steps 10–11 and filed at 14–15, though
`joint` connects COMPONENTS and refuses loose bodies. `_joint_order_findings`
reports a `[joint]` or `[joint_limit]` before any `[make_component]`. Replayed
over 88 plans it fires on that plan's two steps and nothing else. Advisory. 3
mutations fail, one of them deleting the call site from `check_plan`.

**The plan got shorter and worse across the replans: 17 → 15 → 12 steps,
fully marked every time.** The rejections walked it off its knuckles — first
the false finger-notch block, then the reviewer's objections that the pin had
no axial retention and that a fillet overwrote the signature chamfer. The plan
that was built has no knuckles at all. Its hinge is a tunnel cut through the
rear walls for a Ø4 pin in a Ø3.8 hole, the reviewer's "light press-fit",
placed at y = 1 inside a 2 mm wall and at z = 47, below a lid that starts at
z = 49. And it has **no `[make_component]` step**, while still jointing the
parts at steps 10 and 11. The current `check_plan` reports those two joints
(`_joint_order_findings`); run 3's gate, on `3d1673c`, could not. Its signature
had become *"a light press-fit hinge pin"* — the mechanism itself, which
`SIGNATURE_MOVES` says is never a signature. That is one plan, so it is
recorded here rather than given a check.

### What run 3's build met

The build ran the final plan as catalog actions from its first step, and it
is the most live evidence this work has.

- **The face-orientation fix worked inside a pipeline run.** Step 5's
  `shell_body` on the lid, open at the bottom, found the bottom face — the
  step that stopped run 2 with "no flat 'bottom' face". Fusion then failed the
  shell itself, *"Shell2 / Compute Failed // ASM_RBI_INTERNAL"*, because the
  plan shelled a 2 mm plate with a 2 mm wall, which leaves no cavity at all.
  Run 2's plans carried the same `lid_thickness 2`, `wall 2` pair. `shell_body`
  now refuses that before Fusion is asked, naming the body's size, with
  0.01 mm of slack: the stub's 2 mm plate read 2.000000000000002 mm, and a bare
  `>=` let it through. 3 mutations fail. The builder, on the older template,
  re-sent the identical shell and got the same opaque error back.
- **`rod` built live inside a pipeline run for the first time**, twice —
  'PinClear' along X, *"volume 952.7 of 952.7 mm3"*, and then the pin — and
  the first live `combine` with `result_name` cut the clearance out of the base
  as 'BaseWithHole'.
- **`combine` refused the plan's geometry error in its own words.** The pin's
  tunnel sat at z = 47, below a lid starting at z = 49, and the batched cut
  into the lid came back *"the cut removed nothing: 'LidOuter' weighs 10752.0
  mm3, unchanged. 'PinClear' does not overlap it"*. The batch stopped at that
  element and kept the rod before it. That is the outcome guard earning its
  place: a cut that removes nothing is this catalog's most expensive shape,
  and here it was named on the spot rather than three steps later.

**How it ended.** The builder went back to the impossible shell, and the stall
guard stopped the build after 16 steps (15 scripts, 7 failures) on *"the same
error came back 4 times"*. The inspector then reported 7 issues: no finishing,
the lid "TOP SEALED", `disjoint_lumps = 4`, no flat base under the two rods, no
joint in the timeline, and the built width at 126 mm against 84 declared. Every
one is true, and every one is downstream of a lid shell that cannot exist.
Cost, from `summary.txt`: 25 calls, 675,347 tokens, 1060.0 s of model time,
ended cancelled at geometry. The planner averaged **58.8 s a call**, against
run 1's 496 on the same brief — the free tier's spread, not a property of
anything here, and exactly the 24x this file warns against reading into.

**Across the three runs, none built a working hinged box, and the reason moved
each time.** Run 1 stopped on a chamfer, after a union and a fillet had already
broken the part silently. Run 2 stopped on a face the catalog could not find.
Run 3 stopped on a shell that cannot exist. Each of those is now either fixed
in the catalog (the face, the shell) or reported before the build (the union
into one body, the filing and joint order). What is not fixed is the planner's
hinge: it had the knowledge, did not use it, and the gate's rejections walked it
further away each round.

### EXECUTED AGAINST REAL FUSION — 2704.1.53, 2026-09-10, the shell guard

Run 3's own failure, reproduced in a scratch document and closed unsaved:

| plate at z = 38 | shelled open at the bottom, wall 2 | result |
|---|---|---|
| 60 × 60 × 6 | builds | 21600.0 → 9056.0 mm³, 1 body — the bottom face found, the shell sound |
| 60 × 60 × 2 | **refused by the template** | *"a 2.0 mm wall leaves no cavity in 'Plate': it is 60.0 x 60.0 x 2.0 mm ... resending this cannot succeed"* |

The second is the call that came back from Fusion as *"Shell2 / Compute Failed //
ASM_RBI_INTERNAL"* in run 3, four times over. Then `python fusion_selftest.py`
on every template in its final state: 250 PASS lines, and the only failures
are the 2 checks `pattern_rectangular` has always failed on this installation.
The lid plate, the hinge, the renamed-then-shelled vessel and the Case group
all pass, so the guard refuses nothing a real group asks for.

## Fifteen hinge plans, none right — the hinge became an action

PR #172 left one thing unsolved and said so: across its three hinged-box runs
the planner had the knuckle knowledge in its prompt — a knuckle is a boss round
the pin at OD = 2 × its bore, 0.35 per side on the pin, 3 : 2 alternating — and
still drew the hinge wrong every time, a different way each time. It declined
to add a detector, because a check keyed to either failure's words would be the
vocabulary guess this file has reverted before. The question it left was which
of two problems this is: the planner not UNDERSTANDING the rule, or composing a
correct knuckle from primitives being unreliable however well it is understood.
Two more live runs were made to tell them apart, on the unchanged code of
`c960656`, same configuration (`nvidia/nemotron-3-super-120b-a12b` +no_think):

- **Run A, `20260910_192750`** — the same brief, *"Design a small hinged box
  with a lid that opens."*, answered as run 1 was: 80 × 60 × 45 outside,
  jewellery, 3D printed.
- **Run B, `20260910_195431`** — a variant, *"Design a hinged pencil case, 180
  mm long, with a lid that opens on a pin hinge along its long back edge."*, to
  see whether a different span, a different object and a brief that NAMES the
  pin hinge moves the failure.

### Every attempt, laid out against the six facts a pin hinge needs

A working printed pin hinge needs six things right at once: (1) knuckle OD =
2 × bore; (2) bore = pin + 2 × 0.35, cut ALONG the hinge axis; (3) knuckles
alternating between the parts with a running gap, never overlapping; (4) the
axis outside the back faces at the lid line, so neither part's knuckles hit the
other part; (5) each knuckle fused to its own part; (6) a pin, free in the
bores. Across all five runs:

| run / plan | what the hinge was | facts right |
|---|---|---|
| `130331` p1 | a revolute `[joint]` and nothing else | 0 |
| `130331` p2, p3 | a 0.8 mm living-hinge web fusing lid to box | 0 |
| `151335` p1 | Ø4.7 (the BORE) solid rods, patterned into phantom bodies | 1 |
| `151335` p2 | Ø4.7 solid rods, body and lid knuckles overlapping 5 mm, axis on the back face | 1 |
| `151335` p3 | "knuckle_od 4.7 = pin + 2c", bored at Ø4 with `[hole]` — which drills along Z, across it | 1 |
| `181603` p1 | knuckles run along Y under a pin along X, pin "inserted" by `combine` | 0 |
| `181603` p2, p3 | no knuckles: a Ø4 pin tunnelled through a 2 mm wall, below the lid | 0 |
| **A** p1 | a revolute `[joint]`; the spec's five Ø4 hinge "holes" became decorative holes through the FRONT face | 0 |
| **A** p2, p3 | solid Ø4 pegs (the PIN's size) along −Y into Ø4 sockets, no pin, no clearance | 0 |
| **B** p1 | two Z-bosses at the case's ends, drilled along Z, under an X-axis joint, no pin | 1 |
| **B** p2, p3 | the same bosses, OD 6 = 2 × the PIN; a `[rod]` bore at mid-height that never reaches the lid | 1 |

**Fifteen plans, zero hinges.** And the failures do not cluster. The knuckle
came out at the bore's diameter, at the pin's, and at twice the pin's; the bore
was missing, drilled across the axis, too tight and at the wrong height; the
axis was buried in a wall, on the front edge, at mid-height and along the wrong
direction. No two runs shared a failure set.

**It is not comprehension, and the evidence for that is specific.**
`PROCESS_RULES`' hinge paragraph was in the planner's prompt on every run from
`181603` on, and run B's planner *applied* it — its parameter reads *"Outer
diameter of each hinge boss: 2×hinge_pin_dia per printed-part boss rule"*. It
had the rule and the numbers, and then applied the boss rule to the pin instead
of the bore, stood the bosses up along Z under an X-axis joint, and bored them
at a height the lid never reaches. Knowing the rule did not help it compose the
thing. Composing it means about six coupled numbers spread over ten to thirty
steps (five knuckle positions, two diameters, an axis point, a leaf per knuckle,
a bore, a pin), with the axis direction threaded through every one. That is the
composition-reliability case, and it is the case this catalog was built for:
`flute_band`, `groove`, `pin_socket` and `rod` each exist because "tell the
planner how in prose" kept failing on arithmetic spread across steps.

**And the gate cannot be the backstop, because its reviewer composes it wrong
too.** Run A's first rejection told the planner to *"model five cylinders of
diameter hinge_pin_diameter_mm (4 mm) on the lid and corresponding sockets on
the base"*, and the next plan did exactly that. Its last one asked for a 4.2 mm
socket, 0.1 per side on the DIAMETER, where `ASSEMBLY_FIT` gives 0.35 per side
for a hinge pin. Run B's first rejection correctly spotted the axis mismatch,
then prescribed the bore at *"Z = case_height/2 + lid_thickness/2 (≈16 mm)"*,
the case's mid-height rather than the lid line, and the plan took that too.
`DESIGN_REVIEW_RUBRIC` carries `ASSEMBLY_FIT` but not `PROCESS_RULES`, so the
stage prescribing hinge geometry had never been shown how a hinge is made.

`check_plan` returned **zero** findings on run A's first plan and on its third,
the one that was built.

### The fix: `hinge`, the thirty-fifth action

One step, `[hinge]`, takes the two FINISHED bodies and builds the whole thing.
It reads both bounding boxes, puts the hinge line at the base's top, and stands
the axis **outside** the chosen side by a knuckle radius plus the running gap.
It sizes every knuckle as a boss at **twice its bore** round a bore of **pin +
2 × clearance** (0.35 by default, `ASSEMBLY_FIT`'s free fit). It alternates the
knuckles with the base taking both ends, joins each one to its own part with a
leaf sunk half a wall into that part's face, cuts one bore through all of them,
and adds the pin as its own body. Then it prints the axis point and direction
for the `[joint]` that follows filing. The planner states four things: the two
body names, which side, and the pin diameter.

Seven outcome guards, each built on a failure that has actually happened:

- **The lid must stand ON the base.** Run A's plans extruded the lid from z = 0,
  inside the box it was meant to close. There is no hinge line on that geometry,
  so it is refused, naming both z ranges and the fix (`base_z_mm`).
- **Both parts flush on the hinge side**, or there is no shared edge to hinge on.
- **Each knuckle must FUSE**: the body count holds, and the volume gained must
  sit inside the band a knuckle plus its leaf can add. The band is computed from
  the circle, the leaf rectangle and the quarter-disc they share, less the
  embed. A knuckle that landed somewhere else adds the wrong amount.
- **Each part gains exactly one hole through it per knuckle** once the bore is
  cut. This one guards the defect the record is full of: a knuckle that is a
  solid peg (run A), or a bore that missed the axis (run B), leaves the part's
  genus unchanged. Nothing else measures it.
- **The bore severs nothing**, and is scoped to the two parts only.
- **The pin is exactly one new body** of Ø pin × span, carrying the name asked
  for. A pin that fused to anything, or that Fusion renamed, is refused.
- **Knuckle count odd, ≥ 3, each at least as long as the pin is thick; the
  span no longer than the shared edge.**

Every sketch plane and extrude direction is **measured**, not assumed, with
`rod`'s idiom (live-verified): the offset plane is rebuilt on the side that holds
the axis point, and +axis is read off `modelToSketchSpace`.

**Pinned against an independent stub**, the idiom `rod` and `groove` use: the
stub measures each knuckle's cross-section by SAMPLING a grid, treats the part
as solid across its bounding box, and adds a hole to a part only where its bore
actually pierces one of that part's knuckles. So the checks read where material
LANDS, not what the template printed.

**One trap, and it was live.** The stub first gave its bodies `faces` as a plain
list, so `.count` was a bound method. `GENUS_FN`'s arithmetic raised inside its
own `try`, it answered `None`, and the template's hole-count guard **skipped
itself**. The genus assertion still passed, because it read the stub's own
counter. The "bore missed the knuckles" case was the only one that failed, and
that is how it was found. The stub's faces are a counted collection now, and
deleting the guard fails the suite.

**14 of 14 mutations fail `tests/test_actions.py` / `tests/test_design_checks.py`**:
knuckle at the bore, no clearance, axis on the face, hole-count guard deleted,
bore unscoped, lid taking the ends, fuse guard deleted, lid-on-base guard
deleted, volume band deleted, no running gap, and the three `_pivot_findings`
mutations below. One more covers the rubric routing.

### The knowledge routes to it, and the gate's rubric learns it too

`PROCESS_RULES`' hinge paragraph ends by naming `[hinge]` and saying why:
composed by hand, a hinge has come out wrong every logged time, differently each
time. `rod`'s note routes a whole hinge to `[hinge]`, and so does `joint`'s,
which already said a joint builds no material. `ASSEMBLY_FIT` now says a pin
hinge is ONE `[hinge]` step, and that its knuckles are **never pegs at the pin's
own size pushed into sockets**. That line is aimed at the reviewer:
`ASSEMBLY_FIT` is in `DESIGN_REVIEW_RUBRIC`, and the reviewer is the stage that
prescribed the pegs. `pipeline._TOPICS` keeps the attachment, assembly and
cutting sections for a plan that marks it, and `test_contracts`' tag containment
holds that.

### `_pivot_findings`: a revolute joint over nothing

The one shape a marker CAN see. A step marked `[joint]` that names the catalog's
own enum value `revolute`, in a plan where no marked step runs `[hinge]`, `[rod]`
or `[pin_socket]`, has nothing to turn on, and its lid prints loose. **Markers
only, never vocabulary.** What silences it is a marked pivot-building step, not
the words "knuckle" or "pin", which run A's plans used freely about pegs that
could not turn.

**Replayed over all 95 logged plans: it fires on 4**, run A's three and run B's
first. Each one builds nothing for the joint to turn on. It is silent on the
other 11 hinge plans, which use `[rod]` or `[pin_socket]` and are wrong in ways
no marker can see. That is the argument for the action, stated as a limit of the
check. **ADVISORY**, because not one plan in the record builds a CORRECT hinge,
so its false-positive rate on a correct plan has never been measured.

### Two contracts moved, on purpose

A 35th action adds a line to the builder's index, and the index is never
trimmed, so `test_actions`' marked-plan bound went 54,000 → 55,000 with the
reason in the comment. The action's purpose line was cut to 76 characters
first, and the sheet was still 61 over. The prompt-size table above is
re-measured at 68,488 / 94,302 / 73,982 and 49.3%. The fully-marked figure had
drifted past its 5% pin, and part of that drift predates this change.

### EXECUTED AGAINST REAL FUSION — 2704.1.53, 2026-09-10

With the add-in installed from this checkout and Stopped/Run in Fusion,
`python fusion_selftest.py` passes every group except the 2 checks
`pattern_rectangular` has always failed on this installation. The new group,
*"a hinged box: a lid on a shelled base, knuckles, bore and pin, jointed"*,
passes on its first live run: `hinge built`, then the pin as the 1 loose body,
2 parts, 1 joint and 2 bodies inside the parts. The joint is stated at the axis
the action computes, (0, −35.1, 45) along X, and passes its own
neither-part-moved check.

Counts are not geometry, so the same box was built again in a scratch document
and measured:

| | result |
|---|---|
| the action's own lines | `5 knuckles (3 on 'Box', 2 on 'Lid'), 12.48 mm long, OD 9.40 round a Ø4.70 bore; pin 'HingePin' Ø4.0 x 64.00 mm` and `HINGE AXIS along x through (0.00, -35.10, 45.00)` |
| holes through each part (`through_holes`) | Box **3**, Lid **2**, HingePin 0 |
| shared volume (temporary B-rep booleans) | Box∩Lid **0.0000**, Box∩Pin **0.0000**, Lid∩Pin **0.0000** mm³ |
| swing, filed and jointed, min_y side | +45°, +90°, +110°: lid rises to z 94 / 110 / 108 and shares **0.000** mm³ with the box; **−45° drives it 1,396 mm³ into the box** |

**Which way is open depends on the side, and every logged plan bounded its
hinge 0..90 by habit.** Swinging all four sides live, with the base as the
joint's first part: min_y and max_x open at POSITIVE angles, max_y and min_x
at NEGATIVE ones. At ±90°, the lid tops read 110.1 / 49.7 (min_y), 49.7 /
110.1 (max_y), 49.7 / 130.1 (min_x) and 130.1 / 49.7 (max_x), with 0.00 mm³
shared on every opening side. That is the right-hand rule about +axis, and
the action now prints it: *"THE LID OPENS at NEGATIVE angles ... bound it with
[joint_limit] -110 to 0 degrees"*. On two of the four sides, a plan bounding
0..90 would have given a lid that can only swing into its own box. Pinned per
side in `test_actions`, and flipping the rule fails the suite.

### Run C, `20260910_204238` — the same brief on the fixed code, and it still did not build a hinge

On `e1bd463` (the action, the routing and `_pivot_findings`, but not yet the
requirementsAgent change below). Round by round:

- **The spec broke the hinge up again.** requirementsAgent did not pause. It
  chose 60 × 40 × 30 and listed the hinge as two bosses, OD 6 = 2 × the Ø3
  PIN, plus two Ø3 holes. `PROCESS_RULES`' new routing sentence was in its
  prompt and did nothing, because requirementsAgent has no catalog to route to.
- **Plan 1 built exactly those features**: vertical `[revolve_profile]` bosses
  and `[hole]`s along Z, a lid lifted with an invented `[translate]`, and a
  revolute `[joint]` over nothing. `check_plan` blocked the invented action and
  gave the new D5 note, naming `[hinge]`. The reviewer asked for "a
  [pin_socket] or [hinge] step" — the first time a reviewer in the record has
  asked for the right geometry, because `ASSEMBLY_FIT` now tells it.
- **Plan 2 adopted `[hinge]`** between the shelled body and the lid, the first
  plan in the record to do so. It also kept the spec's bosses and holes, still
  extruded the lid from z = 0 (which the action refuses by name), and filleted
  after filing.
- **Plan 3 dropped `[hinge]` again.** The gate's second round asked only about
  the lid's position and the fillet order, so the planner rewrote around those
  and lost the one step nobody was defending. The D5 note had been satisfied
  by plan 2, so round 3 carried no finding about it. The revision cap was
  reached and plan 3 was built.
- **The builder never called `[hinge]`.** It built the spec's bosses by hand,
  failed the invented lid move (`RuntimeError: 3 : invalid transform`), and
  died on the pipeline's 90-second IPC timeout during an all-edges fillet on a
  six-body design. That is the second of the three builds here to die that way
  (run A's was a hand-written knuckle script that took Fusion 5 m 44 s).

What run C shows about the fix: the action works whenever it is called, and
the gate note does get it called. But an advisory note does not survive a
replan that drops the step it asked for, and the spec's decomposition keeps
pulling the plan back to bosses and holes. **The hinge has still not been
built end to end by a pipeline run.**

### requirementsAgent lists a hinge as ONE feature

Three specs in three runs broke the hinge into parts before the planner saw it:
run A's five Ø4 `hole`s at mid-height, run B's bosses at OD = 2 × the pin at
the case's ends, and run C's bosses and holes. In run C the planner built those
features even alongside `[hinge]`. The features contract now says a hinge is
one feature, `{"type": "hinge", "edge": "back", "pin_dia_mm": 4}`, and gives
the reason: the planner builds exactly what the spec lists.
`test_knowledge_consistency` pins the sentence, and drives
`_dropped_requirement_findings` both ways on that shape — a `[hinge]` step
satisfies it, a plan with no hinge is still told it dropped it — so the new
feature form is enforced rather than merely allowed. Removing the rule fails
the suite. **It had not been through a live run when it landed** — it came
after run C had loaded its prompts. **SUPERSEDED: it has now, twice, and it
held** — see **The requirements change, tested live** below.

### What was NOT fixed

- **The hinge is not yet proven end to end in a pipeline run.** The action is
  proven live in isolation (above). The pipeline's planner used it once in
  three plans, then lost it on a replan.
- **`_pivot_findings` stays advisory,** though it now has six firings across
  three runs, every one true, and silence on the one plan that used `[hinge]`.
  Blocking would not have changed run C: the reviewer rejected every round
  anyway, and at the revision cap a blocking finding reaches the builder the
  same way a note does. What would change it is a replan being unable to lose
  a step the previous round needed, which is a different mechanism from a tier.
- **The design reviewer invents actions.** Run C's gate asked for
  `[translate]` twice and `[cylinder]` once. None exists, and the planner
  followed with `[manual]`. `DESIGN_REVIEW_RUBRIC` carries no catalog view.
  One run; worth fixing once a second shows it.
- **Two of three builds died on the 90-second IPC timeout** while Fusion
  computed a single script (a hand-written knuckle; an all-edges fillet on six
  bodies). Both times Fusion was on another macOS Space. Whether that
  matters (App Nap) or the scripts were simply slow is not established.
- **No check can see a COMPOSED hinge that is wrong.** Plans that still
  hand-build a hinge from `[rod]`s get no finding. The hope is that they stop
  doing it; nothing enforces that.

### The requirements change, tested live — 2026-09-11

PR #173's change to `requirementsAgent` had never run against the real model:
it landed after run C had loaded its prompts. Two live runs on `bfabc83`
(`main`, with PR #174's throttling and `messageBox` fixes merged), the same
typed brief, the same configuration (`nvidia/nemotron-3-super-120b-a12b` +no_think):

- **Run 1, `20260911_101623`** — *"Design a small hinged box with a lid that
  opens."* `requirementsAgent` paused for internal dimensions and was answered
  *"80 x 60 x 45 mm on the outside. It holds earrings and small jewellery, and
  it will be 3D printed."*
- **Run 2, `20260911_131053`** — the same brief typed, run with `caffeinate -i`.
  The orchestrator's triage REWORDED it before any stage saw it: the ledger and
  `summary.txt` carry *"Design a small hinged box consisting of a base and a lid
  attached via a hinge, allowing the lid to open and close."* Run C's brief was
  reworded the same way (*"... a lid that is attached via a hinge ..."*); run
  1's was not. `requirementsAgent` did not pause: it chose 60 × 40 × 30 mm
  itself, the size run C chose.

**The spec held, every time it was asked.** Across the six hinge runs before
the change, not one spec listed the hinge as a hinge:

| run | what the spec listed for the hinge |
|---|---|
| `130331` | nothing at all (`features: []`) |
| `151335` | `hinge_knuckle` ×3 and a `hinge_pin` |
| `181603` | a `hinge_pin` only |
| `192750` | a Ø4 `hole` |
| `195431` | two `boss`es and two Ø3 `hole`s |
| `204238` | a `boss` and a Ø3 `hole` |

After it:

| run | what the spec listed for the hinge |
|---|---|
| run 1 | `{"type": "hinge", "edge": "back", "pin_dia_mm": 4}` and nothing else hinge-shaped |
| run 2 | `{"type": "hinge", "edge": "back", "pin_dia_mm": 4}`, with the assumption *"No internal bosses or mounting features required beyond the hinge"* |
| 4 sampled specs, no Fusion | one `hinge` feature each (pin 4, 4, 3, 4) |

The samples are supplementary, not a substitute for the runs: the exact prompt
`stage_requirements` sends for this brief, rebuilt from the real
`_instructions`, `_hr` and `_qa_block` (the brief triggers no research, so the
research block is empty), called through `pipeline.get_agent_decision`.
Three first-turn samples returned one spec and two pauses for dimensions;
three second-turn samples, given run 1's own question and answer, returned
three specs. **0 of 6 before, 6 of 6 after** (run 1, run 2, and the four
specs the sampler drew).

Run 2 against run C is the closest thing to a controlled comparison in the
record: the same typed brief, reworded the same way by the orchestrator, the
same configuration, the same 60 × 40 × 30 chosen without a pause — and run C, on the prompt before the change, listed two `boss`es at
OD 6 = 2 × the Ø3 PIN plus two Ø3 `hole`s, where run 2 lists one hinge.

**One caveat, and it cuts against the result rather than for it.** Most of
those specs are the rule's worked example verbatim — `"edge": "back"`,
`"pin_dia_mm": 4`. This is the transcription pattern this file records for
`EXAMPLE_PLAN`. Here it is harmless, because the example is also a correct
answer for this brief; one sample chose a 3 mm pin, so it is not purely a
copy. A brief whose hinge belongs on a different edge would show which it is.

### Downstream of a correct spec

**Run 1's planner adopted `[hinge]` on its first plan and kept it through
both replans**, which run C did not: the gate's three rejections were all
about a front lip-and-groove (twice that the lip and groove did not meet, once
its clearance) and a chamfer written as "45 mm × 45°", and none of them
touched the hinge. `check_plan` returned one advisory on plan 1 (an unmarked
step) and nothing on plans 2 and 3. So the thing PR #173's own run C flagged —
a replan dropping `[hinge]` once nobody defends it — did not recur in either
run.

**Run 2 kept `[hinge]` through all three plans too, and its gate walked the
order wrong before the arithmetic walked it back.**

- **Plan 1** (11 steps) put `[hinge]` at step 9 and bounded it with
  `[joint_limit]` 0–110°, but filed no part; `check_plan`'s one advisory said
  so.
- **The reviewer's fix was the wrong order**: *"add [make_component] for Base
  and Lid after they are created, then perform [hinge], then [joint_limit]"*.
  `[hinge]` fetches both bodies with `root.bRepBodies.itemByName` and refuses a
  filed one by name, so that order cannot run.
- **Plan 2** (13 steps) did exactly what it was told — `[make_component]` at
  steps 4 and 10, `[hinge]` at 11 — and `_filing_order_findings` reported both
  hinge bodies and the fillet after them as unreachable, advisory. Its fifth
  finding, on step 8's `[cut_pocket]`, is a false positive: that step works on
  'LipBlank', still in the root, but names it without quotes, so the check
  sees no root body in it. Recorded, not changed.
- **The reviewer then caught the order** (those findings reach it) and asked
  for `[unfile_component]` round the hinge. **Plan 3** (14 steps, built at the
  revision cap) ignored that and simply reordered: bodies, `[hinge]` at step 9,
  fillet, `[make_component]` ×2, `[joint]`, `[joint_limit]` — the knowledge's
  own MODELING ORDER. `check_plan` returned nothing on it.

So on a spec that names the hinge, both runs' planners reached for `[hinge]`
on the first plan and neither lost it. What still went wrong upstream of the
build is the lid's height (below), and in run 2 a reviewer prescribing an
order the arithmetic then had to reject.

Four planner-level defects the arithmetic did not see in run 1, recorded and
not fixed:

- **The lid is extruded at z = 0, inside the box, and "positioned" by a prose
  step** (`[manual]` on the replans). `extrude_rectangle` has `base_z_mm` for
  this and `[hinge]` refuses a lid that does not stand on the base. Run C's
  plans had the same defect, and so did all three of run 2's.
- **`[groove]` — a ring turned about Z — was used to cut a lip on a flat front
  face** (plans 1 and 2).
- **Plan 3 asked for a shell "keeping all faces"**, a sealed box, which
  `shell_body`'s `open_face` (`top` | `bottom`) cannot express.
- **No run 1 plan filed a part or stated a joint.** `[hinge]` builds the
  knuckles, bore and pin, but the lid still has to be filed and jointed to
  open. Run 2's plan 3 did both, after the hinge.

### What the build met, none of it the hinge

**Run 1 never reached its `[hinge]` step.** The builder spent 43 steps (41
scripts, 12 failures; 27 of its 43 decisions were hand-written scripts) on
plan steps 2–7: a hollow box, a lid, and a front lip. The clock reserve then
stopped the build at 1:03:54 of build time ("3 min of the run budget is
left, and reviewing this part needs about 3 min"), so `analysisAgent` ran —
the second time this project's record shows it reached — and failed the part
on D1 (no fillet or chamfer in its 13-entry timeline). I answered the
end-of-build prompt with `abort`; the ledger reads `ended: cancelled`,
`reached` 4, 54 calls, 1.79 M tokens, 5241 s working. By then the lid did sit
on the box (z 45–47, flush), which is the precondition `[hinge]` checks — it
was three plan steps away.

**Run 2 never reached its `[hinge]` step either, and stopped two steps short
of it.** Its builder did what run 1's could not: plan 3 still extruded the
lid plate from z = 0, and the builder put it on the base anyway with
`extrude_rectangle`'s `base_z_mm` (z 30–32 on a base of 0–30), so `[hinge]`'s
precondition held five steps early. It then stalled on plan step 7, the lid's
lip: `[cut_pocket]` was asked for a pocket as deep as 'LipBlank' is thick,
which is a through cut, and refused it three times (*"the pocket opened 1 new
hole(s) through 'LipBlank' (0 -> 1)"*) — the genus guard doing its job on a
wrong operation choice. Between those, `check_script` stopped the builder's
hand-written lip script three times for the same misspelling
(`lip_lip_depth` for `lid_lip_depth`). Five failed scripts in a row ended the
build at 27:44 as `stalled`; `analysisAgent` ran and failed the part with 7
issues; I answered `abort`. Ledger: `ended: cancelled`, 16 steps, 15 scripts,
9 failures, 26 calls, 728 k tokens, 2098 s working. Across both runs' 59
builder decisions, **no catalog `[hinge]` call and no hand-written hinge** —
so the action itself is still proven only by `fusion_selftest.py`.


- **The hand-written scripts put millimetres into `adsk.core.Point3D.create`,
  which takes centimetres.** Step 4 built the lid 800 × 600 × 2 mm and printed
  *"LidBlank created: 80.0 x 60.0 x 2.0 mm"*; the hollowing scripts built their
  cutter at 760 × 560 × 410 mm. `llm.check_script` returns nothing on either:
  the value reaches the call through a variable computed as `.value * 10.0`,
  which no existing check follows. **Fixed in PR #175**, which cites this run —
  see **And the reverse: the builder converted correctly, then handed Fusion
  the millimetres** further down. The sibling
  route IS covered, and fired live: step 37 read `box_height`'s `.value`
  (4.5, centimetres) into `mm()`, which would have moved the lid 4.5 mm
  instead of 45, and `_parameter_value_into_helper` rejected it before
  Fusion saw it — a true positive on a real run.
- **`except: ... print(...)` without a re-raise reported failures as
  successes.** Step 5's lid move printed *"Failed: in method
  'MoveFeatures_createInput' ..."* and was recorded `success`; so was a later
  combine. Combined with deleting and rebuilding bodies (a shorter timeline
  reads as progress), that loop is invisible to every guard in
  `_stall_reason`.
- **Twice a single body went where Fusion wants an `ObjectCollection`**
  (`CombineFeatures.createInput`, `MoveFeatures.createInput`), and the builder
  guessed at members that do not exist (`setStartExtent`, `ExtentOffsets`,
  `ExtentStartDefinitions`).
- **PR #174's dialog guard fired live:** step 3's `except` called
  `ui.messageBox`, and stdout carries `[messageBox not shown: nobody watches
  Fusion during a run]` instead of a frozen bridge.

**The run was frozen twice by the laptop lid, not by the bridge.** `pmset -g
log` shows `Clamshell Sleep` from 10:28:57 to 11:12:10 and again from 11:58:12
(28 s after step 31) to 12:46:51, on battery. The pipeline sat at 0.1% CPU on a
dead socket to the gateway and resumed on its own after the wake. The budget
meter uses `time.monotonic()`, which stops during sleep on macOS, so the run
did not blow its budget; it just waited. `caffeinate -i` covers idle sleep and
not a closed lid.

## The planner's three repeating mistakes were three things it was never shown — 2026-09-11

Both runs above adopted `[hinge]` and kept it, and neither build got to it.
What stopped them was the planner making the same few mistakes before the
hinge step. Read against the text the planner actually receives, none of the
three is a composition failure of the kind **Fifteen hinge plans** records,
where the knowledge was in the prompt and the model could not put it together.
**Each is something the planner was never told, or was told wrongly.** That
changes the fix: this is knowledge and catalog text first, with a check behind
it, not a new action.

### 1. The lid at z=0: the planner cannot see slots, so it could not see `base_z_mm`

`planner_view()` shows each action's purpose and `planner_note`, **never its
slots**, by design (see **The action catalog**). `extrude_rectangle` has had
`base_z_mm` since PR #172. Its note never mentioned it, and neither did
`revolve_profile`'s, `extrude_outline`'s or `extrude_ellipse`'s. The only place
the planner met the idea was one clause in `hinge`'s note ("its base_z at the
base's top"), which is in a step that comes *after* the lid is made and names no
action. So the planner built every lid from the origin and wrote a separate
step to put it on the base, a step no action performs.

**It is not only hinge plans.** Replayed over all 104 logged plans, **19 steps
in 14 plans across 6 runs** make a body and then move it: a lid inside a bottle
(`20260819_185559`, `20260820_170655`), a neck under its body, a juicer cup
under its base (`20260905_205055`), and every hinged-box run. The builder then
has to hand-write a `moveFeatures` call, and the record shows what that costs:
`20260819_185559` spent five scripts on one move; `20260911_101623` six, two of
them printing "Failed" and recorded as successes; `20260910_204238`'s died on
`invalid transform`.

- **`planner_view()` prints `fusion_actions.STANDS_AT_LINE` under every
  body-maker with a `base_z_mm` slot**, derived from the slot so a body-maker
  that gains one later is covered. `designPlannerAgent` gains a paragraph,
  NOTHING HERE MOVES A BODY AFTER IT IS MADE, with the form a maker step should
  take ("... standing from z=45 -> solid 'Lid'").
- **`_move_step_findings`** is the backstop: a move verb followed by a quoted
  body name. The verb has to be followed by the NAME. That is what keeps it
  silent on "holes positioned 15 mm from the corner" and on "[rod] ... Position
  its centreline". The record uses "positioned" in that sense constantly.
  **ADVISORY:** a move is expensive, not impossible. The builder can write one,
  and eventually has. Replay: fires on exactly the 19 move steps, every one
  checked by hand, and on none of the other 90 plans.

### 2a. `[groove]` on a box: its own note offered it for a box lid

`groove` turns a ring about the Z axis at the body's diameter. Its note opened
with *"The lip-and-groove joint that makes a lid self-locate"* and never said
the body had to be round. `SIGNATURE_MOVES` then offered "a lip-and-groove
joint" to the **Enclosure** family, which is a box. `20260911_101623`'s first
two plans did what they were told: a `[groove]` cut into "the front face
(Y = 0) of 'Box'" and a raised one on the lid. This is the defect class
**A vase came out a lens** records for `revolve_curved_profile` and `loft`: a
note that promises more than its template builds.

- The note now leads with A RING TURNED ABOUT THE Z AXIS, says it is only ever
  right on a round body, and names what a rectangular box needs instead: an
  `[extrude_rectangle]` lip standing down from the lid, inset by the clearance,
  joined with `[combine]`. `ASSEMBLY_FIT`'s lip-and-groove line says the same,
  and the Enclosure move is now "an inset lip 1.5 deep standing down from the
  lid". `test_knowledge_consistency`'s phrase-to-action table maps it to
  `extrude_rectangle`.
- **`_ring_on_square_findings`, BLOCKING.** It covers a `_ring_actions()` step
  (derived: every action taking the body's surface DIAMETER, which today is
  `groove`, `flute_band`, `radial_ribs` and `perforate_surface`) on a body whose
  lineage traces to `extrude_rectangle`, `extrude_outline` or
  `extrude_ellipse`. Lineage runs through a step that PRODUCES a new name from
  square inputs only ("Shell 'BoxBase' → solid 'Box'"). A mixed or unknown
  lineage is not square, and neither is a maker step that quotes a neighbour
  without stating a result, so every doubt makes the check quieter.
  `extrude_polygon` is deliberately not square: a twelve-sided knob is round
  enough for a band. Blocking because the claim is certain: the template builds
  a ring about Z and nothing else, so the step cannot make what it says. That is
  `_action_findings`' footing. Replay: **4 findings, all in run `101623`'s
  first two plans**, silent on `20260827_133857`'s correct label band on a
  bottle and on every other plan.

### 2b. `[cut_pocket]` through the part: the note never said a pocket is blind, and the guard had a float hole

`20260911_131053`'s plans made the lid's lip as a 2 mm `LipBlank` and asked
`[cut_pocket]` to cut a 2 mm pocket in it. The intent was a rim, which is a
through cut. The note said only "for a recess, a battery bay, a lid rebate".
Three things were wrong, and one was a bug:

- **The height guard let the through cut past.** The plate stood at z 28..30,
  and read back through floating point it is (3.0 − 2.8) × 10 =
  **2.0000000000000018** mm tall. So a bare `depth >= span` judged a 2 mm
  pocket *shallower* than the plate. It cut through and was refused by the
  genus guard instead. `shell_body` already carries 0.01 mm of slack for the
  same reason, and this guard now does too. The stub test puts the plate at
  exactly 28..30, so the float is the real one.
- **Both refusals routed a rectangular through-opening to `hole`**, which is
  round, so the builder had no usable alternative. They now name the
  construction that works: the opening as its own `extrude_rectangle` body,
  removed with `combine` cut. They also say resending cannot succeed.
- The note says A POCKET IS BLIND and gives the same construction.

### 2c. And the builder sent the identical failing call three times

The "EXACT script that just failed" guard compared against
`_scripts(steps)[-1]`. In run `131053`, a preflight-rejected hand-written
script sat between each resend (steps 18, 20, 23), so the last entry was never
the identical one. The guard now compares against **the last script that
reached Fusion**. A script check_script rejected, or one this guard refused,
never ran and changed nothing, so the "nothing has changed" claim stays exact.
A heuristic-rejected script is compared against the last script that RAN,
which is never itself, so `PREFLIGHT_OVERRIDE_AFTER` stays reachable. A script
that failed before a later success is still sent: the design has moved since.
`test_pipeline_flow` drives the real `run_builder` through that exact
interleaving.

### 2d. `[cut_pocket]` reaches only the top, and its note never said so

Replaying the record for 2b turned up the bigger half of it. **Of the 35
`[cut_pocket]` steps in the logged record (30 plans), 23 asked for something the
action cannot make.** It sketches a rectangle on a plane below the body's top and cuts
UP through that top, so it opens only into the top face. The steps asked for
the base face (every recessed-foot mug from 20260820 to 20260826), the bottom
face of a lid, a front face, the outer surface of a mug, and a dozen asked for
a circle. The note invited it: *"For a recess, a battery bay, a lid rebate"*,
and a lid rebate is on a lid's underside. Most of those plans predate
`face_pocket` (2026-08-29) and had no other action to name. Five steps in four
runs came after it and did not pick it: `20260910_151335`, `20260910_181603`,
`20260910_192750` twice, and `20260911_143823`'s first plan.

- The note leads with CUTS A RECTANGLE DOWN INTO THE TOP FACE, and nowhere else,
  and sends the underside, a side, an end or a round pocket to `[face_pocket]`.
  "Lid rebate" is gone. `face_pocket`'s note and its through-refusal gain the
  same BLIND clause and the same routing for an opening that goes through.
- **`_pocket_reach_findings`, BLOCKING:** a marked `[cut_pocket]` step naming
  a face other than the top, or a circle. Two direct phrases only. Blocking on
  `_action_findings`' footing: the step cannot make what it says. Replay:
  **23 findings in 23 plans, every one a real wrong-face or round request**.
  It is silent on the two genuine top-face pockets in the record
  (`20260911_101623`, `20260911_131053`). It misses side slots stated only by
  coordinates, on purpose.
- **`_through_pocket_findings`, ADVISORY:** a `[cut_pocket]`, or a
  `[face_pocket]` on the top or the underside, whose depth reaches the thickness
  of the block a marked extrude made under that name. Both are read off the
  plan's own words and resolved through its parameter table with
  `_eval_coord`. The depth is "depth X", else the third of "A × B × C"; the
  height is the maker's own triple, else "extrude upward X". **Only a chain of
  three counts:** run `131053`'s maker says "length × width × lid_lip_depth ...
  offset downward by wall", and reading the lone "by wall" as the height calls a
  1.5 mm block 2 mm thick and passes the plan. A `[combine]` touching the block
  in between, an unresolvable name, or a side face keeps it silent. Replay:
  **5 findings**, run `131053`'s rim cuts in all three plans and run
  `143823`'s first plan, all real.

**Why this one is composition and 2a–2b were not.** `143823`'s first plan cut a
`finger_notch_depth_mm` = 2 pocket into a `lid_thickness_mm` = 2 lid, and it
did so with the BLIND sentence already in the prompt. The knowledge was there
and the sum was not done. So the answer is the arithmetic at the gate, not a
louder note. The same planner then moved the notch to the right face and cut
its depth to 1 on its own in the next round, which is what a finding in hand
is for.

### Run A, `20260911_143823`: the first pipeline run to build a hinge

Run on `e4472f5` with the add-in Stopped/Run on this checkout (14:37:54), same
configuration and brief as PR #176. `requirementsAgent` paused for a size and
got run `101623`'s answer word for word (80 × 60 × 45 outside, jewellery, 3D
printed). The spec listed the hinge as one feature,
`{"type": "hinge", "edge": "back", "pin_dia_mm": 4}`. This run loaded the
first commit's fixes only: the start-height line, the groove and pocket notes
and the two checks from 1–2c. The 2d checks were written during it.

**Against the three defects, plan by plan:**

| plan | lid at z=0 / move step | wrong action | files before `[hinge]` | gate |
|---|---|---|---|---|
| 1 (10 steps, all marked) | no — "positioned with its bottom face at Z = height_mm − lid_thickness_mm" | `[cut_pocket]` on the lid's **bottom face**, 2 mm deep in a 2 mm lid | **yes, on its own** — steps 6–7 file, 8 hinges | rejected: the filing order (right) and a pin clearance `[hinge]` already applies (wrong) |
| 2 (8 steps) | no | none: moved the notch to `[face_pocket]` and cut its depth to 1 | no; dropped filing entirely | rejected: the notch should be on the top face (a judgement) and its edges filleted |
| 3 (9 steps) | no | none | no | **approved, no issues** — the first approval of a hinge plan on record |

- **Defect 1 did not recur in any of the three plans**, and there was no move
  step at all. The builder then built the lid with `base_z_mm` 43 on its first
  call (z 43..45 on a base of 0..43). Before this, the builder had to work that
  out alone, when it managed at all.
- **Defect 2 recurred once, in a new form**: plan 1's `[cut_pocket]` on an
  underside, as a through-cut. The running process could not see the 2d checks.
  The planner fixed both itself in round 2, with nothing telling it to.
- **Defect 3: plan 1 filed before `[hinge]` with no reviewer prompting.** It
  had the hinge note ("before filing the parts") and MODELING ORDER step 7 in
  front of it. The reviewer caught it correctly, and so did
  `_filing_order_findings`, advisory. The planner then **complied with the
  reviewer twice** where the reviewer was wrong: it wrote a "+0.4 mm bore" into
  the `[hinge]` step, which the action ignores since it applies 0.35 per side
  itself, and it moved the notch to the top face on the reviewer's reading of
  the intent. No sign in this run of the planner pushing back on advice that
  contradicts what it was told. In this run the wrong advice happened to be
  harmless.

**The build reached `[hinge]` at step 18 and it built**, which no pipeline run
had done before. The builder ran:
- steps 1–4 as catalog actions: parameters, an 80 × 60 × 43 block, the shell
  open at the top, the lid at `base_z_mm` 43;
- the notch as a `[face_pocket]`. The first try used the plan's corner-origin
  coordinates on a body centred on the origin; the pocket's own
  cutting-air guard caught it at 50%, and the second try cut 100%;
- a hand-written rename of `BaseOuter` to `Base`, because `shell_body` keeps
  the name and the plan's later steps used `Base`;
- two fillets.

Then `[hinge]` printed, verbatim:

    hinge on the max_y side: 5 knuckles (3 on 'Base', 2 on 'Lid'), 12.48 mm long, OD 9.40 round a Ø4.70 bore; pin 'HingePin' Ø4.0 x 64.00 mm
    HINGE AXIS along x through (0.00, 35.10, 43.00) — state the [joint] revolute there, axis x
    THE LID OPENS at NEGATIVE angles (joint base first, lid second): bound it with [joint_limit] -110 to 0 degrees

The state after it reads **`through_holes` Base 3, Lid 2, HingePin 0**, the same
counts the isolated live test of **Fifteen hinge plans** measured. So the
action behaves in a real pipeline build exactly as it did alone.

**Then the build stalled on the last step, and the hinge note is why.** Plan
step 9 was "fillet all outside vertical edges of 'Lid'", after the hinge. The
builder had already done the base's fillet out of order, before the hinge, and
it held; the hinge built on the filleted base without complaint. The lid's
failed four ways:
- a script typo;
- a hand-written edge search, which looked for corner edges spanning the
  body's height. After `[hinge]` the lid's bounding box includes its knuckles
  (z 38.3..47.7 instead of 43..45), so no 2 mm corner edge matched;
- `fillet_edges` with `where: all` at R2 and then R1. Its `where` offers only
  `all`, `top` and `bottom`, so "vertical edges" was not expressible, and
  "all" now had to run round the knuckles.

Five failed scripts ended the build as `stalled` at 15:10, with the hinge
intact. **`[hinge]`'s own note had told the planner to call it "before the
finishing pass"**, which put the finishing at the one moment it is hardest. It
also contradicted MODELING ORDER, which puts finishing (6) before assembly (7).

- The note now says BREAK BOTH PARTS' EDGES FIRST, then `[hinge]`, then file.
  MODELING ORDER step 7 starts with the `[hinge]` step, and `_pivot_findings`'
  message says the same.
- `_step_findings`' D1 "finishing is not the last geometry step" note skips a
  trailing `[hinge]` the way it skips filing steps, so the new order is not
  told to move its fillet after the hinge. A hole after the fillet still earns
  the note. Its knuckles are cylinders round a bore and want no fillet.
- **Evidence for the new order is one run**: the base filleted before the hinge
  and still hinged, and the lid failed to fillet after it. What has not been
  shown live is a LID filleted before the hinge, whose top edge meets the leaf.
  The hinge's flush-side guard reads bounding boxes, which a fillet does not
  move, so it should pass. Read that as a prediction, not a measurement.

**And the run finished: `ended: completed`, `reached: finished`**, the first
hinged box in the record to do so. It left 3 bodies (base, lid, pin) in PLA.
The end-of-build prompt was answered `accept` both times. The ledger row reads
9 of 9 plan steps marked, 9 catalog actions, 14 labelled scripts, 20 scripts
with 6 failures, 34 calls, 729,751 tokens, and 2,473 s working against 176 s
waiting on the user. By agent: `geometryAgent` 16 calls at 52.5 s,
`designReviewAgent` 3 at 233.4 s, `designPlannerAgent` 3 at 130.8 s.

The materials stage ran: `materialsPlanningAgent` chose PLA, and
`materialsAgent` searched the libraries for it. It was then stopped as
"5 scripts in a row succeeded without changing the timeline". **Applying a
material adds no timeline entry**, so `_no_progress_scripts` reads a materials
build as a stall by construction. That guard gap is now FIXED — see **The
materials phase is not a stall**, under Builder reliability. The analysis after the geometry
build came back degenerate: its repair pass looped one sentence dozens of times
and called the lid "not standing" (a lid does not stand). That is
`analysisAgent`, not the planner, and it is left for the reviewer round.

### Run B, `20260911_152344`: the planner complied with a reviewer the harness had misled

Run on `d1b574c`: every fix above, including the pocket checks and the hinge
order, but before the two below. Same configuration and typed brief.
`requirementsAgent` did not pause and chose 54 × 34 × 26 mm itself, so the two
runs are not size-matched. The spec again listed the hinge as one feature.

**Plan 1 got all three defects right.** The lid starts at `Z=height_base`; there
is no groove, no `cut_pocket` and no move step; all 11 steps are marked. And it
used the order the notes now ask for: fillets (5–6), `[hinge]` (7), file (8–9),
`[joint]` (10), `[joint_limit]` (11).

**Then the gate walked it backwards, and the harness started it.** The joint
step read "along the hinge axis (as generated by the [hinge] action)", which is
the wording `hinge`'s note asks for. `_filing_order_findings` took every
bracketed id in a step as that step's action, so it read the joint as a HINGE
working on filed parts and reported it. The reviewer turned that false note into
three instructions, all wrong:
- move `[joint]` before `[make_component]`, which cannot run, because a joint
  connects components;
- fillet AFTER the hinge, the order that stalled run A;
- add 0.35 mm of clearance, which `[hinge]` already builds in.

**Plan 2 did all of it.** It jointed before filing and filleted after the hinge,
with BREAK BOTH PARTS' EDGES FIRST in its own prompt. That is the clearest
answer this investigation has to question 3: **no sign of the planner weighing
an instruction against what it was told; pure compliance, including an
instruction that makes a step impossible.**

**Plan 3 then followed the arithmetic back.** `_joint_order_findings` flagged the
joint-before-filing, and plan 3 filed before jointing again, while keeping the
fillets after the hinge. The reviewer's last round repeated the false
filing-order advice verbatim, since this run still carried the old check, and
the revision cap sent plan 3 to the builder.

Two changes came out of it, both mutation-checked:
- **`_filing_order_findings` judges a step by its FIRST marker**, which is its
  own action, never by a word in its prose. Replayed: 19 findings in the record
  become 17, the 2 removed being run B's. The 17 left are geometry steps after
  filing, all real.
- **`_finish_after_hinge_findings`, ADVISORY:** a fillet or chamfer, judged by
  first marker, on a body a `[hinge]` step has already put knuckles on. It is
  the harness's own statement of the order, and it reaches the planner on a
  replan beside whatever the reviewer says. Replayed: **34 findings in 11
  plans**, every hinge plan in the record except the one that finished first.
  Those plans followed the old note. Only run A's was ever built, and its lid
  fillet failed.

**The build reached `[hinge]` too: the second pipeline run to**, at builder
step 15, after the base, its shell and the lid at `base_z_mm` 24. The builder
hand-wrote a rename (`BaseExt` to `Base`) because `shell_body` keeps the name
the plan changed; that is the same friction as run A, and it is open.
`[hinge]` printed 5 knuckles, 10.48 mm long, OD 9.40 round a Ø4.70 bore, and a
Ø4 × 54 pin. `through_holes` read Base 3, Lid 2, pin 0, the same shape as run A
and the isolated live test.

Then the builder did something no pipeline run had done: it **filed both parts
and made the joint**. Batched `run_actions` gave `BasePart` and `LidPart` (with
the pin), then `HingeJoint`, a revolute joint about x at (0, 22.1, 24.0), the
axis `[hinge]` printed. Two defects came with it:
- **The joint limit went in as [0, 90]**, the plan's figure. `[hinge]` had
  printed that this side opens at NEGATIVE angles (−110 to 0), and the
  planner's copy of the note says two of four sides do. A lid bounded to 0..90
  on the max_y side swings only into its own box. The planner wrote the plan
  before any hinge existed. The builder had the printed sign in hand and used
  the plan's number anyway. Open: nothing compares a `[joint_limit]` to the
  sign `[hinge]` printed.
- **The builder ran the plan's filing (steps 8–11) before its fillets
  (steps 6–7)**, so the fillet then could not find 'Base' ("Base body not
  found"), which is the one-way door of **Filing a part** above, live. Four more
  attempts failed:
  - a `BRepEdge` put in a Python set;
  - `occurrence.brepBodies`, a typo for `bRepBodies`;
  - a bare-number fillet radius, which `_raw_fillet_radius` stopped before
    Fusion, a live true positive of the 10x guard;
  - Fusion's own fillet failure on the knuckled bodies.

  The build stalled with the hinge, the parts and the joint all standing, and
  no fillet anywhere.

The analysis after it came back with 8 issues. Several are wrong the way run A's
were: the lid "lacks a flat base", and the base is "lying on its side" (height
28.7, which is the knuckles). That is `analysisAgent`, left for the reviewer
round.

**Run B finished too: `ended: completed`, `reached: finished`**, 3 bodies in
ABS, after `accept` at both end-of-build prompts. The ledger row reads 11 of 11
plan steps marked, 11 catalog actions, 1 batched turn, 14 labelled scripts, 29
scripts with 9 failures, 41 calls, 858,917 tokens and 1,288 s working. Its
7,274 s "waiting on the user" is the geometry prompt left unanswered for two
hours while the session driving it was unavailable. That was the operator, not
the run, and the budget meter correctly did not charge it.

**Across both runs, against the three defects:** the lid was never built at z=0
and no plan wrote a move step (six plans). `[groove]` never appeared; a wrong
pocket appeared once (run A, plan 1) and the planner fixed it itself. The
planner's own filing-before-hinge happened once (run A, plan 1). Its compliance
with the reviewer was total in both runs, and in run B that compliance undid a
plan that had every order right. Both builds reached `[hinge]`, and both runs
finished, the first two hinged boxes in the record to do either.

One mutation of that check was **MISSED** first. It changed `named[0] ==
"hinge"` to `"hinge" in named`, and every case I had written contained a real
`[hinge]` step, so both readings agreed. The case that decides it has no hinge
step at all, only a `[joint]` that mentions one.

### 3. The reviewer's "file before hinge": not fixed here, by design

Run `131053`'s reviewer told the planner to file both parts before `[hinge]`,
which cannot run, since the action reads its bodies from the root. The planner
complied literally. That round is recorded under **Downstream of a correct
spec** above. The reviewer is next round's work. What the planner did with it
is recorded in the live runs below.

### Mutation-checked

Every mutation below fails the suite. The first 17 cover 1–2c:
- the move regex loosened;
- either new call site deleted from `check_plan`, either tier flipped;
- the ring lineage turned off or widened (`any` for `all`, a quoted neighbour
  read as made, `extrude_polygon` made square);
- the `STANDS_AT_LINE` append removed, the planner paragraph removed;
- the pocket slack removed, the repeat guard put back on the last entry;
- the groove note, the pocket note and the pocket message reverted, and the
  Enclosure move put back.

The other 12 cover 2d:
- both pocket call sites deleted, both tiers flipped;
- the wrong-face list narrowed to `bottom`, the round-shape test switched off;
- the through-cut made strict (`>` for `>=`), the side-face guard removed, a
  `[combine]` no longer clearing the block;
- the two note changes reverted;
- a non-list `parameters` iterated again, which is the crash the first
  version of the check shipped with and the malformed-input case caught.

Seven more cover what the live runs found:
- the hinge order: the D1 skip for a trailing `[hinge]`, the note's order and
  MODELING ORDER each put back;
- run B's two changes: the filing-order check reading any marker again, the
  finish-after-hinge call site deleted, its tier flipped, and its hinge test
  reading any marker. That last one was MISSED first; see Run B.

36 in all, every one caught.

**The cost is 2,682 characters on the planner prompt** (104,339 → 107,021),
which is sent once or twice a run. None of it goes on the builder sheet that is
resent every builder call.

## Stance was measured as an AREA, so the system asked for a foot ring and then reported it as a defect

Reported as the mug coming out with a raised outer rim on its underside — *"I
like it when it does this, but the system mistook it for a small bottom surface
area."* Both halves are exactly right, and the second is a mistake this file's
own knowledge set up.

**`design_knowledge` asks for that feature by name, three times over.** The
Coffee mug row wants a *"recessed base ~1.5 deep"*; the Bowl row wants a *"foot
ring Ø0.5 × body"*; and `SIGNATURE_MOVES` — the section added so every design
has to commit to one considered detail — uses *"a 2 mm deep recessed foot ring
at Ø56, so the mug sits on a rim rather than a full face and never rocks on a
wet counter"* as its **worked example of a good signature**. So the planner was
instructed to design a foot ring, the builder built one, and the only number
anyone had for stance then read it as broken.

**The cause is that `base_footprint_mm2` is an AREA, and stance is not an
area.** The add-in sums the planar faces at the body's lowest Z, which for a
recessed base is correctly just the rim. On a Ø85 mug:

| base | contact area | reads as |
|---|---|---|
| flat disc | 5675 mm² | fine |
| **4 mm foot ring** | **1018 mm²** | **18% — "small bottom surface area"** |
| cone on its apex | 0 mm² | broken |

The ring is 18% of the flat disc and is the **better** base — a rim cannot rock
the way a nominally flat face can, which is the reason the knowledge asks for
it. Judged on area alone it sits between the two and reads as the bad one.

**What separates a rim from a spike is how far apart the contact points are**,
and nothing measured that. A cone's apex spans ~0; a foot ring spans the full
width of the part. `_base_span_mm` is that span — the widest horizontal extent
of the faces the part actually rests on — exported beside the area, printed by
`format_state_for_prompt`, and named in words when it sees one: *"the part's
FULL width, so it stands on a rim or on feet rather than on a full face. A
small contact area at full span is a deliberate foot ring, NOT an unstable
base."*

Six things are load-bearing, and all five mutations of them fail the suite:

- **Nothing new blocks, and that is the finding rather than a gap.**
  `_stance_findings` blocks at a **near-zero** footprint, so it never fired on
  this mug — the misreading was a reviewer reading the state text, which is
  where the fix went. The tempting tightening is a ratio, footprint against the
  part's own cross-section, and it is exactly wrong: any ratio that catches a
  spike also catches 18% of a flat base, i.e. every good mug this system
  builds. That argument is now in `_stance_findings`' own docstring so the next
  person does not "improve" it back.
- **The pair is the discriminator, never either number alone.** A flat disc and
  a foot ring span the *same* full width, so span alone relabels every
  flat-bottomed part as a rim; a narrow hollow stem is small on area for its
  own span, so area alone excuses a genuinely tip-prone part. Both mutations
  were run and both are caught.
- **The area comparison is against `π/4·span²`**, which under-states a square
  base and so errs toward NOT calling a solid face a rim. The 0.6 threshold
  sits in a wide gap: a real solid base lands at 1.0 or above, and a rim wide
  enough to reach 0.6 would be ~11% of the part's diameter — most of the base
  rather than a rim.
- **`base_span_mm` is a SIBLING of `_base_footprint_mm2`, not a refactor of
  it.** That function's numbers are verified against live Fusion (a cylinder at
  2827.43, a cone at 0.0) and rewriting it to share a face-picking helper would
  put verified code back in question to save eight lines. The two must agree on
  which faces count, which `test_addin_helpers` pins in both directions.
- **`None` never means 0**, the rule `_base_footprint_mm2` already follows: a
  planarity check that silently fails inside some Fusion build must not read as
  a part with no base.
- **It is deliberately absent from `_REQUIRED_FIELDS`.** Every field there
  turns a check *inert* by its absence; this one only sharpens a check that
  still runs, so listing it would raise a D0 on every part built through an
  add-in nobody has reinstalled yet — a warning about nothing.

Four prompts read the old number and all four now read both: the D6 rubric in
`design_knowledge` (which had said *"check base_footprint_mm2, not the
render"*), `analysisAgent`'s field table, and the field tables plus the
pre-`done` self-check in both builder cheatsheets — the builder's mattering
most, since its instruction was to confirm a real base and the obvious way to
satisfy that is to fill the recess back in.

**The trap, and it was live.** The narrow-pedestal case — the real D6 the span
has to keep catching — was first written as a narrow *disc*. A disc is solid
for its own span, so it fails the area test on its own and the case passed
**with the span comparison deleted outright**. It is a narrow *ring* now (a
hollow stem, Ø20 wall 2), small on both, so only the span keeps it from being
excused as a foot. Same vacuity this file keeps recording, caught by mutating
rather than by reasoning.

**Not executed against live Fusion, and that matters here less than usual but
still matters.** `_base_span_mm` reads `face.boundingBox.minPoint.x/.y` — the
same object `_base_footprint_mm2` already reads `.z` off, on faces the same
`_is_planar` already selects, so the API surface is the verified one and only
this function is new. Run `python fusion_selftest.py` with Fusion open before
citing a real number from it.

## The handle went INTO the mug, because the action knew the bar and not the wall

`sweep_handle` buried the two ends of the handle's arc by
`embed = section_dia_mm / 2`. That is a fact about the BAR and none whatever
about the wall it has to fit inside — and on a mug it is always the larger:
half a Ø12 bar is 6 mm and a mug wall is 3–4. **So every handle this action
ever built ended up inside the drinking cavity.**

Measured on run `20260821_010418` step 12 (Ø85 body, shelled to wall 4, Ø12
bar): the end plane landed at r=36.5 against an inner wall at 38.5, and the
tilted cap disc reached 5 mm past it. Two lumps inside the mug. The step
printed three cheerful lines and nothing downstream disagreed. The
`fusion_selftest.py` fixture had the same shape — embed 5.5 into a 3.5 mm wall
— so the one thing that executes these templates against real Fusion was
building the defect too and passing it on its body count.

**The action could not have got this right, because nothing told it the wall.**
It has a `wall_mm` slot now, `embed = min(section/2, wall/2)`, and the deepest
reach is checked before anything is built.

**No measurement downstream can see this, and that is why the arithmetic has to
be in the template.** The intrusion is a sliver of a Ø12 bar a few mm long — a
few hundred mm³ against a 120,000 mm³ mug. The action's own volume check read
86.5% of the free tube and passed it; that check is bounded only from below
(`gained >= 0.99 * _tube` is the graze) and deeper intrusion shares MORE
volume, so it moves the wrong way for this defect and no bound on it separates
the two. Above it, `bbox_fill`, `top_opening_mm2`, `base_footprint_mm2`, the
genus and the envelope are all unmoved by a lump below the rim. Nothing was
added to the volume check to pretend otherwise — the comment there says so.

### The guard that was there was pointed the wrong way

It refused `reach > span/2`, on the stated grounds that past 180° "the tangent
at each end points back OUTWARD, away from the body". **That is false.** For a
three-point arc of sagitta `s` and half-chord `h` the circle is
`R = (s² + h²)/(2s)`, and the identity `h² + (R−s)² = R²` makes the unit
tangent at the end `(h, −(R−s))/R`. Its outward component is `h/R`, positive
for **every** arc. What actually matters is the *tilt* of the end cap, `|R−s|/R`
— which is **zero at a semicircle** (`s == h`) and grows as the arc departs
from one in **either** direction. The rule therefore forbade the good side and
left the bad side wide open:

| handle | arc | cap tilt | verdict then |
|---|---|---|---|
| two-finger mug, 30 mm opening | 210° | 0.26 | **refused** |
| shallow stub, 6 mm opening | 67° | 0.84 | accepted |

And it could not be satisfied at all by a correct mug. `HUMAN_FACTORS` wants a
≥ 25 mm opening over a ≥ 45 mm span, which is always past a semicircle once
half a section is added — so the only way out it offered was a handle no finger
fits. The check now is `embed + (section/2)·|R−s|/R < wall`, and the error
names the span that makes the arc a semicircle, which fixes it while **keeping**
the opening the plan asked for.

### The slot meant one thing to the template and another to the builder

`reach_mm` was "how far the handle bulges outward" — outward from what, to
what. The path is a CENTRELINE, so the opening is the bulge minus half the
section, and the builder had to do that sum. `20260821_010418` did it as
*"(arc radius − mug radius) + handle radius = 12"* and built a 12 mm bulge on a
12 mm bar — a **6 mm** opening, for a plan asking 35. The test fixture's own
comment had the same sum wrong in the other direction (it called `36 − 11` a
25 mm opening; it is `36 − 5.5` = 30.5). When two readers and the author all
disagree, the slot is the bug: it is `clear_depth_mm` now — the gap
`HUMAN_FACTORS` actually pins — and the conversion lives in the template.

Three things worth knowing if you touch this. **The penetration is measured at
y=0**, which is both the strictest slice and the right one: the disc's deepest
point lies on the tilt axis, which is in the sketch plane, and off to either
side the cylinder curves away from the disc and from the cavity by nearly the
same amount. **The cheatsheets taught it too** — `run_script` is the ordinary
path, and the SWEEP recipe said only "bury the arc ends 1-2 mm inside the wall",
in a comment *below* the sweep call, beside an example (`p3d(28, -30),
p3d(52, -47), p3d(28, -64)`) that states no body radius and so demonstrates no
embedding at all. Run through the arithmetic above, that example reaches
**3.57 mm into a 3.5 mm wall** — the recipe taught the defect it warned about.
Both sheets now carry the rule, a worked line (`wall 3.5, Ø11 bar -> embed =
min(5.5, 1.75) = 1.75`) and an arc built from a stated body radius, and
`test_cheatsheet` *computes* the penetration of the recipe's own numbers rather
than grepping for the words — the old example fails it. **And the mutation that
matters most reads backwards**: putting `embed = section/2` back does not only
fail the embed assertion, it makes the correct two-finger handle **refused**,
which is the proof that the old action could never build one.

## Every measured check sized a SPACE, so a plan could build the part out of wire

Reported as *"the last run was good, but the handle is really skinny"*, and
correctly as the broader problem rather than the handle. `20260825_180936` is
the second run in the project's history to reach `finished` — 38 calls, 32
minutes, one body, PETG, every check in `design_checks.py` clean — and its
handle is a **Ø3 mm rod carrying a 400 ml mug**.

**Nothing could have caught it, and the reason is one sentence: every measured
rule in this system sizes a VOID.** `HUMAN_FACTORS` sizes the opening,
`FUNCTIONAL_FIT` the cavity, `PROCESS_RULES` the wall, `PROPORTION` the
envelope, `_cavity_findings` the interior, `_stance_findings` the footprint.
All of them measure space, or the skin around it. **The material between them
had no floor at all.** A wire handle has the right envelope, the right genus,
the right footprint, the right capacity and the right body count, and it joins
to the body exactly as a good one does — so D3, D4, D5, D6 and D9 all pass it,
correctly, because none of them is about the solid.

### The planner had it right and the gate talked it out of it

This is the half worth remembering, because the defect was not invented by the
planner — it was **prescribed by the review stage**, twice removed from
anything true:

| plan | `handle_section` | verdict |
|---|---|---|
| 02 | **9.0** (wall x 3, the rule) | rejected — for an unrelated envelope error |
| 04 | 9.0 | **rejected: "Handle section Ø9 exceeds wall thickness 3"** |
| 06 | **3.0** | approved, built, shipped |

The gate's issue reads, verbatim: *"sweeping the handle with ends sunk halfway
into the wall intrudes into the cavity, breaking the vessel. Reduce handle
diameter to <= wall thickness (**e.g., Ø3 mm**)"* — and plan 06 took the
parenthetical literally, describing its new parameter as *"set <= wall
thickness to avoid cavity intrusion"*.

**The premise was already false.** `fusion_actions.sweep_handle` solves the
embed against the end cap's tilt and bounds it at `wall/2`, so a thick member
cannot reach the cavity however thick it is — that is the whole subject of
**The handle went INTO the mug** above, which fixed exactly this by making the
embed independent of the section. The reviewer re-derived the problem the
action had already solved and pulled the one lever that does not fix it.

**It re-derived it because it had nothing to read.** `DESIGN_REVIEW_RUBRIC`
excludes `ATTACHMENT` — deliberately, since prompt size is a measured
constraint here — so the stage that judges whether an attachment works had
none of the attachment knowledge, while the planner had all of it. A reviewer
reasoning from scratch about geometry the harness has already settled is a
reviewer that writes defects into its own issue list, and this file already
records that the gate's model half is the participant with no measurement
behind it.

### The check

`_member_findings` is `design_checks.py`'s first check on the solid. Two
independent floors and the **larger wins**, the shape `FLOOR_WALL_MULTIPLE`
and `FLOOR_HEIGHT_FRACTION` already use:

- **Absolute** — `MEMBER_MIN_MM` (3.0). `PROCESS_RULES` states the whole ladder
  for FDM in its own words: *"Min wall 0.8, comfortable 1.6–2.4, structural
  >= 3"*. A member IS the structural case, so it gets the structural number
  rather than `MIN_WALL`.
- **Relative** — `MEMBER_WALL_MULTIPLE` (1.5) x the wall. `DESIGN_DERIVATION`
  says to derive a member at wall x 3, and **the record agrees with the rule
  far more tightly than a threshold needs: all 26 swept members in the logged
  history sit between 2.75 and 3.14 x their own wall**, and the defect sits at
  exactly **1.0**. 1.5 is in a wide empty gap — 1.8x below the tightest good
  plan on record, 1.5x above the defect — and is deliberately HALF what the
  knowledge teaches, because this reports a part that breaks rather than one
  that is merely under-designed.

**Measured before shipping: 58 logged plans replayed, 1 finding**, and it is
the plan the user complained about. That is the standard this file sets for a
blocking check — the defect caught and every correct plan silent.

Six things are load-bearing, and all 12 mutations of them fail
`tests/test_design_checks.py`:

- **It reads the PARAMETER TABLE, not the steps, and that is not a
  preference.** `_handle_geometry` already parses a swept member out of the
  prose — and on the very plan that motivated this it returns **None**, because
  plan 06 states its arc as `(handle_x_low,0,handle_z_low)` and `_POINT` needs
  numerals. So every existing handle check went silent on the defect, and a
  check built on the same parser would have too. The parameter table is
  structured data the plan always emits.
- **A section stated as a RADIUS is doubled first.** The record carries
  `section_radius = 6.0` on a 4 mm wall: read as a diameter that is 1.5 x wall
  and reportable, read correctly it is a Ø12 rod at 3 x wall and perfectly
  sound. Worth knowing that **the record cannot prove this one** — 6.0 lands
  EXACTLY on the 6.0 floor and passes either way — so the test uses a case that
  distinguishes (a Ø10 rod stated as `radius 5`), which is the vacuity this
  file keeps recording caught before it shipped rather than after.
- **The stiffener exception runs the opposite way.** A rib, fin, gusset or web
  is deliberately THINNER than the wall it braces — 40–60% of it on a moulded
  part, `PROCESS_RULES`' own number — because a rib as thick as its wall sinks
  the surface. A stiffener holds a shape; a member holds a load. **This
  exclusion was VACUOUS on the first pass** and the mutation caught it: those
  names carry no member noun, so they were silent anyway. It only bites on
  `rib_section`, since `section` alone is enough to name a member — that case
  is now the test.
- **Tokens, never substrings.** `post` is inside `position` and `rod` inside
  `product`, and these are names written by a model rather than a fixed
  vocabulary. `grip` is **absent from the noun list entirely**, for the reason
  **A grip is not a loop** records at length — the bare word names a place the
  hand goes at least as often as a piece of solid, and a grip band's
  `grip_thickness` is a surface feature. Every other noun names a member or
  nothing.
- **`span`, `depth` and `width` are not cross-section words.** On the
  motivating plan `handle_span` (61) and `handle_depth` (35) are the two
  dimensions of the OPENING, which `HUMAN_FACTORS` sizes by a completely
  different rule and `_parameter_findings` already checks. Reading either as a
  section is the conflation this file already records as *"why a correct handle
  gets reported as too small"*, arriving from the other side.
- **The finding names the EMBED as the lever, and that sentence is the reason
  the check exists rather than being a nicety.** A finding saying only "this is
  too thin" sends the planner straight back into the trade that produced the
  defect — the gate objects to intrusion, the planner thins the member, the
  arithmetic blocks it, and the round is spent. It says outright that the
  overlap is 0.4–0.6 of the wall whatever the piece measures and that the sweep
  action already bounds it, so thinning buys nothing and costs the part.

### The knowledge half, and where it goes

`design_knowledge.MEMBER_STRENGTH` states the general rule for a handle, a
leg, an arm, a hook, a stem, a spoke, a prong, a bracket arm — a member's
section from the wall it grows out of, the process's structural floor, and
Ø8–14 where fingers wrap it, since thinner cuts into the hand under load
however strong the material is. It carries the stiffener exception so the rule
cannot overreach, and the lever paragraph so a reviewer cannot re-derive the
mistake.

**It is composed into the REVIEWER's rubric as well as the planner's
knowledge**, which is the narrow exception to that bundle's own rule that a
reviewer gets only what it acts on. This reviewer demonstrably acted on it —
it raised the attachment as a blocking issue and got the lever backwards — so
1.8 KB is the price of the stage not writing the defect itself. Adding all of
`ATTACHMENT` (2.5 KB of taper arithmetic a reviewer does not perform) was the
alternative and is not the same trade.

### What this does NOT do

It reads sections the plan NAMES. A member the plan never states a section for
is invisible to it, and **the built side cannot help** — the whole finding
above is that a wire handle measures correctly on every geometric check there
is. Slenderness (a member's section against its own free LENGTH, which is the
more general statement) is deliberately not implemented: the parser that would
supply the span is the one that goes silent on the motivating plan, and a
ratio nobody has measured would be a threshold set on a hypothesis — the
objection this file already records against `STALL_NO_PROGRESS_SCRIPTS`.
Write it when a run states a member's path in numbers and comes out too
slender anyway.

## The shell action removed the SIDE of every vessel, and said "success"

`20260813_233134` was reported as "the shell bug that made the mug a bare
cylinder", and the visible symptom was the builder inventing Fusion API: five
of its thirteen failures were hand-written shell scripts, each guessing a
different `ShellFeatures.createInput` signature, the last one a
`TypeError: takes from 2 to 3 positional arguments but 5 were given`. The
cheatsheet teaches the correct form, so the obvious reading is that the agent
ignored it.

**It did not. It was routing around a broken catalog action, and the action was
telling it everything was fine.** `shell_body` ran **thirteen times** in that
run and printed, every single time:

```
shelled 'MugBody' wall 4.0 mm, volume now 25446.9 mm3
```

The same number, thirteen times. The builder's own `thought` at step 37 says
what it was actually seeing — *"consistently getting two thin bodies instead of
one shelled body"* — and it spent the last eleven steps of its 40-step budget
trying to do the shell by hand instead.

**The cause is a tie, and it was verified by executing the shipped template
against Fusion 2704.1.36 rather than by reading it.** The template picked the
face to remove with `max(body.faces, key=lambda f: f.boundingBox.maxPoint.z)`.
On a Ø90 × 100 revolve:

```
face 0  Plane      maxZ=  0.0000  normal.z=-1.00
face 1  Cylinder   maxZ= 10.0000  normal.z=n/a      <- max() returns THIS
face 2  Plane      maxZ= 10.0000  normal.z= 1.00
```

The lateral face runs the whole height, so its `maxPoint.z` **ties** with the
top cap's, and `max` keeps the first it meets. Shelling with the side removed
produced `Probe` and `Probe (1)`, **25446.9 mm³ each** — the run's own number,
reproduced exactly, and π/4 × 90² × 4 is precisely a Ø90 × 4 mm disc. Every
logged vessel is a revolve, so this fired on all of them.

Three things follow, and the third is the general lesson:

- **The face is chosen by which way it LOOKS.** Planar faces whose normal
  points the right way, then the extreme among those. `> 0.0` rather than a
  tighter cone so a slanted rim is not rejected; a *vertical* planar face
  (a prism's side) is excluded because its normal.z is 0. An empty filter
  **raises** — a filter can be empty where min/max cannot, and answering that
  by falling back to the unfiltered pick would restore the bug behind a guard.
  Verified against real Fusion after the fix: 636172.5 → **129194.9 mm³**, ONE
  body, top face with **2 loops** (an open rim, not a lid).
- **It raises when nothing was hollowed, and when the body came apart.** The
  volume guard `hole` and `cut_pocket` already carry, on the action that needed
  it most: thirteen identical successes is exactly what a missing one looks
  like. It now prints `volume 636172.5 -> 129194.9 mm3` rather than
  `volume now N`, because a single number cannot be read as progress by anyone.
- **Both cheatsheets taught the same broken pick**, and that is where it came
  from. The `PICKING A FACE BY WHICH WAY IT LOOKS` section says in its own
  first paragraph that a revolved body's side is a cylinder — and then gives
  `top = max(body.faces, key=lambda f: f.boundingBox.maxPoint.z)` as the
  **RIGHT** line. That line is now the WRONG one in both sheets, with the
  filtered form beside it and the "print the count, never fall back" rule
  attached. (The sheets' own SHELL recipe used *average* Z, which happens to
  break the tie correctly — which is why the recipe worked and the general
  advice did not, and why nobody noticed.)

**The test for this reads the AST, not the source text.** The first version
grepped for `max(body.faces` — and the fixed template contains a comment
explaining that exact wrong pick, so the check was satisfied by the explanation
and passed with the bug put straight back. Same trap CLAUDE.md already records
for the PNG-prefix check. `test_actions` parses the rendered template and asks
whether any `max`/`min` call takes `.faces` as its argument.

### What a preflight could and could not have caught

The task was to find whether `check_script` could have rejected these before
the Fusion round-trip. Driven against all five failing scripts, today's
preflight caught **none**. Three of the five are now caught, two are not, and
the split is the interesting part:

| step | what it wrote | caught? |
|---|---|---|
| 39 | `shellInput.setWallThickness(...)` | **yes** — preflight |
| 40 | `shell_input.setRemoveFaces(...)` | **yes** — preflight |
| 41 | `adsk.fusion.ShellFeatureTypes.InsideShellType` | **yes** — preflight |
| 37 | `createInput()` — no arguments | no — see below |
| 47 | `createInput(faces, val_mm(4), val_mm(0), False)` | no — see below |

**`_unknown_member_names` is the new check, and it is a deliberately WEAKER
claim than `_unknown_adsk_members`.** That one resolves the receiver —
`adsk.core.VisualStyles.X` names its own class — and can say the member is
wrong *on that class*. This one never types the receiver at all. It says only
that the name appears nowhere in this Fusion's whole 5513-name vocabulary, is
not an attribute of any builtin type, and is not something the script itself
made. `face.normal` is untouched by it, correctly: `normal` is a real Fusion
name in the wrong place, and separating those needs the receiver's type, which
CLAUDE.md has always said is out of reach.

Five things are load-bearing, and all 15 mutations of this work fail the suite:

- **Measured before shipping, not reasoned about.** 174 known-good scripts —
  every script Fusion ran successfully in the whole logged record, every
  catalog template, every code block in both cheatsheets, and the shipped probe
  scripts — **0 rejected**. That is the standard this file sets for any new
  check and it is the only reason a vocabulary-wide claim is safe to make.
- **It refuses to speak on a partial table** (`MIN_CLASSES_FOR_VOCABULARY`,
  200). Every other reader of the surface asks a question scoped to one class,
  so a partial table just answers fewer questions; `every_name` asks the
  opposite question and a partial table answers it **wrongly for everything it
  is missing**. That is the confident-rejection-of-correct-scripts failure
  `parse_probe_output` already refuses a truncated read to avoid, and the
  existing `test_api_surface` fixtures — which carry a handful of classes —
  caught it immediately.
- **A module attribute is not a class member.** `adsk.doEvents()` is in
  `FRESH_DOCUMENT_SCRIPT`, and `adsk.fusion` legitimately holds SWIG's
  flattened `Class_member` functions. Both shapes are skipped; that whole area
  belongs to `_adsk_class_path`.
- **An attribute reached through an UNDEFINED name is not reported.** The
  undefined-name scan already names the receiver, which is the actionable half.
  Without this the objection list doubles on every broken script.
- **The near miss comes from member names only.** Drawn from every name, the
  closest match to `setRemoveFaces` is the class `RemoveFeatures` — somewhere
  the agent cannot go from the object in hand.

**Steps 37 and 47 are NOT preflight-catchable, and the reason is worth
recording so nobody tries.** The obvious check is arity, and the data kills it:
across this Fusion's API, `createInput` has 59 distinct signatures — seven take
**0** positional arguments, one takes 4, one takes 5, and **six take
`*args`**. So no argument count is impossible without knowing the receiver's
type, and the receiver here is a local (`shell_feats.createInput(...)`) that
the source never types. A union-over-all-classes check would have been silent
on both.

So the answer travels with the ERROR instead, which costs no agent call:
`explain_fusion_error` now answers `Class.member() takes ...` /
`missing N required ...` with the real signature out of the table. Python's
message names the receiver's class — the one place the type IS stated — and
never the signature, so the only way forward from the message alone is to guess
another arity, which is precisely what steps 37, 41 and 47 were.

**And the pull path could not have answered it either, which is the sharpest
finding in this run.** Steps 43–46 are four consecutive `lookup_api` calls with
the **identical** query, `ShellFeatureInput`, returning **byte-identical** text
each time — a bare member list, four agent calls, ~88,000 tokens, and no
mention of `createInput` anywhere, because `createInput` lives on
`ShellFeatures` and the agent asked about the input object. `lookup()` *would*
have printed the full signature for `ShellFeatures.createInput`; nothing made
that reachable from the question the agent actually asked. Two things followed from
this and BOTH have since shipped: a repeated identical `lookup_api` is answered
with a notice rather than the text again (`pipeline.py`'s `ALREADY ANSWERED —`,
keyed on the ANSWER rather than the query, so `ShellFeatureInput` and
`adsk.fusion.ShellFeatureInput` cannot defeat it), and a class lookup now shows
signatures plus the `made by` line that names what returns the type. See **The
pull path could not answer the question that killed a run** below for both.

## `revolve_profile` hung every body it built below the origin, and stacking a second one on top turned a water bottle inside out

`20260818_183101` ("Design a usable water bottle") is the furthest a NEW run
has reached since `20260813_233134` — through the whole geometry phase to
`analysisAgent`, which passed it with **zero issues** — and it built a bottle
with no functional neck: a uniform 60 mm cylinder with a 2463 mm² opening
(⌀56, close to the BODY) at one end and a closed, unstable ~26 mm nub
(530.9 mm², close to the NECK) at the other. The plan was correct — `body_dia
60, neck_dia 28, body_height 199.3, neck_height 20` — and 25 of the run's
40 build steps (63%) were spent hunting for a fillet edge that was never where
the agent expected it, before the run finally died on a Fusion IPC timeout
mid-materials-stage.

**The cause is `fusion_actions.revolve_profile` itself, not the agent.** The
geometryAgent cheatsheet's own REVOLVE recipe says, in capitals, verified
against Fusion: on xZ, sketch-Y runs downward, so the RIM must sit at
**negative** sketch-y (base at y=0, rim at y=-height) or the body hangs below
the world origin. The catalog action's template did the opposite — rim at
`+height_mm` — and had done since the catalog landed 2026-08-06. Invisible on
a plain, untapered cylinder (both caps read the same radius, so nothing looks
wrong), it is there in the data of **both** logged runs that used it:
`20260813_233134`'s mug reports `bounding_box_mm z: [-100, 0]`, this run's
body reports `z: [-199.3, 0]` — both hanging below z=0, exactly the shape the
cheatsheet's own warning describes: *"an upside-down mug whose open end faces
the table, and whose base_footprint_mm2 reads the RIM area."* Nobody noticed
because a single untapered revolve doesn't SHOW it; it becomes destructive the
moment a second body stacks on top, which this run was the first to do.

The stacking made it visible in a way a solid render still passed inspection
on. The neck's own hand-written revolve (step 09/10, `run_script`, because at
the time `revolve_profile` could only ever stand a piece on z=0 and the catalog
had no way to express a second one) continued the SAME wrong
sign the catalog action modeled — `(0, body_height)` to
`(neck_dia/2, body_height+neck_height)`, POSITIVE, "counting up" the way the
plan's numbers read — so the neck landed on the wrong side of the body's rim
edge instead of continuing past it. The wide body ended up occupying 91% of
the height with the shell opening its own cap (the widest face, by the SHELL
recipe's own "which way it looks" rule), and the neck became a sealed nub at
the opposite end. `base_footprint_mm2 = 530.93` (≈⌀26, the neck's own bore) and
`top_opening_mm2 = 2463.01` (≈⌀56, the body's own bore) are the two numbers
this reads directly off — reversed from what a correctly stacked bottle
reports.

**Every existing measured check passed it**, and each miss is informative:
`_envelope_check` compares the overall box, which is identical whichever end
is up; `_stance_findings` only blocks a footprint near zero, and 530.93 mm² is
a real, non-trivial face; `bbox_fill` is scoped to a single revolve's own
taper, not to which of two stacked pieces ended up where. Nothing before this
compared the TOP OPENING against the FOOT, only each against the box — which
is exactly the gap `_neck_orientation_findings` closes: it reads the plan's
own `body_dia`/`neck_dia` parameters, computes the expected area for each, and
blocks (D6) when the measured opening reads close to the wide one and the
measured footprint reads close to the narrow one. Deliberately name-scoped
rather than "any two declared diameters" — a mug's handle section diameter is
routinely far narrower than its body, and the mug is CORRECTLY built with its
opening (rim) wider than its footprint (foot), since it tapers rim-to-foot.
Widening the match to every `*dia` parameter trips on exactly that healthy
mug — confirmed by mutation, and why the check only fires on parameters
literally named `body`/`neck`, the vocabulary this run's own plan used and the
one the fixed cheatsheet recipe now teaches. Replayed against all 225 (run,
step) states across the full logged history that carry both a body and a
preceding plan: it fires on every step of this one run from the shell onward,
and nothing else — 0 false positives, the standard this file sets before any
new check ships.

Both cheatsheets (`agents/geometryAgent.py`, `instructions.py`) now carry a
worked STACKING example alongside the single-piece REVOLVE recipe: continue
the SAME negative-y direction from where the first body's rim ended
(`-body_height` to `-(body_height + neck_height)`), rather than restarting at
a small offset the way "counting up" the plan's own numbers suggests. The
catalog template's sign is fixed, and now prints the built z-range so a
builder can self-check without a second agent call — the same "verify it
landed the right way up" advice the cheatsheet already gave for the
single-piece case, made free.

**And the stacked piece is now an ACTION rather than advice.**
`revolve_profile` takes `base_z_mm` — `coord` rather than `mm`, like `loft`'s
own, because the first piece of every vessel sits at 0 and `mm` refuses it — so
the second revolve no longer has to be hand-written at all. That matters more
than the convenience: hand-writing it is precisely where the sign convention
gets lost, and a cheatsheet paragraph is not enforcement. This run is the proof
— both sheets already documented the downward convention, and the builder
followed the plan's numbers upward anyway.

**The template CHECKS where the piece landed instead of only printing it**,
which is the other half of the same lesson. Printing the bounding box was
already the advice, and the run that built the bottle inside out printed one at
every step while nothing compared it with anything. A revolve is exact, so a
piece that comes back mirrored about z=0, or standing on the origin when it was
asked to stand on the piece below, is the sketch-Y sign being wrong — and that
is the one mistake here that builds cleanly, reports success, and is invisible
on any single untapered piece. It now raises, naming the convention.

`fusion_selftest.py` carries the run rebuilt through the catalog — a Ø60 body,
a Ø28 neck standing on it, joined, expecting **1 body**. The neck starts at 195
on a body ending at 199.3 so the two OVERLAP rather than merely touch, which is
`ATTACHMENT`'s own rule (two solids that do not share a volume are two solids)
and the case that otherwise leaves 2 bodies and reports success. **That group
has now been run against Fusion 2704.1.53 and passes**, leaving the one body it
declares.

## The pull path could not answer the question that killed a run

CLAUDE.md already recorded this as found and not fixed, at the end of the
shell-bug section: `20260813_233134` made **four consecutive `lookup_api` calls
with the identical query** `ShellFeatureInput`, got **byte-identical text** back
each time — four agent calls at a measured 50.8 s and ~88,000 tokens — and the
answer never contained `createInput`, because that member lives on
`ShellFeatures`, the collection class. It then spent its last eleven steps
guessing at an arity. **Every part of the answer was already on disk.**

Reproduced exactly before anything was changed. The old answer was one
alphabetical `has:` list of twelve names, no signatures, no mention of the
maker. Four things now come out of the same table, and all 22 mutations of them
fail `tests/test_api_surface.py`, `tests/test_preflight.py` and
`tests/test_retry_escalation.py`:

- **A member is shown as something you CALL, READ or a CONSTANT.** The flat
  list could not make the distinction that `check_script._properties_called`
  REJECTS scripts over — the tool whose whole purpose is "how do I use this"
  printed `insideThickness` and `createInput` identically. `member_kind` reads
  it off two recorded facts plus one convention **measured rather than
  assumed**: a signature means a method (1,106 names carry one, and none of
  them is in `property_only_members` — the two are disjoint), and a leading
  capital means an enum constant (1,691 of the 1,747 names that are neither,
  and no method or property-only name anywhere starts with one, 0 of 1,106 and
  0 of 2,680). The fallback is `read`, and it is safe in the only direction
  that matters: the 56 lowercase names it catches are properties the probe had
  to exclude for colliding with a builtin (`count`, `index`, `size`) or one of
  Fusion's few lowercase enum values — both are used as a VALUE, and only the
  signature branch ever invites a call.
- **`made by:` names what returns this type.** The universal Fusion pattern is
  `XFeatures.createInput(...) -> XFeatureInput`, and the arrow is recorded, so
  the link is derivable: 5 ms to index all 23,268 entries. Asked
  `ShellFeatureInput`, the answer's last line is now
  `made by adsk.fusion.ShellFeatures.createInput(inputEntities:
  ObjectCollection, isTangentChain: bool = True)` — the class, the member, the
  arity, and the `ObjectCollection` rather than a list, in one line, which is
  everything those four lookups and eleven steps were trying to find.
- **A repeated question is answered with a NOTICE, not the text again.**
  A-RAG's context tracker, which `get_state` already applied to the state and
  this did not. Keyed on the ANSWER rather than the query, which is strictly
  stronger — `ShellFeatureInput` and `adsk.fusion.ShellFeatureInput` are one
  question to the resolver and would defeat any normalisation of what the agent
  typed. It names the step that answered it, says the table cannot change, and
  points at the `made by` line, because the real mistake was the QUESTION.
- **The width is bounded and the error path is bounded harder.** Signatures are
  what a `lookup` is for and it cost a step to ask; an ERROR note is unasked
  for and arrives on every failing step, where the full form measured
  1,620–1,819 characters against 757–801 before. `describe_class(...,
  signatures=False)` is what the error path uses — this file spends a whole
  section on prompt growth being one of two measured causes of runs not
  finishing, and shipping the long form there would have spent that win back.

### The near-miss was searching inside the wrong class

Fusion's `AttributeError` says `'Component' object has no attribute
'userParameters'. Did you mean: 'modelParameters'?` — and **the harness was
repeating that suggestion back**. It is wrong: `userParameters` is on `Design`,
while `modelParameters` is a different collection that cannot add a parameter
at all. Both Fusion's own near-miss and this file's difflib one search WITHIN
the class that failed, so neither can say the thing that is usually true — the
RECEIVER is the mistake, not the spelling.

`holders_note` answers it from the table, and the answer is two different
sentences chosen by how many classes carry the name. A handful means a
misplaced member and the classes get named: `userParameters` → `adsk.fusion.
Design`, `features` → `adsk.fusion.Component`, and even `face.normal`, which
this file elsewhere calls out of preflight's reach, now points at
`adsk.core.Plane`. Past `HOLDERS_NAMED` (8) the name is a PROTOCOL — 164
classes have `itemByName` and 39 have `remove`, every one a collection — and
the useful fact is that the receiver is not one of them, not a list of classes.
The threshold sits in a measured gap: the two logged receiver mistakes are at 4
holders and the two protocol members at 39 and 164.

Paired with a terse list of what the object DOES let you call, because the
holder line alone can be true and useless — `moveTo` exists only on
`Storyboard`, which is no help to a builder holding a `BRepBody`.

**Only one of the three has a live case behind it**, and the dating matters
because this file has been wrong this way before. `'Design' object has no
attribute 'features'` is from `20260813_233134`, the most recent run in the
record, and nothing in either cheatsheet addresses it. The `userParameters`
and `itemByName` cases are from 2026-07-24 and 2026-07-25 16:47, and the
cheatsheet paragraph telling the agent that user parameters live on `design`
landed at 17:56 that same day. Do not cite those two as evidence the prose
failed; they measure the record before it existed.

## The largest error class still reaching Fusion was a helper in the wrong slot

Every failed script in the logged record was replayed through `check_script` to
find out what it still lets past. **133 failed scripts, 36 caught, 97 through**
— and the single biggest group was one line, sent unchanged three times running:

```python
s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), val_mm(30))
```

`val_mm` returns a `ValueInput`, which is what a FEATURE input wants; a sketch
radius is a plain float in internal centimetres, which is `mm`. Fusion answers
`TypeError: in method 'SketchCircles_addByCenterRadius', argument 3 of type
'double'` — an argument index the script does not have, because SWIG counts
`self`, and no mention of either helper.

**`_helper_type_mismatch` is now the most productive check in the preflight**:
sole catcher on **32 of the 133**, more than every other check combined (25),
taking the catch rate from **27% to 51%**.

**It is sound without knowing the receiver's type, and that is the whole
design.** This file records the union-over-all-classes approach FAILING for
arity — `createInput` has 59 signatures here, seven taking 0 arguments and six
taking `*args`, so no argument count is impossible. The difference is the
quantifier. `Surface.param_type` claims a slot only when EVERY class defining
that member annotates it identically, and excludes any name that is `*args`
anywhere; "every class that defines this member annotates slot 1 `float`" holds
however the receiver resolves. 228 positions come back numeric and 160
`ValueInput` out of 1,651, and `add`, `create` and `createInput` are all
correctly undecidable.

Two more things are load-bearing. **`?` is not a type** — a slot every class
leaves unannotated is unanimously *unknown*, and reporting it would hand
callers a string that looks like an answer; the test caught that. And it
**refuses to speak below `MIN_CLASSES_FOR_VOCABULARY`**, for the reason
`every_name` already does: this question is scoped to a member name rather than
a class, so a partial table does not answer fewer questions, it answers them
wrongly — reporting a slot unanimous because the class that disagrees was never
probed. A missing-file test cannot see that; the check installs a real table
that is simply too small.

**Measured before shipping: 414 known-good scripts, 0 rejected** — every script
Fusion ran successfully in the whole record, all 13 catalog templates, every
code block in both cheatsheets, and `FRESH_DOCUMENT_SCRIPT`. That is the
standard this file sets for any new check and the only reason a claim scoped to
a member name rather than a class is safe to make.

**Do NOT cite the 18 logged occurrences as a live bleed.** All 31 of them
predate `1e1aa19` (2026-07-25 17:56), which added the cheatsheet paragraph
naming this exact line, this exact TypeError and this exact fix — and no run
since has hit it. The prose appears to have worked. The argument for the check
is different and needs stating honestly: it is **general where the prose is
specific**. It polices **219 members, of which 15 are named anywhere in either
cheatsheet** — every sketch method and every ValueInput slot in the API, most
of which no paragraph covers and none of which a model has to remember. That is
the same trade `_double_conversions` makes, which also landed after a prose fix
for the same reason: prose is not enforcement.

### And a bare number, by a third route into the same silent 10x error

`_double_conversions` covers a nested helper and `_raw_dimension_values` covers
`createByReal` and the named unit sinks. Neither sees this:

```python
s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), 30)
```

The sketch API is in internal centimetres, so that builds a **Ø600 mm** circle
and Fusion reports success — the family this file calls the most expensive bug
in the system, arriving by a route nothing covered. `_literal_in_typed_slot`
rejects it, and rejects a bare number in a `ValueInput` slot too, which is the
same mistake read backwards and merely a hard TypeError.

Scoped by the parameter's NAME, not its type, and that is the whole reason it
can exist: `float` covers a radius, a ratio and a tolerance alike, so a bare
number is a unit error in the first and perfectly ordinary in the others. 25 of
this Fusion's 133 decidable numeric slots are unanimously named `radius`,
`distance`, `thickness` and the like, and `Surface.param_name` applies the same
unanimity rule as `param_type`. **Literals only** — a variable or a computed
value might legitimately already be in centimetres, and rejecting those blocks
valid scripts.

**NO LOGGED RUN HAS HIT EITHER HALF, and it fires on nothing in the record —
neither the 133 failures nor the 414 known-good scripts.** That is not the
usual reason to keep a check here, so state the argument rather than assuming
it. A silent wrong size cannot appear in a failure log by construction: the
scripts this would catch are recorded as SUCCESSES with wrong geometry, and the
only two routes into this family that anyone has noticed were each found by a
person reading a render. The claim is certain rather than heuristic, and the
false-positive rate — which is what this file actually guards — is measured at
0. If it never fires, it costs nothing; the cheap failure direction is the
right one to be on for a defect nothing downstream can detect.

### The self-test measured that nothing raised, which is the bar the bug cleared

`fusion_selftest.py` executes all thirteen templates and reported each one
PASS if it did not throw. **That is precisely the standard `shell_body` met
while splitting the mug into two discs** — thirteen consecutive times, valid
Python, no exception, a cheerful printed result. CLAUDE.md already names the
fix as a precondition for mandatory markers: assert each action's OUTCOME, not
only its syntax.

Each group now declares **how many bodies it must leave**, and the script
prints the count before closing its scratch document. Chosen because a body
count is CERTAIN rather than estimated — a `JoinFeatureOperation` leaves one, a
2x1 pattern leaves two — so it needs no measurement anybody has to trust, which
is the trap this file records for every unverified claim about live Fusion. The
vessel group's count is **1**, and 2 is exactly the shell bug's signature.

Deliberately not exact volumes or bounding boxes: those would be numbers
guessed from here and then reported as defects on a real machine, which is the
false-alarm direction this file has already been burned by three times over
document identity. A count is structural.

**And the declared counts are now cross-checked without Fusion.** They are
hand-written, and until Fusion is open nothing checked them: a group that
declares the wrong number either fails on correct code or passes on broken
code, and both cost the person who finally runs it. A count is also
DERIVABLE, because what each action does to the number of loose bodies in the
root follows from the feature operation it performs — so `test_selftest` walks
every group and compares. That is `test_knowledge_consistency`'s idiom one
file over: a second, independent statement of the same fact, where a
disagreement says one of the two is wrong **without saying which**, and
running the self-test with Fusion open is what settles it. All sixteen groups
agree today. Every action is classified explicitly and the classification is
asserted COMPLETE, because the dangerous direction is an unclassified one: it
would count as neutral, and a new body-maker modelled that way could make a
wrong declaration agree. **The ASSEMBLY expectation is derived the same way**
— components, joints and filed bodies follow from the `make_component`,
`unfile_component` and `joint` steps — and that half checks the fifteen SILENT
groups as well as the one that speaks, since an absent key defaults to zero
and a stray `make_component` would otherwise hide there. All four mutations
fail the suite: a group's body count changed, an action moved out of the
body-makers as if its template had switched to a join, the assembly group's
component count changed, and a group quietly given a `make_component` while
still declaring no assembly.

`tests/test_selftest.py` proves it against the fake in both directions — a
`split` flavour where every action reports success and the count is wrong, and
a `nocount` flavour where the measurement never arrives and must be REPORTED
rather than read as agreement. Two traps on the way in, both found by mutation:
the fake was manufacturing the count itself, so deleting the print from the
real script changed nothing; and the marker for "did the script ask" was
`bRepBodies.count`, which several TEMPLATES print on their own, so it stayed
true for a self-test that had stopped measuring.

**Still not run against real Fusion** — it was not running while this was
written, and this file's rule is that a claim about live Fusion is worth
nothing until executed. Run `python fusion_selftest.py` with Fusion open before
citing it.

## The geometry builder kept failing the harness's own checks, and two of the three causes were the harness — 20260905_205055

Reported as the geometry agent repeatedly hitting errors caught by the design
check. Auditing every failed step in the whole record — 1,146 logged steps —
ranks them, and the ranking is what settled what to fix:

| | steps | live? |
|---|---|---|
| `param name is not valid` | 74 | no — `user_parameters` fixed it |
| preflight: a member no class in this API has | 53 | yes, and preflight working |
| `addByCenterRadius(..., val_mm(N))` | 31 | no — `_helper_type_mismatch` fixed it |
| preflight: an undefined name | 25 | yes, and preflight working |
| **a JSON array in a `namelist`/`numlist` slot** | **23** | **yes — the HARNESS** |
| preflight: a SyntaxError that is pure FORMATTING | 10 | **yes — the HARNESS** |

The third and fifth rows are the ones with something to fix here, and beside
them sits a class that appears in no failure table at all because Fusion
reports it as SUCCESS.

### `.value` is CENTIMETRES, and the only sentence saying so was being deleted

**45 scripts across 13 runs read a parameter back and handed it to a unit
helper. 11 of them are recorded by Fusion as SUCCESS**, which means eleven
builds whose geometry is a tenth of its designed size and which every measured
check downstream passed — a panel drawn at a tenth of its width, a lid revolved
at a tenth, a lip at a tenth.

`20260905_205055` ("Design a lemon squeezer") is the whole failure in one run.
Its handle step printed

    Handle created: length 8.0 mm, diameter 3.0 mm

for a plan asking 80 and 30, reported success, and the builder then spent steps
22-27 deleting and rebuilding the handle without ever finding the cause. The
line responsible is the one the cheatsheet teaches:

    handle_dia = design.userParameters.itemByName('handle_dia').value
    circles.addByCenterRadius(centre, mm(handle_dia / 2))

**THE FOURTH ROUTE INTO THE SILENT 10x ERROR, and the only one whose figure is
not a literal anywhere.** `_double_conversions` sees a helper nested in a
helper, `_raw_dimension_values` a literal in `createByReal`,
`_literal_in_typed_slot` a literal in a slot the API calls a radius. None of
them can see this: the value arrives through a VARIABLE and lands in exactly
the call the sheet demonstrates.

**And the builder could not have known, because the one statement of it was
being trimmed out of its prompt.** `.value` is described as centimetres in
exactly one place — a trailing comment on a line inside
`<<recipe:user_parameters>>` — and `_trim_recipes` deletes that region for
every plan that MARKS `user_parameters`, which is every plan from
`20260813_233134` onward. The run above marked every step of every plan. So
the rule was removed from the prompt precisely for the builds most likely to
need it, and `test_actions` now pins that the fundamentals version survives a
plan marking that action (and that the recipe really is dropped, so the check
is not silent for the wrong reason).

`_parameter_value_into_helper` is the check. Four things are load-bearing, and
all 21 mutations of this work fail the suite:

- **The claim is certain rather than heuristic, which is what lets it block.**
  The helpers take millimetres, `.value` is centimetres, and there is no
  reading under which passing one to the other is right.
- **The CORRECTED form is excluded at both ends.** `x = p.value * 10` binds
  millimetres and is not tainted; a `* 10` inside the argument clears it at the
  call. A script writes it either way, and reporting one would be a fault found
  in correct work — the failure this file guards hardest against.
- **`.value` is an ordinary word**, so the taint is scoped to a receiver naming
  a PARAMETER collection. An `Attribute` and a `ValueInput` have one too, and a
  bare `.value` says nothing about units.
- **Measured before shipping**, the standard this file sets: 91 known-good
  scripts (every catalog template through the self-test groups, every code
  block in both sheets, `FRESH_DOCUMENT_SCRIPT`) come back silent, and 334
  logged scripts Fusion ran successfully yield the 11 true positives above.

Both sheets now state it in the UNITS **fundamentals**, outside every region,
as a WRONG/RIGHT pair `check_script` actually rejects — `test_cheatsheet` drives
the marked line through the checker, so the sheet cannot warn about something
nothing enforces. `instructions.py` also carried the comment
`# Look up an existing parameter value (returns mm)` directly above a line
saying `value is in cm`; that is corrected.

### And the reverse: the builder converted correctly, then handed Fusion the millimetres — 20260911_101623

`_parameter_value_into_helper` catches a centimetre reading handed to a helper
that takes millimetres. The first live run after it shipped did the
conversion RIGHT and made the opposite mistake:

    def pmm(name):
        return design.userParameters.itemByName(name).value * 10.0   # cm -> mm, correct
    length = pmm('length'); width = pmm('width')
    p1 = adsk.core.Point3D.create(length, 0, 0)                     # takes CENTIMETRES

Fusion built an 80 × 60 lid **800 × 600 mm** (`LidBlank` bounding box max
[800, 600, 2]) and the script printed `LidBlank created: 80.0 x 60.0 x 2.0 mm`
— SUCCESS. Step 11 did the same with the wall and the cavity. **It is the
FIFTH route into the silent 10x error, and none of the four checks before it
could see it**: the value arrives through a variable, nothing is nested in a
helper, there is no literal, and the call it lands in is not a helper at all.

`_millimetres_into_raw_sink` is the check. Its sinks are `Point3D.create`,
`Point2D.create` and `ValueInput.createByReal` however the class is reached
(`adsk.core.X`, an alias, an import), plus — where the API table can decide
it — any numeric slot the API itself names a length, which is the slot set
`_literal_in_typed_slot` covers for literals. Five things are load-bearing,
and all 28 mutations of them fail `tests/test_preflight.py` or
`tests/test_cheatsheet.py`:

- **Only a value PROVABLY millimetres is reported, and there are two proofs.**
  A parameter's `.value * 10` — inline, through a name, through a local
  function whose EVERY `return` is one (the logged `pmm()`), or through
  arithmetic that cannot change a unit: a sum, a sign, a half, a cosine. And a
  name the script itself hands to `p3d()`, `mm()`, `val_mm()` or a loop
  helper's point list, which is millimetres by the script's own statement.
- **The second proof is weaker, and the message says so.** A name that goes
  into `p3d()` and also raw into `Point3D.create` means one of the two uses is
  wrong, and nothing here can tell which, so the objection says "one of the
  two uses builds at the wrong size" and never "ten times too big". It is
  deliberately not followed through further assignments, so it never claims a
  derived name was itself handed to a helper. **No logged run has hit this
  half**; it is kept for `_literal_in_typed_slot`'s reason — the claim is
  certain and the measured false-positive rate is zero.
- **Every factor of ten ends the trail, in silence.** `x / 10`, `x * 0.1`,
  `d / 20` (a diameter in mm to a radius in cm) and `mm(x)` are all correct
  forms, and `_unit_factor` treats any multiple of ten, or of a tenth, as the
  end of what can be said. Any call other than `cos`/`sin` ends it too.
- **Only a name bound EXACTLY ONCE is followed.** `_BoundNames` now counts as
  well as collects, so a reassignment, a loop target or a function parameter
  shadowing a module-level name — the ordinary shape of a script with a helper
  in it — has no single value, and the check goes quiet on it. Counting in the
  same visitor rather than a second walker keeps both readings on one set of
  binding forms.
- **`Vector3D` is not a sink**, because a vector is as often a direction as a
  translation and a direction has no scale to get wrong. A raw `.value` into
  `Point3D.create` is centimetres into centimetres and silent; a centimetre
  reading handed to `p3d()` is left to `_parameter_value_into_helper`, which
  already reports it — reading that name as "millimetres by the script's own
  statement" would blame the correct line for the helper's mistake.

**Measured before shipping**: the 97 known-good scripts in `test_preflight`'s
standing sweep (every catalog template through the self-test groups, every
code block in both cheatsheets, `FRESH_DOCUMENT_SCRIPT`) — **0 rejected**. Over
the 726 logged scripts on disk when this was written — **7 flagged, in 3 runs,
every one a real mistake read by hand**: the lid (step 12) and its cavity
(step 17) recorded as SUCCESS, two scripts of the same run that failed on
something else first, one already preflight-rejected for an undefined name, and
`20260825_231559`'s fillet step twice. That last one is the same error in a
different costume: it put a handle's attachment points at millimetre
coordinates in a centimetre space, searched the mug for edges near them, and
failed with `No edges found near attachment points` — a search that finds
nothing, rather than a part the wrong size.

One objection per sink and cause, naming every argument it reached, so
`Point3D.create(length, width, 0)` is one paragraph — the rule
`_double_conversions` already follows. Both cheatsheets state it in the UNITS
fundamentals, outside every region, as a WRONG/RIGHT pair; `test_cheatsheet`
drives the WRONG line through the check and the RIGHT line directly under it
through every unit check, so the sheet cannot warn about something nothing
enforces.

**What it does not reach.** A parameter object bound to a name first
(`p = design.userParameters.itemByName('w'); w = p.value * 10`) is not traced,
because `_reads_parameter_value` needs the collection in the same expression —
the same limit `_parameter_value_into_helper` has, and the two should be
widened together if a run shows it. Nor does it follow a value through a
container, an attribute or any call but `cos`/`sin`.

### And a parameter's `'mm'` argument only DISPLAYS it — the sixth route, 20260912_013504

Reported as the 10x bug recurring after PR #175 closed it, with that PR's own
stated gap as the lead: a parameter bound to an intermediate name before the
`.value * 10`. **It is not that, and the script that built the wrong geometry
contains no mistake at all.**

The run's final state is a `BoxBody` at a correct 60 x 40 x 30 and a `Lid` at
**596 x 398 x 20, standing at z=300** — exactly ten times the plan's
59.6 x 39.8 x 2 at z=30. (The 628 x 420 x 320 the report gives is those two
together: the box is centred on the origin and the lid runs x 2..598, so the
combined box is -30..598 by -20..400 by 0..320. Both figures are the same
defect; the per-body one is where it can be read.) Tracing the state back, the
parameter table itself went 10x at **step 54**, and step 53 is why: it wiped the
document, parameters included, and step 54 rewrote the table by hand.

    params.add('body_length', adsk.core.ValueInput.createByReal(60), 'mm', '')

`createByReal` takes Fusion's INTERNAL CENTIMETRES, and the `'mm'` argument
**only sets how the parameter is DISPLAYED** — it converts nothing. So the
table came out `body_length = 600`, `body_height = 300`, `hinge_pin_dia = 40`;
Fusion reported success; and `format_state_for_prompt` printed them back as
`600.00 mm`, which is a **faithful report of the wrong number**. That is why
nothing downstream said a word.

**The damage outlives its own step, and that is what makes this the most
expensive route of the six.** Every other one spoils a feature. This one
corrupts the shared table every later script reads, and the two halves of the
run then disagree for a reason no reader could see: `BoxBody` was built by a
catalog action from literal slot values and is correct, while the `Lid` was
hand-written, read `body_height`, multiplied by ten **entirely correctly**, and
landed at z=300. Read the lid script on its own and there is nothing wrong with
it.

**PROVED BY REPLAY, not by reading.** Step 57's arithmetic run against both
tables: on step 54's table it gives a plane at z=300 and a 596 x 398 rectangle
extruded 20 — the observed body, to the millimetre — and on step 09's it gives a
plane at z=30 and a 59.6 x 39.8 rectangle extruded 2, which is exactly the lid
the plan asked for. So that script is correct in every respect and the only
defect in the run is the table. It is also, incidentally, the clearest evidence
for the fourth capability gap below: what it hand-writes is a rectangle inset
0.2 on three sides and FLUSH at the back for the hinge, which is the one thing
`extrude_rectangle` cannot express.

**Every existing check was blind to it, each for its own reason**, and the
reasons are worth keeping because they are what scopes the new one:
`_raw_dimension_values` is scoped to the distance and angle SINKS and `add` is
not one of them; `_literal_in_typed_slot` wants a bare number in a slot the API
NAMES a length, and this slot is named `value` and holds a real `ValueInput`;
and `_millimetres_into_raw_sink` does treat `createByReal` as a sink but only
fires on a value PROVABLY millimetres — a parameter's own `.value * 10`, or a
name handed to a helper — and a bare literal is neither.

`_unit_declared_raw_value` is the check. Five things are load-bearing:

- **THE CLAIM IS CERTAIN RATHER THAN HEURISTIC.** The `units` argument states,
  in the author's own hand, which unit they believe they are writing, and
  Fusion honours it for display and not for the value. A literal paired with a
  declared unit that is not the internal one is therefore provably not the
  number that was meant, and the factor is exact.
- **Silent for `cm`, for `rad`, and for a unitless parameter**, because
  `createByReal` is already right there — which is the unitless-count case
  `_raw_dimension_values` is careful about, met one member over. An
  unrecognised unit string is silent too: it could be mass, time or
  temperature, and guessing at a factor is worse than saying nothing.
- **LITERALS ONLY**, the bargain `_literal_in_typed_slot` makes: a variable or
  a computed value may legitimately already be in centimetres.
- **EXACTLY TWO members in the whole Fusion API pair a `ValueInput` with a
  `units: str`** — `UserParameters.add` and
  `CustomFeatureInput.addCustomParameter` — read out of a real surface table
  (2704.1.53, 23,268 members) by scanning for a signature carrying both. That
  is what makes a member named `add` safe to key on at all, and the guard is
  the whole conjunction: the right arity, a `createByReal` LITERAL in the value
  slot, and a recognised unit STRING in the argument after it. Hand-written
  rather than read from the table at import, the choice `_DISTANCE_SINKS`
  already makes — the generated table is gitignored and so ABSENT on a fresh
  clone, and a check keyed on it would be silent in the ordinary case — with
  `test_preflight` asserting the list against the table WHEN one is present, so
  the two statements of the fact cannot drift.
- **ONE objection for one mistake made nine times**, naming every parameter it
  reached and bounded at `_UNIT_OBJECTION_NAMES` (4). A parameter table is
  written in a single call, so this fires nine times on the observed script —
  and nine near-identical bullets run past `ERROR_PREVIEW_CHARS`, which
  `_condense_error` truncates from the **FRONT** (a Fusion traceback carries
  its meaning at the end; a harness message carries it at the start). The
  builder would be handed the tail of the last bullet and none of the
  diagnosis, which is exactly what growing the catalog did to the
  unknown-action message. The whole rejection is 535 characters against a 600
  limit, and that PROPERTY is what the test asserts rather than the wording.

**MEASURED BEFORE SHIPPING**, the standard this file sets: **0 of the 97
known-good scripts** in the standing corpus (every catalog template through the
self-test groups, every code block in both cheatsheets, `FRESH_DOCUMENT_SCRIPT`)
and **1 of the 922 scripts that parse in the whole logged record** — step 54,
which Fusion recorded as `success`.

Both sheets state it in the UNITS **fundamentals** as an enforced WRONG/RIGHT
pair, and it has to be a fundamental rather than a `<<recipe:user_parameters>>`
line for the argument PR #175 already made about the sibling `.value` rule: a
plan that MARKS the action is the plan whose recipe gets trimmed, and it is
exactly the plan whose builder may still hand-write the table on a rebuild.
**Not hypothetical — in this run step 09 used the catalog action and step 54
hand-wrote all nine parameters anyway.** That took the builder sheet 245 over
its 55,000 bound after the paragraph was already cut from 13 lines to 9, so the
bound is raised to 55,500 with the reason recorded beside it.

**THE STATED LIMIT: `PREFLIGHT_OVERRIDE_AFTER` (2) CAN STILL LET IT THROUGH.**
Raise the same objection twice and the third identical script is sent to Fusion
regardless, because `check_script` is a heuristic and Fusion is the ground
truth — so a builder that insists on `createByReal` three times gets the 10x
table anyway. There is a real argument for exempting this one: the
byte-identical-resend refusal a few lines above it is already unconditional, on
the stated grounds that it "is not a judgement about the code at all... so there
is no false-positive direction to guard against", and that is exactly true here
too — literals only, recognised units only, internal units excluded, and the
objection names a correct form (`val_mm`) that always exists, so it cannot
dead-end a build the way a stale API table can.

It was NOT exempted, for two reasons. PR #175 did not touch the override and
"the same way PR #175 did" is the shape this fix was asked for; and **the
observed run wrote the table exactly once**, at step 54, so nothing has ever
approached the override on this path and changing a shared guard for it would be
the spend-on-a-hypothesis this file refuses everywhere else. Exempt it when a
run shows a builder pushing through, and not before.

17 mutations, all caught. Three were fixed on the way in and each is a trap
this file already records in another form: the vacuity case **RAISED** instead
of failing, which aborts the module and silently stops every check below it;
the grouping mutation crashed on tuple arity instead of exercising the width
assertions it was written for; and dropping the arity guard was **MISSED**
until a case with exactly two arguments existed, because every other snippet in
the section had either one argument or four.

### The state said how BIG every body was and never WHERE — 20260912_133121

Found live, in the run made to test the fix above. Its step 5 is
`[fillet_edges] Fillet the four exterior vertical edges of 'Base'`, and the
builder's own thought says why it hand-wrote it: *"The fillet_edges action does
not support selecting only exterior vertical edges, so we write a script to..."*
— the third capability gap below, stated in the first person. Both attempts then
failed, and the reason is a separate defect:

    if (abs(x-0) < tol or abs(x-80) < tol) and (abs(y-0) < tol or abs(y-60) < tol):
    ...
    Exception: Expected 4 edges, found 0

It hunted for corner edges at `(0,0)..(80,60)`, read off the plan's
`length base_length, width base_width`. `extrude_rectangle` **centres its block
on the origin**, so they are at `(±40, ±30)`. Two steps, both found zero, and
five consecutive failures then stalled the build before it ever reached
`[hinge]`.

**Nothing anywhere in the state could have told it.** The add-in exports
`bounding_box_mm` as `{min, max}` — the full extents — and
`format_state_for_prompt` rendered `BB 80.0×60.0×43.0 mm`, the SIZE, throwing the
position away. So the one number every hand-written script needs in order to
find an edge, a face or a position was exported, and half of it was dropped on
the way to the prompt.

That is the `top_opening_mm2` failure in its worst form. There, a field the
reviewers were told to read was never printed. Here the field IS printed and
**half of it is discarded**, which is why the derived key sweep in
`test_contracts` never noticed: `bounding_box_mm` is in the required set, it is
rendered, and the probe for it was the string `"42.0"` — which in that fixture is
`max[1]` AND `dims[0]`, so it matched whether or not the placement was rendered
at all. The probe is `"x -1.0..41.0"` now, which only the position can produce,
and both halves are asserted separately: a reader needs the SIZE to judge
proportion and the POSITION to find an edge, and rendering either alone was the
defect.

The line now reads `BB 80.0×60.0×43.0 mm at x -40.0..40.0  y -30.0..30.0
z 0.0..43.0`, and both cheatsheets say to read min/max for where the body is
rather than guessing a corner from the sizes that were asked for. It is the
`run_script` path that needs it, so it goes in the fundamentals — which put the
builder sheet 57 over its bound, and the paragraph was folded into the
`Read sizes` line it supersedes rather than raising the bound a second time in
one change.

One trap worth keeping: the first version named the local `span`, which is
already taken by `base_span_mm` twenty-six lines further down, and the state
rendered `BB 80.0×60.0×43.0 mm at 80.0`. It is `extents` now.

### The second "10x" was not a unit error: a finishing pass consumed the part — 20260912_142100

Run 2 of this round, made to test the preflight fix above, ended with a `Box`
**70 x 50 x 3.3 mm** against a planned 33 mm height. That reads as the same
ten-times error in the other direction, and it is not one.

The parameter table was correct from the first step to the last (`height`
33.0 throughout). What happened is in step 82, a batched
`[fillet_edges] body 'Box', radius 2, where all` on a box shelled to a 2 mm
wall: the two R2 rounds on either face of the wall meet across its 2 mm and
remove it, and Fusion keeps the floor. **Volume 21.4 -> 7.2 cm3, height 33 ->
3.303 mm, the top opening gone, faces 11 -> 34 — and the action printed
`filleted 24 edges at 2.0 mm` and reported success**, because its only
outcome guard was that the face count went up, which a collapsed part
satisfies easily. The hinge `[hinge]` had built correctly at step 39 (Box 3
holes, lid 2, pin 0) was already gone by then, in a delete-and-rebuild the
teardown gap below forces; step 58's fillet had collapsed the rebuilt box the
same way.

**`20260910_130331` met the identical collapse by hand, to the same 3.303 mm**,
and this file recorded it at the time as *"The fillet collapsed the part"*
without anything guarding the catalog action against it.

Both `fillet_edges` and `chamfer_edges` now compare the body's bounding box
before and after and refuse — which makes the add-in roll the whole script
back, walls included — when an axis shrinks by **more than 4x the radius AND
more than a quarter of that axis**. A sound pass leaves every extreme face in
place; only a knife-edge extreme may pull in, by a few radii at most, which is
why both bounds have to be exceeded before it speaks. The message names the
collapse, the cause (a size at or over half the thinnest wall) and that
resending cannot succeed.

**Measured over the record before trusting the bound:** every catalog-era run
(112) replayed, 20 successful `fillet_edges`/`chamfer_edges` actions with state on
both sides. The body's extents shrank at all in exactly **2** — run 2's step 56
and step 82, 29.7 mm each — and held in the other 18. So the guard fires on
precisely the defects and on nothing else in the record.

Executed against a stub rather than grepped, since an AST check that finds a
comparison is satisfied by a guard that never fires: the logged collapse is
refused on both actions; a pass that holds every extent, a 6 mm knife-edge
pull-in at R2, a shrink past 4x the size but under a quarter of the axis, and
one past a quarter of a small axis but under 4x the size are all silent. All
three mutations fail the suite — the raise deleted, AND weakened to OR, and
the size bound dropped.

### FOUND AND NOT FIXED: a SyntaxError is reported at line 1 of the escaped text

`20260912_133121`'s materials builder sent a script whose newlines were still
the two characters `\n`, and `check_script` answered:

    SyntaxError at line 1: unexpected character after line continuation character

`normalise_script` was right to decline: unescaped, the script has a GENUINE
indentation error at line 32 — `found = True` and then a deeper `break` — so the
repaired text does not parse either, and the guard keeps only a repair that does.
That is the contract working ("nothing here fixes a missing colon...").

**What is wrong is the message.** It reports the error from the RAW text, which
fails at line 1 because the whole script IS line 1, so the builder is told to
look at a line where nothing is wrong while the real fault is 31 lines down.
That is the *"Fusion's own wording is why several errors were retried instead of
fixed"* class, arriving from the harness's own mouth.

The fix is to report the error from the best-normalised form and say the
newlines arrived escaped, so the line number refers to the unescaped text. It
was NOT built here: it is a fourth mechanism in a round that already carries
three, and the phase it fired in stalls by construction anyway (applying a
material adds no timeline entry, so `_no_progress_scripts` reads a materials
build as a stall — a guard gap since fixed; see **The materials phase is not
a stall**). Careful if you do
build it: `_unescape_newlines` rewrites `\n` inside string literals too, so the
unescaped form is not always what the author meant, and the message must name
both readings rather than asserting one.

### Fusion updated itself, and its startup document refuses a second component — 20260915_164001

Between this round's runs Fusion auto-updated from **2704.1.53 to 2705.1.15**,
and 2705 gives every design an INTENT: Part, Assembly or Hybrid. Run 4 planned a
correct hinged box — fillets, then `[hinge]`, then filing, then joints — and its
step 14 `[make_component]` failed with:

    RuntimeError: 3 : Failed to create component: Part Design documents can only
    contain one component

That is every filed part, every joint and every hinge assembly this system can
build, and on 2704 the same action filed parts without trouble
(`20260911_152344`'s `LidPart:1`). The builder diagnosed it correctly in its own
`unknown_action` — *"We are in a Part Design document and cannot create multiple
components"* — which is the bounce working as designed, with nothing any plan
could do about it.

**Measured live, and the obvious reading was wrong.** A document made through
the API with `documents.add` is **Hybrid** by default; bodies, two components and
filing all work in it. What is **Part** is the blank document Fusion opens at
STARTUP. `start_in_clean_document` creates a new document only when the open one
holds something, so a run that finds the startup document empty builds straight
into it. Runs `20260915_162934` and `20260915_164001` both did exactly that:
neither printed a fresh-document line, and the one document open afterwards was
`Untitled`, Part, holding run 4's `BaseSolid` and `LidSolid`.

`HYBRID_INTENT_SCRIPT` switches a Part design to Hybrid and reads it back, and it
runs in both places a build can land: appended to `FRESH_DOCUMENT_SCRIPT`, and on
its own when `start_in_clean_document` finds the document empty — an empty
document is still left in place, since a new tab per attempt is what that branch
exists to avoid. Four things are load-bearing:

- **HYBRID, never Assembly.** Measured on 2705: an Assembly design refuses
  `moveToComponent` outright — *"Cannot copy a body into this component. The
  target document is an Assembly design, which cannot contain bodies"* — and every
  body-maker here builds a body in the root and files it afterwards.
- **Part -> Hybrid is the documented, supported change**, and the switch is READ
  BACK: a set that did not take is reported, because a Part design then refuses the
  first `make_component` forty minutes into the run.
- **An enhancement, never a dependency.** A Fusion with no `designIntent` at all
  (2704 and older) is silent, and a set Fusion refuses is caught and reported
  rather than raising out of a script whose real job is the document move.
- **Existing stdout markers are untouched**, byte for byte — `MOVED TO A NEW
  DOCUMENT`, `COULD NOT ACTIVATE THE NEW DOCUMENT`, `ALREADY EMPTY` — since
  `start_in_clean_document` is keyed on them. The user is told when the design was
  switched, and warned when it could not be.

Executed against fakes rather than grepped (the lesson `HELPER_PROBE` records):
a Part design switches, Hybrid and Assembly are left alone and silent, a set that
does not take and a set that raises are both reported, and a Fusion with no intent
API is silent. The pipeline half drives the real `start_in_clean_document` on an
empty document and asserts the intent script is sent, no document is created, and
the note reaches the user. Seven mutations were run and all fail the suite; one of
them (catching only `ZeroDivisionError` instead of every exception) fails by the
test module crashing rather than by a named check.

**EXECUTED AGAINST REAL FUSION — 2705.1.15, 2026-09-15.** In a scratch document
set to Part, a component was refused with run 4's own error; the SHIPPED
`HYBRID_INTENT_SCRIPT` text, executed inside Fusion, printed `DESIGN INTENT: Part ->
Hybrid`; the design read back Hybrid; and two components were then created and a
body filed into one (root bodies 0). The scratch document was closed unsaved.

### FOUND AND NOT FIXED: a planner answer that fails to parse is thrown away — 20260915_162934

That run died at the plan stage on `designPlannerAgent failed to produce valid
output after repair`, both attempts `Expecting ',' delimiter` (line 44 col 22,
then line 32 col 22). The endpoint answered a probe in 0.6 s minutes later, so
this is the model's output, not an outage.

**The text that failed to parse is recorded nowhere.** The run directory holds
the two `requirementsAgent` steps and the summary, and nothing of either planner
answer — `log` is written once a turn has produced a decision, and a turn that
never parses produces none. So whether this is a one-off or a repeatable escaping
defect (an unescaped quote inside a step string is the usual shape of that error
at that column) cannot be answered from the record, which is this file's primary
debugging tool. The fix is to write the raw text beside the `PipelineError` before
re-raising, the device `_execute` already uses for a bridge failure. Not built
here: one run, and a round that already carries its fixes.

### Five live runs on the fixed code, and what stopped each build — 2026-09-12 to 09-15

Same brief — *"Design a small hinged box with a lid that opens."* — and the same
configuration (`nvidia/nemotron-3-super-120b-a12b` +no_think) throughout, with the
dimension pause answered *80 x 60 x 45 mm on the outside ... 3D printed* when asked.

| run | code | reached / ended | what stopped the build |
|---|---|---|---|
| `20260912_133121` | preflight + position rendering + filing tier | finished / completed | plan step 5: `fillet_edges` cannot select vertical edges; the hand-written fillet hunted corners at (0,0)..(80,60) on a centred block |
| `20260912_142100` | same | killed by an OS reboot, no summary | **`[hinge]` built at step 39** (Box 3 holes, lid 2, pin 0), lost to delete-and-rebuild; then the R2 fillet collapse |
| `20260915_162934` | + fillet guard | plan / failed (PipelineError) | the planner returned unparseable JSON twice |
| `20260915_164001` | + fillet guard | stopped by hand | `[make_component]` on Fusion 2705's Part-intent startup document |
| `20260915_172014` | + design intent | finished / completed (1 body) | plan step 4, the lid: an off-centre rectangle `extrude_rectangle` cannot place, hand-written on the invented `setStartExtent` three times |

Four things come out of the five, read together:

- **The 10x did not recur in any of them.** The one ten-times-looking result, the
  3.3 mm box, is the fillet collapse above rather than a unit error.
- **The new preflight check never fired live**, and the honest reason is that no
  builder hand-wrote a parameter table in these runs: every one used
  `[user_parameters]`. It is insurance against the route `20260912_013504` took,
  not the reason these runs were clean.
- **No build produced a working hinged box, and the capability gaps are why.**
  Both builds that ran to the end (runs 1 and 5) stopped on a step the catalog
  cannot express — vertical-edge fillets in run 1, an off-centre lid in run 5 —
  hand-written instead and failing on API guesses. That is the first of the
  four gaps below measured as the live bottleneck rather than as a share of the
  record, and it is the thing to build next: an x/y placement slot on
  `extrude_rectangle` and a `where` that selects vertical edges.
- **The harness changed twice under the runs.** An OS reboot killed run 2, and
  Fusion auto-updated from 2704.1.53 to 2705.1.15, which is what surfaced the
  design-intent defect. `fusion_api_surface.json` was probed on 2704 and this
  worktree has none at all, so `_unknown_member_names` was silent on
  `setStartExtent` — re-probe on 2705 before relying on that check.

`python fusion_selftest.py` on Fusion **2705.1.15**, on the final code (2026-09-15): **262 PASS,
3 FAIL**, and none of the three is this work — `pattern_rectangular`'s 6-for-a-2×1 (both lines) and
the vision model no longer listed on this account. Every `fillet_edges` and `chamfer_edges` group
passes, so the consumed-part guard refuses nothing a real group asks for, and the hinge and
hinged-box groups pass on the first Fusion 2705 run of either.

### Half the builder's scripts are hand-written on a FULLY MARKED plan, and four missing capabilities are why

Asked separately from the 10x bug: `geometryAgent` takes the large majority of
every run's calls, so why is it still writing raw script when the planner is
now marking every step? Both recent runs had **100% marker coverage** — 13 of
13 and 11 of 11 — and both still hand-wrote about half their scripts:

| | 20260912_002353 | 20260912_013504 |
|---|---|---|
| plan steps marked | 13/13 | 11/11 |
| `run_script` decisions | 14 | 35 |
| `run_action` / batched elements | 18 | 29 + 14 |

**The builder is not ignoring the markers.** Classifying all 629 hand-written
`geometryAgent` scripts in the record by what their only mutating effect is:

| | scripts | share |
|---|---|---|
| builds something | 418 | 66% |
| delete-then-rebuild in one script | 94 | 15% |
| PURE TEARDOWN — `deleteMe`, creates nothing | 43 | 7% |
| PURE INSPECTION — reads and prints, mutates nothing | 35 | 6% |
| PURE RENAME — `.name =` only | 11 | 2% |

Four concrete capability gaps fall out of that, and each was confirmed against
`fusion_actions.ids()` rather than assumed:

- **NOTHING IN THE CATALOG REMOVES ANYTHING.** All 35 actions add or modify
  material; `unfile_component` deletes an empty occurrence as a tidy-up and
  that is the whole of it. So a builder that has built the wrong body has no
  action to undo it, and **137 of 629 hand-written scripts (22%) delete
  something**. This is the largest single gap and it is upstream of the 10x
  bug: step 53's hand-written cleanup is the **only script in the entire
  record** that deletes a user parameter (AST-verified, 1 of 942), and
  destroying that table is what forced the hand-written re-creation the new
  check now catches.
- **NOTHING RENAMES A BODY.** Only `combine.result_name` exists, added in
  PR #172 for its own reason. 11 pure renames, and this file already records
  the friction twice — a builder hand-wrote `BaseExt` to `Base` because
  `shell_body` keeps the name the plan changed.
- **`fillet_edges.where` is `('all', 'top', 'bottom')`**, so "fillet all
  external VERTICAL edges" — which is what both these plans asked for — is not
  expressible. This file already records that exact gap stalling PR #177's
  first finished hinge; it recurred here and cost four more hand-written
  attempts.
- **`extrude_rectangle` is centred on the origin.** It has `base_z_mm` but no
  x/y placement, so a lid inset by a clearance on three sides and flush at the
  back — which is the ordinary hinged-box shape, because the hinge needs the
  back flush — cannot be asked for. That is what the 16 hand-written lid
  attempts in `20260912_013504` were doing.

**NOTHING WAS BUILT FOR ANY OF THE FOUR, deliberately.** Each is a new action
or a new slot, and this file's own base rate for a catalog action's first
contact with real Fusion is **6 of 29 broken outright** — so four unverified
capabilities bundled beside a measured preflight fix would make one PR's claims
uneven in exactly the way this record keeps warning about. The teardown gap is
the one with both the highest frequency and a traceable causal link to the
reported bug, and it is the one to do next.

**And do NOT answer it with a preflight check.** "Deleting a user parameter is
wrong" was considered and refused: it is a JUDGEMENT, not a certain claim — a
parameter nothing drives can reasonably be deleted — and the new check beside it
blocks only because its claim is exact. One observed case is not grounds for
blocking on a judgement, which is the tiering rule this file applies everywhere
else.

**What the classification does NOT say** is how much of the hand-written half
is recovery from a defect rather than a missing capability. In
`20260912_013504` most of it plainly is: 28 of its 35 hand-written scripts come
after step 54 and are attempts to fix the 10x lid, so the preflight fix should
remove most of that run's hand-written load on its own. Re-measure the split on
a run that does not start from a corrupted table before reading these shares as
a standing property of the builder.

### Two of the four gaps, built — and `bottom` was never the answer to either

The section above names four capability gaps and says plainly that NOTHING was
built for any of them, because this file's base rate for a catalog action's
first contact with real Fusion is **6 of 29 broken outright** and four
unverified capabilities beside a measured preflight fix would make one PR's
claims uneven. Two of the four are built here, on their own, and they are the
two the five-run table measures as the LIVE bottleneck rather than as a share
of the record: **both builds that ran to the end stopped on a step the catalog
could not express**, hand-wrote it, and died on an API guess.

**`where` gains `vertical` and `outer_vertical`.** It was `('all', 'top',
'bottom')`, so *"fillet the four exterior vertical edges of 'Base'"* —
`20260912_133121` step 5, and `20260911_143823`'s last step before it — could
not be asked for at all.

**`bottom` was never the answer, and the reason is worth knowing because it
reads like one.** A vertical edge's `minPoint.z` IS the body's own low water
mark, so `bottom` has always matched every vertical edge along with the base
loop. It is over-inclusive for the word, and **this round left it alone**: it
was the behaviour every live self-test run had passed, and changing it would
have been a behaviour change bundled into a capability addition, which is the
thing this record keeps warning about. It was pinned as it WAS rather than as
its name reads, so the next person to notice would find a test saying so
instead of a bug. Run 2 below then measured what that costs, and the round
after narrowed it — see **`bottom` now means the base plane**. Read this
paragraph as the decision that round took, not as the behaviour today.

**THE SPLIT BETWEEN THE TWO NEW VALUES IS NOT DECORATION.** On a SHELLED body
`vertical` takes the cavity's corners too, and a 2 mm wall carries an outer and
an inner corner 2 mm apart: round both at R2 and the two rounds MEET and
consume the corner — which is the collapse `20260912_142100` logged at step 82
and the reason the consumed-part guard exists. So on the shape this was built
for, `outer_vertical` is the safe value and `vertical` is the dangerous one.
That guard's own message has been telling builders to *"narrow `where` to the
outer edges"* since PR #179, **naming a value that did not exist** — the
note-promises-what-the-template-cannot-build defect this file records for
`revolve_curved_profile` and `loft`, arriving in an error string.

Four things are load-bearing:

- **OUTER IS DISTANCE FROM THE BODY'S OWN AXIS, never from the origin.** A
  cavity's corners are strictly nearer the axis than the outside's, which is
  exact for the rectangular and round bodies this catalog makes. It is NOT
  exact for a body whose outer corners sit at different radii (an L-bracket),
  where it takes only the farthest — and that under-selects, which is the safe
  direction: fewer edges are rounded, the empty-selection and face-count guards
  still hold, and the printed line names how many of how many were taken so a
  wrong pick is visible in the log rather than silent.
- **ONE PICKER, NOT TWO COPIES.** `EDGE_PICK_FN` is shared by `fillet_edges`
  and `chamfer_edges` because the pair has drifted before — `chamfer_edges`
  shipped without the empty-selection guard its sibling had, on the MORE
  requested of the two. The test asserts they share it rather than that each
  happens to say the same thing today.
- **Squared distances, compared without a square root**, so this needs no
  `import math` in a template that would otherwise not have one.
- **It reads `boundingBox` and nothing else** — the same surface this pick has
  always used, so it adds no API the record has not already executed.

**`extrude_rectangle` gains `center_x_mm` / `center_y_mm`**, the names `hole`,
`cut_pocket` and `counterbore` already use for a position in this plane. Every
block this catalog made was centred on the origin, so a lid inset by a
clearance on three sides and flush at the back — the ordinary hinged-box shape,
because the hinge needs the back flush — could not be asked for.
`20260915_172014` stalled hand-writing exactly that on the invented
`setStartExtent`, three times. At 0 the arithmetic is byte for byte what it has
always been, which is what keeps every existing call on the path that has
executed against real Fusion.

**Its placement guard now covers x and y, and that is not symmetry with z.** A
CENTRED rectangle is symmetric about both axes, so a sketch plane whose axes
were swapped or reversed drew the IDENTICAL loop and nothing could tell —
`sweep_handle` and `revolve_profile` each shipped exactly that defect on a
plane that had "worked" for a symmetric case. The moment a centre is off-origin
the mistake has somewhere to show. A rounded corner is tangent to both sides
and so moves no extent, which makes the check an identity rather than a
tolerance.

**Executed rather than grepped**, and 17 of 17 mutations fail the suite.
`_pick_run` drives the real templates over stub edges carrying real geometry
and reports WHICH edges were taken, because an AST check that finds a
comparison is satisfied by a selection that takes the wrong ones. **Two were
MISSED first and both were the check being vacuous rather than the code being
wrong** — every fixture box was centred on the origin, so "measure the radius
from the origin" agreed with "from the body's axis" on all of them; and the
refusal check matched `where=vertical`, which the message interpolates anyway,
so it passed with the description dropped outright. The first is fixed by a
box placed at (100, 50), which `center_x_mm` is what makes buildable.

**And the `extrude_rectangle` stub had never executed the rounded-corner branch
at all.** `_Stub` answers `arcs.count` with another stub, which is never 4, so
every call with `corner_r_mm` set raised *"produced N arcs, not 4"* and the
whole branch was unreachable. It matters now, because a tangent arc moving no
extent is the premise the placement check rests on: if that were wrong the new
guard would fire on every rounded block.

**The builder sheet's bound goes 55,500 -> 56,000**, deliberately and with the
reason recorded beside it: these are SLOTS on actions that already exist, so
nothing here is the index growing, and they are trimmed with their action for a
plan that does not mark one.

#### EXECUTED AGAINST REAL FUSION — 2705.1.15, 2026-09-16

`python fusion_selftest.py` with the add-in stopped and re-run from this
checkout: **279 PASS, 2 FAIL**, and neither failure is this work — both are
`pattern_rectangular`'s 6-elements-for-a-2x1, the quirk this file has recorded
since it was found and deliberately refuses to fudge. Both new groups pass on
their first live run, with no template change:

| group | declares | result |
|---|---|---|
| a shelled box: only the OUTER vertical corners rounded | 1 body | pass |
| a lid placed off-centre: inset three sides, flush at the back | 2 bodies | pass |

**A body count is not the whole of the proof here, so both were measured
directly** in a scratch document, closed again. On a shelled 80 x 60 x 43 box
with a 3 mm wall — 24 edges, 11 faces:

| `where` | edges taken | what it said |
|---|---|---|
| `all` | 24 | every edge |
| `top` | 8 | the top edges |
| **`bottom`** | **8** | **the base loop AND the four outer verticals** |
| `vertical` | 8 | 8 of 24 edges — the outer four and the cavity's four |
| `outer_vertical` | **4** | 4 of 8 vertical, at **r=50.0 mm** from the axis |

`r = sqrt(40^2 + 30^2)` is exactly 50.0, and the `bottom` row is the
over-inclusion this section describes, confirmed live rather than reasoned
about: it is why `bottom` was never the way to ask for the vertical edges.

The lid, on the same bridge:

    Lid volume 9401.0 mm3, 79.0 x 59.5 mm footprint, corner R0.0,
      x -39.5..39.5, y -29.5..30.0, z 43.0..45.0 mm
    filleted 4 edges at 1.0 mm — the outermost vertical edges
      (4 of 4 vertical, at r=49.5 mm from the axis); faces 6 -> 10

Inset 0.5 on three sides and **flush at the back at y=30.0**, standing on a box
that ends at 43 — the shape a hinge needs, landed to the millimetre. Two things
that could only be settled here: the placement guard did NOT fire, so the
offset construction plane's axes ARE the world's, which a centred rectangle can
never reveal; and r=49.5 is measured from the LID's own axis at y=0.25 rather
than from the origin, which is the distinction the origin-measuring mutation
tests.

#### And the builder REACHED FOR IT, live — 20260916_205543

The self-test proves the template executes. What it cannot show is whether a
builder asks for the thing, which is the whole question, since both gaps were
measured as the live bottleneck rather than as a share of the record. Run
`20260916_205543`, same brief and configuration as PR #179's five, step 32:

    thought: Step 5: Fillet the outer vertical edges of 'Base' with radius
             fillet_radius (1.5 mm). Use the fillet_edges action with
             where='outer_vertical'.
    stdout:  filleted 4 edges at 1.5 mm — the outermost vertical edges
             (4 of 8 vertical, at r=36.1 mm from the axis); faces 11 -> 15

**4 of 8 on a shelled box** — the outer four taken and the cavity's four left
alone, which is the whole reason the two values are separate. `r=36.1` is
`sqrt(30^2 + 20^2)` for a 60 x 40 box, so it is measured from that body's own
axis. This is the same plan step that `20260912_133121` hand-wrote, where the
script hunted corner edges at (0,0)..(80,60) on a centred block, found zero,
and stalled the build.

**Both `extrude_rectangle` calls passed `center_x_mm`/`center_y_mm`
explicitly**, at their defaults, from the builder's first body-maker call — so
the slots are visible and used even where this particular plan needs no
offset. The new placement line is in the live output too:

    BasePlate volume 7200.0 mm3, 60.0 x 40.0 mm footprint, corner R0.0,
      x -30.0..30.0, y -20.0..20.0, z 0.0..3.0 mm

**THE BUILD COMPLETED ITS WHOLE PLAN, which no run on this brief had done.**
Step 39 is `done` after all fourteen steps — base, side walls, lid, thumb
notch, both fillets, `[hinge]`, two `[make_component]`s, `[joint]` and
`[joint_limit]` — 31 scripts with 8 failures in 32 minutes. `summary.txt`
records `build attempts: 1. geometry done`. The run itself then ended
`failed (PipelineError)` in the REBUILD, for a reason that is none of this
work's: see the teardown below.

**The reviewers are fast now, and that is the vision default rather than
anything here.** `analysisAgent` cost **12.4 s** and `critiqueAgent` **13.8
s** in this run, against the **1646.8 s** and **1553.3 s** this file records
for `20260813_233134` — the run that motivated `model_bench.py --vision`.
Both stages ran; neither degraded to text-only.

**And what the inspector said was mostly wrong.** It failed the part on D6 for
"no flat base (base 0 mm2)" — the bodies are inside components by then — on D9
for an H/D ratio "outside the **Coffee mug** family band" on a hinged box, and
on the claim that "critical steps (11-14) were never reached", which the
logged responses show succeeded. That is the same shape this file already
records for `20260911_143823` ("the lid not standing") and `20260910_181603`
("the base lying on its side"), now on a working vision model, so it is the
stage's judgement rather than a degraded call.

**THE REBUILD DIED ON THE TEARDOWN GAP, which is the one this file already
names as next.** The critique's fixes sent the builder back, and its first
move was a hand-written script whose own thought reads *"Starting from
scratch: clear existing geometry to ensure a clean build per the approved
plan"* — deleting every occurrence, every body, all **16 sketches** and every
user parameter. On a parametric design each `deleteMe()` forces a recompute,
and Fusion sat at **171-173% CPU for over five minutes** without returning,
so the bridge timed out at 90 s and the run ended. Measured, not inferred: the
add-in logged the request and never logged a result, and Fusion was busy
rather than idle, which rules out the dialog and the App Nap causes this file
documents. It is the "NOTHING IN THE CATALOG REMOVES ANYTHING" gap — 22% of
all hand-written scripts — arriving as a wall-clock failure rather than as a
wrong part, and it is also the script class this file warns destroys the
parameter table.

**A THIRD GAP IS WHAT THIS RUN ACTUALLY FOUGHT, and it is not either of
these.** Plan step 4 asks to shell a block "removing the top and bottom faces"
— a tube — and `shell_body.open_face` is a single enum. The builder said so
itself, in the first person, the way `20260912_133121` did about vertical
edges:

    Step 4: Shell WallBlock, removing top and bottom faces ... note it only
    removes one face. We need to remove both top and bottom. We'll call the
    action twice

Calling it twice fails, because the second shell meets an already-hollow body.
That cost **seven turns** (steps 11, 12, 16, 17, 20, 21, 22) plus a delete and
a rebuild, before the builder escaped it at step 24 with `extrude_rectangle` +
`combine` — CONSTRUCTION_STRATEGY's own SUBTRACT THE NEGATIVE, reached without
being told. Read that as the fourth capability gap arriving on schedule rather
than as a defect in this work, and as the reason a gap costs a build even when
the builder eventually routes around it.

**One gate finding in that run was junk and was acted on.** Its last round
demanded `thumb_notch_depth` be raised to "at least 25mm" on a 3 mm lid — the
finger-clearance floor applied to a notch rather than to an opening fingers
pass through, which is the narrowing PR #178 already made for the bare word
`finger`. Step 28 spent a turn setting it and failed. Not this work's, and not
fixed here.

#### Run 2 reached it by a different route, and found what `bottom` costs — 20260916_220103

Same brief, same configuration, answered 80 x 60 x 45. Its plan shells only the
TOP face, so it never met run 1's tube problem, and its build also finished:
`done` at step 36 in 24:51, with base, lid, hinge pin and joint.

**The collapse guard fired live, on the exact geometry the split exists for.**
The gate talked the planner out of `outer_vertical` and into `where=all` after
the hinge (see below), the builder sent it at R2 on a 2 mm wall, and:

    ValueError: the fillet CONSUMED the part: Base went from 43.0 to 3.3 mm
    along z ... Use a radius under half the thinnest wall, or narrow `where`
    to the outer edges — resending this cannot succeed

**3.3 mm** is the same number `20260912_142100` step 82 and `20260910_130331`
each reached, here refused instead of reported as success. The discrimination
is right too: the identical `where=all` R2 call SUCCEEDED on `LidBlock`, a
solid 2 mm plate with no cavity, and was refused on the shelled `Base`.

**And the builder then took the remedy, which this PR is what makes
followable.** Its next thought: *"Perform fillet on Base and LidBlock with
radius 1.5mm, targeting bottom and outer_vertical edges"*. Before these values
existed, "narrow `where` to the outer edges" named nothing.

**THE FIRST EVIDENCE THAT `bottom`'S OVER-INCLUSION IS HARMFUL AND NOT MERELY
MISNAMED.** That pair of calls — `where=bottom` then `where=outer_vertical` on
the same body — is a sensible finishing sequence and it cannot work, because
`bottom` has ALREADY taken the four verticals. The first call rounded 8 edges
(faces 11 -> 23) and the second came back
`FILLET_NO_EDGE_FOUND - No fillet edge found`, having nothing left to round.
Recorded, and fixed in the round after. Narrowing `bottom` is a behaviour
change to code every live self-test had passed, so it did not belong in a round
whose whole argument was that it only ADDED values. What this run supplied is
the measured case a later round would need — a naming quibble does not earn a
behaviour change and a blocked finishing pass does. See **`bottom` now means
the base plane** below.

**It finished.** `ended: completed`, `reached: finished`, 5 bodies in ABS —
build attempt 1 `done` at 27 steps / 24 scripts / 5 failures, the rebuild
stalled, and the materials phase "stalled" on the no-progress guard, because
applying a material adds no timeline entry (since fixed: **The materials phase
is not a stall**). 51
calls, 1,304,656 tokens, 2615.7 s of model time. Both of this round's runs
therefore got a build through, and the ledger now reads 4 runs on this
configuration, 3 completed.

**The gate is what removed `outer_vertical` from this plan.** Its first round
objected that step 6 filleted *before* the hinge and demanded the fillet be
moved after it — the opposite of what run 1's gate said, and the opposite of
the order `_finish_after_hinge_findings` and `[hinge]`'s own note ask for. The
planner complied, putting `where=all` after both the hinge AND
`make_component`, at which point `_filing_order_findings` blocked it as
unreachable. The third round then corrected itself, naming the right fix —
*"fillet only outer_vertical edges before hinge"* — but the revision cap had
been reached and the plan built as it stood. So the arithmetic protected the
run from its own reviewer, twice, and the reviewer's advice cost the plan the
safe value.

**Two harness guards fired correctly on the way**, both refusing rather than
truncating: `run_actions` was sent **8 actions** and answered *"8 actions is
more than the 5 one call may run. Send the first 5 and the rest next."*, and
every gate round's blocking findings were the arithmetic's rather than the
reviewer's.

**One shape defect worth a future round:** this reviewer emitted its `issues`
as a list of DICTS (`{'issue': ..., 'fix': ...}`), which reaches the planner's
feedback as a Python repr. `AGENT_OPTIONAL_FIELDS` types `issues` as a list and
does not check the ELEMENT type, so a list of dicts passes the boundary exactly
as a list of strings does.

**The `outer_vertical` tolerance is LINEAR, and it was not at first.** Held as
a squared radius the `0.0005` slack read in cm-squared, which at a 50 mm corner
is five ten-thousandths of a millimetre — far tighter than the comment beside
it claimed, and a tolerance whose real size depends on how far out the corner
happens to be is not one anybody can reason about. Found by re-reading the
rendered template rather than by a test, because every fixture is symmetric
enough that both readings agree.

### `bottom` now means the base plane — 2026-09-17

The round above added `vertical` and `outer_vertical` and deliberately did not
touch `bottom`, on the stated grounds that it only ADDED values. It also left
the argument for narrowing on the record, and this is that change: **one
clause**, from the edge's low end to its high one.

```python
# was: every edge that REACHES the bottom
[e for e in _all if e.boundingBox.minPoint.z <= _lo + 1e-6]
# now: every edge that LIES in the base plane
[e for e in _all if e.boundingBox.maxPoint.z <= _lo + 1e-6]
```

**A vertical edge's `minPoint.z` IS the body's own low water mark**, so the old
test matched all four corners along with the base loop. Measured live on a
shelled 80 x 60 x 43 box, `bottom` returned **8** edges where the word names 4.

**What made it worth changing is a cost, not a naming quibble**, and that is
the whole bar this file sets for touching working code. `20260916_220103`'s
builder was refused by the collapse guard, took its advice, and sent
`where=bottom` and then `where=outer_vertical` on the same body — a sensible
finishing sequence. The first rounded 8 edges (faces 11 -> 23) and the second
came back `FILLET_NO_EDGE_FOUND`, with nothing left to round. A value whose
over-inclusion silently eats the next step's work is a defect rather than a
misnomer, and **`chamfer_edges` defaults to `bottom`**, so this is the most
exercised path in the pair rather than a corner of it.

Four things are load-bearing:

- **THE HIGH END IS THE WHOLE TEST.** `maxPoint.z <= _lo` implies the low end
  is there too, so it states "this edge lies at the bottom" in one comparison
  and needs no second clause to go stale against.
- **`top` NEVER HAD THE SAME BUG**, and is untouched byte for byte. It tests
  `minPoint.z >= max(minPoint.z)`, and a vertical edge's minPoint sits at the
  BOTTOM, so it has never matched one. The asymmetry in the old pair was real
  and only ever ran one way.
- **A BODY WITH NO FLAT BASE IS NOW REFUSED RATHER THAN GUESSED AT.** A cone on
  its apex has no edge in its base plane, and the old test picked its lateral
  seam — an edge that reaches the low water mark and is not a base edge by any
  reading. It reaches the empty-selection guard instead, which names `where`,
  the description and the body's total edge count. That is the direction this
  file always takes: a refusal that says what it looked for beats a finishing
  pass on whatever happened to hang down.
- **THE DESCRIPTION CARRIES A COUNT**, alone among the five values, and the
  reason is this round rather than symmetry: `bottom` is the one value whose
  selection has MOVED, so a log has to show what it really took. It reads
  `the edges in the base plane (4 of 12 edges)`, which states the rule in the
  line a builder gets back.

**EXECUTED rather than grepped**, on the stub that carries real edge geometry
and reports which edges came out — the same harness the two new values use,
because an AST check that finds a comparison is satisfied by a selection that
takes the wrong edges. Twelve new assertions across the pair: the base plane
and not the verticals, every picked edge really AT the base, the count in the
description, a shelled box still yielding only the outer base (its cavity floor
stands a wall above the base plane), the no-flat-base refusal, and the run-2
pairing as the property it actually is — **the two selections are disjoint and
neither is empty**.

**All 4 mutations fail the suite**: the old `minPoint` test put back, the count
dropped from the description, the comparison made against the high water mark,
and the tolerance widened to a millimetre.

`fusion_selftest.py` gains the group that proves the remedy live — *"a
finishing pair: the base plane, then the outer corners"*, a shelled box
filleted `bottom` and then `outer_vertical`, declaring **1 body**. The body
count is not what makes it worth running: against the old picker the SECOND
step raises, so the group is red for the exact reason run 2 was.

#### EXECUTED AGAINST REAL FUSION — 2705.1.15, 2026-09-17

`python fusion_selftest.py` with the add-in running and no reinstall — the
picker is client-side, so it travels over the bridge with each request and the
installed add-in never holds a copy of it. **288 PASS, 2 FAIL**, and neither
failure is this work: both are `pattern_rectangular`'s 6-elements-for-a-2x1,
the quirk this file has recorded since it was found and deliberately refuses to
fudge. The new group, *"a finishing pair: the base plane, then the outer
corners"*, passes on its first live run and leaves the 1 body it declares.

**A body count is not the proof here, so all five values were re-measured
directly** on a shelled 80 x 60 x 43 box, wall 3, in a scratch document closed
unsaved — 24 edges, 11 faces:

| `where` | 2026-09-16 | now | |
|---|---|---|---|
| `all` | 24 | 24 | |
| `top` | 8 | 8 | |
| **`bottom`** | **8** | **4** | and **none of them vertical** |
| `vertical` | 8 | 8 | |
| `outer_vertical` | 4 | 4 | at r=50.0 mm from the axis |

The `bottom` row is the change, measured rather than reasoned about: `4 of 24`
against the 8 the same box returned the day before. The other four rows are
byte-identical behaviour and read identically.

**And the pairing run 20260916_220103 could not make**, on that same geometry,
both calls at R1:

```
filleted 4 edges at 1.0 mm — the edges in the base plane (4 of 24 edges); faces 11 -> 15
filleted 4 edges at 1.0 mm — the outermost vertical edges (4 of 8 vertical, at r=50.0 mm from the axis); faces 15 -> 23
FINAL bodies=1  faces=23  z 0.0..43.0 mm
```

**It lands on the same 23 faces run 2's FIRST call reached alone**, from the
same 11 — a different box by a couple of millimetres, and the same topology, so
the counts are comparable. That is the whole point rather than a coincidence:
the same eight edges get rounded either way. The old picker did all eight in the first call
and left the second nothing to find; the new one does four and four, which is
what the builder asked for. The body is still 43 mm tall, so nothing collapsed.

### The dead vision model was a `.env` override, not the default — 2026-09-16

PR #179 recorded `NVIDIA_VISION_MODEL` failing the self-test because
`nvidia/nemotron-nano-12b-v2-vl` "is not currently listed on this account", and
called it a local configuration fact rather than a code defect. Measured, that
is exactly right and worth stating precisely, because the two halves sit in
different files:

| | |
|---|---|
| `llm.py`'s DEFAULT | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` |
| the MAIN checkout's `.env` | `NVIDIA_VISION_MODEL=nvidia/nemotron-nano-12b-v2-vl` |
| that model, on `client.models.list()` | **NOT LISTED** (82 models are) |

So the shipped default is already a model this account can reach, and the
degradation comes from a gitignored override that pins the model the default
moved away from. **Nothing in the repository needs changing**, which is the
answer this bench exists to be able to give with evidence rather than by
reading the catalogue.

`python model_bench.py --vision`, on a real 387 KB ISO render, one sample each:

| model | ok | seconds |
|---|---|---|
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` (the default) | yes | **10.9** |
| `meta/llama-3.2-11b-vision-instruct` | yes | 11.8 |
| `google/gemma-3-12b-it` | NO | 0.1 (404) |
| `nvidia/llama-3.1-nemotron-nano-vl-8b-v1` | — | NOT LISTED |

Two things to carry forward. There is a **working alternate 0.9 s behind the
default**, which is the useful half of the table — somewhere to go without
re-running anything. And `google/gemma-3-12b-it` returned **404 while being
listed**, which is the third time this file has recorded that shape: being in
the catalogue is still not being enabled for the account, and the probe remains
what decides.

`--candidates` was deliberately NOT used: two of that shortlist,
`meta/llama-3.2-90b-vision-instruct` and `google/gemma-4-31b-it`, are already
measured here at **1513 s** apiece — the full `max_retries=4, timeout=300.0`
budget — so re-probing them would have cost most of an hour to reconfirm a
number this file already carries.

### A list slot refused the only shape an agent naturally sends

`namelist` and `numlist` did `str(value).split(",")`, so a JSON array
stringified to `"['base_dia', ...]"` and split into `"['base_dia'"` — not an
identifier. The step then failed on its FIRST element with a message about
quoting rather than about shape. **23 logged steps died that way**, 21 on
`names` and 2 on `values_mm`, every one of them a build's opening action at the
50-1000 s a call this endpoint measures.

Nothing said which shape was wanted either: `_slot_lines` rendered
`names: parameter names` and stopped, so there was no way to get it right
except by being corrected afterwards. `points` had taken both shapes since it
landed; this is that precedent applied to the two kinds that predate it. Both
shapes now render byte-for-byte the same script, every element is still
validated one at a time (a name carrying code inside an ARRAY is still
refused), and the builder's view states the shape.

### Ten rejections were about how the text was WRAPPED

`20260905_205055` step 27 sent a whole correct script whose newlines were still
the two characters `\n`, and preflight answered *"unexpected character after
line continuation character"* — a message about the artifact rather than about
the script, so the next turn had nothing to act on. Step 18 sent one whose
first line was flush and every line after it indented two spaces, which is what
a model writing into an indented JSON block emits. Across the record that is 7
and 3 rejections.

`llm.normalise_script` repairs both. **The guard is the whole design**: a
repair is attempted only when the script as sent does not parse, and kept only
when the repaired text does — so a script that runs today is never touched, and
the alternative in every case this fires is a certain rejection. Every
transformation is pure re-formatting, which the tests assert by comparing PARSE
TREES rather than text.

Deliberately NOT a general repair. Nothing here fixes a missing colon, an
unbalanced bracket or an unterminated string: those are the script being wrong,
`check_script` says so precisely, and guessing at them would be the silent
rewrite the guard exists to rule out — a genuinely broken script is still never
sent, driven through the real builder.

Three traps, all found by mutating rather than by reasoning. **Unescaping runs
first and on its own** rather than as one entry in a list of alternatives,
because a script can arrive both escaped and indented — and with the two
combined into single entries, deleting either individual repair left the suite
green. **A leading blank line is not "the first line"**: an escaped script
opens with one where its leading `\n` was, and counting it as the first puts
the flush opening statement into the set whose shared indent is measured, which
comes out zero and silently repairs nothing. And **two guards were deleted
rather than tested** — a first-line-is-flush test and a shared-indent-is-zero
test, both decided twice by the parse guard, which is the branch-no-test-can-
fail-on rule this file already applies to `_stall_reason`'s floor and the sweep
breach guard.

The case that catches the early return is the one worth keeping: **a bracket
continuation**, which is valid AND stays valid when flattened, so every other
guard lets it through. Without the early return that script is rewritten and
the run log carries a note claiming a repair on a script that was never broken.

**And both call sites are pinned.** Every unit check against `normalise_script`
passes with the call deleted from `run_builder` — the miss this file records
for the settled-row chip at `_settle` — so `test_actions` drives the real
builder and asserts on the text that reached Fusion, and `test_contracts` pins
both senders off the AST, since a source grep for this is satisfied by the
comment explaining the bug.

### What was NOT changed, and why

**The 53 preflight rejections for a member no class in this Fusion has are
preflight working**, not a defect to fix here: `_unknown_member_names` already
answers with the closest real member and, for an invented Java-style setter,
with the rule that Fusion exposes values as properties. The same goes for the
25 undefined names. Those are the model guessing at the API and being stopped
before it costs a Fusion round-trip, which is what that check is for.

## A run never checked the add-in it was about to build through

`ensure_fusion_ready()` checks that `fusion_response.json` EXISTS — that the
add-in ran at some point. It says nothing about whether the copy Fusion is
holding is the one this checkout expects, and Fusion keeps a loaded module in
memory until the add-in is stopped and re-run, so a correct file on disk
changes nothing by itself.

Everything needed to answer this already existed and nothing called it.
`HELPER_PROBE` has lived in `fusion_selftest.py` since that file was written,
but no RUN invokes it; `missing_injected_helper` is purely reactive, firing
only after a script has already failed. So a stale bridge was discovered one
wasted build step at a time, at a measured 60-1000 s each.

**The record carries 18 `NameError: poly / profile_of` failures across 6
runs**, and that is the cheap half of the cost. The expensive half is silent: a
stale bridge also omits `bbox_fill` and `base_footprint_mm2` from the state it
exports, which makes **D4 and D6 inert** — 7/9 MEASURED quietly becomes 5/9
while the run goes on reporting the coverage it no longer has. This file
already called it one root cause that looks like three bugs; what was missing
is that nothing looked.

`check_addin_current()` runs the probe once, before anything is built. Four
things are load-bearing, and all 7 mutations fail `tests/test_pipeline_flow.py`:

- **It RAISES rather than warning**, which is not this file's usual bargain. A
  missing file picker costs a dialog and a missing `caffeinate` costs a sleep
  timer, so both degrade; a stale bridge costs the whole run. Warning would put
  the notice on screen and then spend the next 36-61 minutes anyway, because
  the user cannot repair the add-in without stopping the run they just started
  — and the repair is ten seconds of Stop/Run.
- **`[]` and `None` are different answers and must not be conflated.** `[]` is
  asked-and-fine; `None` is "no recognisable answer came back", which is what
  an older add-in printing nothing looks like. Reading `None` as `[]` lets
  exactly the configuration this exists to catch report a clean bill, and
  reading it as "stale" would stop a run on a guess. Only a POSITIVE report of
  missing names stops anything.
- **It is before `start_in_clean_document`**, because a bridge that cannot
  build is not worth creating a document for — and inside `run_pipeline`'s
  `try`, so a run that dies here still writes its `summary.txt`.
- **A bridge fault is swallowed and a CANCEL is not.** A dead bridge is left to
  `refresh_state` a moment later, which says something more useful about it
  than this function could; a stop request is not a bridge fault, the same
  distinction `stage_research` draws.

One pre-existing assertion had to change and the change is worth knowing.
`test_pipeline_flow` pinned the fresh-document move as `SCRIPTS[0]` under the
label *"before any AGENT script"* — true only while the harness sent nothing of
its own. It now asserts what it always meant: among the scripts that are not
the harness's own probe, the document move is first. Weakening it to "somewhere
before" would have lost the guarantee; the probe ordering is pinned separately.

The trap worth recording: the bridge-fault case was first asserted as *"the
message is not the stale one"*, which an ESCAPING `PipelineError` also
satisfies — so the mutation that lets it escape went undetected. It asserts the
run completes.

`AI_CAD_CHECK_ADDIN=0` turns it off.

## `pattern_rectangular` asked Fusion for 2 bodies and got 6, and nothing noticed

`fusion_selftest.py`'s first-ever live run (see the neck-orientation section
above) surfaced a second defect, in a different part of the catalog: the
group chaining `extrude_rectangle → chamfer → fillet → hole → cut_pocket →
counterbore → pattern_rectangular` left **6 bodies where the test expected
2**. Every action had individually printed `ACTION OK`, so this was the
"every action reported success, so something built the wrong thing quietly"
shape CLAUDE.md already names for the shell bug — found in a different
action this time.

Bisected live against real Fusion (2704.1.36) rather than by reading the
template: every step up to and including `counterbore` held the body count
at exactly 1, and `pattern_rectangular` alone took it from 1 to 6 on a
`count_x=2, count_y=1` request. Reproduced at `count_x=3` (9) and `count_x=4`
(12) — a consistent **3x**, and confirmed with **zero project code
involved**: a rectangle built from raw `sketchLines.addByTwoPoints` calls (no
`poly()`), patterned with a bare `RectangularPatternFeatures.createInput()`
call (no `val_mm()`, no `itemByName()`), still produced 6 elements for
`quantityOne=2`. Every property read back off the
`RectangularPatternFeatureInput` before `.add()` — `inputEntities.count`,
`quantityOne`, `quantityTwo`, `patternDistanceType`, `isSymmetricInDirection*`
— was exactly what was asked for. Varying the entity type (`BRepBody` vs the
`ExtrudeFeature` itself), the direction reference (a construction axis vs a
real body edge), and `patternComputeOption` (`Adjust`/`Identical`/`Optimized`,
all three tried) changed nothing: 6 every time. This is Fusion's own pattern
computation on this installation, not anything a script controls.

**The fix is not a fudge factor.** Given a clean, exact 3x, the tempting
"fix" is requesting `ceil(desired / 3)` and letting Fusion's own tripling
land on the right number. That would be the same mistake this file has
already recorded costing a run twice over — a compensation tuned to what ONE
machine's Fusion happens to do, which would silently build the WRONG count
on any installation where this quirk does not hold, converting an observable
failure into a plausible-looking wrong success. The template instead checks
the EXACT expected count (`before + count_x * count_y - 1`), not merely
`after > before` — that weaker check reads 6 as success, since 6 is not
`<= 1` — and raises naming the mismatch, with the actual fallback: copy the
body by hand with `copyToComponent()` and a `moveFeatures` translation
instead of `rectangularPatternFeatures`. `tests/test_actions.py` pins the
tighter check by source, and it was confirmed to pass on the weaker
`after <= before` guard alone before this landed — proving the older guard
would have read this exact live failure as a clean success.

## A grip is not a loop, and half of every D3 this system ever measured was a false alarm

Reported as *"I asked for a tape holder and it wasn't even functional."* The
run is `20260821_121808`, "Design a tape dispenser with a modern, sleek, and
sculptural aesthetic" — 25 calls, 512,904 tokens, 1483 s, dead on a dropped
connection at step 17 with the geometry stalled. Two separate faults, and the
second is much bigger than the run that exposed it.

**The plan built a mechanism that cannot work.** Its own parameters say
`body_length 25 = "roll width + 6 mm margin"` and `body_width 66 = "roll outer
diameter + 10 mm margin"` — so a Ø56 roll, 19 wide — and then step 3 cuts the
Ø25.6 spindle bore **through the full height** of a 40 mm block. The bore is
sized from the roll's CORE and is drilled across the roll's DIAMETER, so the
Ø56 disc that hangs off it has to lie in a 25 × 66 slot. It does not fit and
there is no cavity for it anyway: the part is a solid block with a hole in it.
Every measured check passed the pieces that were built.

**Nothing upstream could have caught it, because the object was outside the
knowledge entirely.** `FAMILIES` held ten entries, all vessels and stands, so
`resolve_family("tape dispenser")` returned `None` — and that dict's own
comment states the consequence: *"A family that fails to resolve costs nothing
(its checks are skipped)."* `FUNCTIONAL_FIT` derives a vessel's cavity in four
lines and gives one sentence to everything else (*"a phone slot takes the phone
plus its case, a hook takes what hangs on it, a boss takes its screw"*), with
no derivation and **nothing anywhere about an article that TURNS**. The planner
had no rails and invented a plausible-sounding, geometrically incoherent
mechanism, exactly as `PROPORTION_LIBRARY` exists to stop it doing for
dimensions.

**The first fix was a `Tape dispenser` row in the family table, and it was the
wrong fix.** It works, for tape dispensers, and the next unlisted object fails
in exactly the same way — the purpose of this system is not to make tape
dispensers, it is to make what the user asked for. A table of families is a
CACHE of objects somebody has already thought about, and treating a cache miss
as "no rules apply" is the actual defect. That row was removed again; what
follows replaced it.

**A cache miss now triggers research, which is the mechanism that was already
here and was never reachable from a brief like this one.** `research.py`
exists precisely because "no rule in `design_knowledge` can say how tall *that*
vase is" — and its trigger fired only on a link or a proper noun, so *"design a
tape dispenser"* had neither and went straight to the planner. `KNOWN_OBJECTS`
in `design_knowledge.py` is the vocabulary the knowledge can describe, and
`research._unfamiliar` reads a brief for an object it does not cover. Being
absent from that tuple is now the SIGNAL rather than a silent hole, so the
answer to a new object is one research stage instead of a plan built on
invented numbers. Adding a word there is a decision to STOP researching it and
is worth making only once this file really does describe the thing.

Measured over every brief in the logged record: **3 of 34 fire** — the tape
dispenser, a basketball (the run that built one at 749 mm) and a four-door
sedan — and the other **31 stay silent**, including every mug, bottle, cup,
cube and parametric edit. Four ways it stays quiet, and three of them were
wrong on the first attempt and fixed by running the real corpus: a brief naming
no object, a head noun that is a geometric primitive or a pronoun
(`_NOT_AN_OBJECT` — there is no standard cube to look up, and *"make it 20 mm
taller"* is an edit), and `describes()` being asked of the WHOLE brief rather
than the extracted phrase (a comma in *"a nice, usable water bottle"* ends the
phrase at the adjective, and the trigger went looking for "nice"). `describes()`
matches whole words, except that a keyword of six characters or more also
matches inside a compound — the record carries *"make a waterbottle"* twice —
while the short ones stay word-boundary-only, because `cup` inside `cupboard`
would silence a genuinely unknown object.

`FUNCTIONAL_FIT` keeps the half that is general design reasoning rather than a
lookup: **AN OBJECT BUILT AROUND AN ARTICLE IS SIZED BY THE ARTICLE**, name the
article's dimensions as parameters first, and for anything that rotates state
the axis, take the **bore from the core and the space from the outside**, and
leave the swept cylinder empty. What it deliberately does NOT carry is a table
of article sizes — that is the same cache with the same miss, one level down.
It says instead that the article's size is a real fact about the world, that
the harness researches an object it has no entry for, and that a researched
figure outranks the table, which outranks a derivation, which outranks a guess.
`researchAgent`'s prompt gained the matching half: **THE TWO JOBS**, because a
named product and an object CLASS want opposite searches — one wants that
product's own specification and the other wants what such a thing normally
measures, and answering the second the way you answer the first imports one
manufacturer's part number into a generic design. For a class brief it is told
the single most valuable thing to return is the size of the ARTICLE the object
is built around, since that is what the whole part gets sized from and it is
usually a published standard.

**What is still not fixed**, and worth stating plainly: nothing checks
arithmetically that the article fits. The knowledge asks for the article's
dimensions as parameters and the researcher is pointed at them, but until a run
actually emits them there is nothing structured to check — this run's roll
diameter existed only inside a parameter's `description` string and its bore
axis only in the prose of a step. Write that check once a run emits the
numbers; the same condition `_undetermined_arc_findings` waits on.

### The second fault is the one worth remembering

`_loop_findings` fired on this run and reported, **blocking**, that
`DispenserBlock` had no hole through it *"and this plan describes a handle …
which is the difference between a mug and a mug-shaped object"*. The plan
describes no handle. It describes a **3 mm concave thumb recess**, and
`_LOOP_FEATURE` matched the word `grip` in *"providing a comfortable grip"*.

The vocabulary was copied from `geometryAgent`'s own sentence — *"A handle/grip
is a loop you can get fingers through, not a flat plate"* — which means a grip
OF THE LOOP KIND. The bare word means a place the hand goes: a recess, a knurl,
a waist, a band. None of those has a hole in it and all of them are correct.

**Replayed over the whole logged record, the word was wrong every single time
it spoke:**

| trigger | plans matched | described a loop | blocking D3 findings on built geometry |
|---|---|---|---|
| `handle` | 26 | **26** | 21 |
| `grip` | 11 | **0** | **22** |

Eleven plans — a basketball's moulded grip texture, four water-bottle grip
zones, this thumb recess — and **22 of the 43 blocking D3 findings in the
entire record, more than half**, each telling a builder and a reviewer that a
part had no hole through it when none was ever meant to be there. On the two
bottles it is worse than noise: it sends the builder hunting for a handle the
brief never asked for. This is the failure this file says matters most,
arriving at the blocking tier and hiding inside the one D3 check that is
supposed to have *no judgement in it*.

The fix is that a grip word only counts with a loop noun attached
(`grip hole`, `grip loop`, `grip opening`, `finger loop`). Re-measured after
the change: **43 blocking findings become 21, every false positive gone and
every true positive kept** — the standard this file sets for any check, proved
by replay rather than by reasoning.

Three things are load-bearing. **The trade is deliberately toward the false
negative**: a jug whose only word for its loop is "grip" is now missed, and for
a BLOCKING finding that is the right way round — the same bargain
`_properties_called` makes by leaving `count` and `index` out rather than
rejecting a valid script. **The finding no longer assumes a mug**: it names the
feature the plan actually used and says "both ends of the loop", because
"check that the handle arc's two ends" also assumes a SWEPT handle, and neither
reads as anything but a copy-paste to whoever is holding a tape dispenser.
And **the false-positive cases in `test_design_checks` are the three real runs
in their own words**, not invented text.

All three mutations of it fail the suite: re-admitting bare `grip`, dropping
the loop-qualified forms, and restoring the mug wording.

**Eleven mutations of the research trigger fail it too**, and the eleventh is
the one worth recording, because every check written against
`targets().unfamiliar` **passed with the field left out of `Targets.__bool__`**
— at which point `should_research` returns `None`, the stage never runs, and
nothing anywhere says so. It is the same miss this file records for the
settled-row chip at `_settle` and `format_history` at `run_builder`, and the
only assertion that catches it drives `should_research` itself. Assert the
entry point, not the dataclass.

## Builder reliability

The build loop, not the design reasoning, is what makes runs fail to finish.
One observed build spent 8 of 13 steps flailing and never reached the
inspector at all. Two guards, both with tests:

- **Nothing in the system knew how to give up, and that is why runs never
  ended.** The builder's only exits were `done` and the 40-step cap, so an
  operation that simply could not be made to work consumed every remaining
  step: across the 18 logged geometry builds, **7 ended on 5 or more
  consecutive failed scripts**, with dead tails of 19, 15, 12, 10, 7, 5 and 4.
  Then the review loop restarted the builder with a **fresh full cap** however
  badly the last attempt had gone — `20260726_192528`, the one run that has
  ever reached `analysisAgent`, ran 39 steps into the cap, was critiqued, and
  immediately started a second builder for 8 more before the user abandoned it.
  Worst case was 6 builders × 40 = **240 agent calls for one phase**, which at
  the measured 60–1000 s a call is days. Three fixes, and the order matters
  because the first is what made the other two necessary:
  - **`_retry_block` was silenced by its own advice.** It keyed off
    `steps[-1]`, and a `get_state` step is recorded `status: "success"` — so
    the entire block, escalation included, vanished on any step following one.
    Its escalation text says *"call get_state and read what actually exists"*,
    so taking the advice removed the advice. `20260728_224517` ran
    fail → get_state → fail → get_state → fail with the identical
    `'Point3D' object is not callable` **four times** and was never once told
    it was repeating itself. It now judges on the last **script**
    (`_scripts()`), which is also why a `get_state` cannot launder a failure
    streak in `_stall_reason`. **Anything else reading "the last step" inside
    this block has the same bug** — `explain_fusion_error` arrived on `steps[-1]`
    and silently inherited it, since a `get_state` step carries neither `error`
    nor `script`, so the new translation would have gone quiet in precisely the
    loop it was written for. Use `scripts[-1]` here, always.
  - **`_stall_reason` stops a build that has stopped getting anywhere**, with
    `ended="stalled"` — deliberately distinct from `"cap"`, because a capped
    build was still working when the budget ran out whereas a stalled one will
    stall again. Both thresholds are **measured, not chosen**, each set one
    above the worst case a real build ever *recovered* from:
    `STALL_CONSECUTIVE_FAILURES = 5` (longest recovered run: 4) and
    `STALL_REPEATED_ERROR = 4` (most repeats recovered from: 2; every build
    that reached 4 never got that operation working at all). The second exists
    because a build that alternates a failing operation with successful ones
    never runs up a streak. Checked **before** the agent call, not after the
    step — the call is the thing that costs 60–1000 s.
  - **`_stall_reason` also stops a build that never fails and never builds.**
    Both thresholds above count **failures**, and a builder that only calls
    `get_state`, or only asks questions, has failed nothing — both are recorded
    `status: "success"`, which is the same reading `_scripts()` exists to
    prevent. Measured: a builder answering `get_state` every turn and one
    answering `pause` every turn each ran the **full 40-step cap** — forty agent
    calls at 60–1000 s, no script sent, the geometry untouched, and in the pause
    case forty consecutive questions put to the user. `STALL_IDLE_STEPS` is
    `MAX_PAUSE_ROUNDS`, which is not a new number but the cap every *other*
    stage already had: `run_stage_with_pause` enforces it and the builder loop,
    which handles `pause` inline, never did. Widened to cover `get_state` for
    the reason that makes it safe — two `get_state` calls with no script between
    them return the **same** state, so after the first there is nothing new to
    read. Reading the state between every script stays free, which matters more
    than the catch: the builder is *told* to verify its work, and a guard that
    punished it would fight the prompt. `_idle_block` carries the warning one
    step ahead, because `_retry_block` structurally cannot — it returns `""`
    unless the last **script** failed, and a builder that has only called
    `get_state` has no last script at all.
  - **`_stall_reason` also stops a build whose scripts SUCCEED and build
    nothing**, which the three tests above are blind to for the same reason
    twice over: `_idle_steps` breaks on any `run_script` at all, and both
    failure counters return `""` the moment there are no failures. So a builder
    sending scripts that run clean and touch nothing reads as healthy to every
    guard written before this one, and spends the whole 40-step cap.
    It is the shape this file already calls the dangerous one. Run
    `20260728_180258` sent
    `if f.boundingBox.minPoint.z < body.boundingBox.minPoint.z`, which **can
    never be true** — no face of the body lies below the body — so the guarded
    feature was skipped, "No bottom face found" was printed, and the script
    exited 0. Not an error; a silent no-op reporting success.
    The measurement is Fusion's own timeline length, which the state already
    carries and the TUI's `+N −M` counter already reads. `llm.timeline_len()`
    returns **`None`** rather than 0 when the state cannot say, and
    `_no_progress_scripts` degrades to silence on a missing length at either
    end — "nothing measured this script" must never be read as "this script
    built nothing", or a guard meant to save 35 steps stops a good build on
    absent data. `get_state` steps are skipped rather than breaking the run,
    the same laundering `_scripts()` exists to prevent for failures, and a
    script that *shortens* the timeline counts as progress, because a cut or a
    combine legitimately does. `_no_progress_block` carries the warning one
    step ahead — neither `_retry_block` (nothing failed) nor `_idle_block`
    (every step ran a script) can — and names the never-true guard as the
    cause, since "your script did nothing" is not actionable and "your `if`
    never fired" is.
    **`STALL_NO_PROGRESS_SCRIPTS` HAS now been re-derived against the
    record, and the derivation supports leaving it exactly where it is.**
    It used to say it was the one threshold here that was not measured,
    because the logs are gitignored and were unavailable when it landed.
    They were read on 2026-08-20: 93 run directories, of which 44 hold
    step subdirectories at all (the other 49 are `revise.py` fast-edit
    artifacts, which run no builder) and **27 reached a builder phase**.
    Walking every `run_script` step in those and counting consecutive
    successes over a timeline length that did not grow:

    | | |
    |---|---|
    | no-progress streaks found | **9** |
    | longest streak | **3** |
    | longest a build RECOVERED from | **3** |
    | streaks that ended the build | **0** |

    Two things follow, and the second matters more. By the sibling rule —
    one above the worst case a build ever recovered from, which is how
    `STALL_CONSECUTIVE_FAILURES` (5, worst recovered 4) and
    `STALL_REPEATED_ERROR` (4, most repeats recovered from 2) were set —
    the floor is **4**, and the standing value of 5 clears it. And
    **zero dead-ends means the record does not contain the failure this
    guard exists to catch**: no logged build has ever died in a
    no-progress streak. That is a reason to leave the threshold loose,
    not to tighten it to the derived floor, and it is the same tiering
    rule this file applies to a blocking check — a threshold with no
    observed failure behind it spends the budget on a hypothesis.
    So it stays defined as `STALL_CONSECUTIVE_FAILURES` and remains
    deliberately no tighter than the failure threshold: a script that
    runs clean is weaker evidence of trouble than one that raises, and
    this file's own advice to prefer a read-only introspection probe over
    a guess sanctions short runs of scripts that build nothing on
    purpose. Re-derive it if a run ever does die this way.
    One thing to know if you touch `tests/test_pipeline_flow.py`: its fake
    Fusion returned a **fixed** timeline for every successful script, which
    under this guard is a stalled build by definition — so three cases
    testing other budgets stopped at 5 steps until the fake was made to grow
    the timeline the way real Fusion does. The no-progress case has its own
    fake that holds still on purpose.
    **The materials phase is not a stall.** Applying a material or an
    appearance adds no timeline entry and the state export carries no
    material, so every CORRECT materials build is a run of clean scripts over
    a still timeline — and 12 of the 13 logged materials phases ended
    `materials stalled ... 5 scripts in a row succeeded without changing the
    timeline`. `run_builder` now passes a `None` baseline for that phase,
    which switches the no-progress test and its warning off; the idle and
    failure guards still run, and `MAX_PHASE_BUILDER_STEPS` still bounds it.
    **Passing `None` alone did NOT work, and the docstrings said it did**:
    `_no_progress_scripts` skipped only the FIRST comparison, so scripts 2..N
    still compared with each other and a six-script build stalled anyway. The
    unit check "a baseline that could not be read never stalls" used exactly
    `STALL_NO_PROGRESS_SCRIPTS` steps — one short of what the bug needed — so
    it passed vacuously. A `None` baseline now returns 0 outright. Replayed
    read-only over the step logs: 14 materials build attempts, 10 stopped by
    the old guard, 0 by the new one, and no idle or failure guard fires on any
    of them instead. `test_pipeline_flow` drives the real `run_builder` with
    the same decisions and the same frozen Fusion twice: as materials it must
    reach `done`, as geometry it must still stall. Three mutations fail it:
    the phase check removed, the `None` short-circuit removed, and `None`
    passed for every phase.
  - **`MAX_PHASE_BUILDER_STEPS` bounds the phase, not just one build.** Every
    attempt draws on one budget, and when it is gone — or when a build stalled
    — the loop hands back to the user instead of starting another builder. A
    stalled build must never be handed a critique and run again: the critique
    cannot help, because the problem was never the design.
  - **A rebuild that ran no scripts stops the review loop.** Both guards above
    count **steps**, and that leaves a hole they cannot see: a builder that
    answers a critique with two `get_state` calls and `done` spends steps
    without touching the geometry, and one that calls `done` immediately spends
    **none at all** — so `MAX_PHASE_BUILDER_STEPS` never decrements and the
    loop runs its full `MAX_REVIEW_ITERATIONS` rounds over a byte-for-byte
    identical part, at three agent calls a round. This is the review loop's
    `_plan_substance`: the design gate stopped paying for replans that changed
    nothing and nothing did the same for rebuilds. `scripts_run == 0` is the
    test, because only a `run_script` can move the geometry, and it is exact
    rather than a heuristic — no scripts means the next verdict is already
    known. Deliberately **not** applied to the first build: a zero-script
    attempt there is bad but is not evidence that the next one fails too, since
    that attempt had no critique to work from and the one after it does. The
    test pins both halves — 5 reviews become 2, and the first build must still
    be allowed its rebuild.

  The payoff is not only saved time. **Stopping early is what finally lets a
  run reach the inspector** — the stage CLAUDE.md records as having been
  reached exactly once in 58 runs sits directly downstream of the builder
  ending, so a builder that never ends is the reason nothing below it ever ran.

  A guard that only cuts the flailing off would still hand the reviewer a build
  that ended mid-sentence, so the agent half matters too: `_retry_block` warns
  one attempt before the stop, and `geometryAgent` rule 10 / `materialsAgent`
  rule 5 give the builder a **sanctioned exit** it did not have. Its
  instructions correctly push it to retry (*"never abandon the pass"*, *"fix it
  and re-check instead of calling done"*) and had no terminal case at all, so
  flailing was the only behaviour they described. It is now told to build
  everything else first, try the failing operation one *different* way, then
  call `done` **naming** what beat it — a result the reviewer can act on. Rule
  7's fillet ladder (reduce the radius, select fewer edges) is untouched and
  still load-bearing; rule 10 is only what happens when the ladder runs out.

- **The state block never said WHEN it was captured, so the only way to find
  out cost an agent call.** `run_script` returns the full post-script state and
  `run_builder` stores it into `ctx.state_text`, so the `CURRENT FUSION STATE`
  section of the next prompt is *always* post-script — but the heading said
  only "CURRENT FUSION STATE", which is a fact about the section and not about
  the design. A builder with no way to tell a fresh state from a stale one
  spends 60–1000 s on `get_state` to check, and the record is full of it:
  `20260728_224517` ran fail → get_state → fail → get_state → fail with the
  same error four times, and a builder answering `get_state` every turn ran the
  **full 40-step cap** with no script sent. `_state_block` stamps the section
  with the step whose script produced it, whether that script succeeded or
  failed, and states outright that a `get_state` now would return exactly the
  text below. This is AgenticRAG's own deployment finding turned on the state —
  it reports that **line-numbered previews**, which tell the model where in the
  artifact it is, are what stopped it re-fetching — and it is cheaper here than
  there, because the answer is already in `steps` and costs one line of prompt
  and no call at all. Keyed on the last **run_script**, never the last step: a
  read cannot claim to have moved the state, and keying it on `steps[-1]` is
  the identical bug `_retry_block` already had (see `_scripts()` above).
  **Deliberately a statement of fact, not an instruction.** The builder is told
  elsewhere to verify its work, and the rule for `_idle_block` is that a guard
  which punished reading would fight the prompt; this removes the *reason* to
  re-read rather than forbidding it, so reading the state after a script that
  did something surprising stays free.
  The other half is A-RAG's **context tracker**, which answers a re-read with a
  notice instead of the content — "this chunk has been read before", at zero
  token cost — and reports that the notice, not the saving, is what stops the
  agent going back. A `get_state` whose result is byte-identical to the text
  the agent was already shown is recorded `unchanged` and renders as
  `State after: UNCHANGED`, saying that only a `run_script` can move it. It
  compares the **rendered text**, not the state dict: two states differing only
  in a field the formatter drops are, to the reader, the same state. This is
  the half `_idle_block` structurally cannot do — that warns after the second
  idle step, this reports the first one truthfully.

- **A read-only probe beats an assumption.** The bridge accepts any script, so
  attribute introspection — `hasattr` and `print`, creating nothing — answers
  "does this API member exist in the user's Fusion?" without building geometry.
  That is how the ortho-view and planarity assumptions were finally settled (see
  `fusion_addin/CLAUDE.md`); reach for it before writing another fallback chain.
- **And the same probe answers the WHOLE API at once, which is what
  `_FUSION_PROPERTIES` had been approximating by hand.** That set is 24 names
  picked off the back of runs that failed, and its own comment said it was
  deliberately small because there was no way to know the rest. There is:
  `adsk` is introspectable from inside Fusion, and `isinstance(member,
  property)` is exactly the distinction the check needs. Autodesk's own Fusion
  MCP sample does this to answer API questions for a chat client
  (`get_api_documentation`); `fusion_api_probe.py` does it once and writes
  `fusion_api_surface.json`, so the answer costs one probe rather than one
  failed build step per member. Two checks come out of it:
  - **the property list stops being a guess.** `_properties_called` unions the
    hand-written set with the generated one — **union, never replacement**, so
    a machine with no table behaves exactly as this file always has and the
    table can only ever add catches. `test_api_surface` fails if that is
    narrowed to a replacement.
  - **`_unknown_adsk_members` rejects a member this build does not have.**
    Only the exact `adsk.<ns>.<Class>.<member>` shape, because that is the only
    one whose receiver is named in the source — `face.normal` would need to
    infer what `face` is, and a guess there rejects valid scripts. The payoff
    is the near-miss suggestion: this add-in's log carries **41 failures of
    `VisualStyles has no attribute 'ShadedWithEdgesVisualStyle'`** and 58 of
    `deleteMe`, and nothing in Fusion's message points at
    `ShadedWithVisibleEdgesOnlyVisualStyle`, which is the answer.

  Three things are load-bearing and each fails the test when reverted.
  **Member names come from `dir(cls)`, not `cls.__dict__`** — Fusion's classes
  are SWIG-generated and inherit heavily, so an own-dict read reports `cast`
  missing on every subclass and then rejects `adsk.fusion.Design.cast(...)`,
  which nearly every cheatsheet script uses. That mutation was confirmed to
  produce exactly that false positive. **`property_only_members` subtracts both
  the methods and the builtins** — a name that is a method on any adsk class
  might legitimately be called on the object in hand, and `count`/`index` are
  Fusion properties *and* real `str`/`list` methods, so without the second
  subtraction `'abc'.count('a')` is rejected. **`members_of` returning None
  means "cannot speak about this class", not "has no such member"**, and the
  caller must stay silent — treating it as an empty set rejects every class the
  table does not carry.

  The table is **generated, gitignored and optional**. It describes one
  machine's build, so a copy committed by one person would silently become
  everyone else's ground truth. Staleness is the real risk — a table from an
  older Fusion can reject a member a newer one added — and it is bounded
  rather than eliminated: `PREFLIGHT_OVERRIDE_AFTER` already steps aside after
  enough objections, so a wrong entry costs steps and cannot block a build for
  good, and `fusion_selftest.py` compares the recorded build against the
  running one and says to re-probe. A truncated read is refused outright
  (the probe's terminator carries a class count): half a table looks like a
  Fusion missing half its API, which produces confident rejections of correct
  scripts, and that is worse than having no table at all.

  **The agents reach the table two ways, and the free one is worth more.**
  Autodesk's sample exposes only a *pull* tool and its own tips.md concedes the
  weakness — its advice is to **force** lookups from the prompt, because the
  model does not reliably ask. This project cannot afford that: a lookup is an
  agent call at the measured 60–1000 s, drawn from `MAX_PHASE_BUILDER_STEPS`,
  so "look up every class" is a lookup per step and the loop stops closing.
  Worse, a pull tool only helps a builder that knows it is unsure, and the
  logged failures are the opposite — `20260728_224517` re-sent an identical
  `pointOnEdge(0.5)` **four times** without ever doubting it.
  - **PUSH (no agent call).** `explain_fusion_error` now answers
    `X has no attribute 'y'` with what `X` really has, near-miss first;
    `_unknown_adsk_members` lists the real members when the agent is not one
    letter out. The answer is already on disk when the error arrives, so this
    reaches the *confidently wrong* builder — the one the logs are full of —
    and costs nothing.
  - **PULL (`lookup_api`, capped).** For the builder that hesitates *before*
    writing, which is the cheaper problem but a real one. Bounded by
    `MAX_API_LOOKUPS`, and past it the call is **refused rather than quietly
    answered**, because a cap that still answers describes nothing. No new
    stall mechanism was added: a lookup runs no script, so `_idle_steps`
    already counts it exactly like `get_state` and a builder that only ever
    looks things up is stopped by the existing guard well before the cap. The
    cap is for the other shape — lookups alternating with real work, which
    resets idle and would otherwise eat half the phase. Both halves are
    mutation-tested; making a lookup non-idle fails the suite.

  **What was deliberately NOT taken from the Autodesk sample.** Its
  `best_practices.md` is prose the model is meant to read, and it is wrong in
  the way `test_contracts` exists to catch — it states "Y is UP" and to sketch
  floors on XZ, which contradicts this project's own working code (`zmin=0.0
  zmax=100.0` for an upright cylinder, and the bottom-face recipe comparing
  `.z`); it instructs the agent to call `execute_fusion_script`, which is not
  the name of its own tool; and it names a `skip_cleanup` argument no tool
  takes. Its `get_screenshot` is one view per call where `llm.review_image`
  already builds a four-cell contact sheet. And its HTTP/MCP transport would be
  a second bridge racing `fusion_request.json`. The introspection is the part
  worth having, and it needed none of the rest.
- **`python fusion_selftest.py --coverage` answers, with no Fusion at all,
  what a real run WOULD check** — every group, its declared body count and
  assembly expectation, the actions it drives, and any catalog action no group
  covers (today: none, 29 of 29). Every claim in this file about which actions
  have executed against real Fusion is written by hand, and a hand-written
  list of what the catalog holds has already gone stale twice; this is the
  half the code can answer on its own. **It is deliberately reachable before
  `ensure_fusion_ready()`**, because the person deciding whether it is worth
  opening Fusion is exactly the person who cannot run the rest yet. The report
  says in its own last line that coverage is NOT verification and that whether
  any of it has been run is history rather than code — a reader who takes "29
  of 29 covered" for "29 of 29 verified" has been told the opposite of what
  this record says, and `test_selftest` pins that sentence for that reason.
- **`fusion_selftest.py`** is the answer to "the add-in can't be tested here."
  It drives the real bridge and asserts what the prompts promise — helpers
  injected, `poly()` closing a profile, a cylinder reporting a real base and a
  cone reporting none. Run it after any add-in change; it is the only check
  that covers Fusion's actual API surface. `tests/test_selftest.py` drives it
  against fake healthy/stale/broken-planarity add-ins so the reporter itself
  is trustworthy.
- **The unit helpers are not composable, and that was the most expensive bug
  in the system.** `mm()` returns internal cm; `p3d()`, `poly()`, `val_mm()`
  and `val_deg()` take **mm** and convert themselves. So `poly(s, [(mm(87/2),
  0), ...])` divides by ten twice — and unlike every other unit mistake here,
  which raises a `TypeError`, **it succeeds**. The run that found this
  (`20260726_125623`, "Design a standard coffee mug") built a Ø87 × 97 mug at
  8.7 × 9.7 mm, shelled the 8.7 mm body at 3.5 mm, then spent its last
  **nineteen steps** failing to fillet R2 onto a part smaller than the fillet,
  hit the 40-step cap, and never reached the inspector, the materials stage or
  the user. The whole design apparatus below sits downstream of `done`, so a
  build that cannot finish gets none of it. `check_script` now rejects any
  helper nested in another (`_double_conversions`), both cheatsheets forbid it
  by name, and `test_cheatsheet` drives the sheets' own WRONG/RIGHT lines
  through the check so the prompt and the harness cannot drift apart.
- **`createByReal` is the same silent 10× error by a different route.** It takes
  Fusion's **internal centimetres**, so `setDistanceExtent(False,
  createByReal(20))` extrudes 200 mm and reports success. Run
  `20260727_125220` ("Design a cube with dimensions 20mm x 20mm x 20mm") drew
  its 20 × 20 base correctly with `p3d()` and then built it **200 mm tall** on
  exactly that line. Both cheatsheets warned that `createByReal` takes RADIANS
  for an angle and said nothing about lengths. `_raw_dimension_values` now
  rejects a numeric literal in any length or angle sink — scoped to those
  sinks, because `createByReal` is *correct* for a unitless count and
  `instructions.py` uses it for pattern quantity.
- **A section DIAMETER passed into `addByCenterRadius` builds a rod twice as
  thick, and the cheatsheet's own example is what taught it.** The SWEEP recipe
  showed `mm(5.5)` for its Ø11 handle with no note that 5.5 was half of
  anything — while `HOLE` and `COUNTERBORE` right above it annotated theirs
  (`mm(2.5)   # Ø5`, `mm(4)    # Ø8`). **6 of the 7 logged handle sweeps passed
  the plan's diameter straight through** — `mm(13.5)`, `mm(9)`, `mm(12)`,
  `mm(11)`, `mm(11)`, `mm(12)` — and the one that got it right was the build
  that copied `5.5` verbatim without substituting its own number, which is
  `test_cheatsheet`'s "the builders reproduce these snippets almost verbatim"
  seen from the wrong end. Silent, like every unit mistake here that is not a
  `TypeError`: Fusion builds it and reports success.
  **`check_script` cannot catch this** — `mm(11)` is valid Python and a valid
  call — so what is enforced is the ANNOTATION: `test_cheatsheet` reads every
  `addByCenterRadius(..., mm(N))  # ØM` out of both sheets and asserts
  `N == M/2`. An example whose comment disagrees with its own number teaches
  the mistake twice.
  Two traps, both found by mutation. The extractor was one regex over a single
  line, which matched `HOLE` and `COUNTERBORE` and **silently skipped the
  handle**, whose call wraps — so the section reported four clean annotations
  and checked nothing about the recipe that has actually cost builds. And every
  check in it passes on `HOLE`/`COUNTERBORE` alone, which have never gone
  wrong, so there is a separate assertion scoped to the SWEEP recipe itself.
- **The swept solid reaches half a section past each end of its path, and the
  recipe's verification print did not look at the axis that moved.** It printed
  the X/Y/Z extents and said *"A handle on +X widens X only. If Y grew instead,
  the path went on yZ"* — nothing about Z, which is where three logged mugs
  came out taller than their own body. An arc ending at z=91 with a Ø12 rod
  tops out at ~97, so the arc's ends belong half a section BELOW the rim rather
  than on it. Both sheets now print the absolute top and say Z must not grow.
  The trap here is the assertion, not the prompt: `"maxPoint.z" in prompt` is
  satisfied by the pre-existing `maxPoint.z-bb.minPoint.z` **span** print in
  the same recipe, and tightening it to the absolute form was still satisfied
  by the REVOLVE recipe's own `bb.maxPoint.z*10` — so the check passed with the
  new line deleted outright, twice running. `sweep_recipe()` scopes it to the
  recipe under test; a first attempt at that ran to the next ALL-CAPS heading
  and captured 5896 characters across three unrelated sections.
- **Selecting a face is where the build loop actually bleeds, and a wasted step
  costs ~8 minutes.** `20260728_180258` lost 3 of its 10 steps to it and was
  abandoned before the inspector. Three distinct mistakes, all now in both
  cheatsheets with the enforced half where one exists:
  `shellFeatures.createInput([body], False)` — a Python **list** where the
  binding wants an `ObjectCollection`, sent first-try in *both* logged mug
  builds, and answered with a SWIG overload dump that names two C++ prototypes
  and not the mistake (`_list_for_object_collection` now rejects a list/tuple
  **literal** in any `createInput`; scoped to literals and to `createInput`
  because `ObjectCollection.createWithArray` genuinely takes a list);
  `face.normal`, which does not exist on a `BRepFace` — it is
  `face.geometry.normal`, and only on a planar face, since a revolved side is a
  cylinder; and `if f.boundingBox.minPoint.z < body.boundingBox.minPoint.z`,
  which **can never be true** — a face of the body cannot lie below the body —
  so the script **succeeded having done nothing** and printed "No bottom face
  found". That last one is the dangerous shape: not an error, a silent no-op
  that reports success. The sheets now give `min`/`max` over `body.faces`,
  which always return one and have no not-found branch to fall into.
- **A step that creates only user parameters buys nothing, and every logged
  build spent one on it.** `20260728_213222` used step 1 of 5 to add five
  parameters and then hardcoded every millimetre anyway — `poly(s, [(0,0),
  (43.75,0), ...])`, `val_mm(3.5)`, `mm(43.5)`. Not one later step referenced
  one, so at ~8 minutes a call that is a fifth of a build that never reached the
  inspector. Worse, it is not merely inert: the document is **not always empty
  when a run starts** (that run opened onto nine parameters from an earlier
  design, and its first sketch was numbered `Sketch5`), so every
  `if itemByName(...) is None` skipped and the state went on reporting
  `wall = 3.5` under a plan that said 4 — and that table is what the reviewers
  read. `geometryAgent` now folds parameters into the base body's own script
  and says to *assign* an existing parameter's expression rather than leave
  whatever was there. `createByString` is shown as the way to keep a feature
  linked to a parameter, but deliberately not mandated: the builder already
  loses steps to simpler API than that, and the loop closing matters more than
  the output being parametric. **The document being dirty was the deeper half
  of this and now has its own section above** — that is why the guarded adds
  were skipping in the first place.
- **A Fusion PROPERTY called as a method is a mistake the error message hides.**
  `e.pointOnEdge(0.5)` answers `TypeError: 'Point3D' object is not callable`,
  which names the value the property already returned and **never the member
  that returned it** — so there is nothing in it to change. `20260728_224517`
  lost step 17 to it, was told "line 4", and at step 18 rewrote the line into a
  temporary variable, which is the same call. `_properties_called` rejects it
  before Fusion. `_FUSION_PROPERTIES` is deliberately small and every name in
  it is checked against Python's own builtins as well: **`count` and `index`
  are Fusion properties AND real methods on `str`/`list`**, so they are absent
  — including them would reject `'abc'.count('a')`, and a check that rejects
  valid scripts is the one failure this file must not have.
- **Fusion's own wording is why several errors were retried instead of fixed.**
  `llm.explain_fusion_error()` says what the message *means*, once, at the
  point of decision in `_retry_block` — not inside `_condense_error`, which is
  also the repeat-detection signature. Three cases, each with a run behind it:
  `param name is not valid` is a name **collision** (and the state names which
  ones are taken, and the fix is to assign `param.expression`, not to add
  again); `Bad index parameter` out of `BRepBodies_item` reports how many
  bodies there **actually** are; `object is not callable` names the property.
  It also quotes back **the failing line of the agent's own script** —
  `<fusion_script>` frames carry a line number for source Fusion has no file
  for, so the agent has been counting through its own code, and in the observed
  run it did not.
- **A Join leaves nothing to combine, and both sheets now say so.** The same
  run swept a handle with `JoinFeatureOperation`, concluded from its own
  thought — *"it has not been joined to the mug body yet"* — that the handle
  was a loose body, and spent **five steps** combining the body with itself,
  with a collection holding only itself, and finally with its own **edges**;
  Fusion answered `Bad index parameter`, a SWIG dump, then
  `InternalValidationError`. Roughly 35 minutes, and the run was abandoned four
  steps later. The sheets already said to `print` the body count after a sweep
  and that it "must still be 1"; what neither said is that a count of 1 means
  the join **worked** and there is nothing left to do.
- **A stale *running* add-in is one root cause that looks like three bugs.**
  A bridge older than the checkout fails in ways that all look like agent
  errors: `poly`/`profile_of` come back as `NameError` even though
  `check_script` permits them (they are in `FUSION_SCRIPT_GLOBALS`), the old
  rollback removes nothing so every failed script leaves its sketch and
  geometry behind, and `bbox_fill`/`base_footprint_mm2` are simply absent,
  which makes **D4 and D6 inert** — 5/9 MEASURED silently becomes 3/9. All
  three were live in `20260727_125220`.
  **"Running", not "installed" — the difference produced a wrong diagnosis
  here.** In that run all three installed copies were byte-identical to the
  repo and seventeen hours *older* than the failure: the files were correct
  and Fusion was still holding the module it had loaded before them, which is
  the reload gotcha in `fusion_addin/CLAUDE.md`. A `NameError` cannot tell the
  two apart, so `stale_addin_note()` covers both and **leads with stop-and-
  re-run**, since reinstalling alone would not have fixed that run.
  `llm.missing_injected_helper()` recognises the NameError as proof,
  `_retry_block` tells the agent to route around the helper rather than retry,
  and `design_checks` D0 reports a check that *could not run* instead of
  letting its silence read as a pass.
- **The output-repair pass silently opted out of the model routing.**
  `BUILDER_AGENTS -> CODE_MODEL` is a deliberate decision this file and
  `agents/CLAUDE.md` both record, and `_repair_agent_output` called
  `llm.call_text_model(prompt)` with no model — so a `geometryAgent` repair ran
  on `NVIDIA_MODEL` however `NVIDIA_CODE_MODEL` was configured. That is the
  call where the routing matters most: the output being repaired is a whole
  Fusion script inside a `script` field, and this is the one request asking a
  model to re-emit Python through a JSON string. Invisible on the default
  config, where the two models are the same, which is exactly how it survived —
  so `test_contracts` now asserts that **every** `call_text_model` in
  `pipeline.py` names a model, rather than pinning the one call site.
  **The rule is now written exactly once, in `model_for()`**, and both the
  agent call and the repair pass call it. Writing it out twice is what let the
  two drift, so `test_contracts` pins the count at one — and the check that
  pinned the *duplicated expression* was replaced rather than deleted, since
  the property it protected still holds, one level up.
- **The agent boundary checks SHAPE, and for a long time it did not.**
  `AGENT_TOOL_SPECS` was `{tool: [field names]}` and `parse_agent_output`
  tested `f not in obj` — presence only. Three separate bugs came out of that
  one gap, each with a run behind it, each patched in whatever function
  downstream tripped over it rather than at the boundary all three crossed:
  `design_intent` as a **string** (a clean sheet from every check in
  `check_plan`, and an `AttributeError` out of `_plan_substance` that took the
  run down), `parameters` as a **dict** (iterating yields keys, which the
  `isinstance` filter then drops, so every parameter vanished silently), and
  `steps` as one block of **prose** (iterated character by character, failing
  D1 and D4 on a plan that was correct). The table now carries a type per
  field, `AGENT_OPTIONAL_FIELDS` does the same for fields that may be absent
  but must be well-formed when present, and a violation goes down the recovery
  path that already existed — `_repair_agent_output`, one retry — with a
  message naming the field, the type it should have been, and the type it got.
  Three things are worth knowing before touching it.
  **`pass` is checked as a strict bool because the coercion is a live bug**,
  not a tidiness point: every reader does `bool(verdict.get("pass"))`, and the
  string `"false"` is **true** under that — so a reviewer answering
  `"pass": "false"` was recorded as approving the part it had just rejected.
  **`issues` is optional and still typed**, because it is read straight into
  `_merge_measured`; a verdict emitting it as one string gets iterated into
  ~200 single-letter "issues", which is the `steps` bug again on a field no
  earlier fix reached precisely because it was not required.
  And **the candidate chooser uses the same judgement as the reporter**. With
  two objects in the output, presence alone cannot tell a prose `steps` from an
  array one, so the old chooser could take the malformed one and hand it to the
  stage that reads it as design; both now run `_shape_violations`.
  The downstream normalisations in `design_checks.py` and `pipeline.py` stay
  as the second line — a plan can still be built by a test or replayed from an
  older log without crossing this boundary.
  Two traps found while testing this, both the vacuity this file keeps
  recording. The two-candidate check *raised* instead of failing, which aborts
  the module mid-run and silently stops every check below it — it now catches
  and reports. And the model-routing checks asserted
  `model_for(x) == pipeline.REVIEW_MODEL`, which is **true whatever the
  routing does**, because all three model variables default to the same
  string; they now patch in distinct sentinels. That second one passed with
  the review branch deleted outright, and the same weakness was already in the
  pre-existing builder-routing check.
- **An agent emitting TWO tool calls used to kill the run.** `json.loads`
  reports `Extra data`, and the old fallback took the first `{` to the **last**
  `}` — which spans both objects and fails with the identical error, so the
  repair pass reported the same message twice and the run died on output that
  contained a perfectly good call. `_json_objects()` splits balanced top-level
  objects (respecting strings and escapes, because a `run_script` call carries
  a whole Python program in its `script` field), and `parse_agent_output` takes
  the first one that satisfies the agent's own spec — which also recovers a
  chatty object emitted ahead of the real call. Output with no usable object in
  it still fails, with the decoder's real error.
- **`llm.check_script()`** runs before every Fusion round-trip and rejects what
  cannot possibly work — syntax errors, undefined names (with a "did you mean",
  since a `_s` typo cost a whole step), helpers reached for as
  `adsk.core.val_deg` instead of bare `val_deg`, and the nested-helper double
  conversion above. Nothing is sent, nothing in
  the design changes, and the agent gets a precise correction. It only flags
  what is *certainly* wrong: a false positive would block a valid build, so the
  name scan deliberately over-approximates what counts as defined. **The one
  gap in that over-approximation was `match`**, which is the only Python
  construct that binds a name with no `Name` node anywhere — the identifier
  sits on the pattern — so all four binding forms (`case n:`, `case [a, *rest]:`,
  `case {**rest}:`, `case P(x=got):`) came back as undefined and a valid script
  was stopped before Fusion. Worse than a bare rejection: the "did you mean"
  hint is drawn from the builtins, so the agent was told *"`got` is not
  defined. Did you mean `oct`?"* and sent after a typo it had not made.
  `MatchAs` / `MatchStar` / `MatchMapping.rest` are the whole of it — of the
  eight pattern nodes no other one introduces an identifier. And after
  `PREFLIGHT_OVERRIDE_AFTER` rejections it steps aside and lets Fusion judge,
  so the heuristic can never permanently block a build.
  **That override counts OBJECTIONS, and counting scripts made it unreachable
  in the only case it exists for.** The rejection message ends *"Fix these and
  resend"*, so the agent sends different code every step — that is the
  instructed response — and a same-script counter never leaves zero. Driven
  against a builder that reworded its script around one objection each step,
  the override fired **zero times and not one script reached Fusion**; the
  build then stalled out on a heuristic's verdict Fusion was never asked to
  confirm. `llm.preflight_objections()` reads the bullets back out of the
  rendered message — the only form the harness keeps — and the count is per
  objection across every rejected script. Still narrow in both directions: a
  builder making a genuinely *different* mistake each step never trips it
  (nothing repeats, and it is being told something new each time), and an
  objection already raised twice keeps its count when a second one is fixed
  alongside it, which keying on the whole message would have reset. All three
  are tests, and the reworded-script pair fails when the old version is put
  back.
- **`_retry_block` escalates on two different patterns** — the same error
  repeating (agent re-sending one bad call) *and* a run of `STUCK_AFTER_FAILURES`
  failures with different errors (agent guessing at the API). Only checking the
  first missed the worse case entirely.

**The knowledge must agree with itself.** `tests/test_knowledge_consistency.py`
checks the family table arithmetically against the rules that govern it —
proportion ratios, stability, corner radii, wall thickness, the derivation
formulas, and now `FAMILIES` against the prose it duplicates — because a
disagreement makes the planner and the reviewer reach opposite conclusions from
the same source and a correct part gets rejected.

**`EXAMPLE_PLAN` is checked the same way now, and it was wrong three times
over.** It is the most-copied artifact in the system — six logged plans returned
its four prose fields verbatim, which is why `design_checks` imports it — so an
error in it is an error in every plan that copies it. Yet it was neither
knowledge nor code, and nothing looked at it. Its stance said "3 deg taper
narrowing to a Ø72 foot" where Ø85 → Ø72 over H95 is **3.9°**; its
`envelope_mm.width` was 115 where its own handle geometry produces **120**,
an error in the one field `_envelope_check` measures against the built part;
and it declared `handle_opening: 45` — a *single* number where `HUMAN_FACTORS`
insists on two and warns that conflating them is precisely why a correct handle
gets reported as too small — while its own arc built a **39 mm** clear span
against a table asking for 50 × 35. The example now states span and depth
separately, and every number in it is derived from the ones beside it: the
taper angle from the two diameters, the envelope width from the handle path and
section, the clear opening from the arc's endpoints. Each of those five errors
was confirmed to fail the new checks when put back.

The self-referential case is worth knowing about: `check_plan(EXAMPLE_PLAN)`
blocks D2 by construction, because the transcription check compares intent
prose against this very dict. So the assertion is that the example passes
every check it teaches **except** the one that exists to detect it being
copied — anything else blocking means the example teaches a plan the harness
would reject.

Where they conflict, **the family table wins** — it holds measured ranges; the
rule is what gets fixed. That is not a preference, it is the observed record:
seven contradictions have been found this way and the general rule was wrong in
all seven (base ≥ 0.5 × height, the H/Ø bands, the two-finger opening, corner
R = 0.15–0.25 × face, wall = Ø/25, the accidental-cube rule — which flags a
mug at Ø95 × H90, 6% apart and squarely inside the Coffee mug entry — and the
capacity floors below). The tables came from real objects; the rules were
inferred over them, and inference lost every time. Check a new rule against
every family it governs before trusting it.

The cube one was found by **making a rule executable** — `design_checks.py`
drives every corner of every family range through `check_plan` and demands
silence, which is a stronger test than reading the rule. Expect more of these
when a rule moves from prose into code; the fix is always the rule.

The seventh was found the same way and never reached a run: `FUNCTIONAL_FIT`
first said a bottle must hold **≥ 500 ml**, and the table's smallest bottle —
Ø60 × H200 — holds **451** as a *perfect cylinder*, less once it necks. The
rule demanded a bottle the table forbids. `test_knowledge_consistency` now
drives every stated capacity floor against the smallest object its family
allows, hollowed to one wall of floor, so a floor that cannot be met fails
rather than quietly steering the planner outside the table.

- **`through_holes`** — *"A handle/grip is a loop you can get fingers through,
  not a flat plate"* is stated in `geometryAgent`'s own instructions and nothing
  could check it. A swept loop and a slab against the side are **one joined
  body either way**, with the same body count, a sensible bounding box and a
  similar volume, so every other measured check passes both. What separates
  them is topology: a mug with a handle is the textbook genus-1 solid.
  `_genus()` computes it by Euler–Poincaré over the BRep counts —
  `G = S − (V − E + 2F − L)/2` — and blocks a genus-0 part whose plan describes
  a handle. That is the one D3 failure with no size judgement in it: not "is the
  opening big enough" but "is there an opening at all". Scoped to a **single**
  body, because before the join the handle is legitimately its own body and
  neither half has a hole — D5 already reports that, and adding D3 would send
  the builder after a join it has not reached. The arithmetic is exact only if
  Fusion's representation is the one the formula assumes (a periodic face
  carrying its seam edge and vertices), so a non-integer or negative result
  returns `None`, and `fusion_selftest.py` pins it against a block (0) and the
  same block bored through (1).
  **What counts as "describes a handle" is now much narrower, because the
  sentence quoted above is what set the vocabulary and the word `grip` in it
  does not mean what the check read it as** — see **A grip is not a loop**
  below. The trigger is `_LOOP_FEATURE`; do not widen it back.
- **`max_overhang_deg`** — the steepest down-facing planar surface measured from
  vertical, ignoring the face on the build plate, against the 45° `PROCESS_RULES`
  allows. **Advisory, and it has to be**: the rule says an overhang past 45°
  *needs support*, not that it is a defect, and the part may be oriented
  differently on the plate. Scoped to plans that say the part is printed, since
  holding a machined or moulded part to an FDM rule is noise. Planar faces only —
  a cylindrical underside varies continuously and its worst point is not
  readable from one normal, so including it would report a number that is not
  the maximum, which is worse than reporting none.
- **`fillet_radii_mm`** — the timeline said a `FilletFeature` was *present* and
  never how big it was, so everything about edge treatment past "is there any
  fillet at all" was judged by eye, on the defect (D7) whose own definition is
  "a scatter of unrelated radii". The add-in now exports every radius and
  `_fillet_findings` compares them with the ones `design_intent.finishing`
  declared, or — with no spec to compare against — with each other.
  **Nothing there blocks, and that is a fact about the knowledge rather than a
  preference.** The obvious blocking check is "declared R2, built R1.5, so the
  approved finishing was not built" — but `design_knowledge` and both builder
  prompts say, in the same words, *"if a fillet fails on a specific edge,
  reduce the radius or select fewer edges"*. A smaller radius is the documented
  correct response, so failing a build for it would report a fault in work the
  system asked for: the seventh time here a general rule would have overruled
  the specific case. The one asymmetry is that nothing endorses a radius
  *growing*, which is why overshoot is reported separately.
  `_radius_mm` is layered over `radius` / `startRadius` / `endRadius` and over
  `.value` / `float()` for the same reason `_is_planar` is — this cannot be
  exercised from the repo, and this project's own add-in log carries 99
  failures of `adsk` members that were also documented. `fusion_selftest.py`
  puts it to a live build against a known R3 fillet; until that runs, a D0
  finding says the radii could not be read rather than letting silence pass
  for coherent edges.

**How good is it, measurably?** `python tests/design_coverage.py` prints the
scorecard: for each D1–D9 defect, whether the catch is MEASURED (the harness
computes a verdict and acts on it), VISION (a reviewer must notice it in the
render) or PROMPTED (only an instruction; nothing detects a miss). Today
that is **7 MEASURED / 2 VISION / 0 PROMPTED**, and each non-measured entry
records what would upgrade it.

**Three of those upgrade notes were wrong, and finding out required doing the
work rather than reasoning about it.** They had been written as guesses about
what a measurement would buy. Each was checked by attempting it, and the three
outcomes are different:

- **D3** said "export hole/loop inner dimensions". Wrong about the mechanism —
  a handle's opening is a hole through the **solid**, not an inner loop on any
  face, so the topology `top_opening_mm2` uses cannot reach it. But the
  attempt found a better measurement than the note asked for: genus (above),
  which answers "is there a hole at all" exactly, and blocks. **PROMPTED →
  MEASURED.** Size is still out of reach — genus is a count — so the note now
  says that instead.
- **D8** said minimum wall and overhang are "both computable from the BRep".
  Half right. Overhang is, and is now measured; minimum **wall** is a
  medial-axis or ray-cast distance Fusion exposes no measurement for.
  **PROMPTED → VISION**, since the overhang half cannot block.
- **D7** said "export each fillet's radius and check they form one family".
  That was done, and it is the one case where the work did *not* move the tier:
  the check that would have to block is the behaviour the knowledge explicitly
  asks for (above). **PROMPTED → VISION**, and the note now records why no
  further export helps.

A note saying "do X and the tier moves" is a claim like any other here. These
three had never been tested; two were productive and one settled a question.

**The score did not go up when `design_checks.py` landed — it became true.**
The file previously accepted as proof of MEASURED that a number appeared in
`llm.py`'s state formatter and that the word appeared in the inspector's
prompt. That is PROMPTED with better evidence attached: nothing computed
anything, so the honest score was 0/9 while it reported 5/9. D1 was the
clearest case — the "signal" was that the timeline's tail is no longer elided,
which still leaves a model to notice the *absence* of a fillet among 24
entries. A MEASURED claim is now proved by **driving the check**: a defective
input must come back blocking *and* a correct one must come back silent. Both
halves are required, because a check that blocks everything detects nothing and
would otherwise score full marks. This measures *detection* of bad design, not
whether the parts are good; only a live run shows that.

**D2 went to MEASURED when the built side stopped being judged by eye alone**
(`_form_findings`). Only one number from the plan had ever been compared
against the part — `envelope_mm`, against the bounding box — and a bounding box
cannot see a silhouette, so everything the design apparatus decides could reach
the builder and be dropped with nothing noticing. It was. All three logged
vessel builds sketched the identical straight rectangle `poly(s, [(0,0),
(43.5,0), (43.5,-97), (0,-97)])` — lifted from the cheatsheet's own REVOLVE
example — while executing a plan whose step 2 read "Ø87.5 at the rim tapering
to Ø73 at the base" and whose `key_move` was "the taper runs unbroken from rim
to foot". Fusion returned `bbox_fill 0.785` and every measured check passed it.
A solid of revolution's fill ratio is fixed by its silhouette alone: π/4 for a
straight side, strictly less for any taper, so landing **on** the constant
(within 0.005, where a 1° draft is 0.030 off) proves the taper was never built.
Gated on the plan's own words, so a request for a plain cylinder is built and
passed as one; "arc", "curve" and "sweep" are deliberately excluded from that
vocabulary, because every logged mug plan calls its *handle* an arc while the
body is legitimately a straight revolve. **The window is the solid base body**
— once shelled, fill is dominated by the wall, and once the handle joins, the
box grows to cover it — and that is the right window rather than a gap in the
wrong place: `PROCESS_RULES` requires the taper to be drawn *into* the base
feature's profile rather than added later, so the only moment the silhouette is
measurable is the only moment it is supposed to appear. The finding therefore
says outright that it does **not** clear itself in a later step, overriding
`_BLOCKING_ACTION["builder"]`'s default reading.

**The state text now prints the fill to one decimal, and it had to.** At
`{fill:.0%}` the builder read "fills 79%", so the number the cheatsheet tells
it to check — the π/4 signature — was not in what it was shown, and 78.0% and
78.5% were the same string. Whole percents are enough for "is this hollow"
(the D4 divide is 55%) and useless for "did the taper get built", where the
whole question is a 3-point gap. The state, the finding and both cheatsheets
now all say 78.5%.

**Every other plan check measures the plan against the KNOWLEDGE; none noticed
a plan contradicting its own steps** (`_self_consistency_findings`). That gap
was not hypothetical — all three instances of it were sitting in `EXAMPLE_PLAN`,
the artifact six logged plans copied verbatim. It declared a 3° taper in the
same sentence as Ø85 → Ø72 over H95, which is 3.9°; an `envelope_mm.width` of
115 where its own handle path needs 120; and `handle_opening: 45 — two fingers`
against an arc that builds a **39 mm** clear span. Only the last blocks:
`HUMAN_FACTORS` states a hard floor and a loop that misses it is a broken part,
whereas a builder resolves the other two by using the concrete dimension, so the
part comes out right and the plan merely reads as careless. The envelope one
still matters, though — `_envelope_check` measures the **built** part against a
declared envelope, so a too-small one makes a *correct* build report as the
wrong size.

**The same handle was measured across the width and never upward, and that is
how three mugs came back with the handle standing proud of the rim**
(`_handle_reach_findings`). A swept handle's path is a **CENTRELINE**, so the
solid reaches half the section past each end — and no plan on record has ever
done that sum. `20260803_001125` ended its arc at z=93 with a Ø13.5 section
inside a declared 97.5 envelope, which tops out at 99.75; `20260803_225901`
built to 104.2 against a 97 mug and `20260803_005214` to 100.3 against 100.

**It blocks where the width sibling only advises, and the asymmetry is the
point.** A too-small width is untidy: the steps are right, the declaration is
under-stated, and `_envelope_check` then reports a correct part as oversized —
someone downstream sees a wrong number. Height has no such backstop.
`ENVELOPE_TOLERANCE` is ±10%, the observed overshoot was **+7.4%**, and what
the reviewer and the builder were both handed read, verbatim: *"Within
tolerance on every axis — the part is the size and orientation the intent
commits to. Do not raise size as an issue unless the requirements themselves
are unmet."* The one measurement that could catch it instructs everyone
downstream not to mention it, so an advisory here would leave the defect with
no enforcement anywhere. `analysisAgent` then reported the handle as *too
small*.

**It is a contradiction check and never a rule about handles.**
`design_knowledge` says nothing about a handle clearing the rim, and inventing
that here would report a fault in a bucket, a basket or a kettle — the seventh
time a general rule inferred over the family table would have lost to the
specific case. Those plans pass by declaring the reach in `envelope_mm`, which
is the plan they should have written anyway.

`HANDLE_REACH_SLACK_MM` is 1.0, not `ENVELOPE_SLACK_MM`'s 3.0: that one absorbs
rounding across a sum of derived widths, this is an exact sum of two figures
the plan states outright, and 3.0 was tried first and let the observed case
through by 0.75 — the failure `TAPER_SLACK_DEG`'s own comment is about. Scoped
to a path whose ends differ on **Z**, since a tray pull spanning X has no
vertical reach derivable from its path at all.

Two traps, both found by mutation rather than by reasoning. The horizontal-span
case was first written with its top past `_REACH_PARSE_LIMIT`, so the
absurd-coordinate bound made it silent for the wrong reason and the span-axis
guard **could be deleted outright with nothing failing**; it is now kept inside
that limit deliberately. And a `0 <= span_top` floor was written here and then
removed — nothing could reach it that was not already nonsense, so it was a
branch no test could fail on, which is worse than no branch. Negative sketch
coordinates are silent because the arithmetic makes them so, not because a
guard catches them. Worth knowing if you mutation-test this file: two edits
that remove the **same number of characters** within one second leave CPython
serving the first one's `.pyc`, and the second mutation then reports as missed
when it is caught — run the suite with `-B`.

**The plan states a swept path as three points now, and reading only two was
costing more than one number.** "from (40,0,20) to (40,0,81) bulging to x=80"
is seven of the eight figures a three-point arc needs — the height the bulge
happens at is missing, and the builder invented it in every logged build, low
every time: **47 against a midpoint of 56.5, 35 against 55, 35.5 against
55.5**. Two things follow and the plan can see neither. The handle sags into a
form the planner never chose. And the arc stops being symmetric, so the bulge
the plan derived `envelope_mm.width` from is no longer the curve's furthest
point — `20260803_225901` declared x=80 and the arc the builder drew reaches
**85.9**, which with the section that build also doubled is exactly the 141.4
Fusion measured against a declared 130. `_arc_reach` fits the circle through
the three points, and the width check measures against that instead of against
the plan's word for it; `test_design_checks` pins the 85.9 against that
recorded bounding box, so the arithmetic is checked against Fusion rather than
against itself.

**The load-bearing half is that a fully-stated arc used to parse as nothing at
all.** `_handle_geometry` read `points[0]` and `points[1]` positionally, and a
three-point arc's first two points are the start and the **middle**, which
differ on two axes — so it returned `None` and the opening floor, the width
check and the vertical reach check all went silent. The instruction to state
the path completely would have switched off the checks it exists for. The ends
are now found as the unique pair differing on one axis, and *unique* is
load-bearing in the other direction: three collinear positions are every pair
looking like the ends, so a plan drilling a row of holes beside the word
"circle" would otherwise be read as a swept handle and judged as one.

The incomplete form is reported as **D0**, which is the honest code — D0 is
what this file already says when a measurement could not be taken
(`_unmeasurable_findings`), and this is the same thing one stage earlier: the
plan did not state the number, so the width check is running on the plan's own
claim with nothing to check it against. Saying "this is wrong" would be a
claim; "this could not be checked" is what is true. **Advisory, and it has to
be** — every plan in the record states its arc this way, so blocking would
spend the whole `MAX_DESIGN_REVISIONS` budget at 138–700 s a call and fall
through to the builder anyway. That is `20260729_154924`'s 54 minutes bought
again. Tighten it once a run shows the fuller form actually being written.
(The parallel argument that used to sit here — *"the planner has never emitted
an action marker either"* — no longer holds: `20260813_233134` marked every
step of all three plans the first time it was asked with a catalog present. So
"the planner will not produce a new format" is not the reason this stays
advisory; "no run has yet produced THIS one" is. `20260813_233134`'s arcs are
still stated the old way.)

A second unreachable guard was written and removed here, the same way the
`0 <= span_top` floor was: `_arc_reach` checked whether the middle point lay on
the chord, which `_handle_geometry` establishes by construction — `out_axis` is
*chosen* as an axis the two differ on. It is a precondition in the docstring
now rather than a branch no test can fail on.

Every extractor there degrades to silence: a plan phrasing its steps
differently is not defective. `TAPER_SLACK_DEG` is set at exactly the largest
error whole-degree rounding can produce, after a first pass at 1.0° let the
observed case through by 0.09 — a threshold that misses the case it was written
for. **None of this is what makes D3 MEASURED**, and it must not be
read as if it were: the arithmetic here only runs when the steps state the path
in numbers, and MEASURED means cannot-be-missed. D3 reaches MEASURED by a
different route entirely — `_loop_findings` over the genus the add-in exports
as `through_holes`, which answers "is there a hole at all" exactly and blocks.
What stays out of reach is the SIZE of that opening, since a genus is a count.

**The cause was the worked example, not the model.** `test_cheatsheet` already
records that the builders reproduce these snippets almost verbatim, and the
REVOLVE recipe's primary line was a rectangle with the taper described two
paragraphs below in prose. Both sheets now show the tapered profile as the
example and the rectangle as the WRONG line, and the test asserts arithmetically
that the RIGHT line's foot is narrower than its rim — so it cannot drift back.

## A closed loop is not a SIMPLE loop, and profile_of() used to guess

Every profile-based action in the catalog — every `revolve_profile`,
`extrude_rectangle`, `hole`, `cut_pocket`, `counterbore`, `loft` section,
`pin_socket` shank and socket — rests on the same two helpers: `poly()` draws
a closed loop from mm points, `profile_of(sketch)` hands back the region to
build from. Both only ever guarded against the loop failing to close at all
(`profiles.count == 0`). Neither guarded against the loop closing into MORE
than one region, which is a closed loop by every check that existed — Fusion
raises nothing, `profiles.count` is simply 2 (or more) instead of 1, and
`profile_of(sketch)` with no index handed back `item(0)`: whichever region
Fusion happened to order first, with no error and no way for anything
downstream to tell it apart from the one that was actually meant. This is the
exact shape this file keeps finding elsewhere under a different name — `max()`
picking the wrong face in `shell_body`, `pattern_rectangular` returning 6
elements for a request of 2 — a step that reports success and quietly built
something else. `slot_cut`'s own comment already named the risk directly:
*"Overlapping shapes leave Fusion computing several sub-profiles, and
`profile_of(sk)` takes the first — which on a stadium drawn that way is one
end cap."* That comment described the general defect and shipped a fix scoped
to one action; the defect itself sat underneath all seventeen others.

A loop closes into more than one region two ways, and both are real risks
for a generated script rather than hypothetical: a **self-intersecting**
polygon (points given out of order, so the outline crosses itself and splits
into a bowtie of two triangles instead of one quadrilateral) and a
**zero-length segment** — two consecutive points at the same spot, usually
two dimensions that were meant to differ (a wall thickness, an inner vs. outer
radius) coming out equal by mistake, which Fusion may fold into a degenerate
near-zero-area sliver rather than raising.

`poly()` now refuses both **before** anything reaches Fusion, with an error
that names the actual mistake — the duplicated coordinate, or the two edges
that cross — rather than letting Fusion accept the geometry and leaving the
wrong pick to `profile_of()` three lines later. `profile_of(sketch)` called
with **no index** now additionally refuses outright when `sketch.profiles.count
> 1`, naming the count and pointing at the two ways to actually proceed: fix
the sketch so it closes into one loop, or pass the index deliberately
(`profile_of(sketch, 1)`) once `profiles.count` has genuinely been checked.
Passing an index explicitly is unchanged and still trusted — `flute_band`'s
own multi-circle sketch is deliberately multi-profile and never calls
`profile_of()` at all, and `slot_cut`'s pre-existing `profiles.count != 1`
guard still fires first with a message specific to a slot, which `profile_of`'s
general one cannot be.

**This is pure plane geometry, not a Fusion API surface, so it needed no live
Fusion to prove.** Unlike `_is_planar` or `_base_span_mm`, which read live
`face.boundingBox`/`geometry` objects whose shape is a fact about one Fusion
build, both new guards run entirely over the `(x, y)` mm pairs the caller
passed in and raise before a single Fusion call is made — no enum member, no
SWIG object, nothing that could differ across a Fusion version. Driven every
existing catalog template's actual point lists by hand rather than assumed:
every `poly()` call in `fusion_actions.py` builds a straight-sided quad or a
regular N-gon from slots that are already individually validated (a `mm` slot
refuses `<= 0`, `to_z_mm > from_z_mm` is checked before `clear_void` ever
sketches), so none of them can trip either new guard — confirmed by running
the full suite, `test_actions.py` included, unchanged. `tests/test_addin_helpers.py`
execs the real helper source (as it already did for the 0-profile case) and
drives both a self-intersecting and a vertex-touching sketch to a raise, and a
genuinely concave-but-simple polygon (the shape a tapered vessel profile
routinely is) through to a clean build — the failure mode this file keeps
recording for a geometric guard is a false positive on ordinary correct work,
and a concave polygon is the ordinary case an orientation-based crossing test
could get wrong if it were not checked.

## A check that can be deleted with the suite still green is not a check

CLAUDE.md records the same discovery on nearly every page: something written,
reviewed and shipped whose test passed **with the mechanism deleted**. The
settled-row chip at `_settle`. `format_history` at `run_builder`.
`_drop_settled` and `_gate_history_block` at `stage_design_gate`. The
stiffener exception in `_member_findings`, silent because those names carry no
member noun. `ledger.record` in `_write_outcome`. The abdication branch in
`_signature_findings`. Every one was found by breaking the code on purpose,
and **every one was found by hand, one at a time, by whoever happened to
think of it.**

`tests/vacuity_sweep.py` is that, mechanically. It makes each check in turn
return nothing at all, runs the test modules, and reports the ones where
nothing goes red. It is **not** part of `run_tests.py` and the name keeps it
out of that glob: it runs the suite once per check, which is minutes rather
than seconds, and it is a tool for the moment you ADD a check rather than a
regression gate.

    python tests/vacuity_sweep.py              # design_checks' findings
    python tests/vacuity_sweep.py --blocks     # pipeline's prompt blocks
    python tests/vacuity_sweep.py --preflight  # check_script's objections
    python tests/vacuity_sweep.py --predicates # bool rules, BOTH directions
    python tests/vacuity_sweep.py --all

**IT REWRITES SOURCE FILES, SO NOTHING ELSE MAY RUN WHILE IT DOES.** That is
not a caution, it is a measured failure: a full suite run started alongside a
sweep reported `test_budget` and `test_lessons` red on one pass and
`test_preflight` on the next, with the tree clean and every one of them green
on its own. A **different** module each time, which is exactly why it reads as
flakiness rather than as a race — and the other direction is worse, because a
suite that goes GREEN against a mutated file says a check is fine at the
moment the sweep has switched it off. `.vacuity-sweep-running` is an exclusive
lock: a second sweep refuses, `run_tests.py` refuses with **exit 2** (the
machine is busy, not the code is wrong — the D0 split it already makes for a
missing dependency), and the release is in a `finally` for the reason the byte
restore is.

The trap, and it was live: the first version of that check asserted the lock
name, the exclusive create and the exit code **by reading the source**, and
every one passed with `_take_lock()`'s CALL SITE disabled — the miss this file
records for the settled-row chip at `_settle`. Both programs are run for real
now, with the lock held, and have to refuse. The suite run it spawns asks for
`installer` rather than `contracts` deliberately: if the gate ever stopped
firing, asking for its own module would have it re-enter itself without end,
and the cheapest module in the suite makes that failure a passing 21-assertion
run instead.

Four things are load-bearing:

- **It rewrites a source file, so the restore is in a `finally` and then
  VERIFIED.** A sweep that dies half way and leaves `design_checks.py`
  neutered is far worse than the vacuity it went looking for; if the bytes do
  not come back it says so in capitals and exits 2.
- **The neutral value has to match what the function returns**, or the sweep
  measures a `TypeError` rather than the absence of a finding — every module
  would go red and every check would look covered. `*_findings` returns `[]`;
  `_*_block` returns `""`, whose empty case is already supported ("silent when
  there is nothing to say").
- **A mutation that breaks the IMPORT is reported separately, never as
  caught.** That failure makes every module go red, which reads exactly like a
  well-covered check.
- **`-B`**, because two edits of the same length within one second leave
  CPython serving the first one's `.pyc` — the trap this file already records
  for mutation-testing `design_checks`.
- **A boolean rule is swept BOTH WAYS, because one value proves half of it.** A
  predicate neutered to `False` that nothing notices might still be well
  covered in the other direction, and this codebase has broken these both ways
  — `_shares_a_word` was too narrow (`fluted` and `flutes` are the same word
  and neither is a prefix of the other), the `_SIGNATURE_STOP` list too short.
  So the neutral value may be a tuple, and for a `-> bool` it has to be.

### What the first run found

**`design_checks.py`: all 32 findings caught.** 31 by `test_design_checks`,
and `_action_findings` by `test_actions` — which is why the sweep runs every
module rather than the obvious one.

**`pipeline.py`: 18 of 20 prompt blocks caught, and the two misses were real.**

- **`_critique_block` — the review loop's whole payload.** `critiqueAgent`'s
  proposals reaching the builder they are written FOR was never asserted, so
  the entire analyse → critique → rebuild loop could have been decorative and
  the suite would not have said so. This file already spends a section on
  `_approved_plan_block`, because the critic was writing instructions blind to
  the plan; nothing checked that its instructions arrived either.
- **`_qa_block` — the user's own answers.** A clarifying question is the one
  thing this system asks a person for, and an answer reaching no later prompt
  is worse than not asking: the run proceeds as though they had said nothing,
  having made them stop and type.

Both are now driven through their real call sites — the critique through a
real `run_builder` rebuild (and a first build asserted NOT to carry the "FIX
EXACTLY THESE" heading, which a presence check alone would let through), the
Q&A through a real `run_stage_with_pause` round that pauses, is answered, and
must carry both the question and the answer into the next prompt.

**`llm.py`: 10 of 11 `check_script` objections caught, and the miss had NEVER
BEEN EXECUTED.** `_literal_in_typed_slot` — the check for a bare number in a
slot the API itself calls a radius, which is the silent 10x error this file
calls the most expensive bug in the system, arriving by a route
`_double_conversions` and `_raw_dimension_values` do not cover — needs a typed
API table to decide anything at all. Its section tore down the synthetic table
the section above it builds, on the line before it started, and then skipped
itself whenever the GENERATED `fusion_api_surface.json` was absent. That file
is gitignored and made per machine, so it is absent on every fresh clone and
in CI: the positive cases never ran, and had they run, the "says nothing"
cases would have passed vacuously against a checker that cannot speak at all.
The fixture already carried both slots the cases need — a `radius: float` and
a `distance: ValueInput` — so it is simply kept until the section is done, and
the skip is gone, because a branch no test can fail on is worse than no
branch. The module's assertion floor moved 161 → 169 on a machine with no
table; the old 161 is exactly what let eight checks disappear without anything
noticing.

The third and fourth targets are selected by SIGNATURE rather than by a list
of names — private and returning `list[str]`, private and returning `bool` —
so a check added later is swept the day it lands, which is the only version of
this that stays true.

**The `bool` sweep came back clean, and it is worth recording as a result**:
all five rules in `design_checks` — `_shares_a_word`, `_meant_to_stand`,
`_negated`, `_applied`, `_hollowed` — are noticed in BOTH directions.

**It listed `_dims_pinned` when it was written, and that entry is the sweep's
own limitation caught in the act.** Selecting by signature is what makes a rule
added later swept the day it lands — and it is also what makes a rule that
CHANGES its signature leave without a word. `_dims_pinned` returns the REASON
the size is the user's call rather than a bare `bool` (see **The spec is not
the user** above), so it is no longer `-> bool` and no longer swept; `_negated`
arrived in the same change and took its place in the count, which is what made
the swap invisible. Nothing was actually lost — that function's five branches
are driven explicitly in `test_design_checks`, and `test_design_gate` drives
the call site — but the sweep cannot say so, and a sweep whose membership can
change silently must not be read as a census. Check the printed list, not the
number. So are the
same-shaped rules in `research.py` (`_name_like`,
`_capitals_mean_something`, `_quote_supports`) and `revise.py` (`_literal`),
driven the same way. Sixteen mutations, sixteen caught.

## The two cheatsheets had drifted, and every "both cheatsheets now..." was unchecked

`instructions.py` drives the single-agent loop and `agents/geometryAgent.py`
the pipeline. Perhaps fifteen fixes in this file begin "Both cheatsheets
now..." — each a claim about the pair, and **nothing checked one.** One had
drifted, and it is the worst one to lose.

**`JOINING ONE FORM TO ANOTHER` existed only in `geometryAgent`.** This file
states plainly that *"Both cheatsheets carry it as a fundamentals section"*;
that was not true when it was written. The single-agent sheet had the
arithmetic — the embed bounded by the wall, `r(z)` per height, the span that
follows the depth — folded **inside its SWEEP recipe**, so a build attaching a
lug, a boss, a rib or a spout with an extrude-join never read any of it. That
is the reported defect exactly: *"it's not just an issue with mug handles,
it's more global"*, three separate times.

The general section is now in both, and `test_cheatsheet` pins eighteen
concepts — each with a logged run behind it — as present in both sheets. Two
things about it. The probes are **strings only present where the concept is
taught**, never paraphrases, because a loose match goes green on prose that
merely mentions the subject. And both sheets are asserted non-trivial first,
so an extractor that stopped finding either cannot make all eighteen vacuous.

One trap fixed on the way past, and it is the same shape as the section this
file already records for `sweep_recipe`. That extractor scoped to the first
line CONTAINING the word `SWEEP`, and the new section legitimately refers to
"the SWEEP recipe below" — so every check in that section silently rescoped to
a paragraph of prose, and six of them failed. It is anchored at the START of a
heading line now. A scope that loose was already recorded as having misled
this test once, from a different cause.

## A joint could describe motion and never bound it

`joint` states that a revolute joint turns and a slider travels; nothing
before this said how FAR. A hinge with no limit spins a full circle rather
than stopping at the box it is meant to close onto, and a slider runs off the
end of its own rail — `ASSEMBLY_FIT`'s own worked line, *"a hinge whose lid
fouls the box at 30 degrees is a hinge that does not open,"* names exactly the
half this closes: a lid that does not open because it swings PAST where it
was meant to stop is the identical failure to one that never got a hinge at
all, and nothing in the catalog could express the fix.

**EXECUTED AGAINST REAL FUSION, 2026-09-08, Fusion 2704.1.53, and both
branches built clean on the first live run.** The add-in was stopped and
re-run from Utilities > Add-Ins right before, from the main checkout's
worktree under test rather than a stale copy, per the installer's own
warning. Both self-test groups below passed with no template change:
`joint_limit` bounded `CapHinge` to 0–100° on the existing hinge group, and
the new *"a slider joint, bounded to a travel range"* group bounded
`BlockSlide` to ±30 mm — the read-back guard confirmed both, and neither
group's four-count assertion (0 loose bodies, 2 parts, 1 joint, 2 component
bodies) moved. This project's own base rate for a new action's first live
contact is 6 of 29 broken outright (see **The catalog was finally run against
real Fusion** above); `joint_limit` is the exception rather than one more
data point for it. The only self-test failure that run was the pre-existing,
unrelated `pattern_rectangular` quirk (6 elements for a 2×1 request), which
this file already documents and refuses to fudge.

`joint_limit` takes an EXISTING joint by name and bounds either its rotation
(degrees) or its travel (millimetres), never both on one call, and either
bound alone is legitimate — a one-sided stop is a real thing to want. Four
things are load-bearing, and all 9 mutations of them fail `tests/test_actions.py`:

- **`JointLimits` is plain settable floats, not a `ValueInput`.** Every other
  dimension in this catalog goes through `val_mm()`/`val_deg()` because a
  feature dialog wants that object; a joint's `rotationLimits`/`slideLimits`
  do not, so the conversion is `math.radians()` for an angle and the existing
  `mm()` helper for a length — the same internal centimetre float every other
  plain numeric property in this add-in already reads and writes. Getting the
  two swapped between the branches is the shape this whole file calls the most
  expensive bug in the system, arriving by a fourth route: a slider bounded to
  `mm(35)` where `math.radians(35)` was meant asks for a stop at 2006 mm
  instead of 35, and nothing about the write raises — the property accepts any
  float. Caught only by asserting the ACTUAL number landed on the fake's
  `minimumValue`/`maximumValue`, in the unit `JointLimits` itself uses, rather
  than merely that the call did not raise — a swapped-conversion mutation
  passes every other check in the section, because the stub simply reports
  back whatever it was handed. This is the same trap the read-back guard below
  cannot see on its own.
- **The motion type is matched against the add-in's own `_JOINT_TYPE_NAMES`
  ordinals (1 revolute, 2 slider), never assumed.** Giving degrees to a joint
  Fusion reports as anything else, or millimetres to one that is not a slider,
  is refused by NAME — "not a revolute joint (motion type 2, not 1)" — rather
  than silently writing to whichever limits object happens to be non-`None`.
  Rigid, cylindrical and ball joints are deliberately NOT reached: `planar`
  and `pin_slot` were already left out of `joint` itself "to keep the new API
  surface small; add them when something needs one," and the same caution
  applies here — cylindrical's limits split across two axes and ball's across
  three in a shape this session had no live Fusion to verify, so the catalog
  states no opinion on either rather than guessing at one that a plan could
  ship believing works.
- **Read back, never trusted** — the outcome-guard discipline every action in
  this catalog carries, restated because a property WRITE is the one shape
  none of the earlier actions had to worry about: every other template calls
  a Fusion method and checks what the method did, and a method that silently
  no-ops is rare. A property assignment that silently does not take is not
  rare in this API's own history — `user_parameters`' fix for exactly this
  shape is what closed 74 of 217 logged Fusion failures — so the action reads
  `minimumValue`/`maximumValue` back after writing them and raises if either
  disagrees with what was asked, inside a tolerance of 0.01 degrees or
  0.1 micron.
- **The joint is found by NAME, iterating `root.joints`**, the same pattern
  `_find` already uses for occurrences in `joint` itself, and a name that
  matches nothing is reported alongside the names that DO exist — the
  `no body named X` shape this file already spent a whole section making
  truthful, met again one level up.

Both assembly self-test groups now bound a joint after making it: the
existing hinge group adds `[joint_limit]` in degrees (0 to 100) on
`CapHinge`, and a new group, "a slider joint, bounded to a travel range,"
exercises the millimetre branch end to end on a rail-and-block pair nothing
else in the self-test builds. Both have now been run.

`ASSEMBLY_FIT` now states the rule in the planner's own words — *"a joint
with nowhere it stops is not finished"* — right after the motion-type table
it follows from, and names which three motion types `joint_limit` does not
reach so a plan does not ask for what nothing here can set.

## A step is judged by the action it RUNS, and ten checks read every action it MENTIONS

PR #177 fixed `_filing_order_findings` for one step in one run —
`20260911_152344`'s `"[joint] Create a revolute joint ... along the hinge axis
(as generated by the [hinge] action)"`, which it had read as a `[hinge]` on
filed parts. **The same misread was live in ten other places**, because
`fusion_actions.actions_named` returns every bracketed word in a step and
nothing said which one the step actually performs.

`fusion_actions.step_action(step)` is that rule, once: the FIRST marker, or
`None`. **FIRST rather than leading-anchored is measured, not assumed.** Across
all 891 plan steps in the 110 logged plans on this machine, 669 carry a marker,
exactly **3 name more than one** — all three that same `[joint]` step — and the
first marker is the leading one on **every** step, 0 disagreements. A leading
anchor would buy nothing and would go silent on a plan that words its steps
differently.

**Two of the misreads BLOCK, and both refuse a plan for COMPLYING.** That is
the sharpest shape this defect has, and it is not hypothetical prose:

- `_ring_on_square_findings` prints *"a lid that locates on a rectangular box
  is an [extrude_rectangle] lip"* as its remedy — and then blocked a lip step
  saying *"([groove] cannot follow a rectangular edge)"*.
- `_pocket_reach_findings` prints *"a pocket in the underside ... is
  [face_pocket]"* — and then blocked a `[face_pocket]` step saying *"(not
  [cut_pocket], which only reaches the top face)"*.

Both were reproduced before the fix. **`_assembly_only` misread run B's own
step** (`False`, where the step moves no material) and was masked only by the
trailing-hinge skip on the line below it having the identical bug — two bugs
cancelling, which is why PR #177's own regression case could not see it.

**Replayed over all 110 logged plans: 347 findings before, 347 after.** Stated
plainly because it is the honest result. The record cannot show this, for a
reason worth keeping: PR #177 already took the one check that fired on the one
multi-marker step, so what is left is a class with a single historical member.
**What makes it worth having is prospective, and it is measurable.** 9 of the
35 catalog actions now route the planner to a DIFFERENT action in their own
`planner_note` — `[cut_pocket]` to `[face_pocket]`, `[groove]` to
`[extrude_rectangle]`, `[joint]` and `[rod]` to `[hinge]` — and *"use X, not
Y"* is exactly the sentence that produces a step naming two actions. The
routing was added in PR #176 and #177; the exposure grows with it.

`_action_findings` is scoped **on evidence rather than by symmetry**: all 4
invented actions in the record are their step's own first marker and none
appears only in a later position, so scoping gives up nothing the record can
show, and it stops a plan being BLOCKED for naming an action to say it is not
using one.

Three sites are deliberately left reading every mention, and each is the quiet
direction: `focus_from_plan` (a wider focus keeps more of the builder sheet),
`_marker_coverage_findings` (a step with any marker is marked), and
`_pivot_findings`' SILENCER — a plan mentioning a pivot-builder anywhere is
given the benefit of the doubt, while its TRIGGER reads what the step performs.

**11 mutations, all caught. 5 were MISSED first, and the reason is the lesson:**
a case only decides the scoping when the action it CITES would send the step
down a DIFFERENT branch from the one it runs. The first `_joint_order_findings`
case cited `[make_component]`, which that check reads as filing — so the
mutation set `filed = True`, returned nothing, and the test passed either way.
Cite an action the check treats differently, or the case proves nothing.

## The design gate had never seen the action catalog — and invents actions

`planner_view()` goes to the planner and `builder_view()` to the builder. **The
one stage that JUDGES a plan, and writes advice naming actions, was shown
neither.** Measured over the 104 `designReviewAgent` verdicts logged on this
machine: a verdict names an action **36 times**, and **6 of those name one that
does not exist** — `[translate]` twice, `[cylinder]` twice,
`[extrude_cylinder]`, `[join]`. The planner follows the advice, and
`_action_findings` then BLOCKS the plan for the invented marker, so an invented
action costs a whole gate round at the 138–700 s a planner call this file
measures.

**`20260911_152344` is the case in full, and it is worse than the invention
rate suggests: all five distinct issues its three verdicts raised were wrong**,
and each was wrong about one of three facts —

| the verdict said | the fact |
|---|---|
| *"move the [joint] and [joint_limit] steps before the [make_component] steps"* | a joint connects COMPONENTS; it cannot run before filing |
| *"create the hinge first, then fillet all external edges"* | the order the first live hinge stalled on |
| *"the hinge is created with no clearance ... add 0.35 mm per side"*, twice | `hinge`'s own `clearance_mm` slot DEFAULTS to 0.35 |

**The planner complied with all of them.** That is the separate finding this
round rests on and does not fix: the planner does not weigh advice against what
it was told, so the reviewer being right is load-bearing.

`fusion_actions.reviewer_view()` carries exactly those three facts — what
EXISTS, WHERE each action looks for the thing it works on, and what it ALREADY
DOES for itself — and **all three are DERIVED, with no new hand-maintained
field**:

- **purpose** off the action, as `planner_view` already does;
- **scope** off its own TEMPLATE (`action_scope`): `occurrences` means it works
  on filed parts, `root.bRepBodies` means it needs the body loose in the root,
  and `make_component` is the door between them. That is the ordering fact the
  reviewer had backwards twice, and it is readable from the code that runs;
- **"already applies"** off the optional slots' DEFAULTS. **A default IS what
  the action does when the plan says nothing**, which is precisely what the
  reviewer kept asking the planner to add by hand. A default of **zero** is
  left out on purpose — `base_z_mm=0.0`, `corner_r_mm=0.0` mean the action does
  nothing unless asked, so listing them would say the opposite of what the line
  is for and add sixteen entries of noise.

**6,122 characters**, against the builder sheet's 55,000 bound, and sent once
or twice a run rather than on every one of up to `MAX_PHASE_BUILDER_STEPS`
calls. Two sizing decisions:

- **UNSCOPED, unlike `builder_view(focus)`.** Focusing it would hide exactly
  the actions a reviewer invents, which are by definition the ones the plan
  does not name.
- **NO planner notes.** They are 17,399 characters for the catalog and about
  3,000 for a typical plan's own actions. Not one of the six wrong verdicts in
  the record needed one — each was wrong about what exists, where an action
  looks, or what it already does. Add them when a verdict is wrong in a way a
  note would have answered, not before.

**8 mutations, all caught**, including the call site dropped from
`stage_design_gate` — the trap this file records for the settled-row chip at
`_settle` — so the checks read the prompt a real gate call was handed, and
assert the catalog arrives BEFORE the plan it judges. One was MISSED: asserting
the invented NAMES passed with the instruction above them gutted, because the
names sit in the same sentence.

### And the prompt alone is not enforcement

`reviewer_view` tells the gate what exists. By this file's own standing
verdict a rule only a model reads is a rule nothing enforces, so
`_invented_action_note` is the arithmetic beside it: the harness reads the
issue list, and an issue naming an id `fusion_actions.get` does not have is
answered in the replan's feedback.

Four things are load-bearing, and all 6 mutations fail
`tests/test_design_gate.py`:

- **IT CAN NEVER ADD A ROUND.** It reads the ISSUE LIST, which is only
  non-empty on a round already going to rework, and `passed` is computed
  before it runs. So it travels with a replan that was happening anyway.
- **CERTAIN, not a vocabulary guess.** `fusion_actions.get` either has the id
  or does not — `_action_findings`' own footing, applied to the stage that
  SUGGESTED the action rather than the one that wrote it down. That asymmetry
  is the whole point: today the planner is blocked for a defect the reviewer
  introduced.
- **KEPT OUT OF `previous_issues`.** `_gate_history_block` hands that list back
  to the reviewer as "you rejected it for exactly these reasons", and a harness
  note in there is the misattribution this file already records costing a round
  when the measured findings went in that way. The note goes to `stage_plan`'s
  feedback and nowhere else, and that mutation fails the suite.
- **A near miss is offered only when it is NEAR**, and the floor is read off
  the record's own four inventions rather than chosen: `join` → `joint` scores
  0.89, `extrude_cylinder` → `extrude_outline` 0.77, `translate` matches
  nothing, and `cylinder` → **`combine`** scores 0.53 — a suggestion that would
  have the planner add a boolean it does not need. 0.6 sits in that gap.
  `fusion_actions.suggest`'s own 0.5 is left alone, since there a loose guess
  costs nothing.

**What this does NOT do.** Nothing detects a reviewer asking for something an
action already DOES — that would mean matching free-text advice against slot
defaults, which is the vocabulary guess this file has reverted before, and the
view is the only answer to it for now. Nothing detects a reviewer getting the
ORDER backwards either. And whether a reviewer that can see the catalog gives
better advice is a question for real runs; see below for what this round could
and could not measure.

## The first live run on the reviewer's catalog view — 20260912_002353

The view above shipped WITHOUT the catalog's planner notes, on a size
argument, with the condition stated in its own docstring: *add them when a
verdict is wrong in a way a note would have answered, not before.* **The first
live run met that condition in its first two gate rounds**, so this is the
record of what a catalog-aware reviewer did and did not fix.

Same brief as the PR #177 runs — *"Design a small hinged box with a lid that
opens."* — on `nvidia/nemotron-3-super-120b-a12b` +no_think.
`requirementsAgent` did not pause and chose 60 x 40 x 30, the size run C chose.

### What the view fixed

**No invented action, anywhere.** Across all three verdicts the reviewer named
an action **7 times and every one exists** — `cut_pocket`, `slot_cut`,
`face_pocket`, `fillet_edges`. The historical baseline is **6 of 36 mentions
invented** across 104 verdicts. One run and small numbers, so read it as
consistent-with rather than proof; what it does show is that the failure the
view was built for did not occur.

### What it did NOT fix, and why

Both remaining failures turned on **what an action CANNOT do**, and a purpose
line says what an action is FOR:

| round | the verdict | where the fact lives |
|---|---|---|
| 1 | *"Add a [cut_pocket] (or [slot_cut]) on the Lid front face (Y = 0)"* | `cut_pocket`'s PURPOSE says "into the top of a body" — **in the view, and read straight past**. Its NOTE says "CUTS A RECTANGLE DOWN INTO THE TOP FACE, **and nowhere else**" and routes to `[face_pocket]`. |
| 2 | *"Move the [fillet_edges] steps to after the hinge"* | `hinge`'s NOTE — "BREAK BOTH PARTS' EDGES FIRST". **No purpose line states it**, so the view could not have prevented it at all. |

That second row is the sharper one: the fact was not weakly present, it was
absent. So the notes are in, the view is 23,522 characters — about the size of
`planner_view` — and the rule to keep is **the gate sees what the planner saw,
plus the scope tag and the defaults the planner does not need**.

### The loop closed once, and cost a round each time

Round 1's wrong remedy is the shape this whole file is about, and it ran to
completion inside one run:

1. the reviewer asks for `[cut_pocket]` on a front face;
2. **the planner complies** — plan 2's step 6, verbatim;
3. `_pocket_reach_findings` **BLOCKS** it;
4. the measured finding reaches the reviewer, and **round 2 corrects itself** —
   *"Replace it with a [face_pocket]"*, which is right.

So the arithmetic does recover from the reviewer's bad advice, and the price
is one full gate round at the 138-700 s a planner call this file measures.
That is the argument for the reviewer being right the first time rather than
for the backstop being enough.

### And the backstop was SILENT on the advisory half

Round 2's other instruction — fillet after `[hinge]` — was also complied with,
in plan 3, and `_finish_after_hinge_findings` **said nothing**. It read only
QUOTED, capitalised body names, and that plan writes `Fillet all outside
vertical edges of Base` with no quotes. The check existed, the defect was
there, and it went silent on the one round it was written for.

It now speaks when a step names **no** body and stays silent when it names a
**different** one — PR #177's guard kept, since filleting a part the hinge
never touched is not this defect. Replayed over all 113 logged plans: **24
findings across the 5 hinged-box runs**, adding this one, and the duplicate
finding a step naming three bodies used to produce is gone.

**The general lesson is the one this file keeps paying for**: a check that
depends on a formatting convention the planner is never told to follow is a
check that fires only when the planner happens to cooperate. Quoted names are
a convention, not a contract.

### Run 2, with the notes in — 20260912_013504

Same brief, same 60 x 40 x 30 answered at the same pause, same model and
switches. The ONLY difference from run 1 is that the reviewer's view now
carries the catalog's planner notes. Three gate rounds:

| round | what the reviewer said | backed by arithmetic? |
|---|---|---|
| 1 | `[hinge]` makes no body called `'HingedBox'` — "it modifies 'BoxBody' and 'Lid' and adds a pin body" | **no** |
| 1 | the plan is missing `[joint]`/`[joint_limit]`, and they go "**after** filing the lid and body as components" | **no** |
| 1 | the `[fillet_edges]` step runs after `[hinge]` — fillet **before** it | yes, it cites the D1 note |
| 2 | "Joint limit set to 0° to 90°, but hinge action on back edge causes positive rotation to move lid downward; change to -90° to 0°" | **no — `check_plan` returned ZERO findings on that plan** |
| 3 | **pass, 0 issues** | — |

**The round-2 issue is the one that matters, and its attribution is clean.**
No check in `design_checks.py` compares a `[joint_limit]` to the sign `[hinge]`
prints — this file records that gap as open, in those words — and `check_plan`
returned nothing at all on that plan. The fact lives in ONE place: `hinge`'s
own planner note, *"on two of the four sides the lid opens at NEGATIVE
angles"*. **That is the defect PR #177's run B shipped into its build**, where
the builder had the printed sign in hand and used the plan's 0..90 anyway.

So the notes bought a catch that no arithmetic here can make. That is the
strongest single result of this round, and it is one run.

**The ordering advice reversed, too.** On the fillet-vs-hinge question the
reviewer said *"move the [fillet_edges] steps to after the hinge"* in run 1
and in run B, and *"apply the filleting BEFORE the hinge action"* in run 2 —
though that one cites the measured D1 note, so read it as the reviewer
agreeing with the harness rather than as the notes alone. On the
joint-vs-filing question there is no such caveat: run B said *"move the
[joint] and [joint_limit] steps before the [make_component] steps"*, which
cannot run, and run 2 said the opposite with no finding either way. That is
the scope tag.

**Invented actions: 0 of 5 mentions**, after 0 of 7 in run 1, against 6 of 36
in the 104 verdicts logged before the view existed.

**Read the whole thing as two runs.** `MIN_RUNS_PER_CONFIG` is 2 for the
reason this file gives everywhere, the free tier moves 24x on identical work,
and a reviewer that approves on round 3 has not been shown to build a better
part — only to give advice the harness stops contradicting.

### AND NEITHER BUILD WORKED, which is the honest end of it

Both runs reached `finished`, and neither produced a part:

| | run 1 | run 2 |
|---|---|---|
| gate | 3 rounds, rejected at the cap | 3 rounds, **approved** |
| geometry | **stalled** — 33 steps, 16 failures | attempt 1 `done`, rebuild **stalled** — 56 steps, 9 failures |
| what went wrong | `ConstructionPlane.isVisible` has no setter; `createByReal` in centimetres | **built at 628 x 420 x 320 mm against a declared 60 x 40 x 32** — the silent 10x again, and a Ø40 hinge pin for a stated Ø4 |
| calls / tokens | 51 / 1.56 M | 87 / 2.68 M |
| working | 4017 s | 4521 s |

So the reviewer got better and the part did not. Every failure in both builds
is a UNIT or API mistake in hand-written script, which is the bottleneck this
file has measured since the beginning — `geometryAgent` spent 34 and 65 of the
runs' 51 and 87 calls. **Nothing in this round touches that**, and a reviewer
that approves a plan the builder then botches is worth exactly as much as the
builder. Do not read "the gate approved" as progress toward a working box.

Two things did earn their place in the builds, neither from this round:
`_raw_dimension_values` refused a `createByReal(2)` before Fusion saw it,
naming the 10x, and `_parameter_value_into_helper` and the repeat-detection
guard both fired. Run 2 also reached `critiqueAgent`, which this file records
as reached twice in the whole history.

## Nothing in the catalog removed anything, and a hand-written teardown HUNG a run

Every other capability gap this file records costs a slower path: the builder
hand-writes what the catalog cannot express, and the run goes on. This one took
a run down. `20260916_205543` step 42 is the whole of it, and its own `thought`
says what it was doing — *"Starting from scratch: clear existing geometry to
ensure a clean build per the approved plan."*

```python
occs = root.occurrences
while occs.count > 0:
    occs.item(0).deleteMe()
bodies = root.bRepBodies
while bodies.count > 0:
    bodies.item(0).deleteMe()
# ...and the same again for sketches and for user parameters
```

**`deleteMe()` RETURNS A BOOLEAN, and the loop discards it.** When Fusion
declines, the count never moves, `item(0)` hands back the same object for ever,
and nothing raises. Fusion sat at **170% CPU** until the 90 s bridge timeout
ended the run, and the document still held **3 bodies and 51 features** — so
the loop made no progress whatever for the whole hang. The step is on record
only because PR #174 made `_execute` log the script that never came back; it
reads `status: bridge_error`.

Measured over the whole record: **224 of 923 hand-written scripts (24%) delete
something**, bodies in 199 of them, sketches in 145, parameters in 149. Six
unbounded delete loops across **two** runs — the four above, and
`20260912_013504`'s `while fillets.count > 0` twice — so the shape is not a
one-off.

### `delete_bodies`, and why the answer is not a bigger cap

The obvious fix is a bound on that loop. The right fix is that **there is no
loop over a mutating collection at all**: the action walks a FIXED list of
names the caller stated, looks each one up fresh by NAME, and reports a refusal
instead of retrying it. `MAX_DELETE_BODIES` (64) is the second line, not the
first — the list is finite by construction, and what the cap catches is a
caller that has lost track of what it is removing.

Seven guards, and each answers something the hand-written version got wrong:

- **Every name is resolved BEFORE anything is deleted**, so a step naming one
  body that is not there removes none of the others — the preflight bargain
  `run_actions` already makes for a batch. A missing name is refused with what
  the root DOES hold, and a body that has been filed is named with the
  component it went into and pointed at `[unfile_component]`, the one-way door
  this file already makes `explain_fusion_error` tell the truth about.
- **The Boolean is checked**, which is the defect itself. A `False` is reported
  on the spot, in its own words, saying that resending cannot succeed.
- **...and then the COLLECTION is checked, because the Boolean is only a
  claim.** A Fusion that answers True and leaves the body there would otherwise
  read as a clean teardown — the silent-wrong-success shape this catalog keeps
  paying for, from `shell_body`'s thirteen cheerful failures onward.
- **The root count must drop by exactly the number named**, so a delete that
  took another body with it is caught even when every named body did go.
- **A duplicated name is refused**, because it is a step that does not know
  what it is removing and it would make the count check wrong.
- **Bodies only, and that is a scope decision rather than an oversight.**
  Bodies are 199 of the 224 deleting scripts; a teardown that empties the root
  is expressible by naming them all, and the other two collections do not need
  it — `user_parameters` ASSIGNS rather than adds, so a stale table is
  overwritten, and a leftover sketch is debris `_sketch_debris_findings`
  already reports. Deleting parameters is what destroyed the table in
  `20260912_013504` and caused the 10x bug; making that easier is not a gap
  worth closing.
- **`teardown` is its own tag**, not `cut`. A cut removes material FROM a body
  and has to leave something behind, which is the whole subject of the
  `cutting` topic; this removes the body itself and a plan that deletes one
  needs none of that section.

### And the preflight refuses the loop itself, which is the only place it CAN be caught

Every other objection in `check_script` saves a Fusion round trip. This one is
different in kind: **once the loop is running there is no error to report and
nothing to retry, only the timeout** — so the loop has to be refused before it
is sent. `_unbounded_delete_loop` rejects the exact script that hung the run.

The claim is CERTAIN rather than heuristic, which is what lets it speak: the
loop's only exit is the collection emptying, the only thing that empties it is
a call Fusion may decline, and the refusal is a return value the loop throws
away. Whether Fusion happens to decline on this document is not the point.

**ONE OBJECTION FOR ONE MISTAKE MADE FOUR TIMES**, and that was not the first
version. Four copies of the paragraph come to **2,114 characters against an
`ERROR_PREVIEW_CHARS` of 600** — which `_condense_error` truncates from the
FRONT, because a Fusion traceback carries its meaning at the end. The builder
would have been handed the tail of the last bullet and none of the diagnosis,
which is exactly what growing the catalog once did to the unknown-action
message. It is 555 characters now, names every offending line, and the test
asserts the PROPERTY rather than the wording.

Three shapes it leaves alone, each a real one: a loop that walks an index DOWN
(that is the fifth loop in the same logged script, and it terminates whatever
Fusion answers), a loop that READS the Boolean, and the `for` over a snapshot
it advises. **The stated limit is `PREFLIGHT_OVERRIDE_AFTER` (2)**: raise the
same objection twice and the third identical script goes to Fusion regardless.
Nothing has approached that on this path, so it was not exempted — the same
call `_unit_declared_raw_value` made, and the same reason.

## The builder sends `0..110` out of habit, and it is right half the time

`[hinge]` prints which way the lid opens, in as many words. Both of PR #180's
runs sent `[joint_limit] 0..110` anyway, and the outcome differed only because
the side did:

| run | edge | `[hinge]` printed | `[joint_limit]` sent | |
|---|---|---|---|---|
| `20260916_220103` | `min_y` | opens POSITIVE, "0 to 110" | 0..110 | correct |
| `20260916_205543` | `max_y` | opens **NEGATIVE**, "**-110 to 0**" | 0..110 | **wrong** |

**One run looks fine and hides the defect in the other**, which is why this has
to be arithmetic rather than a reading of the logs. A lid bounded to the wrong
side can only swing into the box it closes onto.

**The defect originates in the PLAN**, not in the builder: `205543`'s own step
14 reads *"to 0° minimum and 110° maximum"*, and the builder executed it
faithfully. So the gate is where it costs no agent call and no build step.

The sign is a pure function of the side, so a plan written before anything is
built can still be judged. `fusion_actions.hinge_opens_positive` is that rule,
and it is the SECOND statement of a fact the template also makes —
`test_actions` executes the rendered `hinge` template on all four sides and
requires the two to agree, so they cannot drift.

**ADVISORY, and the reason is specific rather than a default.** The underlying
arithmetic is certain; what is inferred is the SIDE, read from the step's
prose. This project has reverted a prose-vocabulary check before — the
landmark check in **A vase came out a lens** — after a replay that looked
exactly this clean, and the false positive here is unusually harmful: telling a
planner to flip a correct sign INTRODUCES the defect rather than wasting a
round. Promote it when a second run's worth of readable sides comes back
silent.

Replayed over **148 logged plans**: 51 mark a `[hinge]`, 12 state a side this
can read, and it fires **twice — both in `20260916_205543`**, on the two plans
that shipped the wrong limit. **0 false positives.** Every one of the 12
readable sides was checked by hand, and two were confirmed against ground
truth: the builder's own `hinge` call carried `edge: max_y` and `edge: min_y`
respectively, matching what the parser read out of the prose.

Every doubt makes it quieter: an unreadable side, an unreadable angle, a range
that STRADDLES zero (a two-way stop is never this defect), two hinges on
different sides, no hinge step, no limit step. `_dash_normal` earned its place
immediately — `220103`'s own plans write "the –Y side" with U+2013 and "the −Y
side" with U+2212, so an ASCII-only reading would have gone silent on one of
the two runs this exists for.

### Verified against real Fusion 2705.1.15

`python fusion_selftest.py` with the add-in stopped and re-run from this
checkout: **306 PASS**, and the only 2 failures are `pattern_rectangular`'s
6-elements-for-a-2x1, which this file has recorded since it was found and
deliberately refuses to fudge. Both new groups pass on their first live run,
with no template change:

| group | declares | result |
|---|---|---|
| a teardown: two scratch bodies deleted, the keeper untouched | 1 body | pass |
| an emptied root: every body deleted by name | 0 bodies | pass |

**A body count is not the whole proof for the first of those, so it ends on a
FILLET.** A delete that reported success while leaving the bodies would pass a
count taken before it, and one that took the wrong body would leave nothing for
the fillet to find — the device the `unfile_component` group already uses.
Measured directly in a scratch document as well: `deleted 2: ['Scrap1',
'Scrap2']; root bodies 3 -> 1`, the survivor reading back as `['Keep']`, and a
name the root lacks refused as `no body in the root named ['Nope']`.

### Two live runs, and the builder reached for it — 20260917_204626, 20260918_094710

Same brief and configuration as PR #180's, on Fusion 2705.1.15.

**Run 1 died on the gateway, not on anything here.** `ended: failed
(PipelineError)`, `Error code: 503 - Service temporarily overloaded`, 26
minutes in. Its build ran six catalog actions clean and then had one
hand-written fillet script REFUSED by the preflight for
`addConstantRadiusEdgeSet(... createByReal(1) ...)` — a live true positive for
`_raw_dimension_values`, on the 10x route that reports success. It never
reached a rebuild, so it had no occasion to tear anything down.

**Run 2 is the first plan in the whole record to carry `[hinge]`, `[joint]`
AND `[joint_limit]` together**, and it did two useful things.

**It exposed a false silence in the new sign check**, which is recorded above:
its limit reads `-80 deg ... 0 deg (lid opens upward ~80 deg)` and the
parenthetical MAGNITUDE made the range look like it straddled zero. Fixed, and
the fix is one-directional.

**And its REBUILD reached for `[delete_bodies]` rather than hand-writing a
teardown loop** — twice, at steps 36 and 37, its own thought reading *"Delete
incorrect bodies MugBody and LidOuter"*. That is the question this work was
built to answer, and it is answered: given the action, the builder used it.

Both calls were REFUSED, by the action's own guards, and both refusals are the
designed behaviour rather than a defect:

| step | what it asked | what it got back |
|---|---|---|
| 36 | delete `MugBody` **and** `LidOuter` | `no body in the root named ['LidOuter']. The root holds ['MugBody'].` |
| 37 | delete `MugBody` | `the root went from 1 to 1 bodies where deleting 1 should have left 0` |

The first is the resolve-every-name-before-deleting guard doing exactly what it
exists for: one bad name in the list, and **nothing was deleted** — the batch
was refused with the root's real contents named, rather than half-emptying the
design. The second is the count guard, and **it is not fully explained by the
log**: the document was already in a confused state (a `MugBody` belongs to no
step of this plan) and read completely empty two steps later. What the guard
did is the point — it refused rather than reporting a success it could not
substantiate, which is the whole of *"the Boolean is only a claim"*.

**The action itself was re-verified live against that exact shape afterwards**,
on a PARAMETRIC design, since that is the one thing the self-test's fresh
documents do not prove: one body named `MugBody`, `deleted 1: ['MugBody']; root
bodies 1 -> 0`, body gone and the timeline 2 -> 1. So the refusals were about
the document, not the template.

**Build attempt 1 reached `done`** — 21 steps, 18 scripts, 1 failure, through
`[hinge]` (step 23), `[joint]` (26) and `[joint_limit]` (27) — and BOTH
reviewers ran, `analysisAgent` at 8.4 s and `critiqueAgent` at 18.8 s. The run
then died at step 40 on a 90 s bridge timeout, on a parameter-table script that
is **not** a teardown and whose `createByReal(value / 10.0)` is correctly
converted. 39 calls, 1,144,774 tokens, 2441 s working.

**THE PREFLIGHT CHECK NEVER FIRED LIVE, and the reason is the honest one:
neither run hand-wrote a delete loop.** It is insurance against the route
`20260916_205543` took, not a mechanism these two runs exercised. What they did
exercise is the other half of the same fix — the builder had an action to reach
for, and reached for it.

Two things stayed broken and are not fixed here. The hinge SIDE is still
unreadable on real plans (`the face at y = width`, and a first draft's
`y = 60 mm` with no sign), so the sign check is silent on run 2 — correctly, as
it happens, since a `max_y` hinge does open negative and `-80..0` is right. And
`face_pocket` refused a call for a missing `center_z_mm`, which cost a step and
a `lookup_api` before the builder supplied it.

## The hinge opened backwards, and the sign had only ever been checked against itself

Reported from the screen: the lid swings the wrong way. It does.
`20260918_094710`'s hinge, driven in its own document and measured by the
lid's bounding box rather than by anything printed:

| rotationValue | lid z-range | |
|---|---|---|
| 0 | 38.29 .. 47.71 | closed, sitting on the base |
| **-20 deg** | **16.31** .. 49.04 | underside drops INTO the box |
| **-60 deg** | **-15.74** .. 49.43 | underside is BELOW the base's own floor |
| +60 deg | 36.57 .. **101.74** | opens |
| +110 deg | 36.96 .. **105.79** | fully open, swung back over the hinge |

That run's `[joint_limit]` is **-80..0**, so the only motion the plan allowed
is the one that buries the lid. `[hinge]` printed `THE LID OPENS at NEGATIVE
angles` and `hinge_opens_positive("max_y")` returns `False`; both are wrong.

### The arithmetic is right and its precondition was never stated

Fusion turns a revolute joint's **FIRST geometry relative to its second**. The
template's reasoning — *"the lid lies inward of the axis, so about +x it rises
for a positive angle on the min_y side"* — is correct **for the lid turning by
+theta**. Pass the BASE first and a positive angle turns the base, so the lid
is seen to move the other way and every sign inverts.

Measured live 2026-09-18 by driving the joint on all four sides in both
orders, a fresh scratch document each time, the shipped templates throughout:

| the joint's first part | agreement with `hinge_opens_positive` |
|---|---|
| **lid first** | **4 of 4 correct** |
| **base first** | **4 of 4 inverted** |

The numbers mirror exactly — `min_y` and `max_y` swap the same pair of lid
tops (49.66 / 92.37), as do `min_x` and `max_x` (49.66 / 106.51) — which is
what a one-frame sign error looks like and not what four independent mistakes
would look like.

### Why nothing caught it, which is the part worth keeping

**`hinge_opens_positive` and the template's print are the same expression**,
and `test_actions` executes the rendered template on all four sides and
requires the two to agree. That check passed throughout. It could not have
failed: it compares a copy of a rule with the rule. **Two statements of one
fact agreeing is not evidence about the world** — and this file had recorded
that idiom as a strength (*"a second, independent statement of the same
fact"*) without noticing that here the second statement is not independent,
it is the same arithmetic pasted twice. No test had ever driven a joint.

**And the live self-test passed for a reason that is worse than not testing
it.** Its hinged-box group names the base first AND grounds it — so
`joint`'s grounded swap fires, the lid becomes the moving part, and the sign
comes out right BY ACCIDENT. `20260918_094710` named the base first and
grounded nothing, so no swap happened, the base stayed first, and the lid
swung backwards. The self-test was green on a configuration no real run
produces.

**The grounded swap was documented as free, and it is not.** `joint`'s own
comment read *"which one Fusion would have moved is immaterial and the swap
costs nothing"*. That is true of POSITION — both points are put at the same
world coordinates, so nothing moves either way — and false of the ROTATION
SIGN, which it silently reverses. A claim that is right about one property
and wrong about another is exactly the shape this file keeps paying for.

### The fix, and why it is the order rather than the sign

Negating the arithmetic was the obvious repair and is wrong: it would be
correct for a run that grounds nothing and wrong for a properly grounded
assembly, where `joint` already swaps to lid-first. `ASSEMBLY_FIT` requires
exactly one grounded part, so the well-formed case is the one negation would
break.

So the convention is made explicit instead, in the direction that is already
true whenever the assembly is well formed:

- **`hinge` tells the builder to name the LID first** and says why — Fusion
  turns the first part, and the other order reverses the sign. The arithmetic
  is then correct as written, in both the grounded and the ungrounded case,
  because the lid is never the grounded part.
- **`joint` prints which part a positive value drives**, and says outright
  when it swapped the order it was given. A swap that reverses every
  `[joint_limit]` in the plan must not be silent.
- **`hinge_opens_positive`'s docstring states the precondition** and records
  that the pair-agreement check is not evidence.

`_joint_limit_sign_findings` and `hinge_opens_positive` are unchanged
arithmetically — the bug was never in the expression.

### The standing guard DRIVES the joint

`fusion_selftest.py`'s **"A hinge opens the way the sign says"** builds a
hinged box on each of the four sides, joints it lid-first, sets
`rotationValue` to +45 and -45 deg, and reads the lid's own bounding box back.
It asserts the lid is HIGHER at the sign `hinge_opens_positive` claims. A
printed claim about a sign is what let this through, so the check moves
something and measures it.

### What this does NOT do

It does not stop a plan naming the base first with nothing grounded — that
build now gets a printed warning naming the mover, and nothing refuses it.
Enforcing the order at the gate would mean reading the `[joint]` step's
component order out of prose and predicting the grounded state, which is the
vocabulary guess this file has reverted before. And the four sides are
measured on ONE box geometry; the sign is a function of the side and the
joint order, both of which are exercised, but not of every shape a hinge can
be asked for.

## The planner was told the opposite of the builder — 20260918_192916

PR #183 fixed the hinge sign by making the ORDER explicit: `joints.add` turns
the FIRST geometry, so the template stopped saying "joint base first, lid
second" and started saying "State the [joint] with the LID's component FIRST".
It changed the template's printed line and **left `hinge`'s `planner_note`
alone**, and that note still read *"after filing, state the [joint] revolute
at that point, base first"* — written 2026-09-10 in `e1bd463`, when the sign
had been measured base-first and the measurement was wrong.

So for eight days the two halves of the system were told opposite things:

| | what it read |
|---|---|
| the PLANNER, from `planner_view()` | state the [joint] **base first** |
| the BUILDER, from the template's own output | state it with the **LID first** |

**The planner writes the `[joint]` step, so the planner's copy is the one that
decides the build.** `20260918_192916` — the first run after #183 — read that
note and wrote `[joint] Join 'Base' and 'Lid' with revolute joint`, base
first, with nothing grounded. It did exactly what it was told.

Found by reading `planner_view()` rather than by running anything: both
statements render from the same module and neither test compared them. The
existing checks pinned the note's BORE claims ("twice its bore", "0.35 per
side") and the template's SIGN, and nothing pinned the one fact they now
disagreed about.

### The ground truth, measured a second way

`fusion_selftest.py`'s guard drives the joint and scores the lid's bounding
box `maxPoint.z`. That is one method, and #183 records its first cut reading a
0.0 box as "did not rise". So this was re-measured independently, on Fusion
2705.1.15, scoring **the volume the lid and base actually SHARE** — temporary
B-Rep booleans, because "swings into its own box" is an interference claim and
interference is what to measure. All four sides, both orders, nothing
grounded:

| edge | `hinge_opens_positive` | lid named first | base named first |
|---|---|---|---|
| min_y | positive | **positive** ✓ | negative ✗ |
| max_y | negative | **negative** ✓ | positive ✗ |
| min_x | negative | **negative** ✓ | positive ✗ |
| max_x | positive | **positive** ✓ | negative ✗ |

Opening reads **0.0 mm³ shared**; the wrong sign buries **3202–3914 mm³** of
lid inside the base with its underside below the base's own floor (z −6.4 at
45°, −15.7 at 60°, against a floor at −0.01). **Lid-first agrees 4 of 4,
base-first inverts 4 of 4** — #183's claim, confirmed by a method that shares
none of its arithmetic.

### Both of PR #180's verdicts were read off that sign without its precondition

The table in **The builder sends `0..110` out of habit** calls one run right
and the other wrong. Both were read from the template's printed sign, and
neither joint was ever driven. Re-read against the measurement above:

| run | side | order | grounded | its limit | that table | actually |
|---|---|---|---|---|---|---|
| `20260916_205543` | max_y | BASE-first | nothing | 0..110 | **wrong** | **right** |
| `20260916_220103` | min_y | BASE-first | builder grounded `BasePart` | 0..110 | right | right |

`20260916_205543` is the run `_joint_limit_sign_findings` was built on and the
only thing it ever fired on — **twice, and both findings were the exact
inverse of the truth.** Its step 34 printed the pre-#183 line *"THE LID OPENS
at NEGATIVE angles (joint base first, lid second)"*, its steps 35/36 filed
both parts with no `GROUNDED` line, and its step 37 jointed `'BaseComp'` to
`'LidComp'`. Base-first on max_y opens POSITIVE, so its 0..110 was correct and
the check's *"Bound it -110 to 0 degrees instead"* would have buried the lid.

**The check would have introduced the defect it describes.**

### And the gate cannot decide it for a base-first plan at all

The obvious repair is to read the `[joint]` step's order and invert. That was
written, and `20260916_220103` killed it. Its plan says only *"Turn 'Base'
into a component named 'BasePart'"* — and its **step 31 printed `'BasePart' is
GROUNDED`**. The builder grounded it; the plan never said so. `joint` swaps
its two geometries when the part named first is grounded, so the mover swings
back to the lid and that plan's 0..110 is right for a reason nothing in its
text states.

So the mover is a function of the part order AND the grounded state, and
**grounding is routinely a BUILD-time decision**. A gate reading plan text
cannot tell a base-first-and-grounded plan from a base-first-and-floating one,
and those two want opposite limits.

`_joint_limit_sign_findings` therefore speaks in **one configuration only —
the LID named first**, which is what this system now prescribes and what
`hinge` prints. Five things are load-bearing, and all 7 mutations of them fail
`tests/test_design_checks.py`:

- **The order is read from the plan's OWN names, never from a vocabulary.**
  `hinge` takes its bodies base-then-lid, so the joint's first component is
  tied to whichever of those two the hinge step named, by shared prefix. A tie
  to both or to neither is silence.
- **`_MIN_PART_PREFIX` is 3**, because the domain's own word is `Lid` and
  nothing shorter separates it from `Base`/`Box`. Safe at three here and
  nowhere else in that file: this is a two-way test between the plan's own two
  names rather than a search over a vocabulary. At one, `Cap` ties to `Cover`
  on a single letter and the check rules on a plan naming neither part.
- **A plan that grounds ANYTHING is silent**, per `20260916_220103`.
- **Two `[joint]` steps are two orders**, the rule two hinges already follow.
  The case that proves it states base-first THEN lid-first: with the lid-first
  joint written first it passes whatever the guard does, and that version was
  written first and the mutation walked straight through it.
- **An unreadable order is not a licence to assume the good one.** 19 of the
  23 readable `[joint]` steps in the logged record name the BASE first, so
  assuming lid-first assumes the rarer case and hands back inverted advice.

Replayed over all 150 logged plans (53 marking a `[hinge]`): **0 findings**,
against 2 before — and the 2 were the inverted pair above. The check is
narrower than it was and it is now correct rather than lucky.

### The two runs

Same brief and answer as every prior round (*"Design a small hinged box with a
lid that opens."*, 80 × 60 × 45), same configuration
(`nvidia/nemotron-3-super-120b-a12b` +no_think, vision
`nemotron-3-nano-omni-30b-a3b-reasoning`), Fusion 2705.1.15.

- **`20260918_192916`** — `reached: design gate`, `ended: failed
  (PipelineError)`. Its plan was fully marked 13/13 and named the **base
  first**, which is the live confirmation of the defect above. It then died
  when `designReviewAgent` returned an invalid tool and, on the repair pass, a
  `verdict` missing `pass`. That is the model failing the output contract
  twice, not a gateway fault: no 503, no timeout, and the gate's own calls
  averaged 163.6 s. 10 calls, 199,148 tokens, 891 s.
- **`20260919_040104`** — run with the corrected note. `ended: completed`,
  `reached: finished`, plan marked 10/10, 2 bodies in PLA, 28 calls, 619,518
  tokens, 1816 s. **And it never built a hinge.** Three gate rejections, fell
  through at the revision cap; its planner never wrote a `[joint]` step in any
  of the three plans (plan 1 invented `[finger_notch]`; plans 2 and 3 state a
  `[joint_limit]` with no `[joint]` to limit), so it does not answer the order
  question either. Its `[hinge]` was refused by the action's own guard —
  *"'Lid' does not stand ON 'OuterBox': the base's top is at z=45.0 and the lid
  spans z 43.0..45.0"* — the plan having built the lid overlapping the base
  rather than on it. The builder then hand-wrote replacements and was stopped
  twice by the preflight's 10x guard (`Point3D.create` handed millimetres from
  a `.value * 10`), which is `_millimetres_into_raw_sink` earning its place
  live. Geometry stalled at 10 steps / 9 scripts / 5 failures; the materials
  phase stalled on the no-progress guard, because applying a material adds
  no timeline entry (since fixed: **The materials phase is not a stall**). `analysisAgent` read the
  result correctly: *"the hinge mechanism is missing, and the lid is solid and
  sealed, so it cannot be opened or closed."* Its brief was reworded by the
  orchestrator to *"Design a small hinged box featuring a lid that attaches via
  hinges and can be opened and closed."*, so compare it on that rather than on
  what was typed.

**NEITHER RUN DROVE A HINGE, and that is the honest limit of this round.** The
sign is now measured 4 of 4 both ways and the arithmetic agrees with it, but
no pipeline run has yet built a hinge, jointed it and had the result driven.
The question #183 left open — *does a real planner follow "name the lid
first"* — is still open: run 1 predates the fix and run 2 wrote no joint.

### The A/B, and what it does and does not show

The open question — *does a real planner follow "name the lid first"* — does
not need a 40-minute run. The technique this file already records for the
`requirementsAgent` hinge change works here: call the REAL
`designPlannerAgent` prompt on the same brief and spec, once with the old note
and once with the new, and read which part the `[joint]` step names. The only
difference between the arms is `hinge`'s `planner_note`, swapped by exact
string replacement in the instructions the agent actually receives
(`_evidence_20260919_hinge/note_ab_sampler.py`).

| arm | readable | wrote a `[joint]` | order |
|---|---|---|---|
| OLD note ("base first") | 3 | 3 | **all BASE-first** |
| NEW note, 420 chars | 3 | 0 | — |
| NEW note, 321 chars | 3 | 1 | **LID-first** |

The one plan that wrote a joint under the corrected note named `'LidPart'
(first)` and `'BoxPart' (second)`, annotating the order itself. **That is one
sample.** It points the right way and settles nothing on its own, which is the
same bar `MIN_RUNS_PER_CONFIG` sets everywhere else here.

**A HYPOTHESIS WAS FORMED FROM THESE SAMPLES AND IS NOT SUPPORTED, and it is
recorded because it was nearly acted on.** The first corrected note ran 420
characters against the original's 221, and all three of its readable samples
dropped the `[joint]` step — as did all three of `20260919_040104`'s plans,
which ran with it. Six observations in a row reads like a cause, and the
obvious reading was that the extra text pushed the step out. Then the baseline
was measured: **20 of the 53 hinge plans in the logged record wrote no
`[joint]` step at all, 38%, every one of them under the OLD note.** At n=3,
three omissions against a 38% base rate is a 5% draw and two is unremarkable.
The omission is a standing planner behaviour that long predates this change,
and nothing here shows the note made it worse.

The note was shortened to 321 characters anyway, for the reason that always
applies rather than the one that turned out to be wrong: it goes to the
planner on every run and this file spends a section on prompt growth being one
of two measured causes of runs failing to finish. Do not read the shortening
as a fix for an omission problem — there is no evidence of one.

**The unparsed rate is the other thing to carry forward.** Two of five samples
in the short arm and one of four in each of the others came back as a
`PipelineError` — the same output-contract failure that killed
`20260918_192916` at the design gate, on the planner rather than the reviewer.
A third of this experiment's calls produced nothing usable, which is worth
knowing before anyone sizes a future one.

### The 90-second timeout of 20260918_094710 was the add-in being stopped

That run is recorded as dying on a bridge timeout at step 40, on an ordinary
parameter-rewrite script, and the cause was left as "not this project's bug".
The add-in's own log settles it. Its last lines around that run are:

    10:26:15 stopped
    10:26:47 started — watching .../athena-fusion-local-setup-467ea8/...
    10:27:10 get_state: returned 0 bodies, 0 sketches
    10:27:17 stopped

and then **nothing until 11:10**. Step 39's response landed at 10:27:10 and
step 40's `bridge_error` at 10:36:56, so the script went out around 10:35 —
eight minutes after the add-in was stopped, and it was never picked up (no
`execute_script` line for it anywhere). Not a slow script, not App Nap, not a
dialog, not the gateway: **somebody stopped the add-in under a live run**,
which is the installer hazard this file already warns about, seen from the
other side. The `get_state` returning 0 bodies in the same window is the same
event — the document had been reset too.

Worth keeping as a diagnosis rather than a fix: the bridge cannot tell "nobody
is listening" from "Fusion is busy", and the add-in log is what separates
them. Check it before attributing a timeout to anything else.

### A bridge timeout now says which fault it was — `fusion_ack.json`

8 of the 20 logged runs that ended `failed (PipelineError)` ended on `Timed
out after 90s`, and the message could not say which of those two faults it
was. The add-in now writes a receipt, `fusion_ack.json` (request id, stage,
pickup time, pid, the `PROJECT_ROOT` it watches), atomically — when the watcher
thread picks a request up (`picked_up`), and again when Fusion's main thread
starts it (`started`), both BEFORE the request is handed on, so a Fusion that
freezes the instant it gets one still leaves a receipt. `_wait_for_response`
reads it only on a timeout: a receipt for another request means the add-in
never saw this one (stopped, or watching another checkout — and the installed
copy's `project_path.txt` is named when it points elsewhere); `picked_up`
means the main thread is held; `started` means Fusion is running it. **No
receipt at all gives today's message unchanged**, because an add-in too old to
write one must read as "cannot tell", never as "not picked up".
`RESPONSE_TIMEOUT_SECONDS` stays 90. `tests/test_bridge_ack.py` exec's the
watcher, the handler and `write_ack` out of the add-in source and drives all
the messages; 13 of 13 mutations fail it. **It has NOT been executed live**:
the receipt exists only once the add-in is reinstalled from the checkout it
should watch and Stop/Run in Fusion — until then every timeout keeps the old
message.

## Parts that drive each other: gear trains and motion links — 2026-09-23

Every joint before this related one part to the ground: a lid to its box, a
block to its rail. A mechanism whose parts depend on EACH OTHER — two meshing
gears, a rack and pinion — is several joints that are not independent, and
Fusion states that as a **motion link**. Nothing in the system could make one,
and nothing could make a tooth either.

Two parts hinged together and two parts merely touching are the same bodies;
two gears whose joints are linked and two gears spinning independently with
their teeth passing through each other are ALSO the same bodies, parts and
joints. So, like the joints before them, the links are the one statement of the
mechanism no measurement recovers — and the geometry that makes them work (the
centre distance, the tooth phase, the ratio and its direction) is exactly the
arithmetic a plan gets wrong and every measured check passes.

### Three actions, one of them changed

- **`spur_gear`** — an involute gear from module, tooth count and thickness.
  The outline (`GEAR_OUTLINE_FN`) is the textbook profile drawn as straight
  chords, so its area is exact by the shoelace formula and the built body's
  volume is ASSERTED (to 0.2%), the identity `extrude_outline` rests on. A gear
  built with `mesh_with` + `mesh_angle_deg` is placed at exactly m(z1+z2)/2 and
  turned so its teeth fall in the partner's gaps (`GEAR_PHASE_FN`), and the
  pair's shared volume is measured with a temporary B-rep boolean — the action
  REFUSES a mesh whose teeth overlap. A gear placed BY HAND is checked against
  every gear already built: at exactly the meshing distance it is phased to
  mesh automatically; closer than the tips reach is refused as a collision.
  `axle_into` stands a clearance-fit axle (0.35 per side under the bore) on the
  frame and fuses it there; the frame's surface under the gear is found by a
  containment search down the gear's axis, because once one gear has stood its
  axle the frame's bounding box top IS that axle's tip, and every later gear
  was refused (measured live). Every gear stamps its numbers onto its body as
  ATTRIBUTES, and every later step reads them back rather than re-deriving them.
- **`motion_link`** — ties two joints at a ratio. Between two `spur_gear` gears
  the values are derived from the tooth counts (360 : 360·z1/z2), the link
  refuses two gears whose centres do not mesh, and it DRIVES the pair through
  0.25, 0.5, 0.75 and 1.3 tooth pitches in each direction to find the one in
  which the teeth do not collide — because the sign of a joint's positive
  rotation depends on which part it names first, "external gears counter-
  rotate" does not decide `isReversed` on its own. Explicit values (deg for a
  revolute, mm for a slider) cover a rack and pinion.
- **`joint` gained `at_gear`**: the joint sits at the named gear's centre on
  its underside, about z, read off the gear. The origin slots became optional
  (one or the other is required).

### What only Fusion could say, and said

- **A proxy body carries no attributes.** A body filed into a part is reached
  through its occurrence as a proxy, and the proxy reported 0 attributes where
  its native body held all nine. `_gear_of` reads the native body and moves its
  centre by the occurrence's translation.
- **The collision check is evidence only because it has been seen to fire.**
  With one link's direction flipped, the reversed pair shares **100.58 mm³** at
  a quarter pitch — and **0** at a half pitch, because turning both gears half
  a pitch the wrong way lines a tooth up with a gap again. So every direction
  probe includes a quarter pitch, and the self-test judges the flip there.
- **Driving the first joint propagates through BOTH links.** Rotating J1 to
  4.5 … 200° read J2 at exactly −2/3 and J3 at exactly +4/3 (the idler reverses
  once each way), with zero overlap between any pair of gears and between each
  gear and its axle at every angle.

`fusion_selftest.py` carries both halves: the *gear train* catalog group
declares 0 loose bodies, 4 parts, 3 joints, 4 filed bodies and — a fifth count,
`LINKS`, printed by every group — 2 motion links; and **A gear train turns
together** drives it and requires the flipped link to collide.
`tests/test_selftest.py` proves the reporter with `gearslip` (a link carrying
the wrong ratio) and `gearblind` (an overlap check that never sees a collision).
**Executed on Fusion 2705.1.15, 2026-09-23: 364 PASS, and the only 2 failures
are `pattern_rectangular`'s known 6-for-a-2×1.**

The gear geometry is also executed WITHOUT Fusion in `test_actions`: every
outline from 10 to 80 teeth is one simple loop reaching exactly its tip and
root radii, and an independent point-in-polygon test shows four gear pairs
meshing clear through a turn — and colliding half a tooth out of phase or
turned the same way, which is what makes the passes mean something.

### The state export carries the links

`_motion_link_info` exports each link's joints, values, direction and
suppression; `format_state_for_prompt` prints them, and says outright when a
design has several moving joints and no link. `test_contracts` now DERIVES the
list of `_*_info` serialisers from the add-in, so the fifth collection could
not have been added unswept.

### What the first live runs found

**`20260923_135157`** — *"Design a gear train of three meshing spur gears on a
base plate, so that turning the first gear turns the other two."* The spec
listed the three gears as features (the new requirements rule worked), named
the object "Base plate for three meshing spur gears", and the planner built
each gear as a revolved CYLINDER joined into the plate. The reviewer approved
it and every check passed: `_mechanism_findings` went quiet on "clearance" in
"clearance hole", its wide silencer doing what it was built for. Fixed by
`_gear_feature_findings` — BLOCKING, a count of the spec's gear features
against the plan's `[spur_gear]` markers — plus the part line naming the WHOLE
object, a planner rule that a `gear` feature is a `[spur_gear]` step and its
own part, and `_step_strings`: that planner emitted its steps as
`{"text", "tool"}` objects (1 of 127 logged plans ever has), which left every
marker-based gate check reading nothing.

Four latent defects the runs would have met were fixed before they did:
`_pivot_findings` would have reported every gear train as "a lid printing
loose" (`spur_gear` builds the pivot); `_body_count_findings` would have
BLOCKED the loose gears mid-build (`\bcomponent` cannot see `make_component`
— the underscore is a word character); a signature's "Ten mm" was a size
refused for having none; and `joint`'s origin could not come from a gear.

**`20260923_140617`** — the same brief, and the first time the LLM pipeline
built a working moving mechanism. The plan now used `[spur_gear]`, `[joint]`
and `[motion_link]` (20, 40 and 20 teeth, module 2), but stated every centre
itself and named no `mesh_with`; the reviewer objected to the missing phase on
the third and last round, too late. The BUILDER added `mesh_with` on its own,
and build attempt 1 ended `done` with three gears on fused axles, four parts,
three revolute joints and two motion links, each link's own drive check
passing at 0.000 mm³ of tooth overlap. Fixed so it no longer rests on the
builder's initiative: the gate BLOCKS a linked gear placed without
`mesh_with`, and `spur_gear` checks a hand-placed gear against every gear
already built, root or filed.

Then the inspector reported "the motion links are missing" and "the gear
bodies were never created", about a state listing all of them, and the critic
asked for all three gears again. The rebuild tried to tear the frame down,
unfiled it — and **unfiling a part silently deleted every joint and link that
named it**. Three fixes: both reviewers now get `_mechanism_block`, the parts,
joints and links as measured, ahead of the state and silent when a design has
no joint; `unfile_component` reports the joints and links it takes down;
`spur_gear` refuses a name already filed in a part rather than building a
second gear through the first. The state text also stopped misleading: a
joint's point-only sketch no longer reads as "loops closed but enclosing
nothing", an assembly with nothing grounded says so, and link values print
in degrees. The run was stopped during the rebuild.

**`20260923_155029`** — the gate's reviewer asked for "a hole in the base plate
for each gear axle", then for the axle to be joined to the plate as a press
fit. The plan drilled three holes; `axle_into` then found no plate under the
gear's centre and said the centre was "not over" the plate (it was — over a
hole); and the builder, following the carried-forward review note, COMBINED
Gear1 INTO the plate. A gear fused to its frame cannot turn and nothing saw it:
the plate's volume simply grew. Four fixes: `combine` refuses to join a gear
into anything but another gear; `_consumed_gear_findings` BLOCKS a state in
which a gear's sketch (`<name> gear outline`) exists and no body of that name
does; the gate BLOCKS a `[hole]` drilled for an axle under gears that build
their own; and the `axle_into` message tells a drilled hole from a centre off
the frame. The knowledge and the action's note now say plainly that the axle is
fused INTO the frame and runs CLEAR through the gear, and is the whole bearing.

### A moving part never touches what it moves over

Reported from the render of `20260923_140617`: the top of the plate touched
the bottom of the gears. Its plan stood them at `base_z = base_thickness` — the
natural reading of "on the plate" — and `axle_into` looked for material only
under the gear's CENTRE, where the plan happened to have pocketed a Ø6 recess,
so a gear lying flush on the plate built cleanly.

`spur_gear` now keeps `running_clearance_mm` (0.5, the free-running fit
rounded up) to its `axle_into` frame. The frame's highest point anywhere under
the gear is found by intersecting the frame with a cylinder the size of the tip
circle, so a boss or a raised pad under the teeth counts as well as the plate's
top. A gear stated less than the clearance above it is LIFTED — by up to 3 mm,
which is the plan meaning "on the plate" — and says so; anything deeper is a
gear buried in its frame and is refused with the height to use. The gap is then
PROVED rather than assumed: a copy of the built gear moved down by the
clearance must intersect nothing. Measured live on 2705.1.15 with gears stated
flush on a 4 mm plate: both lifted to z 4.50, and Fusion's own
`measureMinimumDistance` from each gear to its frame reads 0.35 mm — the
axle's radial fit, the tightest gap anywhere — where it read 0 before.
`fusion_selftest.py`'s gear train now states its gears flush on purpose and
requires that distance to be at least 0.3.

### `gear_train`: the whole mechanism in one step, because composition kept failing

Three live runs composed a train from `spur_gear`, `make_component`, `joint`
and `motion_link`, and each got a DIFFERENT piece wrong: centres stated by
hand with no phase, fillets after filing, a plate narrower than its gears,
axle holes drilled where the axles had to stand, a gear placed off the plate's
edge. That is `hinge`'s argument met again — the arithmetic is spread over a
dozen steps — and the answer is the same: one step.

`gear_train` is the catalog's first MACRO. An `Action` may carry `expand`, a
function from its slot values to a list of `(action_id, args)`; `render()`
validates the macro's own slots as usual, then renders each piece through its
OWN template and joins them into ONE script. Two properties fall out of that
and both matter. Every piece keeps the outcome guards it was proved with — the
volume identity, the collision measurement, the clearance proof, the drive
check — so the macro adds no unverified Fusion code at all. And the whole train
is ONE bridge request, so the add-in rolls the lot back if any piece raises:
a half-built train cannot be left behind.

The expansion derives what the plans kept getting wrong: each centre from the
one before at m(z1+z2)/2 along `angles_deg`, a plate sized to the union of every
tip circle plus max(5, 2m), the gears' height from the plate's top (each then
lifts itself to its running clearance), a grounded plate, one `<gear> axle`
joint per gear and one `<a>-<b> mesh` link per pair. A train whose angles fold
it back so two non-meshing gears would collide is refused before Fusion is
touched. The gate treats a `[gear_train]` step as having built the spec's gears
and needing no joint or link steps of its own; `_moves_no_material` excludes
macros, since an empty template is not an empty build.

Measured live on 2705.1.15: one request, 18.6 s, and the self-test now drives
BOTH the composed train and the macro — exact ratios to 200°, zero tooth
overlap, every gear clear of the plate by Fusion's own minimum distance, and
the reversed link colliding in each.

### The spec is checked against the brief — 20260923_182347

The brief asked for "three meshing spur gears on a base plate".
`requirementsAgent` listed **four** gear features and a **148 x 12 mm** plate
under gears up to 63 mm across; its own assumption reads "width 12 mm to
accommodate gear face plus 2 mm clearance", so it took the gears' face width
for the plate's width. Everything downstream then enforced that spec. The
planner noticed, paused twice, and was told "three gears" twice. The gate's
`_gear_feature_findings` still BLOCKED it for building three. The reviewer
told it to shrink its correctly sized 73 mm plate to 12 mm. The last plan built
four gears on a 12 mm strip.

Every check here judges a plan against the spec, and nothing judged the spec.
`design_checks.spec_findings` is that check. It makes two claims, both
arithmetic on the spec's own numbers:

- **A gear count the user's words contradict.** `brief_gear_count` reads "three
  meshing spur gears" or "3 gears". A tooth count ("a 20 teeth gear") is not a
  gear count, and a brief stating two different counts states none.
- **A frame narrower than its biggest gear's tip circle**, m(z + 2). That is
  true whatever the layout. A line of gears longer than its plate depends on a
  layout the spec does not state, so it is not claimed.

`stage_requirements` hands a failing spec back **once**
(`MAX_SPEC_REVISIONS` is 1) with the findings in the prompt, so fixing it costs
one call rather than a gate round per stage it misleads. A second miss goes on
to the gate. Separately, the gate's own gear count now takes the **user's**
number over the spec's list, the rule `_dims_pinned` follows for a size.

Replayed over all 72 logged specs, it fires on 3 runs and on nothing else.
All three are gear runs whose plate was narrower than its gears (30 mm under
84 mm in `140617`, 20 mm in `155029`, 12 mm here). Five mutations fail
`test_actions`. One was MISSED first: the `gears` exclusion in the count
regex, until a case with no "and" between two counts was written.

### Runs 8 and 9: a working train, then a rebuild that took it apart — 20260923_185027, 20260923_190310

Same brief, same configuration, materials skipped as irrelevant to a gear test.
Run 9's FIRST build is the first LLM-built gear train that does everything the
goal asks for. Three gears stood 0.5 mm clear of the plate, filed as 4 parts
with 3 revolute joints and 2 motion links, and both links' drive checks passed
at 0.000 mm³ of tooth overlap. The critique then asked for a rebuild, and the
rebuild took the working mechanism apart and never put it back together.
Each defect below was found in that sequence and fixed at its source.

**The spec is widened when a respec still gets the plate wrong.** Run 8's
respec came back with the plate still narrower than its gears.
`design_checks.widen_frame` raises the plate's narrowest side to the largest
tip circle plus max(5, 2m), and writes the change into `assumptions` in its
own words. It never overrides a size the user stated: a brief carrying a
measurement is left alone.

**A train composed by hand on one plate is BLOCKED toward `[gear_train]`.**
All 15 composed gear plans on record got a different piece wrong. So did run
8's, which laid out meshing `[spur_gear]` steps axled into one plate. The same
footing `hinge` stands on: one step builds what composition keeps failing. A
fillet or chamfer after `[gear_train]` is blocked with "delete it". The macro
filed every body it would act on, and the plate comes rounded.

**"Never reached" was a false claim about a finished build.** Steps that are
not labelled BELOW the highest step the build claimed were built under another
step's label. They are now `unlabelled`, and the block says to judge them by
the state. The old wording became the inspector's claim that the build
"stopped after script 13", about a finished gear train.

**`delete_bodies` uses a Remove feature in a parametric design, never
`deleteMe()`.** The rebuild unfiled all four parts and deleted them, and the
delete reported "the root went from 4 to 3". `deleteMe()` deletes the FEATURE
that made the body, and every later feature that joined into it recomputes
without it. Measured live on 2705.1.15, on a plate with two gears whose axles
were fused into it: deleting the plate turned the two axles into loose bodies
named `Body4` and `Body5`, **in either delete order**. The add-in's rollback
cannot restore a deleted feature either: after the failed script the document
still held `Body4`/`Body5`, and run 9's next step hand-deleted `Body10`–`Body12`
for the same reason. `root.features.removeFeatures.add(body)` takes the body out
of the result and leaves the history, and every name, as it was. It is also a
timeline item, so a failed delete rolls back cleanly. A direct design has no
history and still uses `deleteMe()`. Verified live: the train built, all four
parts unfiled, deleted 4 → 0, and rebuilt under the same names with 4 parts
and 3 joints. The template now also compares the survivors' NAMES before and
after, because a recompute can leave the count right and every name wrong.

**A joint that will not turn was reported as a link that does not carry the
motion.** In run 9's rebuilt document, `Joint_Gear1_BasePlate` ignores being
driven. Set to 0.3 rad it reads back 0.0, with or without a link, while the
other two joints and every other gear document on the machine drive normally.
The joint's limits, lock, suppression, health, rigid groups, snapshots and
the part's grounding all read the same as in a working document. So
`motion_link` said *"driving J1 by 0.1745 moved J2 by 0.0000 — the link does
not carry the motion"*, and the builder resent the link four times. The drive
check now reads the DRIVEN joint back first. A joint that did not move is
reported as stuck, with the advice that resending the link cannot help.

### The whole base moved with the gears: nothing was grounded

Reported from the screen: in some runs, turning the gears moved the whole
base. Every open gear document on the machine was read back for grounding,
and the split is clean. The trains built by `[gear_train]`, the self-test and
run 9 ground their frame, and they behave. Run `20260923_140617`, the first
working LLM-built train, filed its plate with `grounded` left at
`make_component`'s default of no. So did four experiment documents. In those
nothing held the plate, and dragging a gear in Fusion carries every part
jointed to it, the plate included.

**Driving a joint through the API does not show this**, which is why every
drive check passed on those trains. Measured on 2705.1.15, with the plate
ungrounded and named first or second in the joint: setting `rotationValue`
turned only the gears. The drag is what the solver resolves differently, and
the only fix is for the assembly to have a fixed part.

`joint` now grounds the frame itself when nothing in the design is grounded
and exactly one of its two parts holds a `[spur_gear]` gear. Three things
about how it does that matter:

- **The frame is found by what the parts hold, not by `at_gear`.** Run
  `140617` gave its axle joints explicit origins, so keying on `at_gear`
  would have missed the very run that prompted this.
- **It says so**: `'Plate' is now GROUNDED`. The printed mover still names the
  gear. A frame named first is swapped second, as a grounded first part always
  was.
- **Any other joint is only warned about** (`NOTHING IS GROUNDED`). Which of a
  hinge's two parts is the base is the plan's call, and grounding the wrong
  one would move the box instead of the lid. A design whose grounding cannot be
  read is left alone.

Verified live in both joint orders: the plate grounded on the first joint and
stayed put, and the gears turned at the linked ratio. Three mutations fail
`test_actions`.

**And the other route to the same defect was Fusion pinning the first part.**
Fusion marks the FIRST occurrence made in a design `isGroundToParent`,
which fixes it to the root. Measured across every open document on 2705.1.15:
the first part made read True and every later part False. `[gear_train]` and
the self-test file the frame first, so the pinned part was the frame and
nothing showed. Run 9 filed Gear1 before its plate. Gear1 was pinned, so its
revolute joint read 0.0 whatever it was driven to. That is the "stuck joint"
above, reproduced in 12 steps. Clearing the flag made the joint turn (0.3002).
The `exp_link` trains filed Gear1 first AND left the plate ungrounded. There
the pinned gear cannot move at all, so the only way to satisfy a drag on it is
to swing the whole base round it.

Two changes, both verified live:

- **`make_component` frees a part it is not asked to ground.** It clears the
  first-part pin, reads it back, and says so. A pin that will not clear is
  raised rather than left to lock a joint later.
- **`joint` frees a pinned GEAR** that was filed before this change, and only
  a gear. A pinned hinge base is the plan's call, and freeing it would set it
  floating.

The same file, unfile and re-file sequence that stuck run 9's Gear1 now drives
both joints. `fusion_selftest.py`'s gear-train drive now builds the train
three ways: composed, `[gear_train]`, and **gears filed first with the frame
ungrounded**. It requires the frame to be grounded and no gear pinned, as well
as the ratio, the clearance and the collision. All 15 checks pass live.
`test_selftest`'s `gearfloat` flavour proves the check FAILS on the defect.
Nine mutations of the two changes fail `test_actions`.

### Double gears, and a compound train that climbs a level per double — 2026-09-24

Asked for "a chain of connected vertical double gears in a two-wide line".
Before this, every gear was one flat disc on one axle and a body carried one
gear's numbers. A double gear, two tooth counts fixed on one axle, was not
expressible.

- **A body carries one stamp group per LEVEL**: `athena_gear`, then
  `athena_gear_2`, and so on. `_gear_levels` reads them all, `_gear_of` stays
  the first level, and `_gear_level_at` picks the level at a given height.
  `spur_gear`'s `mesh_with` meshes the partner's level at its own height, and
  its placement check walks every level.
- **`stack_gear`** adds a level above or below an existing gear, never
  through it:
  - The new level is centred on the same axle, and its bore is READ off the
    gear by containment rather than restated.
  - A hub joins the levels. It is a tube inside both roots, reaching 0.5 mm
    into each level so the join fuses rather than meeting on a face.
  - The volume gained is asserted exactly (level area × thickness plus the
    hub's ring over the gap), and the axle is carried up through the level.
  - The sketches are named `level N outline`, never `gear outline`, which
    would read to `_consumed_gear_findings` as a gear that was joined away.
- **`motion_link`** ties the level pair that shares a height at m(z1+z2)/2.
  None is "do not mesh". Two such pairs are refused as locked.
- **`gear_train` takes `lower/upper` teeth** (`15, 40/15, 40/15, 40`). **A
  compound train STEPS UP**: a double is driven through its lower gear and
  drives the next shaft one level higher, and a single gear stays on its
  level. The two-level alternation came first and was refused by its own
  check: with 40/15 doubles, each pair's other gears sit 55 mm apart with tips
  reaching 59. They would mesh a second time and lock the train. Stepping
  gives neighbours exactly one shared level, and `angles_deg` 60,-60,60 lays
  the chain in a two-wide zig-zag. Before Fusion is touched, the layout is
  refused for any two same-level gears that are not a meshing pair and whose
  tips would meet, and for any gear that reaches another shaft's axle.

Verified live on 2705.1.15. `15, 40/15, 40/15, 40/15, 40` zig-zagged 60/-60
built in one request: 5 parts, 5 joints, 4 links. Every link passed its own
drive check at 0.000 mm³. Driving the first gear to 200° turned every shaft
at exactly the compound ratio (error 0.000000°), and no two parts, frame
included, touched at any of 7 angles. The self-test gains a single double
gear (2 bodies) and a double train (5 parts, 4 joints, 3 links); both pass
live.

The reviewer-view budget went to 29,000 and the marked-builder saving bound
to 0.82 (with an absolute floor of 18,000), each with its reason beside it:
the catalog grew, the savings did not shrink. The self-test's fake matched
groups by action ids alone, and two single-step `gear_train` groups share
them, so it now matches by script too.

**Not done: gears standing on edge.** Every gear still turns about Z.

### Gears are part of a design, not the whole of it — `assemble no` and `assemble_gears`

Reported as a direction rather than a bug: the gear and movement tools must
integrate into full designs. They did not. `gear_train` built the gears AND
filed every gear and the frame as parts, jointed and linked, in one step.
Filing is a one-way door for every action that edits a body. So once the train
existed, nothing could:

- join a crank or a pointer into a gear;
- hinge a lid to the housing the train stood in;
- add anything to the parts it had filed.

The mechanism had to be the last thing built, and a product with a mechanism
in it was not expressible.

**Building and assembling are now separate steps.** `gear_train assemble no`
builds the train and files nothing. The plan then edits the gears and the
frame like any other bodies:

- anything that turns WITH a gear is `[combine]`-joined into it, and the gear
  keeps its name and its stamps;
- the housing takes a `[hinge]`.

**`assemble_gears`** is the one step at the end. It files the frame (grounded,
with any `fixed_bodies`) and every gear, and joints each gear at its own axle.
Then it links **whichever pairs mesh, decided in Fusion** from the gears'
stamps (a level of one at the other's height at m(z1+z2)/2), because the
gears may have come from `[spur_gear]`/`[stack_gear]` steps the plan
describes only in prose. Four things are load-bearing:

- **The check runs first, while every gear is still loose.** It refuses a
  body that is not a stamped gear, and a gear that meshes with none of the
  others (nothing would drive it).
- **Each link piece runs only for a pair the check found.** `render()` gained
  `__if__` on a macro piece: the piece is indented under a condition
  computed in Fusion, so a pair that does not mesh is skipped, not refused.
- **It reads back what it made**: a part and a joint per gear, the frame
  grounded, and a link for every meshing pair. Anything missing raises.
- **The assembly steps are shared with `gear_train`** (`_assembly_steps`),
  so the two cannot drift.

The gate follows: `_gear_train_findings` is silent when `assemble_gears` is in
the plan, and `_filing_order_findings` treats `gear_train ... assemble no` as
filing nothing and `assemble_gears` as the filing step.

**Verified live on 2705.1.15, as a full product**:
- a housing shelled open at the top;
- `20, 40/15, 40` on its floor, built with `assemble no`;
- a crank joined into Gear1, and a lid hinged on the back edge;
- `assemble_gears`, which found `Gear1-Gear2` and `Gear2-Gear3`, skipped
  Gear1–Gear3, and linked both;
- then the lid filed and jointed lid-first.

Driving Gear1 to 250° turned the others at exactly the compound ratio, and no
two of the housing, the gears (crank included), the lid and the hinge pin
touched at any angle. The lid rose to 133 mm at −60°, the side `[hinge]`
predicts for `max_y`. It is a self-test group now: 1 loose body, 4 parts, 3
joints, 2 links, 5 filed bodies.

**And the spec check had become a limit of its own.** `spec_findings` read
"six double gears" as six and bounced a spec listing twelve gear levels.
`requirementsAgent` answered with six plain 20-tooth gears, and the doubles
were gone (`20260924_132329`). When the user's words say
double/compound/stacked/cluster, a count of N or 2N now agrees with them.
`requirementsAgent` is told a double gear is ONE feature,
`{"type": "double gear", "teeth": [40, 15]}`, and that gears sit beside the
housing, lid and crank as features of a larger design.

## One run, thirteen causes — 20261002_145745, "make a case for a pi5"

Reported as: it took so long, it asked unnecessary questions, the research was
no good, and it kept remaking things as though the design check knew things
the designer did not. All four are right, and the run's own log says where each
came from. On Athena's own kernel, `nvidia/nemotron-3-super-120b-a12b`
+no_think: **105 model calls, 2.09 M tokens, 85 minutes, cancelled by the user
with an empty document.**

| | minutes | what happened |
|---|---|---|
| the conversation | (the user's) | four questions and two failed lookups before anything started |
| research, three passes | 1.5 | 12 calls, 0 verified facts |
| first gate | 10.5 | 3 plans, 3 rejections, a different objection each round |
| build 1 | 15 | **complete at 11 minutes**; then the lid rebuilt twice more; then bounced |
| replan + second gate | 12 | 3 plans, 3 rejections, one of them the opposite of round 1 |
| build 2 | 41 | whole part deleted and rebuilt four times; hit the 60-step cap empty |

**Build 1 had finished the part 24 minutes into the run.** Everything after
that — 61 minutes — was the system undoing and redoing its own work.

### The lead interviewed instead of starting

"make a case for a pi5" was answered with a question, and so was every reply
after it: the dimensions, the features, the wall, the board's size, the height.
The user said "decide yourself" twice. The prompt said *"When you are not sure
what they want, ask"*, beside a rule that later stages fill in what is missing.
The lead then wrote "2 mm wall thickness and external height of 15 mm" into the
brief. The user had said neither, every stage is told the brief is the user's
own words, and a Pi 5's connectors stand about 16 mm off its board.

- **The prompt now says START, DO NOT INTERVIEW.** A message naming the object
  is a complete request; a missing size is something the stages work out and
  record as an assumption.
- **`MAX_LEAD_QUESTIONS` is 1, and the harness enforces it.** Before a design
  exists, the lead's second question is not shown: the design starts from the
  user's own words. Scoped to a conversation that reads as a request for a
  part, so "thanks" followed by a question starts nothing.
- **A measurement the user never gave cannot enter the brief**
  (`_invented_measurements`). Numbers are matched by value against the user's
  messages, the notes and the VERIFIED research facts. A brief carrying one is
  replaced by the user's words; a clean brief is kept with their words after it,
  which makes `_brief_block`'s "their own words" true on this path for the
  first time.
- **An empty lookup tells the lead not to ask the user for it.** That run's lead
  read "nothing found" and asked the user for the board's dimensions.

### Research could not reach the web, for three separate reasons

Each alone made every lookup return nothing, and none is about the model.

- **No certificates.** A python.org macOS build ships no CA bundle, so
  `ssl.create_default_context()` verified against an EMPTY store and every
  https fetch answered `CERTIFICATE_VERIFY_FAILED`. The model client never
  showed it: httpx carries certifi's bundle. `research.tls_context()` adds
  certifi's bundle, or the system's, to an empty store. Verification is never
  switched off.
- **The search endpoint declined every query.** DuckDuckGo's `html` endpoint
  answers this client 202 with an empty challenge page. `search()` now tries
  `lite`, then `html`, then Bing, moving on when a page lists nothing.
- **Every result link was thrown away.** DuckDuckGo writes results as
  `//duckduckgo.com/l/?uddg=<page>`. The extractor kept only `http` links, and
  `_search_hits` dropped the engine's own host. Protocol-relative links are
  kept now and redirects are unwrapped (`_unwrap`, Bing's base64 form too).

So the note this file carries — *"5 research turns across every run on record,
0 ever called fetch or search"* — was half the story: when a researcher did
search, it got nothing back.

Three more changes, each from this run:

- **A long page is cut to its measurements** (`research.excerpt`). The cap was
  the first 8,000 characters, and Wikipedia states the board's size 168,000
  characters in. The opening is kept, then the lines stating a length, those
  naming a word of the question first, each with the label above it.
- **A dead network costs one line** (`research.unreachable`). Two transport
  failures in a row that are this machine's fault — a certificate, DNS, no
  route; never a slow site — stop the pass and skip the next ones for five
  minutes, with no agent call. The run made three passes and each rediscovered
  the same failure.
- **A direct question is not skipped untried.** The first lookup's researcher
  answered on turn one that it had "no time to search". Refused once, as an
  unsourced finding already is.

Search working was not enough, and the first live pass after it showed why:
the researcher searched, then fetched a PDF, a page answering 403 and a page
that timed out, and was out of turns with nothing.

- **The harness reads the results** (`RESEARCH_PREFETCH`, 3 pages, fetched
  together, PDFs skipped), and it searches BEFORE the first call when the brief
  carries no link: a direct question as asked, a named product or an
  unfamiliar object by its dimensions. The researcher's first turn has pages
  in it, as it always did for a linked page.
- **An unsourced fact beside fetched pages is refused once**, and a skip on a
  direct question is refused once while results are unread. A search that
  came back empty is an answer, and a skip after it costs one call.
- **A photo off a page the harness SEARCHED for is not the design's
  reference.** `_adopt_research_photo` took any fetched photo, which was right
  for "copy this vase <url>" and had never met a searched page, since search
  never worked. On the first live run it made a picture of the BOARD the
  reference for its case — "the part must read as THAT object" — and moved the
  planner and the gate onto the vision model to look at it. Only a page the
  user linked supplies a reference now. The researcher still sees the photo.

### And then a page that was simply wrong came back VERIFIED

The second live run after search was repaired read three pages. One was a
marketplace's generated article stating, in so many words, *"Raspberry Pi 5
dimensions are 65 mm × 30 mm"* — a Pi Zero's size. The quote was on the page
and the number was in the quote, so `verify` passed it, VERIFIED outranks
everything a later stage knows, and the spec came out as a case for a 65 × 30
board. **A quote check proves provenance and nothing else**, which this file
already says about relevance; this is the same hole for truth, and it had never
been reachable because no search had ever returned a page.

- **A marketplace or an aggregator is read only when a search offers nothing
  else** (`research.WEAK_HOSTS`), and a fact quoted from one is graded
  UNSUPPORTED — quoted correctly, from a page nobody answers for. It travels
  on as a guess. A page the USER linked is exempt whatever its host: a shop
  listing they pointed at is the object they want.
- **The researcher is shown what each page says, side by side**
  (`research.sizes_stated`), under "DO THEY AGREE?", and told VERIFIED means
  the page says it, not that it is true.

**Measured live on the Pi 5 brief, 2026-10-02, three passes after that:** two
returned no verified size and said why ("sources either do not list the Pi 5 or
give conflicting measurements"), and one fetched the marketplace page itself
and reported 65 × 30 — which is now UNSUPPORTED. Each took 4 calls. So the
honest state is: **research can now reach the web and can tell a weak page
from a specification, and for this product the specification is not readable.**
The maker's pages answer 403 and its drawings are PDFs, which the fetcher
refuses. A spec stage with nothing verified falls back on what the model knows
and records it as an assumption, which is what it did before search worked.
Reading PDFs is the next thing that would change this.

### The gate asked for one thing per round, and then for the opposite

Six reviews, six rejections, eleven different objections, none repeated. Round
one asked for a lip and groove; the first review after the bounce asked for
the lips to be removed. The last round of each gate is told to approve unless
the part would be wrong or unusable, and rejected for sharp edges both times.

- **The reviewer is told to report every defect in one verdict**, to check each
  marked step against its catalog entry, and not to reverse itself.
- **`ctx.gate_requests` carries its requests across a bounce**, and a later
  gate's first round is shown them. A gate after a bounce used to start with
  no record that it had ever spoken.
- **The last review's findings are written INTO the plan**
  (`_fold_final_review`). They used to reach the builder as notes beside a plan
  that said otherwise, and the builder did both: it cut the lid's grooves
  where the plan put them, deleted the lid, cut them where the notes put them.
  One more planner call and no further review. The arithmetic is re-run, and
  the reviewed plan is kept, with the notes as before, when the replan is
  unreadable, changes nothing, or fails a check the reviewed plan passed.

### The planner asked actions for things they cannot do

- **`[slot_cut]` for an opening in a side wall.** It cuts down, along Z, and its
  note never said so. `_slot_reach_findings` BLOCKS it, on
  `_pocket_reach_findings`' footing. Replayed over 159 logged plans it fires on
  this run's three and nothing else; the record holds no other `[slot_cut]`
  step, so its silence on a correct one rests on the four cases in the test.
- **A blind `[face_pocket]` as deep as the shelled wall.** Refused by the action
  three times across two builds. `_wall_window_findings` reports it, advisory.
- **Nothing in the catalog could open a wall at all.** `face_pocket` has a
  `through` slot now: a window must open exactly ONE passage, so a depth short
  of the wall is refused and so is one that carries on through the wall
  opposite. Breaking into a sealed cavity merges two shells rather than adding
  a handle, and counts as the passage.

### The tick list told the builder its finished work was unreached

A batch is one model call, and the builder labelled the call at most once. The
batches that built plan steps 8–10 and 11–14 carried no label, so those steps
stayed unticked under a legend reading *"a step you never labelled shows as
unreached whatever you built. Before `done`, every box is ticked"*. The builder
built the lid a third time, still could not tick the boxes, and sent the plan
back to the planner over `slot_cut` — at its 30th step, on a slot it had cut
another way at its 8th.

- **Each action of a batch carries its own `plan_step`**, the call's label goes
  to the action whose marker matches that step, and an unlabelled catalog
  action ticks the first unclaimed step with its marker (`_infer_plan_step`),
  provided the step's quoted names include the body it works on.
- **A number past the end of the plan is not a label.** That builder sent 15,
  18, 25, 38, 46 and 58 on a 14-step plan: its own count of calls.
- **The legend says an unticked step is not evidence of an unbuilt one.**
- **The first `unknown_action` on a build that has built something is answered,
  not obeyed** (`_unknown_action_refusal`). It says what a bounce costs and
  whether the action exists. A second one is honoured.
- **The bounce no longer tells the planner an existing action is missing.** The
  message read "`slot_cut`, which is not one of the build actions this system
  has", and the planner swapped in another action that could not do it either.
- **A rebuild after a bounce starts in a clean document.** It used to start
  step 1 of a new plan on the abandoned build's bodies and filed parts, and
  ended on "a part named 'BottomPart' already exists".

### Four calls lost to form, each a minute or more

- **A parameter's NAME in a number slot** (`"length_mm": "external_length"`),
  three times. `_resolve_slot_names` reads the value off the parameter table,
  and simple arithmetic over names, through `_eval_coord`.
- **A batch of six**, three times: refused whole and resent as five. It now
  runs the first `MAX_ACTIONS_PER_TURN` and the last record names what was not
  run.
- **`plan_step` written into the slots**: read as the label.

### The kernel rounds a corner before a loop, and the remedy was "rebuild the body"

On the kernel a vertical corner can be rounded before the top or base loop it
ends on and never after. The refusal said so and told the builder to rebuild
the body. One review note asked for one more fillet, the builder applied it in
the wrong order, and the whole part was deleted and rebuilt four times.

- **`fillet_edges` and `chamfer_edges` reorder for themselves.** The kernel
  remembers each body's solid from before its first edge pass. When a corner
  pass fails after a loop pass, it starts from that solid, makes the corner
  pass first and re-applies the earlier ones. Measured on FreeCAD 1.1.4: the
  result is the solid the right order makes (26 faces, 10.9294 cm³, 48 tangent
  edges both ways). The memory is trusted only while the body still is the
  last result it recorded, so a cut made in between gets the old refusal.
- **A loop that cannot take the radius is skipped, and said so.** `where: top`
  on a lid with a 0.3 mm label recess is the rim AND the recess, and the pass
  used to fail for the recess. The action now prints `LEFT SHARP: 4 of the 8
  edges ...` with where they are.

### What is and is not proven

All of the kernel behaviour above is executed against the real kernel in
`test_kernel` (372 assertions). **The Fusion `face_pocket` `through` branch is
proven against stubs only**, and this file's base rate for a template's first
contact with real Fusion is 6 of 29 broken. The reorder and the skipped loop
are kernel code; Fusion's own fillet has neither problem.

All 54 mutations of these mechanisms fail the suite. One was MISSED first:
counting a slow site as an outage. The unit check on `_local_fault` passed
with `_read` recording every failure, because nothing drove the call site —
the trap this file records for the settled-row chip at `_settle`.

**No live run has COMPLETED on the fixed code.** Three were started on
2026-10-02 and each was stopped early: the first two exposed the photo and
wrong-page defects above, and the third (`20261002_173629`) was stopped at
the requirements stage when the session ended. In all three the lead started
the design on the first message, with no question. What is measured is each
mechanism: the lead against the real model (3 of 3 samples start the design),
search and fetch against the real web, the kernel against FreeCAD. Whether a
Pi 5 case now comes out in one build is still a question for a run.

## The inspector read a hinged box as a mug with no base — 20261002_071405, 20261002_095255

Two finished hinged-box runs were failed by `analysisAgent` for things that
were not wrong. The lid and the pin read `base 0 mm2`, so the box "has no flat
base"; the knuckles raise the height, so it "lies on its side"; the
Coffee-mug H/D band was applied to a box; and three extra fillet attempts that
failed and rolled back were read as "the fillets failed" on a part whose plan
fillets had all built.

Each reading is the reviewer reasoning from a number with no context. The fixes
give it that context in its own prompt:

- **`_mechanism_block` says WHAT STANDS.** When some body stands (footprint
  ≥ 1 mm²) and another reads none, the block names the body that stands on its
  base and says the others ride on it. This is ahead of CURRENT FUSION STATE,
  for both reviewers, with or without joints.
- **An assembly of two or more parts says so,** and says one object's family
  proportion band does not apply to it.
- **A finished build's failed scripts are described as ROLLED BACK.**
  `_build_outcome_block` used to be silent, or worse, on a `done` build that
  carried recurring errors. Now it says the build finished, that each failed
  script left nothing behind, and to judge the part by the state.

**The state text is deliberately unchanged.** `format_state_for_prompt` still
prints NO FLAT BASE for an ungrounded lid: a cone beside a mug must stay
flagged, and `test_design_gate` and `test_defect_evidence` pin that. The
correction lives only where the reviewer reads it. A first version put it in
the state formatter and broke both.

**Not confirmed by a live run.** The prompts are asserted in `test_actions` and
`test_pipeline_flow`, and every change fails a test when reverted. Whether the
inspector now passes a correct hinged box needs a run on the Mac.

## Redesign loops did not end, and a part could pass without working

Reported against a part that should have been simple: it kept redesigning, so it
took forever, and it finished with the object open at both ends and nothing
holding what it was for. Two separate faults, and neither is about the object.

**No run log was available for it** (`self_correction_logs/` is gitignored and
absent from this checkout), so what follows is read off the loops' structure and
the one logged run that shows the same shape, `20261002_145745` — six reviews,
six rejections, eleven different objections, none repeated. It has NOT been
re-run live; every mechanism below is driven through its real call site in
`tests/test_convergence.py` and `tests/test_function_logic.py`.

### Why it would not stop

Every loop that sends a design back is driven by a reviewer's objections, and
nothing compared one round's objections with the last. Their budgets also
multiplied rather than added: a builder bounce re-ran the WHOLE gate, up to three
reviews and three plans, so a simple part could reach nine plans. Four
mechanisms, each with a reason:

- **The first review is the review.** In rounds after the first, the gate acts
  only on a MEASURED finding or an objection the reviewer already made
  (`convergence.same_objection`). A new unmeasured opinion about a plan it has
  read in full is reported ("N new suggestion(s) ... were not acted on") and not
  acted on. The inspector gets the same rule after a rebuild (`stage_analysis`'s
  `earlier`), and both prompts SAY so, since a prompt claiming something the
  harness does not do is the false-claim class `test_contracts` guards.
- **An issue that survives two rebuilds goes to the user**, not to a third
  builder that will be told the same thing (`convergence.recurring`).
- **One replan budget for the run** (`MAX_RUN_REPLANS` 4, `ctx.replans`,
  counted when the planner call is MADE). The gate's cap, the fold of its last
  review and the bounce all draw on it.
- **A bounce re-gates with arithmetic only** (`_light_gate`): no reviewer, at
  most one replan. The reviewer's job — naming what no arithmetic reaches — was
  spent on the first gate, and asking it again about one changed step is how a
  design argued with itself.

Things that are load-bearing:

- **The match is generous and is containment, not overlap-over-union.** Calling
  a repeat "new" drops an objection the planner never fixed; calling a new one
  "a repeat" costs one more round, which is the status quo. A union-based test
  was tried beside containment and mutation showed it is never the one that
  decides (it implies containment for every size an objection can have), so it
  was deleted rather than kept as a branch no test can fail on.
- **A measured finding is never set aside**, including one whose wording changed
  between rounds (its numbers moved), which the matcher sees as "new". That
  mutation was MISSED until a case with changing measured text drove it, and the
  first version of that case was vacuous too: the text also appears elsewhere in
  the critique prompt, so the assertion is scoped to the issues section.
- **`_replans_left` is read at the gate's start**, so a run that already spent
  replans on a bounce gets a SHORTER gate, never a longer one.
- **The thresholds are not measured.** `CONTAINMENT` (0.6), the two-rebuild stop
  and `MAX_RUN_REPLANS` have no logged run behind them, because nothing ever
  recorded a repeated objection. They are set toward the direction that costs
  least when wrong, and `python ledger.py` is where to see whether runs now
  finish.

### Why it could pass without working

Every measured rule here sizes a FORM. None asks what the part is for, so a
plan could clear all of them and be an object that does not work: a holder open
at both ends is a correctly proportioned, walled and finished slot, and no
number the bridge exports tells a pocket that holds from a tunnel that does not
(genus cannot say WHERE a hole is — see the cut section above).

`design_intent.function` makes the plan argue it in directions, the one
vocabulary every part shares: an article can leave in six ways, ±X ±Y ±Z of the
part's own axes. `design_checks._function_findings` checks the declaration
against ITSELF and never infers what an object is, so nothing in it is written
for any one object:

- `mode` is `encloses` (the article sits inside), `supports` (rests on or hangs
  from the part) or `none`. A part built for something is never `none`.
- `encloses`: ONE `access` direction, every other direction named in
  `closed_by`, or `through` for an article longer than the part (a cable, a
  rod). A direction left open, or an access also listed closed, blocks.
- Only an access straight up (opposite `down`) is held by gravity. Any other
  opening, or a part with no fixed orientation, needs a `retainer`: a feature
  with a NUMBER, built by a step (both words and numbers absent from the plan
  blocks, `_signature_findings`' two-signal rule).
- `supports`: something must be under the article; a part with no fixed
  orientation needs a retainer.
- Closures no step mentions are an ADVISORY note: they are mostly the base
  solid's own walls, stated in whatever words a plan likes.

Blocking, on `_signature_findings`' footing: every finding is the plan
contradicting its own declaration or declining to make one. Missing `function`
blocks too, so a planner cannot dodge the check by omitting it. The false-
positive half is most of `tests/test_function_logic.py`: a vessel whose one wall
is all four sides, a hook open on every side, a cable clip open at both ends, a
ring the article slides through, a pocket entered sideways with a detent. All
must come back silent. 24 mutations of the mechanism fail that module.

`function` is in `_plan_substance` (a replan whose only change is the function
is not "unchanged"), the planner's protocol and `BEFORE YOU EMIT` carry it with
a walk-through step, `DESIGN_DEFECTS` D3 tells the reviewer to read it against
the BRIEF, and `analysisAgent` is told to check the built part against it.

**The limit, stated rather than hidden:** a planner that declares `mode: none`
for a part that holds something walks straight past it. The declaration is
checked for consistency and nothing else; whether `none` is honest is a
judgement the gate reviewer is told to make. And nothing checks the BUILT part
against the declaration beyond what the inspector can see.

**Cost:** a planner that omits or mis-declares the field costs one gate round
(a planner call and a review). The worked example carries it, so the common
failure is a leaking declaration rather than an absent one.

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
