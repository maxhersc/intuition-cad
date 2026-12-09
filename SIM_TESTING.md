# Simulation testing that is right, and an edit loop that is quick

Status: **approved and built, 2026-11-28** ("Yes, build all eight"). Section 6
says what was built and measured; section 7 the live checks (exp6, exp7) and
the fixes they led to.

The owner (2026-11-28): "The sim testing needs to be great. This also means
editing can't be inefficient." The one agent's loop is *edit, rebuild, check*,
and `check` is where the simulation runs (`held`, the take-apart, `sweep`,
`mass`, `balance`, `statics`). The simulation has to give the right answer
every time, and it has to be fast enough that the agent can afford to run it
after every edit. This note says what was measured on the exp5 runs (10 runs,
`/Users/Shared/athena-bench/exp5`), what is wrong, and the changes, in the
order they would be built.

## 1. What was measured

**Where a run's time goes** (exp5, mean per run, from the transcripts'
timestamps; wall clock 280 s):

| tool | calls | seconds | per call |
|---|---|---|---|
| `check` | 3.6 | 93 | 26 |
| `done` | 1.0 | 36 | 36 |
| `program` | 3.9 | 27 | 7 |
| `simulate` | 1.5 | 20 | 13 |
| everything else | | 9 | |

The model's own time between tool calls is about 80 s. **The kernel is most
of the run**, and `check` and `done` are most of the kernel.

**Wasted work.** Every `done` (10 of 10) came straight after a `check` with
nothing built in between, and so did 8 of the 36 checks. Both recompute every
measurement from scratch: 522 s of the 1,283 s spent in `check` and `done`
across the ten runs (41%) measured a design that had not changed.

**One gearbox check, profiled** (exp5 gearbox r2 rebuilt in a fresh kernel):

| step | seconds |
|---|---|
| the program's own geometry | 0.9 |
| state (`isValid` on every body) | 1.6 |
| the render after the program | 12.7 (7.0 of it `ancestorsOfType`, called 6,293 times) |
| `held` with the take-apart | 18 |
| the `motion` sweep | 30, then **cut short: NOT MEASURED** |

## 2. What is wrong

### 2.1 The sweep passes a gear train that jams (correctness)

The default sweep takes 24 steps over a joint's range. Over ±360 deg that is
30 deg a step: exactly one tooth pitch of a 12-tooth pinion, so every pose it
samples looks like the first. Measured on exp5 gearbox r2:

- default sweep of `j_in`: "no collision over 25 poses" (`ok: true`);
- the same joint at 7.5 deg steps: "COLLISION: Input meets Mid from about
  j_in = 0.762".

The pinion jams in under one degree, and the default says it turns freely.
In all five exp5 gearboxes only the 30 s time limit stopped this from
becoming a passed `motion` item. Any sampled sweep misses what happens
between samples; a step tied to the range instead of to how far a surface
moves cannot be trusted.

### 2.2 A program cannot link gears (missing capability)

