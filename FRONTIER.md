# Frontier pivot — design note

**Status: proposal, 2026-10-14; revised 2026-10-22. Nothing is built.**
Written to be reviewed and answered before any code. Supersedes
`ANTHROPIC_PROVIDER.md` (its provider work becomes Phase 1 below).

What the 2026-10-22 revision changed, so a reader of the first version can
find it:

- **A baseline comes first** (§4.1): the bare Fusion MCP on five briefs, run
  before any harness change, sets the bar and names what a frontier model
  still gets wrong on its own. That list, not this note, decides which tools
  get built.
- **The pipeline is not ported** (§5). The first version ran today's
  ten-agent pipeline on Claude as condition C. It is the layer most likely to
  lose, so no effort goes into moving it; Phase 1 goes straight to one agent.
- **The toolset is longer and every tool must answer a baseline failure**
  (§6.1): measurement queries, a contract for "done", scripts with
  postconditions, reference solids, manufacturing checks.
- **Knowledge is data the agent looks up** (§6.4), not prompt text.
- **The output is a parametric model** (§6.5), not a timeline.
- **The benchmark becomes a permanent eval suite** (§4.6), run on every
  significant change and every new model.
- **Condition B2** (§6.6): an Opus lead that delegates bounded tasks to
  Haiku workers running in parallel. It has to match B's pass rate at a
  lower cost and in less time, or it does not ship.
- **A general core API** (§6.7) replaces the 43 catalog actions as the
  agent's vocabulary: CAD operations in any orientation, selectors, features
  that follow the body's own surface, and part kinds (enclosures, hinges,
  gears) as a library built on the core.

## 1. The claim this pivot has to earn

> On a fixed, held-out set of briefs, the same frontier model produces parts
> that meet the brief **more often, and at a cost a user will pay**, inside
> Athena than it does with a bare Fusion MCP.

Every phase below exists to make that claim true or to find out that it is
false. Nothing in this repo measures it today.

Beating a bare MCP is the first bar, not the last. Once it is met, the same
suite is run against at least one third-party text-to-CAD tool (§4.3,
condition D). "Best" is not a word this project uses about itself until that
table exists.

## 2. What is known now

Measured, from `self_correction_logs/` and the ledger on `main` (66 rows):

- 21 completed, 26 failed, 18 cancelled, 1 over budget. Several "completed"
  rows are 0-minute edits, not designs.
- Full designs take 27–56 min on the NVIDIA free tier; one died on
  `NVIDIA API request failed: Connection error` after 38 min.
- **Vase, `20261012_204700`**: brief asked for vertical ribs; the part has
  none. The rib step "could not be built", the review said so, and the run
  ended `completed`. The harness, not the model's judgement, was the limit.
- **iPhone 16 case, `20261013_212729`**: research read "List of Xbox 360
  accessories", "Computer mouse" and "Dell Inspiron laptops", and marked four
  button positions VERIFIED at the same 0.45 mm. The part is a shallow tray.
- **Pi 5 case, `20261014_000458`**: plausible. It works because
  `design_knowledge.BOARDS` / `CONNECTORS` hold hand-entered board data and
  `plan_repair._board_case_layout` lays the case out itself.

Decided (2026-10-22): Haiku's cost is close enough to the current NVIDIA
setup that the weak-model premise the pipeline was built on no longer holds.
A part of the harness that helps only a weak model is not worth keeping.

Not known: how any Claude model performs here; how a bare-MCP agent performs
on the same briefs (Haiku included); how often the harness helps versus gets
in the way.

## 3. The principle

A harness for a frontier model should supply what the model **cannot get for
itself**, and stop supplying what it can.

| Keep and strengthen (the model cannot do this) | Retire or shrink (the model can) |
|---|---|
| Kernel with guarded, transactional operations | Ten agents with hand-offs between them |
| Measured state: sizes, volumes, holes, openings | Long per-agent tutorial prompts and cheatsheets |
| `design_checks` as arithmetic over the part | JSON-in-text tool calls, repair and mend passes |
| Verified research with sources, and data tables | Retry escalation and stall heuristics tuned to weak models |
| Rewind, undo, parametric edits, snapshots | A reviewer model grading a render with no measurement |
| Budgets and cost ceilings | Catalog-only building with no escape hatch |
| The eval suite and the ledger | |

