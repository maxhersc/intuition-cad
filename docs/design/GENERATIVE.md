# Generative design: stress, optimize, topology — design note

**2026-12-14: stage (c), section 7, is replaced by `TOPOLOGY.md`, which makes the result a body of the design.**

**Status, 2026-11-30: stage (a) BUILT as `simulate("stress")` (`ENGINEERING_MCP.md` step 6a, `kernel/athena_kernel/stress.py`); the rest set aside.**
Written 2026-11-27 on `claude/busy-dirac-048aac` (commit `21f083a`) and copied here.
The owner left the call to me. Stage (a), `stress`, is the plan's FEA query (its §5
and §9). Stage (b), a server-side `optimize` loop, is dropped: under
`ENGINEERING_MCP.md`'s rule of primitives, not workflow, Claude Code runs that loop
itself by editing `P` and calling `stress`. Stages (c) `topology` and (d) exp4 wait
for a live run that uses `stress`. One change to (a): a point load is answered
NOT MEASURED with the reason, not refused (the owner's standing rule, the harness
informs). The GPL finding (section 2.1, decision 2) stands and is carried into
`ENGINEERING_MCP.md` §10. The original status line follows.

*Proposed, 2026-11-27. Nothing here is built and nothing is approved.*
No code until the owner approves it or says what to change (section 11). It
extends `SIMULATION_MACHINES.md`, which built `mass`, `balance`, `statics`,
`sweep`, `beam` and `buckle` behind the `simulate` tool; read its sections 3, 7 and 12
first. It assumes the one agent's authoring since 2026-11-27: a single FreeCAD
`Part` program per design whose numbers sit in a top-level `P = {...}`
(`program_recipe.py`, `kernel/athena_kernel/program.py`), rewritten with `ast`
and no model.

**Base.** `simulate`, `mechanics.py` and `structural.py` are on the unmerged branch
`claude/agent-sim-tools-d5278e`, not on `main`; `program_recipe.py` and
`program.py` are on `claude/output-quality-research-b92973`, also unmerged. This
branch is the first on top of the first of those. Stage (a) needs only the first;
stage (b) needs both merged (section 10).

## 1. The problem, and the claim

The owner asked about something like Autodesk Fusion's generative design and
design optimization. A person who says "a bracket that carries 5 kg, as light as
you can" gets today a part the agent chose the thickness of by feel, then checked
with a beam formula. The closed forms of `beam` and `buckle` cover a bar of one
section. They say nothing about a gusseted bracket, a boss next to a hole, a
web with a pocket, or where on a part the material is doing no work.

The claim to earn, and it is only worth building if a measurement shows it:

> On a part that carries a load, an agent with a real stress query, a numeric
> optimizer over its own parameters and a picture of where material is needed
> ends with a lighter or stiffer part that still passes an independent scorer,
> compared with the same agent without them.

Order, as agreed in the main session: **(a) `stress`**, then **(b) `optimize`**,
then **(c) `topology` as guidance only**, with **(d) an experiment** to say whether
any of it helps. Each stage is useful and testable without the next, and the
experiment can stop the series after (a) or (b).

## 2. What exists (read from the code on this branch, and probed)

- **`beam`, `buckle`, `read_section`** (`mechanics.py`, `structural.py`): closed
  form, a body's section by slicing the exact solid, E, yield and a tagged
  `source` from the caller. Tests in `test_structural` and `test_kernel_beams`.
  These are the validation targets for `stress`.
- **`simulate(query, args)`** is the one agent door; queries are
  `mechanics.QUERIES`, reached through the existing `measure` request
  (`measure.py` falls through to `mechanics.QUERIES`), so the bridge, the pool and
  `acceptance` need no new protocol. `measure` has a `WALL_SECONDS = 20` limit.
- **Measurements read and never write**: no transaction, fingerprint unchanged,
  and a test compares the fingerprint before and after.