`program.py` and `plus.py` offer `joint` but no link, so a gear train built
by a program has three independent joints. The kernel can only turn each gear
on its own, and a correctly meshed train *must* collide when one gear turns
alone. So the product's simulation cannot test a program-built gearbox's main
function, the gears turning together. The benchmark scorer can
(`motion/gear_turn` turns the shafts by the ratio itself). The kernel already
has motion links (`assembly`, the catalog's `motion_link`).

### 2.3 Library screws have no mass (gap in the harness)

All 22 NOT MEASURED lines in exp5's arm checks are a mass, balance or torque
item reading INCOMPLETE, and in 16 of them (runs r3, r4, r5) the bodies named
as having no mass include screws or nuts built from the parts library. The
library knows what each screw is (ISO 4762, steel), but `place_part` and
`library_part(...)` give it no material, so every item that needs the total
mass is unprovable until the agent sets a material on each screw. That is
the harness making work for the agent.

### 2.4 The harness refuses things it could accept (wasted edits)

10 of 39 exp5 `program` calls failed, and 9 of those were the harness's own
rules rather than geometry:

- 5 × `library_part(length_mm=) must be a literal number`: the parts are
  resolved by reading the program's text before it runs, so `length_mm=L`
  or `P["screw_len"]` is refused;
- 4 × `axis (0, -1, 0) points along -y: give +y and reverse the range
  instead`: the harness knows the fix and asks the agent to make it.

Each one costs a model turn and a full resend of the program.

### 2.5 Smaller costs

- The render after every program takes 12.7 s on a gearbox: a per-edge
  `ancestorsOfType` search, once per edge, instead of one map built per
  shape.
- The take-apart retests every remaining unit against all the others in
  every round. Whether body A blocks body B along a direction does not change
  when a third body is taken out, but it is measured again each round.
- A change to one body re-measures every pair, the unchanged ones too.
- Each `program` call resends the whole program (3.3k characters a call,
  13k a run in exp5) to change a few lines.

## 3. The changes, in build order

Each is one commit with its own tests. Every new check is broken on purpose
once to confirm its test fails.

1. **The sweep never steps further than a surface can safely move.** The
   step for a revolute joint is chosen so that no point of a moving body
   moves more than `travel_mm` (default 0.5 mm) between samples. That bound
   comes from the body's largest radius from the axis; a slider moves by its
   own step. A pair whose bounding boxes are far apart may take larger steps,
   up to the distance between them (conservative advancement: a far pair is
   cheap, a close pair is careful). Every answer states the largest surface
   travel between samples, in place of a bare step count. Regression test:
   the exp5 pinion, which must collide at its default settings.
2. **`link(driver, driven, ratio)` in the program namespace,** recorded as
   the kernel's motion link, so `sweep` turns linked joints together and
   `gear_turn`-style checks become possible in the product. When two moving
   parts that both rotate collide in the first steps, the sweep says they
   look meshed and asks for a link, not just "collision". The prompt line
   about gear trains says to link them.
3. **Library parts carry their material.** A fastener built from the library
   is stamped with the entry's material, so its mass counts with the
   density's source stated. If no entry names a material, the entry gains
   one with a source (the parts library's sourcing rules apply: no material
   from memory), and until it has one the mass stays missing and says why.
4. **Don't recompute an unchanged design.** The deep evaluation is kept
   against the design's fingerprint, the item list and the gate settings; a
   `check` or `done` on the same key returns the same results at once,
   marked as reused. Any build, rewind or item change makes a new key.
   Expected: about 40% of check/done time in exp5 goes.
5. **Results per pair, kept across edits.** `held`, the take-apart and
   `sweep` keep each pair's answer keyed by both bodies' exact content (a
   hash of the shape, not the cheap fingerprint) and their relative
   placement or pose. An edit to the lid re-measures only the pairs with the
   lid in them. The take-apart memoises per (body, obstacle, direction), so
   each pair is stepped once rather than once per round.
6. **The render's edge lookup built once per shape.** One edge-to-faces map
   instead of 6,293 searches; the face normals are read from the same pass.
   Target: the gearbox render under 3 s, with byte-identical edge output on
   the existing mesh tests.
7. **Stop refusing what can be fixed.** `library_part` takes any number the
   program computes (resolved when the program runs, not from its text), and
   a joint on a negative axis is turned into the positive axis with the
   range reversed, and the reply says so. Each refusal it replaces gets a
   test that the program now runs and builds the same part.
8. **`program_edit`: change part of the program.** Exact text replacements
   (`old` must occur once) applied to the last accepted program, which then
   runs as a whole as now (the geometry is under a second; the program stays
   the one source of truth and the recipe is unchanged). The agent sends a
   few lines instead of the whole program. `program` stays for a rewrite.

Then **exp6**: the exp5 briefs (arm-payload, gearbox), 5 reps each, the same
product arm with 1–8, against exp5's numbers: wall clock, cost, `check` and
`done` seconds, NOT MEASURED lines, the sheet, held and apart. A gearbox that
passes `motion` in exp6 has to be one whose gears are linked and turn.

## 4. What this does not do

- Collisions are still tested at samples; step 1 bounds what can be missed
  (a surface moving at most `travel_mm`), it does not make the sweep
  continuous.
- Nothing runs measurements in parallel across kernels; the pool
  (`kernel_pool.py`) could, later, if exp6 shows the kernel is still the
  bulk of a run.
- No change to what an item means or to the scorer, so exp3 to exp5 stay
  comparable with exp6.

## 5. Questions for the owner

- The order above puts correctness (1–3) before speed (4–8). Build all eight,
  then run exp6?
- Step 3 needs a sourced material per library fastener. If a source cannot
  be found for one, it stays massless and says so. Is that acceptable?

## 6. Built (2026-11-28), and what was measured

Every new check was broken on purpose and failed; each is named below with
its test.

1. **Sweep steps bounded by surface travel** (`mechanics._grid`,
   `TRAVEL_MM` 1 mm, `MAX_GRID_STEPS` 1500), one turn for a lone revolute
   joint (`_one_turn`), one joint per linked train (`_one_per_train`), and the
   mesh pre-filter (`kernel/athena_kernel/contact.py`). On the exp5 gearbox
   r2: the default sweep of the pinion said "no collision" in 25 poses; it now
   finds Input meeting Mid from 0.76 deg. A sweep of the mid shaft: 258 poses
   in 7.3 s (25 s before the pre-filter was tuned: `Mesh.section` instead of
   `getSelfIntersections`, the containment test once per pair while a step is
   smaller than both bodies, a box test before any point test).
   `tests/test_kernel_motion.py` (the coarse request now finds the post; a
   12-blade rotor aliased at 30 deg is found by default).
2. **`link(name, driver, driven, ratio)` in programs** (`plus.link` over
   `gears.motion_link`). The exp5 gearbox with its two pairs linked at
   -12/36 sweeps clean in 189 poses, 6.8 s: its teeth do mesh. Unlinked, the
   collision line says to link the two joints. `tests/test_kernel_program.py`
   (a wrong-sign link collides).
3. **Library fasteners carry a sourced density.** The pages the entries
   already cite state no material; fasten.it's mass tables for ISO 4762,
   7380-1 and 7089 say they are computed at 7.85 kg/dm3, and that is what the
   25 entries now carry (single-source, the caption quoted in the note).
   ISO 4032 nuts: no density on either cited page, so a nut is still
   massless, and says so. `tests/test_kernel_program.py`,
   `tests/test_parts_schema.py`.
4. **An unchanged design is not measured again** (`one_agent._Run.results`,
   keyed by the state, the list, the blocking findings and the gate).
   `tests/test_one_agent.py` (check then done measure once; a build between
   them measures again).
5. **Exact answers kept across queries and edits** (`contact.cached`, a hash
   of each body's BREP in its own frame and their relative placement).
   `held` on the exp5 gearbox: 16.5 s, then 0.64 s after the same program is
   rebuilt, every pair reused (a rebuilt program gives byte-identical BREPs).
   The take-apart's repeated steps are the same keys, so its memo is this
   cache. Also: held's moved copies use `Shape.translated` (0.2 ms against
   22 ms for `copy()`), and validity is kept by the same hash.
   `tests/test_kernel_held.py` (reused for the same design, measured afresh
   for a changed one, a body moved 1 mm is a new answer).
6. **The render's edge lookup built once** (`helpers.edge_faces`, plane
   normals from the plane's axis, each face's surface read once). The
   gearbox's picture: 12.7 s, now about 3.0 s; the map and the old per-edge
   search agree on every edge of seven shapes, and the smooth-seam test on
   every edge of five.