The right-hand column was correct engineering for the models it was built
around. It is the part a frontier model is most likely to find slower than
doing the work itself.

**Durable versus judgement.** Each model release narrows what the harness
adds to the model's judgement: planning, reviewing, reading a render. What a
release does not make obsolete is the kernel, measurement, the guards, checked
data, the eval suite and the app. Most of the effort goes there.

## 4. Phase 0 — the benchmark (blocks every other phase)

Build this first. Without it, no later phase can show it helped.

### 4.1 The baseline, before anything else (1–2 days)

- **5 briefs**, each with its acceptance sheet (§4.4) written before any run:
  the vase with ribs, an iPhone case, the Pi 5 case, one family Athena knows
  poorly (a gear pair or a hinge), and one it does not know at all (a bracket
  with a gusset, a cable clip or a knob).
- Run them through condition A only: the Claude app with a Fusion MCP, on
  **Haiku, Sonnet and Opus**, one run each, and three runs on whichever model
  the product is likely to use.
- Record today's pipeline on the same five briefs once, as it is (NVIDIA,
  unported), as the historical reference.
- Score with the separate scorer (§4.4).

Two outputs:

1. **The bar** Athena has to beat, per model.
2. **The failure list**: what a frontier model still gets wrong with no help.
   Each entry is tagged with the tool in §6.1 that would answer it, or "none".
   A §6.1 tool no entry points at is not built until one does.

If the bare MCP already passes most items on Sonnet, that is the finding
§11 warns about, and the plan shrinks to the durable column of §3.

### 4.2 Briefs

- Grow to **12 briefs**, then freeze. Mix: harness-covered families (device
  case, mug, box, vessel), families it covers poorly (vase with ribs, gear
  pair, hinge assembly), and families it does not know at all (a bracket with
  a gusset, a cable clip, a knob). The five from §4.1 are among them.
- Split **6 search / 6 held-out**. Changes are tuned against the search six
  only. The held-out six are run once, for a decision, so the result is not
  just a measure of what the harness was tuned on.
- This grades **built parts**, end to end. Nothing in the repo does that
  today.

### 4.3 Conditions, same model in each

| | Condition | What the model gets |
|---|---|---|
| A | Bare Fusion MCP | A general Fusion MCP: run API code, read state, screenshot. No Athena. |
| B | Athena tools, one agent | Phase 2's toolset, one frontier agent, no pipeline. |
| B2 | Athena tools, lead + workers | B's toolset plus `delegate`: an Opus lead hands bounded tasks to Haiku workers running in parallel (§6.6). |
| D | A third-party text-to-CAD tool | Added once B beats A; its own model, recorded as such. |

B2 is the one condition that is not "the same model in each": its point is
the mix. It is compared with B on Opus (does delegating keep the pass rate?)
and with A and B on Haiku (does the lead buy quality Haiku alone lacks?).

