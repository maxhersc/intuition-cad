# A simulator that tests machines in motion (design note, 2026-12-04)

The owner, 2026-12-04:

- "How good is the sim? It needs to be amazing: movement, input and output force, driving motors, aerodynamics, gravity, stress tests."

**Nothing below is built until the owner says yes.** This note says:
- what the simulation does today and where it stops;
- what each missing piece would take, and whether it is worth it;
- the order to build it in;
- how each piece is proved before anyone trusts it.

## 1. Where it stands today

Everything today is **static or kinematic**: it reads exact geometry at one pose, or at many poses one after another, and never runs time forward.

| Area | Built | Where |
|---|---|---|
| Movement | Joints turned or slid through their limits. No surface moves more than 1 mm between samples. A collision's onset is bisected to 0.05° or 0.05 mm. Gear links turn meshed gears together by ratio. | `mechanics.sweep`, `contact.py`, `assembly.pose_state` |
| Gravity | Mass and centre of mass from the exact solid; balance over the support polygon. | `mechanics.mass`, `balance` |
| Joint loads | The torque each joint must hold against gravity, a payload and a force, at ONE pose, plus what its shaft or bearing carries. | `mechanics.statics`, `structural.joint_carried` |
| Strength | Linear-static FEM on one body (gmsh + CalculiX, tet10, within about 1 % of textbook cases), and closed-form beams and buckling. | `fem.py`, `stress.py`, `structural.py` |
| Printing | The print check (layer-by-layer slice). | `print_check.py` |
| Holding together | Whether it holds together and whether it can be taken apart. | `held.py` |
| Electrical | Rail currents and battery run time from stated loads. | `electrical.py` |

**Where it stops:**
- **No time.** Nothing has velocity, acceleration or inertia.
- **No motor model.** A servo is a torque rating typed in by the caller.
- **No force through a gear train.** Links carry motion only, and the benchmark's torque check assumes direct drive.
- **No closed linkages.** A pose needs a tree of parts.
- **No aerodynamics** of any kind.
- **FEM on one body only.** No contact, no bolts, no vibration modes, no fatigue, and a print is treated as equally strong in every direction.
- **No live agent run has used most of what is built.**

## 2. The rules this keeps

These come from the owner's standing decisions (the memory notes: harness informs, no narrow rules, test and adjust):

1. **Every physical number is the caller's, with a tagged source.** That covers a motor's stall torque, a gear's efficiency, a prop's thrust table, an interlayer strength and a drag coefficient. The tags are `datasheet | brief | measured | calculated | guess`. Nothing is looked up from a table in the code. A number with no source is kept and tagged `guess`.
2. **The harness informs and never refuses.**
   - A result leaning on a guess is reported with the guess named.
   - An acceptance item it decides reads NOT MEASURED, never passed.
   - A figure that is only a bound can fail an item and never pass one.
3. **Read-only.** A simulation never changes the design: no document, transaction or history step, which is what `mechanics.py` and `stress.py` already promise.
4. **A GPL program is run only as a separate program on files** (CalculiX, gmsh, and OpenFOAM if ever used). A library linked in must have a permissive licence.
5. **No piece is trusted until it matches a case with a known answer** (section 8). The tolerances in its tests are the measured series, not chosen.
6. **No object-specific recipe.** The simulator measures; the model decides what to change. The `study` tool (`TEST_AND_ADJUST.md`) already sweeps a parameter of `P`, so any new query becomes something a design can be tuned against for free.

## 3. Dynamics over time: a multibody engine

### 3.1 Which engine

| Engine | Licence | Install | Closed loops | Notes |
|---|---|---|---|---|
| **MuJoCo** | Apache-2.0 | pip wheel; `pip index` lists 4.1.0 for this Mac's Python 3.14 / arm64 (not installed, not tried) | equality constraints (`connect`, `weld`, `joint` coupling with a polynomial, which is a gear ratio) | Fast and stable at contact. Actuators with a gear ratio and force limits. Exact inertia can be given per body. Collision uses CONVEX hulls of meshes. |
| Project Chrono | BSD-3 | conda; heavy | yes | Richer: gears, belts, FEA in the same engine. Much harder to bundle. |
| PyBullet | zlib | pip | limited | Little maintained; weaker constraints. |
| Drake | BSD-3 | heavy | yes | Excellent and rigorous; large and slow to bundle. |