7. **Computed screw lengths and negative axes are accepted**
   (`program_recipe.run`; `assembly.AXES` holds -x, -y, -z).
   `tests/test_program_recipe.py`, `tests/test_kernel_program.py`.
8. **`program_edit`** (`one_agent.apply_edits`). `tests/test_kernel_program_edit.py`
   through the real MCP server and kernel.

## 7. The live checks: exp6, then exp7

The same ten runs each time (arm-payload and gearbox, 5 reps, `program-held`,
Sonnet 5.5; `/Users/Shared/athena-bench/exp5`, `exp6`, `exp7`). exp6 ran with
1-8; reading its transcripts found four more costs, fixed before exp7.

| | exp5 | exp6 | exp7 |
|---|---|---|---|
| gearbox, minutes a run | 6.3 | 4.5 | **3.2** |
| arm, minutes a run | 5.5 | 5.7 | 5.7 |
| gearbox `check`, seconds a call | 54 | 32 | 23 |
| arm `check`, seconds a call | 5.4 | 20.7 | **4.8** |
| `done`, seconds a call (both) | 36 | 7 | 7 |
| `check`s on an unchanged design: seconds, 10 runs | 522 (with `done`) | 298 | 30 |
| program text sent, characters a run | 13k | 6k | 6k |
| refused computed lengths and negative axes | 9 | 0 | 0 |
| gearboxes whose gears are linked | 0 of 5 | 5 of 5 | 5 of 5 |
| items passed (arm, gearbox) | 0.90, 0.93 | 0.87, 0.89 | 0.87, 0.87 |
| held, apart (of 10) | 10, 10 | 9, 10 | 9, 10 |

