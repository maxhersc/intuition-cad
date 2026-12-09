# Output quality, measured — design note

> **2026-12-09:** The app this note calls released was removed on 2026-12-08 (`MCP_ONLY.md`); the product is the local MCP server.

**Status: proposal, 2026-11-25. Nothing here is built. Written to be read
and answered before any code.**

The app is released and the UX is in place. The next job is to make the parts
it produces better. This note proposes doing that like research: a fixed
eval set, a scorer that is not Intuition CAD, a baseline, a failure list
taken from real runs, and one change at a time, each kept only if the numbers
move. Most of the instruments already exist (`BENCHMARK.md`, `benchmark/`,
`FRONTIER.md` §4). What is missing is the loop that runs them.

## 1. What is known today

Read from the main checkout's `self_correction_logs/runs.jsonl` (160 rows) on
2026-11-25.

- **The benchmark has never been run on what ships.** The scorer, six sheets
  and the ledger's `condition` column were built for `FRONTIER.md` §4. The
  thing that runs a brief under a condition and records the score was never
  built (`BENCHMARK.md` §10). No brief has been scored on the one agent, on any
  model.
- **The app is running a model nobody has measured.** The active provider is
  Gemini (`gemini-4-hydrogen`, through the OpenAI-compatible path). Every
  quality argument in the repo was made about Claude or NVIDIA, and
  `tool_backend.py` itself says nothing shows that a non-Claude model can
  drive these tools.
- **Half the recent runs never reached the model's judgement.** Of the 14
  one-agent runs since 2026-11-20: 3 completed, 4 cancelled, 7 failed. All 7
  failures were provider errors (3 `NotFoundError`, 3 `RateLimitError`, 1
  `APIStatusError`). To the person using the app that is poor output too, but
  it is a reliability problem, not a design-quality one, and the eval has to
  report it separately (the D0 rule: a run that could not run is not a run
  that failed).
- **The agent's own pass mark carries almost no information.** The laptop
  holder (`20261121_150053`, 978 s, 702k tokens) ended `completed` with
  "6 passed, 1 not measured". The six that passed were the overall sizes the
  agent had chosen itself, one body, a wall it chose, and "no blocking
  finding". The one item that said whether the part does its job (the
  12.2 mm slot holds an 11.3–11.5 mm laptop) was a `stated` judgement and was
  never measured. `acceptance.py` checks what the agent declares, and the
  agent declares what is easy to check.

## 2. What the literature says

From a short scan on 2026-11-25. These are abstracts and excerpts only, not
full papers. Treat them as leads, not findings.