- **Selectors** (`kernel/athena_kernel/pick.py`): faces, edges, bodies by
  geometry, adjacency and the operation that made them, parsed with `ast`, never
  evaluated; a selector that matches nothing is a refusal that names the filter
  that emptied it.
- **`P`** (`program_recipe.params`, `with_params`): the literal numbers a program
  states, set without a model and without running anything. A number outside `P`
  is the agent's to change.
- **`kernel_pool`**: a few kernel processes and `fork(design)`, a copy of a design
  in one of them. Evaluations that rebuild a program belong on a fork, never on the
  design.
- **The kernel FreeCAD has the pieces for FEA** (checked on this machine,
  2026-11-27, `FreeCAD-1.1.4` under `~/Library/Application Support/Athena/kernel/`):
  `Fem` and `femtools` import; `bin/gmsh` is 4.15.0; `bin/ccx` is CalculiX 2.23;
  numpy 1.26.4 and scipy 1.16.3 import in the kernel's Python. `netgen` is not
  there. The host's Python 3.14 has no scipy or numpy requirement
  (`requirements.txt`), so numerical work runs in the kernel, not the host.
- **No strength data is sourced anywhere**: no modulus, yield or density table
  (`SIMULATION_MACHINES.md` 7). `ops.MATERIALS` densities are unsourced.
- **Benchmark sheets**: `shelf-bracket-load` (PETG, 5 kg at 200 mm, tip sinks at
  most 2 mm, stress under half of 40 MPa yield, scored by beam theory over 80
  cross-sections) and `arm-payload` (SG90 arm holding 50 g, joint load at most
  0.15 N·m, collisions, tipping) are on the research branch
  (`benchmark/sheets/`). `benchmark/` must not import from the tools and the tools
  must not import from it.

### 2.1 A licence finding that comes first

`CAD_BACKEND.md` and `SIMULATION_MACHINES.md` (section 2) both say **`ccx` and
`gmsh` are GPL and must not ship**, and `SIMULATION.md` lists them under "avoid,
or run as a separate program". **Nothing enforces that.** `gui/make-release.sh`
copies the whole FreeCAD app into `Contents/Resources/kernel` with `ditto`
(step 4) and strips nothing, and `gui/RELEASE.md` says nothing of GPL. So a
release built today very probably already carries `bin/ccx` and `bin/gmsh` (I
have not built one to look). This is true whatever happens to this note, and it
is the owner's call (decision 2). It is the reason the design below puts the
solver behind **a separate process and a narrow interface** and why the
topology stage uses no GPL code at all.

## 3. What Fusion's generative design does, and what is deliberately not copied

From memory of Autodesk's documentation, not fetched for this note, and with no
numbers in it that anything depends on. A study is set up from: **preserve
geometry** (material that must stay: bolt bosses, mating faces), **obstacle
geometry** (space that must stay empty), **structural constraints** (fixed or
pinned faces) and **loads** (forces, pressures, moments, gravity), a **material**,
an **objective** (minimise mass, or maximise stiffness for a mass target) with a
safety factor, and a **manufacturing method** (unrestricted, additive, 2.5-, 3- or
5-axis milling, die casting). It solves in Autodesk's cloud, spends cloud credits,
and returns **many outcomes** to browse; an outcome is a mesh or T-spline body
that the person converts or remodels into a B-rep.