The arm is now the model's time (190 s of a 250 s transcript in exp7); its
kernel time is about 33 s a run. Neither experiment moved the checklist: the
sheet fails on reading the brief (every gearbox's shafts come out 9 to 9.5 mm
where it asks 10; two arms drew each servo with its output shaft, 36 to 38 mm
tall against the sheet's plain 31 mm block).

**What exp6 showed, fixed before exp7** (each with its test, each broken on
purpose once):

- **A whole-list reuse key broke on every `accept`**: the next `check`
  re-measured every item. Now each item's result is kept by the design's state
  and the item (`one_agent._Run.results`); an `accept` that adds one item
  measures one. `tests/test_one_agent.py`.
- **Faces that only touch forced the boolean.** A link resting on the servo
  face that drives it was 2,400 booleans in one arm sweep, each 0 mm3. The
  meshes are shrunk `contact.SHRINK_MM` 0.005 mm inward first, so a touch does
  not cross; a penetration under about 0.02 mm can be missed, and every answer
  says so. That sweep: 24.5 s to 7.4 s, the same verdict.
- **The mesh test's answer was not kept**, only the boolean's, so a repeated
  sweep still cost seconds. The whole pair answer is now `contact.cached`.
- **A list naming every joint of a linked train** drove the others past their
  limits and read NOT MEASURED; one gearbox widened its limits three times. A
  train is swept once (`same_train`), within every linked joint's limits
  (`cut_to_train`). `tests/test_kernel_program.py`.

Replayed (the runs' own tool calls, no model), exp6's runs needed 17 to 67%
less kernel time: arm r2 277 to 155 s, arm r1 60 to 20 s, gearbox r2 285 to
170 s, gearbox r1 269 to 223 s.

**What exp7 showed.** Every gearbox (in exp5 to exp7 alike) first declares a
wall item with no body, "no housing wall under 2.5 mm". That samples every
body under one 20 s limit, and three gears of 1,114 faces take all of it: the
check is 30 to 44 s while the item stands, the item FAILS on whatever thin
wall it reached first, and the agent then names the housing. Changed
(`measure.wall_thickness`, `acceptance`):

- a body's finished wall is kept by a hash of its BREP and the region, so an
  edit re-samples only what changed;
- with no body named, the bodies are sampled fewest faces first (the housing
  before the gears) and a library fastener is passed over and named (an ISO
  4762 socket head is 1.3 mm round its hex; its walls are the standard's);
- what the limit cut is named (`cut_short`), and **a cut-short wall can fail
  an item but never pass one**: it was a PASS whenever what it reached was
  thick enough (no exp5 to exp7 item was passed that way; all were FAILs).

`tests/test_kernel_measure.py`, `tests/test_acceptance.py`. NOT fixed: a gear
still cannot be sampled inside the limit (each ray is an exact `section` of
the whole gear, about 3.6 ms; 5 rays on each of 1,114 faces), so the item
costs its 20 s in every check until the agent names a body. Replayed with the
change, the five exp7 gearboxes' kernel time is 557 s to 460 s (17% less): a
wall measured again on an unchanged body is now 0 s (it was 28 s and 21 s),
and a check that holds an unnamed wall item is unchanged (26 to 44 s).

Not verified: any change after exp7 in a live run.

## 8. Gates written for weaker models, removed (2026-11-28)

The owner, on reading the above: "it seems like this software is still being
built with the same logic as when I started and was using a 120b llm." Partly
true. The one agent's own prompt (1.9k characters) and tools are built for
Sonnet and Opus, but every `check` and `done` ran it through the ten-agent
pipeline's rulebook (`design_checks.check_geometry`, 9,919 lines), and its
inputs were policed. Across every benchmark run the rulebook's only findings
for the one agent were two: "the add-in is out of date, run
`install_action_runner_addin.py`" (147 runs; that file went with Fusion on
2026-11-11) and "no fillet anywhere" refusing `done` (116 runs; one gearbox
called `round_edges` four times to get past it). Removed:

- **The rulebook is not the one agent's gate.** `check` reports
  `design_checks.physical_findings` only (a body in disconnected pieces, as a
  note), and nothing it says refuses `done`. The harness's own `check` item
  ("no blocking finding") is gone. `delegate`'s workers report the same.
  The pipeline keeps its rulebook, unused by default.
- **`accept` never refuses.** Refusing the whole call over one item cost a
  turn in 12 of 20 exp6-7 runs ("give a number it can be checked against", "a
  reach needs the `body`"). An item that cannot be measured as written is kept
  under its id and reads NOT MEASURED saying what is missing; mending it is
  not a revision; an item with no id is named in the reply; a repeated id
  keeps the last; there is no cap on the list's length (it was 12) and the
  prompts no longer say "3 to 8 items".
- **A wall item's answer names each body's wall** and the library parts left
  out, so a gear's tooth (1.6 mm) or a screw's head (1.3 mm) is told apart
  from the housing in one reading, rather than by refusing an item with no
  body named.
- **Fusion leftovers that still ran:** `llm.addin_gone` (always False),
  `llm.missing_injected_helper` (always None) and `stale_addin_note`, with
  their callers and tests; the D0 texts that sent a person to reinstall the
  add-in now say only what the CAD did not report; "Fusion could not be
  read" is "The CAD could not be read".

Kept, because they say what is physically true and no model can see it in a
picture: the measurements, sweep, held and take-apart, mass and statics, the
rollback of a failed program, and `done` refused while a MEASURED item fails
(with `give_up` always open). Not done: deleting the ten-agent pipeline
itself, which most of the code still is.
