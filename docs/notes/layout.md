# Intuition CAD design notes — layout

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

Sections in this file:
- Layout
- Measurements are read-only and the wall is sampled


## Layout

- `backend.py` — which CAD a run builds in: `fusion` (the add-in) or
  `kernel`. One function reads `AI_CAD_BACKEND` at call time, so a test or a
  session can switch it. `choose()` is the switch both front ends use, and
  `choices()` names the picker's rows.
- `kernel_client.py` — Intuition CAD's side of the kernel: find it, start it, send a
  request, restart it after a crash. No model and no Fusion.
- `kernel/` — the code that runs INSIDE the kernel process (FreeCAD's own
  Python, not Intuition CAD's): `server.py` (the request loop), `model.py` (bodies,
  parts, history), `state.py` (the state dict), `ops.py`, `surface.py`,
  `assembly.py` and `gears.py` (the catalog's operations), `measure.py` (read-only
  measurements), `mesh.py` and `render.py` (triangles and the review pictures). See **The CAD kernel**
  above.
- `llm.py` — single-agent loop **+ shared infra** (IPC, state, NVIDIA client, logging,
  the multi-view review sheet)
- `instructions.py` — the single-agent system prompt (Fusion API cheatsheet)
- `pipeline.py` — multi-agent harness (drives agents, review loops, events, pauses)
- `design_checks.py` — the design rules as arithmetic, not prose: pure functions
  over a plan dict and a state dict, no Fusion and no model. See below.
- `web_facts.py` — the internet, reduced to facts the harness can check. Fetch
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
- `providers.py` — where the models come from, and how to say so: one
  `Provider` object holding the base URL, key rule, retry budget, `/no_think`
  turn and vision model together. No model and no Fusion, like
  `design_checks.py`. See **A provider is not a model name** in
  `runtime-and-ui.md`.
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
  The wordmark is `INTUITION CAD` as Unicode banner text — full blocks for the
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
  `<project>/.athena/<run id> <request>/` — a HIDDEN folder, because a project
  folder is the person's own files (it is what `@` offers in the message box)
  and these are the app's working papers; runs exported before this sit directly
  in the project as `<run id> <request>/`, which `projects.is_run_folder` and the
  `@` list recognise and leave out. The per-run logs deliberately STAY in
  `self_correction_logs/`: `lessons.py` and `ledger.py` read that one tree
  across every run, and relocating logs per project would silently starve
  both. A copy that fails is a `notice`, never an exception, since the run has
  already finished. No model and no Fusion, like `ledger.py`.