**Recommendation: MuJoCo.**
- It is permissive, so it can live in the app's Python.
- One wheel, no compiler.
- It already has the three things a machine needs: gear-coupled joints, actuators with limits, and closed loops.

**It runs in a process of its own**, started by the harness like gmsh and CalculiX. It is not run inside the kernel, so a crash or a long run never touches the design.

### 3.2 From a design to a model (the export)

A new read-only kernel request, `dynamics_export`, writes one folder per design state, kept by a hash of every body's BREP and the joint records (as `contact.cached` and `measure._WALLS` keep theirs).

- **Each part is one rigid body.** Its mass, centre of mass and inertia tensor are read from the EXACT solid: the kernel's `Shape.MatrixOfInertia` and `CenterOfMass`, times density. They are never estimated from a mesh.
  - A body with no mass (a bought part with nothing stated) makes the model INCOMPLETE, exactly as `mass` does today.
  - The test: the exported mass and centre agree with `simulate("mass")` to 1e-9.
- **Joints come from `joint_records`:**
  - revolute → `hinge`;
  - slider → `slide`;
  - cylindrical → a hinge and a slide;
  - ball → `ball`;
  - rigid → the bodies merged.
  - Limits are carried. A positive value keeps the kernel's definition (right-handed about the axis as stated).
- **Gear links** (`link(name, driver, driven, ratio)`) become a joint-equality coupling, NOT colliding gear teeth.
  - Rigid-body contact between printed involute teeth is noisy and says nothing true about a real mesh.
  - The coupling carries torque exactly, at the ratio, with an efficiency (section 4.2).
  - Whether the teeth really mesh stays the sweep's job, as today.
- **Collision shapes:**
  - convex hulls of each body's mesh;
  - for a concave body (a housing, a cradle), a convex decomposition (CoACD, MIT licence);
  - pairs that are jointed, or that are swept clear today, are excluded from contact by default.
  - The answer says which pairs can touch and how each was shaped. A contact found on a hull that is bigger than the part is checked against the exact solids with `contact.py` before it is reported as a collision.
- **The table** is the plane z = 0 with a friction coefficient the caller states. It is unchanged from `held`.

### 3.3 Closed linkages

The kernel's pose needs a tree of parts, so a four-bar linkage, a parallel gripper or a delta arm cannot be posed today.
- The joint that closes the loop would be recorded as a LOOP joint.
- The kernel keeps posing the tree without it.
- The dynamics model adds it as an equality `connect`.
- The kinematic sweep of such a design stays honest by saying it ignored the loop. Sweeping the loop correctly needs the dynamics model to solve the loop's positions (MuJoCo's constraint solver does this at rest), so it comes after 3.2.

### 3.4 What a run is

`simulate("motion", {...})`:

| Input | Meaning |
|---|---|
| `drive` | per joint, a target (a position profile, a hold, or a stated torque) |
| `payload` | `{body, mass_g, at}` |
| `duration_s` | how long to run |
| `dt_s` | the time step; default chosen from the stiffest joint, and said |
| `friction` | per joint, stated and sourced, else 0 and said |
| `table_friction` | as above |

| Output | What it is |
|---|---|
| Positions and speeds | each joint's, against time (summarised, and the full series written under `build/`) |
| Joint loads | each joint's torque or force against time, with its peak and the time of the peak |
| Reaction forces | at every joint and at the table |
| Tip | the end-effector's speed and the force it can apply |
| Tipping | whether the base lifts off the table at any time, and when |
| Collisions | every contact between parts that should not touch, with the time |
| Energy | the energy balance (a check on the step size: a drift over 1 % says the step was too coarse, and the answer says so) |

A run cut by its time limit is `ok: null`, never clear, as `sweep` is.

## 4. Motors, transmissions, and force in and out

### 4.1 Motor and servo models