- **Measured feedback beats visual feedback.** CADSmith
  ([arXiv 2603.26512](https://arxiv.org/html/2603.26512)) argues that
  feedback from looking at a render, with no numbers, gives the model little
  to act on for dimensional errors. CADCodeVerify
  ([ICLR 2025, arXiv 2410.05340](https://arxiv.org/html/2410.05340v2)) gets
  only single-digit gains from VLM self-questioning on a render.
- **Tests that run on the part are both the benchmark and the guide.**
  CADTestBench ([arXiv 2605.07807](https://arxiv.org/html/2605.07807v1))
  writes executable checks per prompt and reports that the same tests, used
  during generation, beat other text-to-CAD methods. That is our
  acceptance-list idea, but the tests come from the prompt, not from what the
  agent finds easy.
- **A part that builds is far from one that works.** CAD-bench
  ([ICML 2026](https://icml.cc/virtual/2026/67851)) reports agents that build
  a gearbox in about 97 % of attempts but score about 4 % on function.
  FunCADBench ([arXiv 2610.26861](https://arxiv.org/pdf/2610.26861)) and
  CADEngBench ([arXiv 2608.09296](https://arxiv.org/pdf/2608.09296)) say the
  same: good-looking geometry does not predict a working design.
- **Counterpoint on images.** LLM4CAD, as cited in the first search, found
  text-only input beat image input for CadQuery generation. So `look` should
  be tested, not assumed to help.
- **Benchmarks to borrow from, not copy:** Parametric CAD Bench v3
  ([arXiv 2611.02659](https://arxiv.org/pdf/2611.02659)) for
  drawing-to-part tasks, BenchCAD
  ([arXiv 2605.10865](https://arxiv.org/pdf/2605.10865)) for edit and numeric
  QA tasks, and Hephaestus-CCX
  ([arXiv 2605.17448](https://arxiv.org/html/2605.17448v2)) for FEA-checked
  requirements.

Taken with §1, this says the biggest gap is probably not prompting or model
size. It is that nothing in the loop measures whether the part fits the thing
it is for.

## 3. The method

Each experiment follows the same five steps.

1. **Hypothesis, written down first.** What changes, which items it should
   move, by how much, and what result would show it wrong.
2. **One variable.** Same briefs, same model, same budget. Only the thing
   under test differs.
3. **Search set only.** Changes are tuned on the search briefs. The held-out
   briefs are run once, for a decision (`FRONTIER.md` §4.2).
4. **Three runs per brief per arm at least**, with the spread reported. One
   run says almost nothing; the laptop holder alone ran from 31 s to 978 s on
   the same words.
5. **Kept only if it helps.** A change that lowers the search-set pass rate
   does not merge without a stated reason (`FRONTIER.md` §4.6).

**What gets reported per run**, split so that the different kinds of failure
never mix:

| Measure | Source |
|---|---|
| Items passed / measured, and whole sheet passed | `benchmark/scorer.py` on the exported STEP |
| Could not run (provider error, crash, budget) | the ledger's `ended` |
| Self-grade calibration: agent said done and the sheet passed, said done and it failed, and so on | the agent's `done` against the scorer |
| Cost: tokens, dollars, model calls, wall clock | the ledger |
| Questions asked of the person | `ask_user` count |

Self-grade calibration is new, and is probably the number that matters most
for a person: an agent that says "done" on a part that does not fit costs
more trust than one that says "I could not".

## 4. Step 0: the runner

`benchmark/run.py`. Given a sheet, a provider and model, and a run count, it
does the following:

- Runs the sheet's brief through the one agent headless, with the brief's
  own words (`BASELINE_BRIEFS.md`) and no front end. `ask_user` is answered
  "use your judgement" and counted.
- Exports the part to STEP with the kernel's own `export`.
- Scores it with `benchmark/scorer.py`. The scorer stays as it is and shares
  no code with `design_checks`.
- Writes one ledger row with the score, the calibration cell and
  `config.condition = B`. It also writes a run folder holding the STEP, the
  score JSON and the run's own log.
- Prints a table: per brief, per model, items passed, the spread, cost and
  time.

It adds no model call path: it calls `one_agent` the way `tui.main` does. It
is tested with a scripted model and the real kernel, like `test_kernel_one_agent`.
Size: small to medium, one PR.

## 5. The eval set: machines, not mugs

**The target is hard designs** (owner, 2026-11-25): robot arms, drone
frames, mechanisms with moving parts and bought components. Single parts are
kept only as a cheap check that nothing regresses. The set is built around
machines.

### 5.1 Three tiers

| Tier | What | Role | Briefs |
|---|---|---|---|
| 1 Parts | one or two bodies | regression floor, cheap, run on every change | the five baseline briefs (vase, iPhone 16 case, Pi 5 case, hinged box, shelf bracket) |
| 2 Mechanisms | 3–10 bodies, at least one moving joint, bought parts | the middle of the curve | planetary gearbox, pan-tilt gimbal, lead-screw linear stage |
| 3 Machines | 10–40 bodies, several joints or sections that must meet, an engineering requirement | **what the work is judged on** | robot arm, quad frame (open), XY gantry |

### 5.2 Every hard brief comes in two forms

- **Specified.** The brief gives the layout and the numbers, as
  `TREE_BRIEFS.md`'s quad frame does ("plates 100 × 100 × 3 mm, 30 mm apart,
  arms 22 mm wide"). This tests whether the agent can *model* a machine.
- **Open.** The brief gives only what the machine must do: the motor class,
  the reach, the payload, the mass limit. The agent chooses the layout. This
  tests whether it can *engineer* one.

The gap between the two scores is a finding in its own right. If the agent
models well and engineers badly, the work belongs in calculation tools and
reference data, not in more CAD operations.

### 5.3 The hard briefs (drafts; sheets written before any run)

All of them use parts already in the library (`parts/`): SG90 servo, NEMA 17,
608 and 6800-series bearings, GT2 belt and pulleys, T8 lead screw and nut,
LM8UU, 2020 extrusion and T-nuts, ISO screws.

1. **Robot arm (tier 3).** A 3D-printed 4-axis desktop arm on five SG90s:
   base yaw, shoulder, elbow, wrist pitch and a gripper. 200 mm from the base
   axis to the gripper centre at full reach, holds 20 g there, each servo held
   by its tabs with screws, each joint supported on the side opposite the
   horn. *Measured:* reach; each joint axis coincides with a servo output
   shaft; each joint's range without collision; gripper opening; the centre
   of mass over the footprint at full reach; every part fits a 220 mm print
   bed; *torque at each joint against the servo's rating* (blocked: the SG90
   entry has sizes only, no sourced torque or mass).
2. **Quad frame, open (tier 3).** The specified form is `TREE_BRIEFS.md`
   brief 6, already a sheet. The open form: a 5-inch frame for 2207 motors
   and 5.1-inch props, a 30.5 mm flight stack, a 19 mm camera, printed in
   sections that bolt together, under 120 g. *Measured:* motor patterns,
   stack pattern, props clear each other and the frame, no interference,
   sections joined by screw holes through both, mass from volume and the
   stated material.
3. **XY gantry (tier 3).** A pen plotter on 2020 extrusion with two NEMA 17s,
   GT2 belts and 608 idlers, 300 × 200 mm of travel. *Measured:* travel on
   each axis without collision, the motor's 31 mm pattern on each mount,
   the belt runs parallel to its axis, the extrusions are fixed by T-nut
   holes.
4. **Planetary gearbox (tier 2).** 5:1 on a NEMA 17, printed gears, the
   output on a 6800-series bearing. *Measured:* the ratio by turning the input
   (the kernel's gear links are driven and measured), no tooth interference
   through a turn, the bearing fit, the motor pattern.
5. **Pan-tilt gimbal (tier 2).** Two SG90s carrying a 19 mm camera, ±90° pan
   and ±45° tilt. *Measured:* both ranges without collision, the camera
   mount's size, the axes intersect within 2 mm.
6. **Linear stage (tier 2).** 150 mm of travel on a T8 lead screw, two 8 mm
   rods and LM8UU bearings, a NEMA 17. *Measured:* travel, the rods parallel
   to the screw, the bearing and nut fits, the motor pattern.

Split for tuning: the robot arm, the open quad frame and the gimbal are
the search set. The gantry, the gearbox and the linear stage are held out.
Tier 1 is all search.

### 5.4 What the scorer needs for machines

The scorer today measures a STEP file. A STEP file has no joints, so most
machine items cannot be scored from it alone.

- **Joints.** I propose the runner writes the kernel's joint records beside
  the STEP (axis, kind, the two bodies), and the scorer checks each record
  against the geometry *itself*: the axis must lie on a bore or shaft of both
  bodies. Then it sweeps the joint and checks for collisions with booleans,
  as `motion/turn` already does for one pin. That trusts Intuition CAD to say
  where a joint is, and nothing else. The alternative is to find joints
  from geometry alone (coaxial bores between bodies). That is harder and
  more independent; your call (§8).
- **Bought parts.** A servo or bearing placed with `place_part` is found by
  matching the library's solid. The scorer reads the library's numbers from
  the sheet, never from `parts_library`, so it stays outside Intuition CAD.
- **New kinds:** `motion/range` (several joints, chained), `reach`,
  `mass` (volume × the sheet's density), `centre_of_mass/over_footprint`,
  `print_bed`, `torque/static` (needs sourced ratings), `ratio` (a driven gear
  train). Each one gets a part that passes and one that fails, and its check
  is broken on purpose and seen to fail, as `BENCHMARK.md` §8 did.
- **Not scored yet:** stiffness, deflection under load and anything needing
  FEA (`SIMULATION.md` is not built). Those items are written down and
  `blocked`, so a machine cannot pass on geometry alone while its sheet says
  it should carry a load.

### 5.5 Edit briefs

Edit briefs (`FRONTIER.md` §4.7) come after the new-design baseline. On a
machine they matter more than on a part: "make the forearm 40 mm longer"
has to move the wrist, the gripper and the cable path with it.

## 6. The first experiments, in the order I'd run them

Each is a hypothesis to test, not a change to make.

| # | Hypothesis | Arms | Why this order |
|---|---|---|---|
| E0 | **Baseline.** How the shipped setup does | Gemini 4 hydrogen, Claude Sonnet 5.5, Claude Haiku 5.5 on the same harness | Costs no code past the runner, and says whether the model is the cheapest lever |
| E1 | **Acceptance from the brief, not from the agent.** Require one measured fit or clearance item for every outside object the brief names, and refuse `done` while that object has none | today's `accept` against the required items | The laptop-holder failure exactly; CADTestBench's result |
| E2 | **The agent writes its tests in the scorer's vocabulary.** `accept` takes sheet-format items (`clearance/ref`, `position/opening`...) that run the independent scorer's measurements on the live part. The real sheet stays hidden | E1 against E1 + scorer-vocabulary tests | Gives the agent the measurements the benchmark uses, without showing it the answers |
| E3 | **Real dimensions from a source, not memory.** Named products (laptop, phone, board) come from the parts library or verified research before building | lookup required against optional | The iPhone history (`FRONTIER.md` §2): positions read off the wrong pages |
| E4 | **Does `look` help?** | with the render tool against without | The literature disagrees; it costs tokens and time on every turn |
| E5 | **Plan with numbers before building.** The agent states every dimension and interface first, then builds | plan step against none | Cheap; separates "chose wrong numbers" from "built the numbers wrong" |
| E6 | **Decomposition for machines.** On tier 3, the agent tree (condition `T`, `agent_tree.py`: section leads, a contract between sections) against one agent | one against tree, same model and total budget | Built and never run; machines are what it was built for |
| E7 | **Bought parts as real solids.** Servos, motors and bearings placed from the library with `place_part`, against drawn from memory | required against optional | A servo pocket 0.5 mm small is the most likely way a printed arm fails |
| E8 | **Engineering calculations as tools.** Torque at each joint, mass and centre of mass, thrust-to-weight, gear ratio, returned as numbers the agent can check against the brief | with against without | The specified/open gap (§5.2) says whether this is where the loss is |
| E9 | **The part as one program, in a vocabulary models know.** The agent writes the whole part as one parametric program, run as one guarded script. Two arms (§6.1): **E9a** in CadQuery or build123d style; **E9b** in plain Python with about 15 explicit geometry operations, real parts, and `assert`s as its tests | E9a, E9b and today's one typed tool call per operation, same model, briefs and checks | The laptop holder took 19 round trips and 700k tokens in a vocabulary invented here. E9a against E9b says whether "familiar" means a CAD library or plain Python |
| E10 | **Skeleton first.** The agent declares the layout before any solid: joint axes, mounting planes, motor and bearing positions, each part's envelope. Each part is then built relative to it | skeleton first against building directly | Machines fail where parts meet, and an edit ("forearm 40 mm longer") has to move what hangs off it |

E0 runs every tier. E1–E5 are tuned on tiers 1 and 2, where runs are cheap,
and confirmed on tier 3. E6–E8 and E10 are tier 3 only. E9 runs every tier,
since it changes how every part is written. Each takes about a day of code
for its one arm, plus the runs. E9 takes more (§6.1).

### 6.1 E9 in more detail

Both arms share the reasons it might win:
- **Whole-part.** It plans the part in one place instead of one call at a
  time.
- **Patterns are loops.** "Twelve ribs" is a `for`, not twelve calls.
- **Edits are diffs.** A change to the part is a change to the program,
  which is what `FRONTIER.md` §6.10 ("Cursor for CAD") asks for.

And they share what stays: the program runs in one transaction and declares
its postconditions (`guarded_script.py`, `expect`). The acceptance list, the
measurements and `simulate` read the result exactly as they do now. The
program is kept as the recipe entry, so `rewind` and `undo` replay it.

**E9a: a CAD library's style.** The agent writes CadQuery or build123d.
Models have seen far more of that than of any catalog of ours. But their
method chains and selector strings (`.faces(">Z").workplane()`) are still a
specialised vocabulary, and a small corpus next to Python itself.

Checked before E9a can be built:
- Whether build123d or CadQuery runs inside the kernel's FreeCAD process.
  Both sit on OpenCascade, as FreeCAD does, but their bindings are their own.
- Their licences and their dependencies' licences (not checked here).
- Whether they run on Python 3.14.

If neither fits, E9a uses `core.py` exposed under their function names and
argument shapes.

**E9b: plain Python with a tiny geometry vocabulary.** The CAD-specific part
is kept as small as possible. Everything else is ordinary Python: arithmetic,
loops, functions, dataclasses, `assert`. A sketch of what the agent writes:

```python
reach = 200
servo = part("towerpro-sg90")              # the library's solid

upper_arm = box(120, 24, 8).move(x=60)
upper_arm -= servo.pocket(at=(0, 0, 4))
for i in range(4):
    upper_arm -= hole(d=2.2, at=(10 + i * 30, 0, 0))
upper_arm = fillet(upper_arm, edges=longest(4), r=1)

assert clearance(servo, upper_arm) >= 0.2
assert sweep(shoulder, 0, 120).first_collision is None
```

- **About 15 operations**, each explicit about where it goes, as three.js
  is: solids (`box`, `cylinder`, `sphere`, `extrude` and `revolve` of a 2D
  outline given as points, `loft`, `sweep`), booleans as `+` and `-`, `move`
  and `rotate`, `shell`, `fillet` and `chamfer` on edges picked by geometry
  (`kernel/athena_kernel/pick.py`), `mirror`, and `part()` and `joint()`. No
  operation refers to a face by a name an earlier one made.
- **Tests are `assert`s** over the measurement and simulation tools
  (`clearance`, `fit`, `wall`, `sweep`, `mass`, `torque`). A failing assert
  aborts the transaction with its numbers, as a missed `expect` does, and
  `done` counts the program's asserts as acceptance items.
- **Engineering arithmetic is just Python** beside the geometry: a torque
  budget or a gear ratio is a few lines the model writes and the asserts
  check.
- **Exact underneath.** Each operation calls the kernel, so the result is a
  B-rep solid, measured exactly and exported to STEP as now.

What E9b needs that E9a does not:
- **A face picked in the app maps to a line.** The runtime records which
  source line made each face while the program runs. Then a click on a face
  names the line and the parameters on it, and "3 mm thicker" edits that
  parameter. This replaces `face_origin`'s slot matching.
- **A sandbox.** Arbitrary Python can do anything. The 11 scripts in
  `script_shapes.jsonl` (all from `20261122_222013`, Gemini) built no
  geometry: they listed directories, called `open()` and read an STL file
  byte by byte. So kernel scripts can read files from the kernel process
  today. That needs closing whatever E9 decides: no `open`, `os` or imports
  beyond `math` and the geometry module.

What it would cost to adopt either arm, if one wins: the recipe,
`rewind_edit`, `face_origin` and `face_edit` assume catalog actions with
typed slots. A program has none. That cost is why E9 is measured before
anything is rewritten.

### 6.2 E10 in more detail

The skeleton is a record the agent writes first, through a new `layout`
tool: named datums (points, axes, planes) and envelopes (boxes a part must
stay inside). Each body then states which datums it is built on. The harness
checks two things: every joint lies on a declared axis, and no body leaves
its envelope. On the agent tree (`agent_tree.py`) the skeleton is the
contract between sections, which `contract.py` already models as envelopes
and interfaces. E10 on the tree is the same arm with the skeleton written by
the root.

It is tested on the robot arm and the quad frame first. It is also tested on
one edit brief per machine ("forearm 40 mm longer", "arms 10 mm longer"),
because carrying an edit through the rest of the machine is half its point. Which come
next is decided by the failure list from E0, not by this table. If E0 shows
the failures are mostly something else (e.g. kernel operations refusing),
that goes first.

**The failure list.** After E0, each failed item is labelled with one cause:
wrong reference number, misread brief, operation unavailable, operation
refused, built but misplaced, ran out of budget, said done on a failing part,
or provider error. That table, not this note, decides the order of the work
(`FRONTIER.md` §4.1 asked for the same list and it was never made).

## 7. Cost

A tier-1 part cost about 700k tokens (the laptop holder). A tier-3 machine is
nothing like that: 20 to 40 bodies, several joints, bought parts. I expect 5
to 20 million tokens and one to three hours a run, but that is a guess until
E0 measures it. Most of the tokens are cached input.

- E0: 5 tier-1 + 3 tier-2 + 3 tier-3 search briefs (tier 3 in both forms, so
  6) = 14 briefs × 3 runs × 3 models = 126 runs. Tier 3 dominates the cost.
- A cheaper first pass: tier 3 on one model only. Run the robot arm and the
  quad frame, both forms, 3 runs each (12 runs), before any other tier. That
  says early whether a machine is in reach at all, and what breaks first.
- Each later experiment: the search set, 3 runs, 2 arms, on one model.

I can work out a dollar figure once the models are chosen.

## 8. Questions for you

1. **Which models are in E0?** The app runs Gemini 4 hydrogen today; the
   repo's design assumed Claude. I suggest both, plus one cheap model.
2. **Spend per experiment**, roughly, and whose keys (`ANTHROPIC_API_KEY` is
   not in this worktree's `.env`).
3. **The four `blocked` items and sign-off of `BASELINE_BRIEFS.md`.** Every
   result on those sheets waits on them.
4. **The hard briefs** (§5.3): are the robot arm, the open quad frame, the
   gantry, the gearbox, the gimbal and the linear stage the right six? Is
   anything harder missing, such as a legged robot, an RC car chassis or a
   3D-printer frame?
5. **Joints in the scorer** (§5.4): read the kernel's joint records and check
   them against the geometry, or find joints from geometry alone?
6. **SG90 torque and mass.** The robot arm's torque item stays blocked until
   a datasheet value is sourced. Should I source it, or use a different
   servo (e.g. MG996R) you have a datasheet for?
7. **Visual items.** Five are carried for a person to score blind. You, or
   leave them out for now?
8. **Provider failures.** Seven of the last 14 runs died on provider errors.
   Fix that first as its own task (retries and a clear message on 429 and 404
   from the OpenAI-compatible path), or run the eval around it?

## 9. Order

1. This note, answered.
2. `benchmark/run.py`, with a scripted-model test and one real kernel run.
   It writes the joint records beside the STEP.
3. The machine kinds in the scorer (§5.4), each with a passing and a failing
   part and a deliberate break.
4. The hard sheets, written before any run and frozen.
5. The tier-3 first pass (§7), then the rest of E0, then the failure list as
   a section of this note.
6. One experiment per PR, each with its hypothesis, its table and a "not
   verified" list.