Condition C (today's pipeline ported to Claude) is dropped. If B fails to
beat A, porting the pipeline becomes an experiment worth running then (§7);
it is not worth building in advance.

A runs in Fusion by necessity. B runs in Fusion too for the comparison, so
the CAD system is not a variable. The kernel is measured separately, as B on
the kernel against B on Fusion.

### 4.4 Scoring — must not be Athena grading itself

This is the trap: if parts are scored with `design_checks`, Athena wins by
grading its own homework.

- Each brief gets an **acceptance sheet written with the brief**, before any
  run: 4–8 pass/fail items in plain terms ("fits a 147.6 × 71.6 × 7.8 mm
  phone with ≤ 1 mm clearance", "eight vertical ribs", "lid closes"), and
  each item's measurement from the exported part.
- Measured items are checked by a **separate scorer** over the STEP/state,
  written fresh, sharing no code with `design_checks.py`.
- Visual items are scored by a person **blind to condition** from the same
  render set.
- A run that ends with an open issue is **not** a pass, whatever its status
  says.
- Also recorded per run: wall clock, tokens, dollars, tool calls, and
  whether a human had to intervene.
- **3 runs per brief per condition.** One run says almost nothing.

### 4.5 Output

One table per decision: pass rate on acceptance items, cost, time, by
condition and model, with the per-brief rows under it. Rows go into
`ledger.py` with `condition` and `model` columns so the history stays
comparable.

Rough size: 12 briefs × 3 conditions (A, B, B2) × 3 runs = 108 runs for a
full pass on one lead model; the search half alone is 54. The baseline
(§4.1) is about 20.
Spend estimate needs your model choice (§9).

### 4.6 The suite is permanent

The benchmark is not a one-off for this pivot. It is what makes any later
claim checkable, and what lets a new model be adopted on the day it ships.

- **Every failed real run becomes a brief** with an acceptance sheet. New
  briefs join the **search** set only. The held-out set is replaced, not
  added to, at each decision, so it never becomes something the harness was
  tuned on.
- It runs on every significant harness change and every new model, and the
  table is compared with the last one.
- A change that lowers the pass rate on the search set does not merge without
  a stated reason.

## 5. Phase 1 — Anthropic provider and one agent

From `ANTHROPIC_PROVIDER.md`, simplified now that the target is a frontier
agent rather than a drop-in replacement, and **without porting the
pipeline**:

- Native `anthropic` SDK. **Native tool use** replaces the JSON-in-text
  contract (`parse_agent_output`, `_repair_agent_output`, the JSON mend),
  which exists because weaker models emitted malformed JSON.
- **One agent**, grown from the lead, with the tools that already exist:
  `state`, catalog actions, `check`, `rewind`, `ask_user`, `done`. The harness
  keeps budgets, a transaction per call, logging and the ledger. It stops
  deciding the order of work.
- Images sent as image blocks (renders, review sheet, drawings).
- Prompt caching on the stable system prompt and tool definitions.
- One model table: the agent, research extraction, and vision. The effort
  level (`low` / `medium` / `high`) picks the agent's model per run. For the
  benchmark the model is fixed per run.
- NVIDIA stays until the benchmark decides; it is deleted last (§8).

Then re-run the §4.1 briefs as condition B with only these tools. That
measures what the existing harness is worth to a frontier model before
anything new is built.

## 6. Phase 2 — Athena as a toolset (condition B)

One frontier agent, the toolset below, the harness enforcing budgets and
recording everything. This is the thing most likely to beat bare MCP, and
the cheapest version of Athena to maintain if it does.

### 6.1 Tools

Built in the order the §4.1 failure list sets. A tool no failure points at
waits.

| Tool | Backed by | What it gives a frontier model |
|---|---|---|
| `action(id, slots)` | the 43 catalog actions today; the core API and its library after §6.7 | Guarded operations, and the fast path: a silent failure becomes a refusal |
| `script(code)` | kernel or Fusion, transactional, preflighted | **Escape hatch.** The vase's ribs failed for lack of one. After §6.7, scripts call the core API, so the guards come with it. Postconditions below |
| `state()` | the existing state dict | Measured facts, not a render |
| `measure(a, b)` / `wall_thickness(region)` / `clearance(a, b)` / `interference()` / `section(plane)` / `mass()` | new, on the kernel's geometry | Numbers for the questions models misjudge from pictures |
| `check(scope)` | `check_geometry`, `check_plan`, spec findings, the acceptance list | Measurement on demand, as findings with numbers |
| `fit(reference)` | a device or board built as a solid from §6.4 data | Clearance, interference and port access against real geometry |
| `manufacture(process)` | new: overhangs, minimum wall, hole sizes, fit tolerances | A part that prints on the first try; arithmetic, so Athena's to own |
| `render(views)` | review sheet, front/right/top, section, dimensions drawn on | Perception from several angles, beside the numbers, never instead |
| `research(question)` | `research.py`, fixed per §6.4 | Real dimensions with sources |
| `snapshot` / `rewind(n)` / `undo` | session, rewind | Cheap exploration and recovery; branching (§6.2) |
| `edit(param, value)` | the parametric fast path | Changes without a rebuild |
| `ask_user(question)` | `pipeline.ask_user` | Clarify instead of guess |
| `done(summary)` | gated by the acceptance list (§6.2) | Ends the run |

**Script postconditions.** A script bypasses every per-action guard, and the
kernel returns an unchanged solid for an impossible shell and an invalid one
for an oversize fillet. So after every script the harness checks, and
reports as a refusal: the solid is valid; the volume changed in the direction
the agent declared; body and lump counts are what it declared; openings added
or lost. The agent declares the expected change with the call. Every script
is logged by shape, and a pattern that recurs becomes a candidate catalog
action.

### 6.2 What makes it more than an MCP

1. **A contract for "done".** At the start the agent turns the brief into a
   short checkable list (the same shape as §4.4, but its own). `check`
   reports against it after every operation. `done` is **refused** while a
   measured item fails, unless the agent names the item it is giving up and
   why. A run that gives an item up ends not done, and the ledger and the UI
   say so. This is the vase fix.
2. **Branching.** The kernel makes snapshots cheap: try two ways to build a
   feature, measure both, keep the better. A bare agent in Fusion pays for
   every dead end in timeline mess.
3. **Verified facts in, measured facts out.** Research results and data
   tables arrive with sources; `state`, `measure` and `check` return numbers.
   The model never has to read a size off a picture.

### 6.3 Exposure

Build it as an **MCP server** over the same code, as well as inside the
Athena app. Then condition B can be run from any MCP client, and Athena's
toolset can be compared with a bare Fusion MCP on equal terms.

### 6.4 Knowledge as data, not prompt text

The Pi 5 case works because of data, not prompts. Grow that into tables the
agent queries through a tool, each row with its source:

- **Boards and devices**: outline, mounting holes, connectors and buttons
  with positions (today's `BOARDS` / `CONNECTORS`, extended).
- **Fasteners and inserts**: clearance, tap and heat-set bore sizes by thread.
- **Fits and tolerances**: by process and fit type.
- **Process rules**: minimum wall, overhang angle, bridge length, by process.

And fix research, which currently marks irrelevant pages VERIFIED:

- Rank sources (manufacturer drawings and datasheets first) and drop pages
  whose subject is not the device asked about.
- Cross-check each value against a second source and a plausible range; a
  value with one source is reported unverified.
- A verified value can be written back to the tables, with its sources, so
  the next run starts from it.

### 6.5 Output: a parametric model

A bare MCP leaves a Fusion timeline of whatever the model happened to do.
Athena's output is a replayable recipe with named parameters, editable
without a rebuild (`rewind`, `REWIND.md`), exported to STEP and STL, and
built on Athena's own kernel with no Fusion needed. That and the Mac app are
the product; the agent is what fills them.

### 6.6 Condition B2 — an Opus lead with Haiku workers

The bet: most of a run's tokens go to bounded tasks a cheaper model can do,
and several of those tasks are independent. If so, an Opus lead that hands
them to Haiku workers running in parallel matches B on Opus for pass rate,
at a cost nearer Haiku's and in less wall clock.

This is **not** the ten-agent pipeline with better models. The pipeline runs
fixed stages in a fixed order on every run, and the hand-offs between them
are where the 27–56 minutes goes. In B2 the lead decides whether to delegate,
what, and to whom. It is B's toolset plus one tool:

`delegate(tasks)`: a list of briefs, each `{kind, brief, snapshot, model}`,
run in parallel. Each worker gets its own kernel session forked from
`snapshot`, the tools its `kind` allows, and a budget. It returns a
structured result: findings with numbers, or a built variant's snapshot id
and its measured state. The worker's transcript goes to the log, not to the
lead.

**Delegated to Haiku** (bounded, checkable, often independent):

| Kind | What the worker does | Why it suits a worker |
|---|---|---|
| `research` | One fact per worker (a board's hole spacing, a port's position, a thread's bore), with sources | Facts are independent; two workers on the same fact give the cross-check §6.4 needs |
| `variant` | Build one feature one way from a shared snapshot | The harness measures each variant; the lead picks by numbers, not by reading code (§6.2, branching) |
| `component` | Build one part of an assembly (lid, base, pin) to a stated interface | Parts are independent until they are joined |
| `diagnose` | Read a refused action or failed script and the state; return the cause in one line | Saves the lead reading the whole error and state |
| `extract` | Pull dimensions out of a datasheet, drawing or photo | Already a separate model call today (§5's model table) |

**Kept by the lead** (judgement, where a worker's mistake compounds):

- The acceptance list, the plan, and every call on whether the part is done.
- Choosing between variants, accepting or rejecting a worker's result.
- Joining components, and any sequential work on one body (a shell follows
  the solid it shells; that does not parallelise).
- Anything a worker failed twice: it comes back to the lead, not to a third
  worker.

**Kept by no model**: checking and measuring. `check`, `measure` and the
acceptance list are arithmetic, for the lead and the workers alike.

**What has to be built first:**

- **A kernel pool.** `kernel_client.Kernel` already runs one process with its
  own settings folder and autosave, and the server has `save_document` /
  `open_document`, so a snapshot can be forked into a second process. But
  every bridge call in `llm.py` goes to the one `kernel_client.shared()`
  instance, which handles requests one at a time behind a lock. B2 needs a
  pool of `Kernel` instances, a fork from a snapshot into one of them, and
  per-session render and autosave paths. Fusion has one document and one
  request file, so **B2 runs on the kernel only**; its comparison with A
  needs B on the kernel as the bridge (§4.3).
- **Worker briefs.** A worker needs a tight brief: the snapshot, the slots,
  the one thing to do, the result shape. The research and diagnosis prompts
  in `agents/` are the starting point; the pipeline stages are not.

**How it is measured**, on the same briefs and scorer as A and B:

| Comparison | Question | B2 earns its place if |
|---|---|---|
| B2 vs B, both led by Opus | Does delegating cost quality? | Pass rate within noise of B's (3 runs each, per brief) |
| B2 vs B on Opus | Is it cheaper and faster? | Lower dollars **and** lower wall clock per passing part |
| B2 vs A and B on Haiku | Does the Opus lead buy what Haiku alone lacks? | Higher pass rate, at a cost per passing part a user pays |
| B2 vs A on Opus | The headline claim | Higher pass rate at lower cost per passing part |

Recorded per run, beyond §4.4: tokens and dollars split by lead and workers,
tasks delegated by kind, worker results the lead rejected, tasks that came
back to the lead, and the wall clock saved by parallelism (the sum of worker
time minus the time the workers actually took). **Lead tokens spent fixing
worker output** is the number that decides it: if it eats the saving, B2
loses to B.

### 6.7 A general core API, with part kinds as a library

**The problem.** The catalog's 43 actions were built for models that could
not write geometry: each brief they failed on became an action. That was
right for those models. For a frontier model it is an odd, narrow
vocabulary to think in.

- **About 17 are named after one kind of part.** Vessels: `revolve_profile`
  (rim and foot diameters), `revolve_curved_profile` (bulge), `clear_void`.
  Mugs: `sweep_handle`. Bands on a round body: `flute_band`, `groove`,
  `radial_ribs`, `perforate_surface`. Case macros: `enclosure`,
  `fitted_case`, `hinge`, `pin_socket`. Gears: `spur_gear`, `stack_gear`,
  `gear_train`, `assemble_gears`.
- **The general ones are narrower than they look.** Most shapes start on a
  horizontal plane at a `base_z`; only `face_pocket`, `rod` and `angled_cut`
  work in another direction. Four extrudes (rectangle, polygon, ellipse,
  outline) and five cuts (pocket, slot, hole, counterbore, face pocket) are
  each one operation with a different profile. `loft` joins two circles and
  nothing else.
- **Edges are picked by a few words.** `fillet_edges` and `chamfer_edges`
  take `where` = `all`, `top`, `bottom` or `vertical`
  (`helpers.pick_edges`). "The edges of the opening" or "the face the user
  picked" cannot be said.
- **Surface features make the model describe the body.** `radial_ribs`,
  `flute_band`, `perforate_surface` and `groove` take
  `surface_dia_bottom_mm` / `surface_dia_top_mm`, which describe a straight
  cone. That is why the vase's ribs could not be built: the kernel knew the
  bulging surface, and the action asked the model for two diameters instead.
- **Missing:** a profile with arcs and splines on any plane or face, sweep
  along a path, loft between arbitrary profiles, mirror, move and rotate,
  split by a plane, offset and thicken, draft, countersunk and threaded
  holes.

**1. The core operations.** One operation per CAD concept, in any
orientation, each keeping the guards the kernel already has (a valid solid,
volume changing in the declared direction, a refusal instead of a silent
failure):

| Operation | Covers today's |
|---|---|
| `profile(plane_or_face, segments)` — lines, arcs, circles, splines, rounded corners | the shape half of every extrude and revolve |
| `extrude(profile, distance, operation)` | `extrude_rectangle`, `extrude_polygon`, `extrude_ellipse`, `extrude_outline`, `cut_pocket`, `slot_cut`, `face_pocket` |
| `revolve(profile, axis, angle)` | `revolve_profile`, `revolve_curved_profile`, `revolve_outline` |
| `sweep(profile, path)` | `sweep_handle`, `rod` |
| `loft(profiles)` | `loft` |
| `boolean(target, tool, operation)` | `combine` |
| `shell(body, faces, wall)` | `shell_body`, `clear_void` |
| `fillet(edges, r)` / `chamfer(edges, d)` | `fillet_edges`, `chamfer_edges` |
| `hole(face, centres, kind)` — simple, counterbore, countersink, thread | `hole`, `counterbore` |
| `pattern(features, linear / circular / along a path)` | `pattern_rectangular`, `pattern_circular` |
| `mirror(features, plane)`, `transform(body, move, rotate)` | — |
| `split(body, plane_or_face, keep)` | `angled_cut` |
| `offset(face, distance)`, `thicken(face, wall)`, `draft(faces, angle)` | — |
| `text(face, string, depth)` | `emboss_text` |
| `parameters(names, values)` | `user_parameters` |

Components, joints, limits and links (`make_component`, `joint`,
`joint_limit`, `motion_link`) are already general and stay as they are.

**2. Selectors instead of fixed words.** Every operation that takes faces or
edges takes a selector, resolved by the kernel against the body as it is
now and reported back with what it matched ("4 edges, 47.0 mm each"):

- by geometry: `faces(normal="+X")`, `faces(at="max Z")`,
  `edges(parallel="Z")`, `edges(kind="circle", dia_mm=3.2)`
- by relation: `edges(between=(face_a, face_b))`, `edges(of=face)`,
  `faces(made_by=step)` (the recipe step that made them; `face_origin.py`
  already answers this for several actions)
- by the user: `picked(n)`, the faces chosen in the Mac app (`faces.py`)

A selector that matches nothing, or more than the agent said to expect, is a
refusal, as today's `where` already is.

**3. Features that follow the body.** Ribs, flutes, perforations, grooves
and knurls are placed on the body's real surface, which the kernel reads.
The agent states what it wants (count, width, depth, from and to heights);
it never states the surface's diameters. A guard that refuses one says
which part of the surface did not fit and by how much, not a generic depth
complaint. This is item 3 of `PROMPT_FRONTIER_PIVOT.md` (the vase), done
once for every surface feature.

**4. Part kinds as a library on the core.** Enclosures, fitted cases,
hinges, pin sockets and gears hold real knowledge: lid fits, knuckle
clearances, involute teeth. They become library functions written in core
operations, which the agent can call, read or ignore. They are no longer
the vocabulary it has to think in. Each is documented with what it builds
and what it assumes, and each records into the recipe as its own core
operations, so a user can edit one feature inside it.

**5. The shape: a Python API, not 43 tool schemas.** On the kernel an action
is already a Python function in `kernel/athena_kernel/ops.py`. Frontier
models write Python against a well-documented API far more reliably than
they fill in many forms with odd fields, so the main way to build becomes
`script(code)` calling the core API, with the guards inside the API's
functions. Every core call records into the recipe with its arguments, so a
script made of core calls replays and edits like today's actions. Code that
reaches past the API (raw FreeCAD or OpenCASCADE) is recorded as a script
step: it replays, but it has no named parameters to edit, and the log
counts it (§6.1).

The names and style are modelled on **CadQuery or build123d**: open-source
Python CAD libraries on OpenCASCADE, the kernel FreeCAD uses, which models
already know from training data. Whether to adopt one or only borrow its
vocabulary is open (§9): neither its licence nor whether it runs inside
Athena's FreeCAD process has been checked.

**What must not break.** Four modules read action ids and slots directly:
`plan_repair.py` (29 references), `design_checks.py` (33), `face_origin.py`
(5) and `rewind_edit.py`, along with `pipeline.py` and the agents. Saved
sessions hold recipes of today's ids. So:

- Each of today's 43 actions is re-implemented as a library function over
  the core, **with the same id and slots**, so saved recipes replay and the
  checks keep working.
- The checks then move one at a time from reading slots to reading measured
  geometry (a hole is found on the part, not in the `hole` action's slots),
  which they need anyway once a script can make a hole.
- The old ids stop being tools the agent is shown as soon as the core and
  library cover them. They are deleted only when nothing reads them (§8).
- The Fusion templates do not get a core API for free. Either each core
  operation gets a Fusion template, as each action has today, or B moves to
  the kernel for its comparison with A and the CAD system is recorded as a
  variable (§9).

**How the switch is measured**, on the search set, as one more change in
the benchmark:

- **Before:** the §4.1 failure list tags each failure that needs an
  operation the catalog lacks (sweep, loft between profiles, off-axis
  features, a feature on a curved surface). That is the gap the core is
  meant to close.
- **B with the catalog against B with the core**, same model and briefs:
  pass rate; tool calls and tokens per passing part; refusals per run;
  scripts that reach past the API (falling means the core covers more);
  prompt size.
- **No regression on covered families.** The Pi 5 case, the mug and the box
  must pass as often as before, and `test_kernel`, `test_kernel_gears` and
  `test_kernel_pipeline` stay green with every old id replaying through the
  library.
- **Improvement on uncovered families.** The vase with ribs, the bracket
  with a gusset, the cable clip and the knob are where the core has to earn
  its place.
- **Every core guard broken on purpose** and its test seen to fail, as for
  every guard before it.

## 7. Phase 3 — decide from the table

After the search-set pass:

- **B clearly beats A**: build the product on B. The lead agent becomes the
  single agent. Plan the deletion of the pipeline's stages (§8). Then add
  condition D.
- **B2 matches B's pass rate at lower cost and time**: B2 is the product's
  default, and B (one model, no workers) stays as the fallback when no
  worker kind fits. If B2 loses pass rate, find which worker kind cost it
  (turn one off at a time) before dropping B2.
- **B ≈ A**: find which tools moved any item (remove one at a time and
  re-run). If none did, try porting the pipeline as condition C before
  concluding.
- **Neither beats A by a margin worth the cost**: the harness is not the
  product. The kernel (a closed-source CAD system with its own kinematics)
  and the app may still be; that is a different plan, and worth knowing early.

Then the held-out six, once, for the decision.

## 8. Phase 4 — remove what lost

Only after Phase 3, as its own commits, after listing every reference:

- If B wins: `requirementsAgent`, `designPlannerAgent`, `designReviewAgent`,
  `critiqueAgent`, `analysisAgent` as separate stages; the JSON repair path;
  retry escalation tuned to weak models; `_rebuild_warranted` (and #327's
  question with it). Their measured checks survive inside `check`.
- NVIDIA provider, `model_bench.py`'s NVIDIA candidate list.
- Old catalog ids (§6.7), once no recipe, check or prompt reads them. Saved
  sessions are migrated first, or the ids stay as library functions.
- Prompts: cut the tutorial sections the benchmark shows a frontier model
  does not need. Measure prompt length against pass rate; do not cut blind.

## 9. Open questions for you

1. **Which Fusion MCP is condition A?** Autodesk's own, a community server,
   or one we write to a minimal spec? The result depends on it, and §4.1
   cannot start without it.
2. **The five baseline briefs.** Are the five in §4.1 the right ones? You
   write the acceptance sheets, or review mine.
3. **Spend.** The baseline is about 20 runs across Haiku, Sonnet and Opus; a
   full pass with A, B and B2 on one lead model is about 108. What spend is acceptable?
4. **Who scores the visual items blind?** You, or someone else? You built it,
   so blind to condition matters.
5. **Fusion or kernel for the benchmark?** I propose Fusion for A and B, and
   B on the kernel measured separately.
6. **Which third-party tool is condition D**, once B beats A?
7. **B2's lead and workers.** Opus lead with Haiku workers as proposed, or
   also Sonnet as the lead? Each lead model is another full set of runs.
8. **The core API's shape (§6.7).** Adopt CadQuery or build123d inside the
   kernel, or write Athena's own API borrowing their names? Their licences
   and whether they run inside Athena's FreeCAD process are unchecked.
9. **The core on Fusion.** Write a Fusion template per core operation, or
   run B on the kernel for its comparison with A and record the CAD system
   as a variable?
10. **#327 (rebuild gate).** Merge now as a pipeline fix, or hold, since Phase
   4 may delete the gate entirely and the vase run suggests it may skip a
   rebuild that was right?
11. **Free tier.** Is a free NVIDIA path still a product requirement, or can
   it go after Phase 3?

## 10. Order and size

| Step | Depends on | Size |
|---|---|---|
| 0a Five briefs and acceptance sheets | — | small, needs you |
| 0b Independent scorer + ledger `condition` / `model` columns | 0a | medium |
| 0c Baseline: condition A on five briefs, three models | 0b, Q1 | runs |
| 1 Anthropic provider + one agent with existing tools; re-run the five as B | — (parallel to 0) | medium |
| 2 Tools the 0c failure list points at, one per PR | 0c, 1 | large |
| 2b Knowledge tables + research fix | 0c | medium |
| 2c Kernel pool, snapshot fork, `delegate` and worker briefs (B2) | 1 | medium–large |
| 2d Core API and selectors; surface-following features; old ids re-implemented as a library (§6.7) | 0c, Q8 | large, several PRs |
| 0d Grow to twelve briefs, freeze, split | 0c | small, needs you |
| 3 Search-set pass, decision | 0d, 2, 2c, 2d | runs, not code |
| Held-out pass | 3 | runs |
| 4 Deletions | 3 | medium |
| Condition D | 3 | runs |

Each code step: its own commits, suite green per commit, guards
mutation-checked, and a "not verified" list at the end.

## 11. What would show this plan is wrong

- The baseline already passes most items on Sonnet: the toolset has little
  left to add, and the product is the durable column of §3.
- A ≈ B on the search set: the toolset adds nothing a frontier model lacks.
- B wins only on families `design_checks` or the data tables cover: the
  value is the checks and the data, not the toolset, and the product is
  narrower than a general CAD agent.
- Cost per passing part in B is several times A's: better, but not a price
  a user pays.
- B2 loses pass rate to B, or the lead's tokens spent fixing worker output
  cancel the saving: delegation is not worth its hand-offs, and the product
  is B.
- The core API does not raise the pass rate on uncovered families, or
  lowers it on covered ones: the catalog's narrowness was not what limited
  the agent.
- B's lead over A shrinks with each model release and the durable column
  does not hold it: the harness is a stopgap, not a product.

Any of these is worth knowing before the deletions in Phase 4.