**A DC motor** is the standard linear model:
- torque = Kt × current;
- voltage = R × current + Ke × speed;
- inductance is ignored, and the answer says so.

All of it is stated from a datasheet's stall torque, stall current, no-load speed and voltage, each with its source. From those four numbers the model gives Kt, Ke and R.

**A hobby servo** (SG90 and the like) is that motor behind a gearbox and a position loop.
- Datasheets give stall torque and speed (seconds per 60°) at a voltage. The straight torque-speed line follows from those two.
- The position loop's gains are published nowhere. They are a `guess` unless the caller states them.
- **Any answer about tracking, overshoot or settling time therefore reads as resting on a guess.**
- An answer about **whether it can hold or lift the load at all** (does demanded torque exceed stall torque, anywhere along the motion) does not depend on the gains. That is the question that matters most, and it is reported as measured.

A motor is a `bought` body (`PART_KINDS.md`), so its numbers live on its record in `electrical.json` (`components.<id>.ratings`), which already carries sourced ratings. Nothing new is stored in the design.

### 4.2 Transmissions

A gear link already states a ratio. It gains an optional `efficiency` with a source. Torque out = efficiency × ratio × torque in.
- `statics` uses it as well, which fixes the benchmark's direct-drive assumption (`BENCHMARK_SPECS.md`): a servo behind a 3:1 reduction is judged at its own shaft, not at the joint.
- Belts and leadscrews are a ratio and an efficiency too: a leadscrew turns rotation into travel (lead in mm per turn).

### 4.3 Force in, force out

From the run:
- **Into each motor:** torque, speed, current and power against time.
- **Out of the machine:** the force the tip can push with at each pose. This comes from the motors' stall torques through the Jacobian, a static calculation that needs no time step and is valid for any tree.
- **Into the electrical record:** each motor's average and peak current over the run. These become a measured duty for `power`, so a rail's margin and the battery's run time come from the motion, not from a typed duty.

### 4.4 Loads become stress cases

The step that ties dynamics to strength:
1. The peak reaction at each joint over a motion is a load case.
2. `simulate("stress")` takes it on the part that carries it: the forces at that joint's faces, with gravity and inertia, at the worst instant.
3. Stress is then checked at the worst moment of the real motion, not at a pose somebody guessed.

## 5. Aerodynamics

Honest tiers, cheapest first. Only the first two are recommended.

| Tier | What | Trust | Cost |
|---|---|---|---|
| A | **Propeller thrust and torque from a sourced static thrust table** (thrust and current against throttle or RPM, as motor makers publish for a motor and prop pair). Gives thrust-to-weight, hover throttle and hover current (into `electrical` for flight time), and the arm's load at full thrust (a stress case, 4.4). | High: it is the maker's measurement | Small |
| B | **Body drag** as ½ ρ v² Cd A. A, the projected area along the flow, is MEASURED from the solid (the silhouette area from the kernel). Cd is the caller's, sourced. | Exactly as good as the Cd | Small |
| C | Momentum or blade-element theory for a prop with no table. Momentum theory gives an ideal hover power. Blade-element theory needs the airfoil's lift and drag data, which is not in the repo. | Low without sourced airfoil data; momentum theory is a bound only | Medium |
| D | CFD (OpenFOAM, GPL, separate program; snappyHexMesh meshing). | Needs validation per class of shape | Large: minutes to hours a case, a big bundle |

**Recommendation: A and B now; C as a stated bound only; D not built.**
- MuJoCo has a simple fluid model (drag from an equivalent ellipsoid). It is useful for damping a falling part, and is not offered as an aerodynamic answer.
- A quad frame's real questions are mostly answered without airflow:
  - Does it lift its weight with margin (tier A)?
  - Does an arm survive full thrust (A plus FEM)?
  - Does the frame resonate at the motors' running speed (the modal analysis, 6.1)?

## 6. Strength beyond one body

CalculiX already has each of these procedures, so most are input decks plus reading results, inside the existing `fem.py` boundary.