| Fusion does | Intuition CAD |
|---|---|
| Preserve and obstacle geometry | **Copy**: keep-in from the agent's own features and library-part interfaces, keep-out from `sweep` (section 7). The same idea, drawn from what the design already knows. |
| Loads and constraints on faces | **Copy**: faces picked by `pick.py` selectors, loads in N or MPa, as in `stress`. |
| Objective plus a safety factor | **Copy** as acceptance items measured by the harness; `optimize` minimises a stated mass or volume subject to them. |
| Many outcomes to browse | **Not copied.** One guidance picture and the agent's redraw, checked by number. A gallery of outcomes is a UI and compute cost, and it hands the choice to the person instead of to a measurement. |
| Cloud solve and credits | **Not copied.** Local, in the kernel, with a time limit that says so when it fires. Nothing leaves the machine. |
| Outcome is a mesh or T-spline body | **Never.** The product promise is exact B-rep solids whose `P` a person edits. A voxel or mesh result enters no recipe, no `.athena` file and no export. It is a picture. |
| Milling, casting, additive constraint modelling | **Not copied.** Those are methods for manufacturing the optimized shape; our shape is drawn by the agent from stated rules (minimum wall, overhang, tool access are caller-stated numbers, `design_knowledge`), not carved out by a solver. |
| Its materials library | **Not copied.** See the repo rule below. |

## 4. The principle, and the repo rule

The tools read; they decide nothing. Every answer is a number with its assumptions
in words, and an answer that could not be computed is `NOT MEASURED`, never a
pass (the project's D0 rule). They know no kind of part: a body is a name, a face
is a selection, a load is a vector.

**Every E, Poisson's ratio, yield strength and density is the caller's, with a
tagged source** (`structural.parse_source`: `datasheet`, `brief`, `measured`,
`calculated`, `guess`). Nothing in the repo looks one up, this note adds no table,
and a result built on `guess` says GUESS in its first line and reads `NOT MEASURED`
in acceptance. (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone.) `datasheet` is a claim the harness cannot check; only the sourced
table of `SIMULATION_MACHINES.md` decision 2 would, and it is still not built.

Also repeated here, because it is where generative tools go wrong: **a result
that comes from the solver is not an independent check.** The scorer for the
experiment (section 9) is written separately and shares no code with these tools.

## 5. Stage (a): `stress` — a real linear-static FEA

A query beside `beam` and `buckle`, in `mechanics.py`, reached through
`simulate("stress", {...})` and through the existing `measure` request.

**Inputs.** `body`; `fixed`: one or more face selectors held in all three
translations (`faces(...)`, `pick.py`); `loads`: a list of `{faces, force_n:
[fx, fy, fz]}` (total force spread over the selected faces) or `{faces,
pressure_mpa}` (normal, positive pushes in), optionally `gravity: true`; `E_gpa`,
`poisson`, `yield_mpa`, **each with its tagged source**; `mesh_mm` (default from the
body's size, stated in the answer). **A point load is refused**: a force at a point
has no finite stress, and a number from one would only measure the mesh. `converge:
true` runs the mesh again at half the size and reports how far the answers moved.

**Outputs.** Maximum von Mises stress and **where** (point, and the face it is
nearest); maximum displacement and where; the safety factor against yield; the
reaction force summed over the fixed faces next to the applied load (they must
agree: a cheap check that the setup was what was meant); the mesh size, node and
element count; the solve time; and **warnings**, in every answer: linear elastic,
small displacement, isotropic (a printed part is not: layer direction is weaker,
infill is ignored and the solid is treated as fully dense); a peak at a fixed or
loaded face's edge is reported as such, because stress there depends on the mesh
(a constraint singularity) and is **not** a yield prediction; no contact, no
bolts (a bolt is a fixed face or a load face, said so), no stress concentration
below the mesh size; "mesh not converged" unless `converge` ran. A solve that fails
or exceeds the time limit is `NOT MEASURED` and says why.

**Method.** The kernel runs both tools as **separate processes on files** (not
imported into the kernel): export a copy of the body's shape to a temporary folder,
mesh it with `gmsh` to second-order tetrahedra, find the nodes on each picked face
by distance to that face's own shape (not by face number, which does not survive
meshing), write a CalculiX input, run `ccx`, read the result file, remove the
folder. Written against an interface `solve(mesh, boundary, material) -> fields`
so that a scipy solver (BSD) on a different mesher can replace `ccx` without any
other line changing. This does not use FreeCAD's `Fem` objects, which would put
objects in a document. **It reads and never writes**: work is on a copy of the
shape in a temporary folder; no document, no transaction, no log entry; the test
checks the design's fingerprint before and after, as every measurement does.

**Acceptance.** `structure` gains checks `fem_stress` and `fem_displacement`
(a limit with its source; the item reads `NOT MEASURED` on `guess`, with no solver,
or for a refused setup). (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone.)

**Validation, the bar for the commit.** Against the closed forms the repo already
tests, on the real kernel:

- A cantilever bar (the 10 × 10 × 100 mm steel bar of `SIMULATION.md`, tip load
  100 N, E 200 GPa): tip deflection against `beam`, and root bending stress against
  `σ = M c / I`, away from the root's singularity (read one depth in from the
  fixed face, and that choice is stated). Linear elasticity includes shear and the
  root's Poisson constraint, which beam theory does not, so the comparison is against
  `beam` **plus** its shear term, or the tolerance says it is not: **the tolerance is
  measured on a mesh-refinement series (three sizes) and written in the test as a
  number, with the refinement trend, not chosen to pass.** The expectation is a few
  percent on deflection and 10 % on stress; neither is a result until run.
