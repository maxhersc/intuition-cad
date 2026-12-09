# Testing machines while they are built — design note

**Status: approved as written by the owner, 2026-11-25, and built in six
commits (section 9). Section 12 lists what changed after approval; section 13
what is built and what is not verified.** It is the machines half of
`SIMULATION.md`: that note covers closed-form physics for a part (its section
3); this one adds what a robot arm, a quad frame, a gantry or a gearbox needs
before `done` can mean anything: does it move without hitting itself, what does
it weigh, will it tip, what must each joint hold, will a member bend or buckle.

## 1. The problem, and the claim

A laptop holder passed 6 of 7 self-chosen items; the item that mattered (does
the slot fit the laptop) was never measured. For machines it is worse: a
gearbox that builds and an arm whose elbow hits its own base look the same in a
render. The claim to earn:

> For a machine, `done` is refused until the motion, the mass, the load on each
> joint and the thin members have been measured by the harness, not stated by the
> agent.

It is only worth building if a run with these tools passes more of an
independent scorer's functional checks than a run without them. That scorer is a
separate effort (`benchmark/`). **Nothing here imports from `benchmark/`, and
`benchmark/` must not import from here**: if the tool and the scorer shared
code, the tool would grade its own homework. Same rule as `SIMULATION.md` 7.

## 2. What exists (read from the code on this branch)

- **Joints are records** (`assembly.joint`): `{name, motion: revolute | slider |
  cylindrical | ball | rigid, part_one (the mover), part_two, origin, axis: x|y|z,
  value, min, max}`; `joint_limit` sets the bounds; links (`motion_link`) tie
  two joints by a ratio. `assembly.pose(values)` computes each part's
  placement as the chain of its joints' motions and **moves the real parts**
  (`part.Placement`, and `value` in the meta). `swept_check` drives ONE joint,
  tests the mover against every other part, and leaves the assembly **at rest**
  (not where it was). It does not chain joints, does not tell a collision that
  is there at rest from a new one, and reports nothing about reach.
- **Mass inputs.** `ops.MATERIALS` is `name -> (density g/cm3, colour)`;
  `state.body_info` reports `mass_g` when a body has a material. **The
  densities have no source in the code** (they read like common values, not
  datasheet lookups): every mass below is as good as them. Section 8 asks for
  them to be sourced. A library part placed by `place_part` is a reference
  solid, with no material, so no mass.
- **Measurements are read-only** (`measure.py`, MAX-43): no transaction, nothing
  logged, and the design's fingerprint is compared before and after in the
  tests. `llm.measure(query, **args)` is the one door; kernel pool forks,
  the MCP server and the acceptance list already use it.
- **`acceptance.py`** checks `DEEP` kinds by calling `measure(query, **args)`;
  `UNMEASURED` never blocks `done`, `FAIL` does.
- **The parts library holds sizes only.** `towerpro-sg90.json` has three listed
  dimensions and says in its own note that the mounting tabs and spline are not
  entered. The NEMA 17 and 23 frames hold body square, hole spacing, shaft
  diameter. **No torque, mass, stall current or speed is sourced anywhere.**
  A rating is therefore an input (section 6), never a lookup, until the
  library gets one with a datasheet behind it.
- **Strength is not in the repo**: no modulus, yield or allowable stress for
  any material (`SIMULATION.md` 2 and 4). The structural tools are blocked on
  that (section 7).
- **GPL solvers (`ccx`, `gmsh`) must not ship.** Everything here is closed form
  or geometry, in the kernel's own Python and FreeCAD's `Part` kernel (LGPL, the
  boolean and volume operations `measure.py` already uses). No new dependency.

## 3. Principle