| Piece | CalculiX | Worth | Cost |
|---|---|---|---|
| **Natural frequencies and mode shapes** | `*FREQUENCY` | High: a frame resonating at motor RPM, a wobbling arm | Small |
| **Linear buckling** | `*BUCKLE` | Medium: thin walls and struts under compression; replaces the closed form for real shapes | Small |
| **Several bodies, bonded** | `*TIE` | High: an assembly glued or printed together is analysed as one structure | Medium |
| **Several bodies in contact** | `*CONTACT PAIR` | High for brackets and clamps. Nonlinear, slower, and convergence is not guaranteed (a failure is NOT MEASURED, saying so) | Large |
| **Bolted joints** | preloaded beam elements or a tie under the head | Medium | Medium |
| **Printed parts are anisotropic** | `*ELASTIC, TYPE=ENGINEERING CONSTANTS` in the print frame. Strength is reported apart for stress across layers versus along them, against an interlayer strength the caller states with a source. | High: a print fails between layers first | Medium |
| **Fatigue** | none needed: stress cycles from the motion (4.4) against an S-N curve the caller states | Low until sourced S-N data exists for printed plastics | Medium |
| Thermal | `*HEAT TRANSFER` | Low for now | Medium |

The rules of `stress.py` stay:
- a peak at a fixed face is a singularity, not a prediction;
- every modulus and strength has a source;
- a guessed Poisson's ratio does not void the result.

## 7. How the agent reaches it