- `gui/` — the SwiftUI app (a SwiftPM package; `gui/build-app.sh` wraps it into
  `Intuition CAD.app` and compiles `gui/Resources/AppIcon.icon`, an Icon Composer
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


## Measurements are read-only and the wall is sampled

*MAX-43, 2026-10-27. `kernel/athena_kernel/measure.py`, tested by `test_kernel_measure`.*

`FRONTIER.md` §6.1 lists the numbers a model misjudges from a picture. Five of
them are built; `mass()` (volume times a material density Intuition CAD does not yet
keep for every material), `fit` and `manufacture` are not. Each is a function
of the live bodies and nothing else:

| call | answers |
|---|---|
| `distance(a, b)` (alias `measure`) | shortest distance between two bodies, faces or points: the nearest points, the vector between them, and whether they are `apart`, `touching`, `overlapping` (with the volume) or a point is `inside` (with its depth) |
| `clearance(a, b, required_mm)` | the gap between two bodies with a verdict (`clear`, `touching`, `interfering`) and `meets` against a rule; with only `a`, its nearest neighbour and the next few |
| `interference(a, b)` | the volume two bodies share, where (box and centre), as a fraction of the smaller; with one body or none, every pair that overlaps, largest first. Pairs whose boxes cannot meet are not intersected |
| `wall_thickness(body, region, min_mm)` | the thinnest wall and where, up to five distinct places with the pair of faces each runs between; `region` is a box and only walls that start in it count |
| `section(plane, bodies, deflection_mm)` | the cut at a plane (`{"axis": "z", "at": 10}`, `"z=10"` or `{"point", "normal"}`): area, centroid, perimeter, and each closed loop as an `outer` or a `hole` with its points |

A target is a body's name, `[x, y, z]`, or `{"body": name, "face": n}` where
`n` is the face's place in the body's face list (the mesh's numbering; a
picked face is the same number) or one of `+x -x +y -y +z -z top bottom`, which
picks the flat face facing that way that reaches furthest.

**They change nothing, and this is checked.** A request is `{"type": "measure",
"query": ..., "args": {...}}`; the handler opens no transaction and calls no
`model.log`, and `model.shape_of` returns copies. `test_kernel_measure` runs a
battery of all five and compares the design's fingerprint, the timeline length
and the history a revert walks before and after. A request may name a design
like any other (`ON_A_DESIGN`), and a measurement of one design cannot see
another's bodies.

**They are about no kind of part.** The tests measure boxes, cylinders, a
sphere and booleans of them; nothing in `measure.py` knows a case, a mug or a
gear. A check that wants "the wall of a case" asks `wall_thickness` for the
body and `region` for the part of it.

**Sizes are exact.** `model.bbox` (`optimalBoundingBox`) for every box, never
`Shape.BoundBox`; areas, volumes and distances are the B-rep's own.

**Boxes only decide what is not worth asking (2026-12-18).** A face's or a
body's `BoundBox`, read from a copy with no tessellation (which holds it; a
mesh's box can fall 0.025 mm inside a curved face) and grown by
`BOX_SLACK_MM`, is used only to skip work whose answer it already knows: a
wall ray is not crossed with a face whose box it misses, `clearance` with one
body stops measuring once a body's box is farther than the fifth nearest
body, and `section` does not slice a body whose box lies wholly on one side of
the plane. `interference` keeps what two exact solids share by both BREP
hashes (which carry where each sits), in the process and in `diskcache`, so
a `check` on an unchanged design intersects nothing again. Every answer is the
same as before; `test_kernel_measure_speed` runs the old code beside the new.

**`wall_thickness` is a sample, and the answer says so** (`sampled`,
`rays_cast`, `complete`). A wall is the material between a face and whatever
the ray along its inward normal meets next. Rays leave a grid of points on
every face (7 x 7, fewer when the body has many faces, to stay near 2,400
rays), each cast EXACTLY against the solid's faces (`Face.section` with a line,
one face at a time, nearest box first, stopping at the first box that begins
past the nearest crossing found: the same crossing, to the last bit, as
`Shape.section` of the whole solid, which it was until 2026-12-18, at a tenth
of the time or less on a gear; `test_kernel_measure_speed` runs the old code
beside the new), the stretch measured is checked to be material
(`isInside` at its middle, so a ray that grazed a face is dropped; that check
and the corner check are made only for a crossing that would be the thinnest
so far on its face, since no other can change the answer), and the
eight thinnest faces' best points are walked downhill in the face's own (u, v)
until no neighbour is thinner. The walk is what finds a ligament between a hole
and an edge that no grid point pointed at: in the test, a hole whose ligament
lies 17 degrees off every sample reads 1.2285 on the grid and 1.0 after the
walk. Consequences worth knowing:

- A wall it cannot find reads THICKER than it is, never thinner, because every
  number is a real straight-line thickness between two real points. A
  measurement that invented a thin wall would send a builder to fix a part
  that is fine.
- Faces that meet at an edge are not a wall where they meet: every sharp
  corner has zero thickness and nobody asked about it.
- A solid cube's wall is its smallest dimension (10 for a 10 mm cube): it has
  no inside, so every face looks through the whole thing.
- A sheet or wire in the design is passed over when the whole design is
  measured (`skipped_not_solid`) and refused when named.
- A time limit of 20 s returns what was found with `complete: false`.
- Choosing the first crossing rather than the farthest is protected twice, by
  the `isInside` check and by every wall having two faces to be measured from;
  a mutation that picks the farthest crossing changes no result at the level
  of `min_mm`, and that one mutant survives.

**`section` closes the cut into faces** with `FaceMakerBullseye`, which nests
holes and islands, so a pipe is one outer loop and one hole, a cut along its
length is two outers, and the area is the faces' exact area. Outline points are
discretised to `deflection_mm` (default 0.1) and capped at 400 a loop.

**Not built, on purpose:** `mass()`, `fit`, `manufacture`, and a negative
clearance (the depth of an interference; `interference` gives the volume).
`FRONTIER.md` §6.1: a tool no failure points at waits.

**Not verified:** nobody has watched a live model use these; they are exposed
through the bridge (`llm.measure`) and to scripts (`measure.<call>`) and are not
yet a tool in any agent's list or in the benchmark's bare MCP (condition K must
not have them). Walls on shapes of several hundred faces (a gear) run into the
rays budget and the time limit, and have been measured only for how long they
take, not for accuracy.