The five tools below are arithmetic over the exact solids and the joint
records, as `measure.py` is. They know no kind of part (no "arm", no
"gearbox"); a body is a name, a joint is a record, a point is a point. Every
answer is **a number with its assumptions and inputs in words**, and says when an
input was missing, stated by the agent, or sourced. An answer that could not be
computed is `NOT MEASURED`, never a pass (the project's D0 rule). A figure
that is a lower or upper bound says which.

## 4. One new agent tool, `simulate`, shaped like `measure`

```
simulate(query, args)    reads the design, changes nothing
  queries: sweep | mass | balance | statics | beam | buckle
```

It lives in `one_agent.core_tools()` beside `measure`, so `one_agent.tools()`
carries it to the agent tree, the workers (if their read-only whitelist takes
it: to check in `delegate.py`) and the MCP server, with no second copy. In the
kernel the six queries are `measure.QUERIES`-style entries in a new module
`kernel/athena_kernel/mechanics.py`, reached through the **existing**
`measure` request (`llm.measure("sweep", ...)`), so the bridge, the timeout,
the kernel pool and the acceptance callable need no new protocol. The pure
formulas (beam, buckling, hull and torque arithmetic) are in
`kernel/athena_kernel/structural.py`, importing nothing of FreeCAD, so they
test on any machine as `guard.py` does.

**A pose is computed, not applied.** `assembly.pose` moves the document. A
sweep that did that would write to the design (and `swept_check` leaves it at
rest, not where it was). Instead `mechanics.placements(values)` reproduces
`pose`'s chain (`world(part) = world(parent) x motion(joint) x rest(part)`) as
pure arithmetic over copies of the shapes. A test proves it equals the real
`pose` + `shape_of` for a chained two-joint arm, so the two cannot drift. The
design, its meta and every `Placement` are untouched, which the fingerprint
test checks.

Units: mm, deg, g, N, N·m. Gravity is -Z (stated in every answer that uses it).

## 5. The five tools

### 5.1 `sweep` — the motion test (and reach)

Arguments: `joints` — a list of `{joint, from, to}` (default `from`/`to` = the
joint's `min`/`max`; with neither set and none given, refused naming the joint:
an unbounded sweep is not a stated range); `steps` (default 24 per joint, at
most 200 poses in all); `mode` — `each` (default: each joint alone, others at
their start) or `together` (all joints move in lockstep from start to end, for
a coordinated move); `at` (values the joints not swept stand at, default 0);
`ignore` — pairs `[[a, b, reason]]` that are meant to touch (a shaft in its
bearing), each echoed back with its reason; `max_overlap_mm3` (default 1e-3);
`min_gap_mm` (optional: also treat a closer approach than this as a hit);
`reach` — `{body, from_point}` (optional; `from_point` defaults to the first
joint's origin) for the envelope.

What it does: poses the copies at each step; for every pair of **parts** (bodies
of one part are rigid together and skipped) that passes an exact bounding-box
prefilter, takes the shared volume (`common`, as `interference` does). **Pairs
that already overlap at the start pose are reported separately, as "overlapping
before the sweep" with their volume, and only growth beyond that volume counts
as a collision** — so a joint that is built with its parts touching is not a
false alarm, but a part that is already inside another is still said.

Answers: `ok`; the **first collision** per swept joint: the two bodies, the
step and value it was first seen at, a **bisected onset** (the boundary between
the last clear step and the first hit, found to 0.05° or 0.05 mm, stated as
such), and the overlap volume there; the **worst** overlap and its value;
number of poses and pairs tested; `complete: false` and why when the time limit
(30 s, like `WALL_SECONDS`) cut it short — a cut-short sweep that found nothing
says "no collision in the poses reached", never "clear". Reach: for the named
body, the farthest distance from `from_point` over the sweep, at which values,
the point itself, and the box the body's points swept through. Points are
the body's tessellation at 0.2 mm deflection and lie on the surface, so reach
**reads short by at most the deflection, never long**; said in the answer.

Limits stated in the answer: collisions are tested at the steps (plus the
bisection), **not continuously** — a thin part that passes through another
between two steps is missed; the answer gives the step size. It sweeps joint
position, not time: no speed, no acceleration, no cables.

Acceptance kind `motion`: `joints`, `ignore`, `max_overlap_mm3`, `min_gap_mm`.
PASS when no new collision; the measured text is the first collision or "no
collision over N poses, step 5.0 deg". Kind `reach`: `body`, `from_point`,
`min_mm`/`max_mm` on the farthest distance (and, optionally, a box the body must
stay inside).

### 5.2 `mass` — mass, centre of mass, and balance

Arguments: `pose` (joint values, default rest); `extra` — `[{name, mass_g, at |
body, source}]` for what has no density: a purchased servo, a battery, a
payload (the agent states `source`: "datasheet", "brief", or "guess"; a guess
is printed as a guess); `footprint` (optional polygon `[[x, y], ...]` in mm).

Per body: `volume × density` and the exact solid's centre of mass
(`Shape.CenterOfMass` at that pose), per part, and the assembly. A body with no
material has **no mass** — it is listed under `no_mass` and the assembly total is
marked **a lower bound** (never defaulted). A `stated` extra mass carries its
`source` into the answer.

`balance` (a query of its own, same arguments): the **support polygon** is the
convex hull of the points of the grounded part's bodies within 0.5 mm of its
lowest point (or the agent's `footprint`); the answer is the assembly centre of
mass projected on the ground, **inside or outside the hull, and the signed margin
to its nearest edge in mm**, and the pose it was computed at. It says it is a
static test with gravity -Z, nothing about tipping under acceleration; with a
missing mass it proves **neither** (an unweighed body can move the centre
anywhere), and says so.

Acceptance kinds: `mass` (`body` optional, `min_g`/`max_g`, `pose`, `extra`;
a lower-bound total is a **FAIL** against `max_g` when the bound already
exceeds it, and `NOT MEASURED` otherwise) and
`balance` (`pose`, `min_margin_mm` default 0).

### 5.3 `statics` — the torque each joint must hold

Arguments: `pose`; `payload` `{mass_g, at: [x, y, z] | {body, offset}}` (the
point is in the pose's world, or on a body so it follows the arm); `force`
`{n: [fx, fy, fz], at}` (optional extra load, e.g. a thrust); `joints` (default
all); `extra` as above for unmodelled masses.

For each joint: the parts **outboard** of it (every part reached through the
joint tree from the mover), their masses and centres of mass at the pose, and
the **joint's load** from `τ = axis · Σ rᵢ × Fᵢ` about the joint's own axis
and origin (revolute and cylindrical: N·m about the axis; slider: N along the
axis). `Fᵢ = −mᵢ g ẑ` plus the payload and the extra force. The answer lists
each term: "forearm 41.2 g at 83.0 mm lever: 0.0335 N·m" — so the person can
check it by hand. Bodies with no mass are listed and the figure is marked as a
**INCOMPLETE** (outboard weight unknown): an unweighed body can add torque of
either sign, so the figure is the load of the known masses only and proves
neither a pass nor a fail.

Compared with a **rating that the agent supplies** (`rating_nm`, and
`rating_source`, free text, mandatory): the answer is the load, the rating, the
ratio and where the rating came from. `rating_source: "guess"` is printed
as a guess. There is no library lookup, because no entry holds one (section 2);
when one does, `rating_from: <part id>` reads it and a part without a torque
fails with "this part has no sourced torque".

Not included, said in every answer: **joint-side torque only** (a motor's
torque is this divided by the gear ratio and efficiency, which are the agent's
to state; the `motion_link` ratio is shown beside it where one exists);
static only, no acceleration, friction, or bearing preload; a servo's stall
torque is not its continuous torque, so a rating is the agent's choice and
shown as such. Acceptance kind `joint_torque`: `joint`, `pose`, `payload`,
`max_nm` (the brief's number, or a rating with its source), `limit_source`.
An INCOMPLETE load is `NOT MEASURED` against any limit.

### 5.4 `beam` — bending deflection and stress

Cases, closed form (Euler-Bernoulli, small deflection, linear elastic, uniform
section): cantilever with tip load, with uniform load; simply supported with
centre load, with uniform load; fixed-fixed with centre load. Arguments: `case`,
`length_mm`, `load_n` or `load_n_per_mm`, `section` (see below), `material` or
`E_gpa` + `yield_mpa` + `source`; optional `self_weight: true`.

Section: `{rect: [b, h]}`, `{circle: d}`, `{tube: [D, d]}`, or `{body, at}`
— the kernel slices the named body perpendicular to a stated axis at a stated
station and computes area, second moment about the stated bending axis and the
extreme-fibre distance from the exact 2D face (`Face.MatrixOfInertia`) — for the
case a bar is not a rectangle. (**Second step of this commit**; the explicit
sections come first, and the body's slice is tested against the explicit
formula on a tube.)

Answers: tip or midspan deflection (mm), maximum bending stress `σ = M c / I`
(MPa), safety factor against yield, reaction and moment at the support;
the formulas used and each number in words ("cantilever, tip load 100 N,
E = 200 GPa [source], 10 × 10 mm, 100 mm long: δ = P L³ / 3 E I = 0.20 mm").
Assumptions printed: self-weight ignored unless asked; a notch, hole or
fillet's stress concentration is **not** included (so `σ` is the nominal
value, and the answer says it is not a limit on a part with a sharp corner);
shear deflection ignored (said when length / depth is under 10, where the
formula reads **low**); and a warning when deflection exceeds a tenth of the
length (the linear theory is no longer valid).

### 5.5 `buckle` — Euler buckling of a slender member

`P_cr = π² E I / (K L)²` for pinned-pinned (K = 1), fixed-free (2), fixed-pinned
(0.7), fixed-fixed (0.5). Arguments: `length_mm`, `end` (one of those, or `K`),
`section`, `E_gpa`, `yield_mpa`, `source`, `load_n`. Answers `P_cr`, the factor
`P_cr / load`, the slenderness `K L / r`, and the **limit of the formula**: when
slenderness is below `π √(2E / σ_y)` the member yields before it buckles and
Euler's load is above the real one; the answer then says the value is **not
valid** and gives the yield load `σ_y A` as the bound instead. (A Johnson
parabola would give a better number; it is not included in this step.)

Acceptance kind `structure`: `check` (`deflection` | `stress` | `buckling`) plus
the arguments of `beam`/`buckle` and `max_mm` / `min_safety_factor` /
`min_factor`. Pass or fail on the number, with the material source in the text.

## 6. Acceptance kinds, together

| kind | measured by | passes when | blocked on |
|---|---|---|---|
| `motion` | `sweep` | no collision beyond the rest overlap, no hit under `min_gap_mm` | nothing |
| `reach` | `sweep` | the farthest distance / box is in range | nothing |
| `mass` | `mass` | total or body mass in range, none missing | densities sourced (§8) for a trusted result; works now |
| `balance` | `balance` | CoM margin to the support polygon ≥ `min_margin_mm` | masses of purchased parts (agent-stated) |
| `joint_torque` | `statics` | load ≤ limit, none missing | a **rating**: supplied, never looked up |
| `structure` | `beam`/`buckle` | deflection, stress, factor within the limit | sourced E and yield (§7) |

All six go in `acceptance.DEEP`, so they read `UNCHECKED` after a cheap
operation and are measured at `check` and `done`, as `clearance` is. A kernel
that cannot answer (no kernel, Fusion) is `NOT MEASURED`. `accept`'s tool text
is built from `acceptance.KINDS`, so the agent sees them with no second edit.
The system prompt (`one_agent.py`) gets a short paragraph: for any part with a
joint, declare `motion`; with a load, `joint_torque`/`structure`; a rating or
material it does not have a source for it states as `guess` and says so.

## 7. What is blocked on sourced data

- **Elastic modulus and yield strength** of every material: none in the repo
  and none written here. The structural tools take `E_gpa`, `yield_mpa` and
  a mandatory `source` from the caller; a result built on `source: "guess"`
  says GUESS in its first line and its acceptance item reads `NOT MEASURED`,
  never PASS. (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone.) **Proposal:** a sourced table `parts/materials/<id>.json` in the
  parts library's own format (each value cites a source id; `verified` needs
  two source kinds from two publishers; a source with no redistribution
  statement cannot be cited), so a `material: "aluminium 6061-T6"` can fill them. I
  would fetch the datasheets (supplier and standards pages) after approval and
  hand the table to the owner to check before it is used: **decision 2.** FDM
  parts are weaker across layers; the table holds a value only where a datasheet
  gives the direction, and a printed material with no such value is refused for
  `structure` unless the caller states the number.
- **Servo and motor torque, mass, stall current:** nothing sourced
  (`towerpro-sg90.json` says so). `rating_nm` is the caller's, with its source.
  A later step may add the SG90's and the NEMA 17's datasheet torque as library
  params with sources; that is a library change, not this note's.
- **Densities** in `ops.MATERIALS`: unsourced in code. They are used by the
  existing `state.mass_g`; the mass tool cites them as "the kernel's table", not
  as a datasheet value (§8).
- **FEA and CFD**: out. Needs the licence decisions of `SIMULATION.md` 8 and 9.

## 8. Decisions needed from the owner

1. **Approve this note**, or say what to change. No code until then.
2. **Materials:** may I build the sourced `parts/materials/` table (web research,
   every value with a URL and date, handed back for the owner's check), or will
   the structural tools take caller-supplied E and yield only, for now?
3. **Densities:** source the 28 in `ops.MATERIALS` the same way (they are
   cited nowhere today)? I recommend yes, in the same table, since mass is
   used by `statics` and `balance`.
4. **One tool name.** `simulate` (new, beside `measure`) or the six queries
   added to `measure`'s enum? I recommend `simulate`: the description of
   `measure` says "from the exact solids", and a pose is computed, not read.
5. **A moving part is a part.** Collisions are tested between **parts** (a
   component of bodies), not bodies. A robot arm built as loose bodies with no
   `make_component` and `joint` would have nothing to sweep: the tool refuses
   with that sentence. Fine, or should a body count as its own part?

## 9. Order, tests, how each is broken

One commit per tool, in this order (each depends only on earlier ones), each
with a test on the real kernel (`tests/_kernel_harness.py`; `SKIP` and pass with
no kernel) and a pure-arithmetic test with no kernel; each module ends
`raise SystemExit(report(min_checks=N))`; `CLAUDE.md`'s Layout line is edited in
the same commit as the module.

| # | Commit | Known answers it is tested against | Broken on purpose |
|---|---|---|---|
| 1 | `mechanics.placements` + `mass` + `balance` (`structural.py` hull and CoM arithmetic) | a 10 × 20 × 30 mm steel block: 47.1 g at its centre; two blocks' joint CoM by hand; a CoM 3 mm inside, on and 3 mm outside a 40 × 40 square footprint; `placements` equals real `pose` for a chained two-joint arm | drop the density factor; use the bbox centre for the CoM of an L-shaped body (must read wrong); signed margin sign flipped; a body with no material counted as 0 g and not reported |
| 2 | `statics` | **two-link arm**, steel bars: the shoulder holds `g (m₁ L₁/2 + m₂ (L₁ + L₂/2) + m_p (L₁+L₂))`, hand-computed; at 90° the lever shrinks to the horizontal projection; the elbow holds only the outboard terms; a slider's load is the weight along its axis | omit the payload; use the joint origin and not the axis for the lever; count inboard links; drop `cos` of the pose; a missing mass not marked INCOMPLETE |
| 3 | `sweep` and `reach` | a bar swung by a revolute joint into a fixed block: onset angle `atan` of the hand-solved geometry within the bisection tolerance; a bar that clears for the whole range: no hit; a collision that exists at rest is reported and not a "new" one; chained shoulder + elbow reach = `√((L₁ + L₂ cos θ)² + (L₂ sin θ)²)` on a known pose; fingerprint before and after is identical | step too coarse and the thin wall missed (the answer must say step size); bisection off; treat rest overlap as a collision; reach from the wrong origin; a cut-short sweep reported "clear" |
| 4 | `beam` and `buckle`, explicit sections | `SIMULATION.md`'s cantilever, 10 × 10 mm steel bar, 100 mm, 100 N: 0.20 mm with E = 200 GPa; SS centre `PL³/48EI`; UDL `5wL⁴/384EI`; Euler column of a 10 × 10 × 500 mm bar pinned-pinned; tube section I = 4637 mm⁴ for 20/16; slenderness below the Euler limit refused as invalid | `3EI` → `8EI`; `K` for fixed-free taken as 1; σ with the wrong fibre distance; no unit check on GPa vs MPa; Euler value printed without the validity warning |
| 5 | `structure` section from a body (the slice), `place` | the slice of a modelled tube equals the explicit tube | wrong axis; the hole not subtracted |
| 6 | the six acceptance kinds in `acceptance.py`, `simulate` tool in `one_agent.py`, the prompt paragraph, MCP exposure | `test_acceptance` cases for each kind (pass, fail, lower bound, `NOT MEASURED`, revised); `test_one_agent` scripted loop where `done` is refused on a failing `motion` item; `test_kernel_one_agent` with real numbers; `test_contracts` (prompt vs tools, Layout line) | an item that always passes; a missing `source` accepted |

Each commit: `python -m ruff check . --select F,E9`, `python tests/run_tests.py`
(under `caffeinate -is`, since a sleeping Mac makes the kernel tests take
fifteen minutes with every assertion passing), a live call on a built two-link
arm in the real kernel before commit, and a "not verified" list in the message.

## 10. What would show this is wrong

- Runs with and without `simulate` score the same on the independent machine
  scorer: the agent already kept collisions and torques right, or does not
  read the numbers; the tools are decoration.
- The agent states `guess` ratings and materials to get green items: the gate
  then rewards a sentence. Mitigation: a `guess` source is `NOT MEASURED`
  and printed in the summary (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone: the risk is accepted, the estimate named in every verdict.), but nothing stops an agent writing a false
  `datasheet`. Only a sourced library fixes that, which is why §7 comes first.
- Sweeps at 5° steps miss real collisions or cost too much on an assembly of
  forty parts: the pair prefilter is the guard, and the time limit says when it
  fired.

## 11. Not verified

- **Nothing in this note has been run.** Every formula and number is textbook
  arithmetic written here; none is tested in the repo yet.
- `Shape.CenterOfMass` on a solid built by this kernel, and `Face.MatrixOfInertia`
  on a slice: assumed from FreeCAD's API, not tried here.
- That `common` of two exact solids is fast enough for a 200-pose sweep over
  forty parts; the prefilter's saving is a guess until measured.
- That `placements` equals `assembly.pose` for every joint kind (ball, cylindrical);
  proven only for revolute and slider by the planned test.
- Whether `delegate.py`'s worker whitelist takes `simulate` without an edit.
- The densities in `ops.MATERIALS` (unsourced), and every strength value
  (none exists).
- That an agent uses the tools: **no live run has been made** with them, and
  none has been made on any machine brief at all.

## 12. Changes made after approval (2026-11-25)

- **Missing masses prove nothing for torque or balance.** The note first said
  an incomplete load or balance could prove a fail. It cannot: an unweighed body
  can add torque of either sign, and move the centre of mass anywhere. Only a
  total MASS is monotone, so `mass` keeps "bound above `max_g` fails, bound at
  or above `min_g` passes"; `statics` and `balance` are `NOT MEASURED` when
  incomplete.
- **A stated mass or load carries a tagged source** (`datasheet`, `brief`,
  `measured`, `calculated`, `guess`: `structural.parse_source`), not free text,
  and a `guess` reads `NOT MEASURED` in acceptance. (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone.)
- **`pose` means every joint at the value given, the rest at 0 (as built)**,
  never the pose a previous call left, so an acceptance item gives the same
  answer whatever else was posed. A pose outside a joint's limits is refused.
- **`assembly.pose` now shares its arithmetic** with the queries
  (`assembly.pose_state`) instead of the queries re-deriving it; the equality
  test stays, against the real applied pose.
- Worked example fixed: the 10 x 20 x 30 mm steel block is 47.1 g (6 cm3 x 7.85),
  not 11.7 g.
- A stated mass is given per body (`masses`) or as a point mass carried by a
  body (`extra`, with `at` in the as-built pose).

## 13. Built (2026-11-25) and still not verified

Built, one commit each, every check broken on purpose and its test seen to fail:
`mass` and `balance`; `statics`; `sweep` and `reach`; `beam` and `buckle`; a
section read from a body; the `simulate` tool, the six acceptance kinds and the
prompt paragraph. Tests: `test_structural` (pure arithmetic), `test_kernel_mechanics`,
`test_kernel_statics`, `test_kernel_motion`, `test_kernel_beams`,
`test_kernel_sections`, `test_acceptance_machines`,
`test_kernel_acceptance_machines`, and the `simulate` section of `test_one_agent`.

Not verified, in addition to section 11:

- **No live run.** No model has called `simulate` or declared a machine item. The
  loop is proven with a scripted model at the SDK boundary against the real
  kernel; whether an agent uses the tools well is the open question of section 10.
- **No sourced materials table** (decision 2): every modulus, yield, mass and
  rating is the caller's, with a tagged source, and `datasheet` is a claim the
  harness cannot check. The densities in `ops.MATERIALS` are still unsourced.
- Speed of a 200-pose sweep on an assembly of dozens of parts; the prefilter
  is a bounding-box test only.
- Cylindrical joints (the axial force is ignored in `statics`), ball joints
  (skipped), and the ratio of a `motion_link` (not shown beside a torque).
- Sections that are not prismatic along an axis, bodies of several solids, and
  walls thinner than the 0.002 mm tessellation of the section.
- Below the Euler limit there is no Johnson parabola: no critical load is given.
- `delegate.py`'s workers other than `diagnose` do not have `simulate`; `diagnose`
  reaches the queries through its free-form `measure`.
- The Swift app has not been touched and shows a `simulate` call as any tool.