- **New queries of the existing `simulate(query, args)`:**
  - `motion` (3.4);
  - `drive` (motors and the tip's force, 4.1 and 4.3, static, no time);
  - `modal`, `buckling`;
  - `stress` extended with `bodies` and `anisotropic`;
  - `thrust` (5 A);
  - `drag` (5 B).

  There is no new tool, so the MCP server, the agent tree and the app's agent get them the day they exist. Each answer puts its summary and assumptions first, as `one_agent.simulate_text` does.
- **New acceptance kinds**, re-measured at `check` and `done` with the item's own arguments:

  | kind | passes when | with |
  |---|---|---|
  | `motor_margin` | peak demanded torque ≤ stall torque × a stated fraction, over a stated motion | a source |
  | `moves_to` | each joint reaches its target within a time and a tolerance | |
  | `no_tip_moving` | the base never leaves the table during the motion | |
  | `min_frequency` | the lowest natural frequency ≥ a stated value, for a frame clear of motor RPM | |
  | `thrust_to_weight` | at least a stated ratio | sourced table |
  | `fem_stress` | extended to a `load_case` from a motion | |

  A guessed number, a cut-short run or an incomplete mass reads NOT MEASURED. One that is only a bound can fail and not pass. (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone.)
- **`study`** gets each query for free, so "find the lightest arm whose motors keep a 30 % margin over this motion" is a loop the model runs, not a recipe written here.
- The descriptions say what is measured and what is assumed, and name no way to build anything.

## 8. How each piece is proved

Each must match before it is trusted. The tests run the real engine and SKIP without it, as the kernel tests do.

| Piece | Known answer |
|---|---|
| Export | Mass, centre and inertia equal `mass` and a hand-worked box and cylinder. |
| Pendulum | Small-angle period 2π√(L/g); the large-angle period from the elliptic integral; energy drift under 0.1 % over 100 periods at the chosen step. |
| Double pendulum | Energy conserved; a chaotic trajectory is NOT compared point by point (stated). |
| Gear coupling | Reflected inertia = r² × J; output torque = η × r × input; a 9:1 train turns nine to one. |
| Motor | Step response matches the first-order solution, time constant J·R / (Kt·Ke); a held load equal to stall torque is the limit. |
| Servo lift | The robot-arm fixture's hand-worked shoulder torque (0.121 N·m with 75 g) is reproduced at rest by the dynamics model, and agrees with `statics`. |
| Tipping while moving | A block on a cart under a known acceleration tips at a/g = half-width / height. |
| Closed loop | A four-bar's output angle against its input matches the analytic position equation. |
| Tip force | The Jacobian force of a two-link arm, worked by hand. |
| Modal | A cantilever's first bending frequency (1.875²)·√(EI / (ρAL⁴)) / 2π; a free-free beam's. |
| Buckling | Euler's load for a pinned column, against `structural.buckle`. |
| Bonded bodies | Two tied halves of a bar give the same answer as the whole bar. |
| Contact | A Hertz contact of a sphere on a flat, peak pressure within the measured series. |
| Anisotropy | A bar in tension along and across layers returns each stated modulus. |
| Thrust | The hover throttle read back from a stated table; momentum theory's ideal power for a stated disc. |
| Drag | ½ ρ v² Cd A with the silhouette area of a box and a cylinder. |

## 9. Order of work

Each step is its own small commits with tests and a "not verified" list. Earlier steps never wait on later ones.

1. **Quick wins inside what exists:**
   - gear and belt efficiency in `statics` (4.2);
   - `modal` and `buckling` with CalculiX (6);
   - `drag` (5 B).

   No new dependency.
2. **The export and a passive dynamics run** (3.2, 3.4 without motors): MuJoCo in its own process; the pendulum, gear and tipping cases.
3. **Motors and servos** (4.1, 4.3): `drive` and `motion` with actuators; the current fed to `electrical`.
4. **Loads into stress** (4.4).
5. **Thrust** (5 A).
6. **Several bodies in FEM:** bonded first, then contact, then anisotropy (6).
7. **Closed loops** (3.3).
8. **Acceptance kinds and descriptions** (7), as each query lands; the prompt texts pinned by `test_contracts` and the MCP description tests.
9. **Benchmark briefs that need it**, written as specifications (`BENCHMARK_SPECS.md`): an arm that moves a payload from one point to another in a stated time with its servos, and a quad frame with a stated thrust table, thrust-to-weight and a lowest frequency clear of the motors.
   - The scorer must measure these with code of its own (it imports nothing of Intuition CAD's).
   - A second dynamics implementation in the scorer is real work. Running MuJoCo from the scorer on its own export is the likely answer, and an owner's decision (question 4).

Fatigue (6), thermal (6), blade-element theory (5 C) and CFD (5 D) are not in this order. Each waits on sourced data or a real need.

## 10. Costs and risks

- **Bundle:** the MuJoCo wheel (tens of MB) and CoACD go into the release's Python (`tools/stage_bundle.py`, `gui/make-release.sh`). Neither has been run in the bundle.
- **Time:** a 2 s arm motion at a 1 ms step is milliseconds of engine time. The export (inertia from exact solids, hulls, decomposition) is the cost, and is kept by hash.
- **Convex hulls overstate a concave part.** Hence the decomposition and the exact re-check (3.2). A collision seen only on a hull is not reported as a collision.
- **Contact in FEM may not converge.** That reads NOT MEASURED, never as passed.
- **Servo gains are unknowable,** so tracking answers will mostly read as resting on a guess; only the holding and lifting answers are firm.
- **Gear teeth are never simulated in contact;** whether they mesh stays the sweep's.

## 11. Questions for the owner

1. **MuJoCo as a dependency** (Apache-2.0, in the app's Python, run in its own process): yes?
2. **Servo position-loop gains:** report tracking at all, clearly labelled as resting on guessed gains, or only report whether it can hold and lift?
3. **Aerodynamics scope:** tiers A and B only (sourced thrust tables, stated Cd), with CFD not built — agreed?
4. **The benchmark's own dynamics:** may the scorer run MuJoCo on an export it makes itself from the STEP and `joints.json` (independent code, same engine)?
5. **Interlayer strength and S-N data for printed plastics:** the caller states them with a source, as every other number. Is a starter set from datasheets wanted in a project's `project.toml`, or nothing in the repo?
6. **Order:** start at step 1 (no new dependency), or go straight to the dynamics core (step 2)?

## Not verified

- That MuJoCo installs and runs on this Mac's Python 3.14 (only `pip index` was read), or in the release bundle.
- Any number in section 8 against this code: none of it exists yet.
- That a model given these tools uses them, or that designs get better (as for every tool before it, only runs show that).
- CalculiX's `*FREQUENCY`, `*BUCKLE`, `*TIE` and `*CONTACT PAIR` with the bundled ccx 2.23: known procedures, not tried here.