- A tube (hollow section) against the same form, and a bar in pure tension
  (`σ = F / A`, uniform), which has no singularity to hide behind.
- Reaction equals load; refinement moves a converged quantity less than a
  stated fraction and a singular one (the peak at the root edge) **more**, which the
  test demands to see, since a check that cannot tell them apart is not testing
  anything.

**Broken on purpose, each must make the test fail:** the wrong fixed face (the
tip); a load on the wrong face; units off by 1000 (mm and m, GPa and MPa);
Poisson's ratio of 0.5 (locking), E halved; the load direction flipped (sign check
on deflection); the reaction omitted from the answer.

**Cost.** Unknown until run: a few thousand tet10 elements should solve in
seconds on this machine; the note makes no claim. The limit is the existing
`WALL_SECONDS` unless the measurement shows it is too short, in which case it is
raised for `stress` alone and said.

**Not in the first commit:** several bodies and contact, moments and torques as
loads (a moment is a pair of face loads), thermal and modal, a stress
concentration factor, anisotropy.

## 6. Stage (b): `optimize` — tune `P` against measured limits, no model calls

**What it is.** The agent states which numbers in `P` may move and their bounds, an
objective, and constraints; the harness rebuilds the program at each trial and
measures it. No model is called inside the loop.

```
optimize(vary: {name: [lo, hi]}, minimise: mass | volume | tip_displacement,
         subject_to: [acceptance items], budget: {evals, seconds})
```

- A trial is `program_recipe.with_params(code, values)` run on a `kernel_pool`
  **fork**: the real design is never touched. A program that raises at a trial
  point is an **infeasible point, recorded with its error**, not a crash of the
  search (thin walls make many programs fail, and that is information).
- Constraints are the **existing acceptance items**: `structure`, `mass`, `fit`,
  `motion`, and the new FEA ones; the optimizer calls the same measurement the
  gate does, so what it satisfies is what `done` will check. It adds no new notion
  of correctness.
- Algorithm, deliberately plain: one parameter is a bracketed bisection on the
  constraint (the common case: the thinnest wall that holds the load); several are
  a bounded derivative-free search with a penalty on violations (Nelder-Mead, in
  the kernel's scipy). Evaluations are few (default budget 40) because each is a
  rebuild plus a solve. Trials on forks in parallel are a later step.
- **Answers**: every trial as a row (values, objective, each item's number, or the
  error), the best **feasible** trial and its margin on each item, whether the budget
  or the time ran out, and the program rewritten at the best trial **as a proposal**.
  The agent applies it through the same `with_params` entry the fast path uses; the
  tool never writes the design itself. That keeps "the part changed" and "the part
  was measured" on one path.
- **Says what it cannot see**: a local optimum only, no topology change (a pocket
  that does not exist in the program is never added), a design that looks better
  only inside the model it was measured with. It also reports the **margin left**: a
  result at exactly the limit of one solver is a failure under any other, so it
  stops at a stated safety factor, never at 1.0.

**Where it lives.** The search is a pure module (a trial function in, trials out;
fakes test it with no kernel), driven from the host, calling a fork's `measure`
for each trial. It is a **tool of its own**, not a `simulate` query: it runs a
program many times and holds a pool fork, and `simulate` promises to read one
design. It needs `program.py` and `program_recipe.py` merged.

**Tested** on a program whose answer is known (a bar's thickness for a deflection
limit has a closed form: the search must land within its tolerance of it), on a
program that fails below some wall, on a budget cut, and for "the design is
unchanged". **Broken on purpose:** a constraint ignored, the best returned instead
of the best *feasible*, a failed trial counted as feasible, the real design written.

## 7. Stage (c): `topology` — where material is needed, as guidance only

**What it is.** A SIMP topology optimization on a voxel grid inside a design
space, solving for the density field that minimises compliance for a volume
fraction. **Its output is a picture and numbers for the agent to redraw from; it is
never a solid.** No marching cubes, no STL, no body. The density field is not stored in
a recipe, not saved in `.athena`, not exportable; what survives into the design is
the agent's redraw in its `program`, which is B-rep, parametric and carried by `P`.
That redraw is then **measured by `stress`** against the same loads, which is the
only thing that says the redrawn part works.

**Inputs.**
- *Design space*: a body (or the box around bodies) the agent names.
- *Loads and fixed faces*: the same face selectors and tagged material as `stress`.
- *Keep-in*: material that must stay. Taken from what the design already knows: any
  body the agent names (a boss, a load pad, a rim), a face selection grown by
  `pad_mm`, and a **library part's interface**: the seat face and axis a
  `place_part` mate uses (parts library, sourced), grown to the part's head or
  flange clearance. The agent chooses what to name; the tool invents nothing.
- *Keep-out*: space that must stay empty. For a machine, **`sweep`'s swept
  volume**. That does not exist yet: today `sweep` answers collisions, onsets and
  reach, not the volume a body sweeps. It needs a new output (the union of the
  mover's posed copies, voxelised), a change to `mechanics.sweep` of its own, with
  its own test against a known swept volume (a bar turning through 90° sweeps a
  quarter disc). Plus any body named as an obstacle, with a clearance.
- *Volume fraction*, *minimum feature size* (a density filter radius, mm; the
  agent states it from the repo's minimum wall for the process, a number with a
  source, not a hidden default), grid size (default chosen so that the run fits the
  limit and **stated**), one load case in the first step.

**Method.** Hexahedral elements on the voxel grid, SIMP with penalty 3, a density
filter, optimality-criteria updates, a sparse stiffness assembly in numpy and scipy
in the kernel's Python. **No GPL code**: stage (c) does not use `gmsh` or `ccx`.
Grid sizes in the tens of thousands of elements with several dozen iterations are
the target; whether a direct or an iterative solve is needed, and how long it takes
on this machine, is **a spike before any commit** (section 10, step 0).

**Output (guidance).**
- Three axis-aligned views of the density (mean along each axis) and a set of
  section slices, as images the agent looks at, as it looks at `render`.
- Numbers: the compliance of the optimum against the compliance of the full design
  space (the lower bound on what any redraw can reach), the volume fraction reached,
  the fraction of voxels that are neither solid nor void (a result that is mostly
  grey is not guidance), and, per slice, the connected solid regions as boxes and
  areas, so that "a web 3 mm thick along the line from A to B" can be said in numbers.
- After the agent redraws: a compare step (`stress` on the redraw at the same loads)
  giving the redraw's compliance and mass as a ratio of the optimum's.

**Honest limits, printed in the answer.** Compliance is not stress: a design with
the lowest compliance can have a stress peak at a sharp corner the voxel grid
cannot see, so the redraw is checked by `stress` and nothing here is a safety
statement. Staircased boundaries and grey density; the result depends on the grid
and the filter radius; linear, one material, one load case, isotropic; a printed
part's layers are ignored.

**Tests.** A cantilever or a short-beam (MBB) problem has a published
optimum shape and compliance; the compliance of the **uniform** design is checked
against `stress` or the closed form on the same loads; a keep-out region must come
back empty and a keep-in solid in every iteration; symmetry in, symmetry out. **Broken on
purpose:** the keep-out ignored; no filter (checkerboards, which the test counts);
a stiffness penalty of 1 (no solid/void separation); the load on the wrong face.

## 8. What is deliberately not built

A solid from the density field, in any form (mesh, voxel, T-spline, a fitted
B-spline); manufacturing-constrained solves (milling and casting directions, the
overhang fills of additive); a gallery of outcomes; a cloud service; stress-
constrained topology; multi-material, anisotropic or lattice-filled results;
dynamic and thermal studies; **a materials table** (the owner's decision 2 of
`SIMULATION_MACHINES.md` stands unresolved).

## 9. Stage (d): how to know whether it helps — exp4

Same shape as exp3 (`research/`): fixed briefs, a fixed scorer that does not share
code with the tools, arms that differ in one thing.

- **Briefs**: `shelf-bracket-load` (a stiffness and stress brief, mass is free) and
  `arm-payload` (joint torque, collisions, tipping, mass). Both exist as sheets.
- **Arms**, each the one agent with program authoring and the `simulate` machine
  tools of `SIMULATION_MACHINES.md`:
  `T0` as is; `T1` plus `stress`; `T2` plus `stress` and `optimize`; `T3` plus
  `stress`, `optimize` and `topology` (only if stage (c) was built). The brief
  says "as light as you can" in every arm (so lightness is asked for, not
  rewarded afterwards).
- **Model and repeats**: one model, fixed; **5 runs per arm per brief** unless the
  owner asks for more (40 runs for four arms and two briefs). That is enough to see
  a large effect and not enough to prove a small one, and the report says so.
- **Scorer**: the sheets' own items, **plus an FEA check written for the scorer
  from scratch** (its own mesh and solve, under `benchmark/`, validated on the same
  closed forms and importing nothing from `mechanics.py`), because the sheet's
  stress and deflection are beam theory and an agent that optimized against FEA
  could be graded by a different method than it was tuned on, which is the point of an
  independent score but also the way an agent that exploits one solver's quirks gets
  caught. A part that passes `stress` and fails the scorer's FEA is a finding, not
  noise.
- **Primary measure, stated before any run**: the fraction of the load-bearing
  items passed by the final design, and **mass among the runs that pass all of them**.
  **Secondary**: tokens and cost, wall-clock, whether the tool was called at all (the
  most likely way an arm differs from its label), number of redraws after a `topology`
  picture, margin to the limit under the scorer's own FEA.
- **Reading**: a stage earns its place if the pass fraction is no lower and the
  passing mass is lower, at a cost the owner finds acceptable. If `T1` does not beat
  `T0`, `optimize` and `topology` stop there. Five runs a cell is descriptive, not a
  test.
- **Cost and timing**: **not before exp3 finishes**, and not with the owner's usage
  limit shared; runs are the owner's to start. This note starts none. The runner
  would reuse `benchmark/research/b123d_runner.py`'s shape.

## 10. Order, tests, how each is broken

A design note first (this), then one commit per piece, each with a test on the real
kernel (`tests/_kernel_harness.py`; `SKIP` and pass with no kernel) and a pure test
with no kernel, each module ending `raise SystemExit(report(min_checks=N))`; the
`CLAUDE.md` Layout line is edited in the same commit; every check broken on
purpose and the failure seen; `python -m ruff check . --select F,E9`; the suite
under `caffeinate -is`; "not verified" in the message.

| # | Piece | Known answers it is tested against | Needs |
|---|---|---|---|
| 0 | spike, not committed: `ccx`+`gmsh` on a copy of a shape; a 40k-element SIMP solve time | numbers for this note's cost lines | nothing |
| 1 | `stress` (section 5), its acceptance checks | cantilever, tube, tension; refinement series | `simulate` branch |
| 2 | `optimize` | bar thickness for a deflection limit; failing region; budget | 1; `program` branch merged |
| 3 | `sweep` swept-volume output | a bar turned 90° | `simulate` branch |
| 4 | `topology` | MBB or cantilever optimum; keep-in and keep-out held | 1, 3 |
| 5 | exp4 runner, scorer FEA, the briefs' "light as you can" wording | scorer on hand-made good and broken brackets | 1 to 4, owner start |

## 11. Decisions needed from the owner

1. **Approve this note**, or say what to change. No build until then.
2. **GPL.** `ccx` and `gmsh` are GPL; the notes say they must not ship and
   `make-release.sh` ships them anyway (section 2.1). Choices: (i) run them only as
   separate programs, ship them with GPL notices and an offer of their source, after
   a legal reading as `CAD_BACKEND.md` 2b did; (ii) strip them from the release and
   have `stress` read `NOT MEASURED` there; (iii) use a different mesher and a
   scipy solver (more code, a less tested solver). **My recommendation:** build
   `stress` against the separate-process interface now, so (i), (ii) and (iii) all
   stay open; decide at the release audit `CAD_BACKEND.md` already requires; and
   either way fix the release script and `RELEASE.md` so the answer is deliberate.
3. **Materials.** Still the caller's, tagged. A sourced table is its own piece of
   work (`SIMULATION_MACHINES.md` decision 2); this series does not need it, but
   an agent that has to supply E and yield from its own memory will say `guess`
   and its FEA items will read `NOT MEASURED`, which limits what exp4 can show.
4. **Tool names.** `stress` as a `simulate` query (recommended: it reads one design
   like the others); `optimize` and `topology` as tools of their own (they run
   a program many times, or a long solve, and hold a fork).
5. **Merge order.** The two unmerged branches this depends on. Stage (a) on the
   `simulate` branch only; (b) after `program` lands.
6. **exp4.** The runs and the model, after exp3. A scorer FEA written from scratch
   is a real piece of work; is it wanted, or is beam theory enough?
7. **`topology` at all.** After (a) and (b) are measured, with the cost numbers of
   the spike: go, or stop at (b).

## 12. What would show this is wrong

- `T1` scores the same as `T0`: the agent already got these parts right with
  closed forms, or does not call the tool.
- The agent tunes to the tool and fails the scorer's own FEA: the tools reward a
  solver's quirks. Mitigation: stop at a stated safety factor, report the margin,
  and let the scorer be a different solver.
- `topology` pictures are ignored or mis-read, and the redraw is worse than the
  agent's own: guidance an agent cannot use is decoration. Counting redraws and
  comparing the redraw's `stress` numbers to the optimum's tests it.
- A constraint-singularity peak is read as a yield failure and the agent adds
  material that does nothing; the warning and the `converge` option are the guard.

## 13. Not verified

- **Nothing in this note has been run** apart from the existence of `Fem`,
  `femtools`, `gmsh` 4.15.0, `ccx` 2.23, numpy 1.26.4 and scipy 1.16.3 in the
  kernel, and the reading of the release script and the two notes.
- That `gmsh` and `ccx` run from the kernel's process the way this note says, how
  long they take, and that nodes on a picked face can be found by distance on a
  curved face.
- That a SIMP solve at tens of thousands of elements fits any time limit.
- Fusion's description is from memory; no page was fetched.
- No live run with any of it; whether an agent uses the tools is the open
  question of section 12.
