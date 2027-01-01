# Cooling: time, radiation, joints, air and liquids (2026-12-24)

What was built, all local and with nothing new to install (numpy and scipy come with the CAD kernel):
- `thermal` takes time, radiation, joints that resist, air or coolant that warms as it passes, conductivity by direction, temperature or infill;
- `stress`'s `thermal` takes radiation, streams, and a material that softens when hot;
- `simulate("cooling", ...)`: film coefficient, pressure and best size of a heat sink or cold plate, from published correlations;
- `simulate("flow", ...)`: air or coolant round the design's own bodies in three dimensions, with their heat (CFD);
- `topology` with `heat_w` in place of `force_n`: the shape that carries heat best;
- acceptance kinds `thermal_max` (the new inputs too) and `flow_max`.

The plain steady problem and its validation are in [thermal.md](thermal.md).

## Which one to use

| Question | Query |
|---|---|
| What h does this heat sink get, and which fin spacing suits this fan? | `cooling` with `curve` and `vary` |
| How hot is the drawn part, given h? | `thermal` with that `convection` or `streams` |
| How hot after 30 s at full load? | `thermal` with `transient` |
| Where does the air go, and what does the second chip breathe? | `flow` |
| What shape should the metal be? | `topology` with `heat_w` |

A server: `cooling` to size the sinks on the fan's curve; `flow` for the chassis, each fin bank a `resistances` box with the pressure `cooling` gave; `flow` or `thermal` on one sink for its hot spot; `thermal` with `transient` for the load's steps.

## `thermal`, what is new

| Input | Meaning |
|---|---|
| `k_w_mk` | a number, `[kx, ky, kz]` along the world's axes, or `{table: [[°C, k], ...]}` |
| `radiation` | `[{faces, emissivity, emissivity_source, ambient_c}]`: to surroundings at one temperature |
| `contacts` | `[{bodies: [a, b], r_m2k_w}]`, or a paste's `k_w_mk` and `thickness_mm` |
| `streams` | `[{faces, h_w_m2k, inlet_c, flow_m3_h, fluid, direction}]`: warms slice by slice along `direction` |
| `infill` | `{percent, wall_mm}`: a printed body's core conducts less |
| `transient` | `{duration_s, step_s, start_c, heat_schedule, repeat_s, limit_c}`, with `density_g_cm3` and `cp_j_kgk` |

Any of these (and a `k_w_mk` that is not one number) is solved by `heat_solver.py` on the same gmsh mesh in place of CalculiX. The two agree to 0.001 °C on a problem both can solve. Time is stepped by a second-order implicit method; `converge` halves the step with the mesh. Over time, the temperatures in the answer are those at the moment of the peak, and `transient.bodies` gives each body's own peak and history.

To run any of these with motion, a controller or each other over time, see [coupled.md](coupled.md). For it `flow` also takes `pose` {joint: value} and `exchange`, and answers each body's `force_n` and what the air turns each joint with.

## `stress`: softening

`thermal.softening` is `[[°C, share of E, share of yield], ...]`, or per body in `thermal.materials`. The safety factor is then the least of any place's own yield over its own stress, and `weakest_when_hot` says where. No creep, no yielding.

## `cooling`

Shapes `fins`, `fins_natural`, `channels`, `plate`, `plate_natural`. Give `flow_m3_h`, or the fan's or pump's `curve` with the rest of the path's `system` resistance. `vary` tries every combination of the sizes given.

**With a stated flow the tightest fins always win**, because nothing makes them pay for their pressure: the answer warns of it. Size fins on a `curve`.

Correlations: Teertstra et al. 1999 (forced fins), Muzychka and Culham (pressure), Bar-Cohen and Rohsenow 1984 (upright fins), Shah and London, Petukhov and Gnielinski (channels), Churchill and Chu (upright plate). Each is good to about 10 to 25 % on the shapes it was fitted to. A case outside a correlation's range is said.

## `flow`

Steady incompressible flow on box cells (`voxel_flow.py`): a staggered grid, implicit steps to a steady state, a pressure projection, van Leer limited convection, the LVEL wall-distance model where a passage's Reynolds number passes 2300, Boussinesq buoyancy, and heat solved through the fluid and the bodies together. Where wakes never stand still, the figures are of the flow's mean and the answer says so.

- A side of the domain nobody names is an insulated wall.
- Each body's volume in cells is compared with its own. One lost between cells, or more than 15 % off, is warned of.
- Fluid in passages under four cells wide is warned of. For fins, solve one pitch between two `symmetry` sides.
- Not settled, heat that does not balance, or flow lost: said first, and `flow_max` reads NOT MEASURED.
- `converge` solves a grid with cells 1.4 times larger first and gives the change. It is on when `detail` is given (not with `exchange`), unless the call says `false`.
- **The caller's limits.** `time_limit_s` (90 by default, any), `max_cells` (200,000 by default) and `max_iterations`. Above 200,000 cells the run goes on while the computer's free memory holds it (about 4.5 kB a cell), and `cost` says what to expect.

### `detail`: which parts need an accurate answer

`detail [{body | box | faces, cell_mm | level, wake, why}]`: small cells where they are asked for, growing by at most a fifth from one to the next elsewhere, where `cell_mm` of the call holds.

| Field | Meaning |
|---|---|
| `body`, `box` or `faces` | a body's name, `[[x, y, z], [x, y, z]]`, or a selector (`wing:faces(at="min x")`; with one body its name may be left out) |
| `cell_mm` | a number or `[x, y, z]` |
| `level` | `coarse`, `normal` or `fine`: 10, 20 or 40 cells across the middle one of the part's three sizes (a wing's chord), up to 4 times longer along its length |
| `wake` | `true`: the space between this part and the bodies up the flow from it gets cells at most twice this part's; or a number, mm |
| `why` | for the reader |

It says WHERE and HOW FINE, not how a solver does it: another flow engine can take the same rows. `layers` (cells along a wall) is accepted and answered with a warning, since box cells have none.

`convergence.bodies` then has a row for every body, asked for or not: its force and temperature rise on the coarser grid, `force_good_to_n` along each axis, `good_to` as a share, a `verdict` (`good` to 5 %, `rough` to 25 %, `not to be used`) and the same in words. The error is taken as 3.1 times the change between the two grids (Roache's grid convergence index for two grids). Where wakes swing, what the body's mean force still moved by (`force_still_moving_n`) is added. What two grids cannot show is said beside it. **A body with more than 5 % of its skin slanted or round is never called good**: both grids make a staircase of it.

A fine part in a rough one's wake is said to be: the settled flow is followed backward from round the part, and `air_came_past` is the share that passed close to each rougher body. The warning gives the `box` that would refine the way between.

The lines between the cells run right through the domain, so a small part's fine cells are also paid for beside it. For a car-sized box with one fine wing: 193,000 cells, against 7,000,000 even ones and 49,000 for the best that cells refined only locally could do; with two fine wheels as well 586,000 against 84,000. Local blocks would so save 4 to 7 times and are not built.

### `moving`: roads, belts, wheels

`moving [{side | body | faces, velocity_m_s | rpm + axis + at}]`: a wall that runs along itself. `at` is a point on the axis (a body's centre of mass when left out), and `rpm` turns by the right-hand rule. For a body, the answer's `moving` has the fluid's torque about the axis and the power it takes to keep it going (`drive_w`); for a side or picked faces, only what was asked.

**A part that is not round about its axis is only roughly right**, and is said to be: it stands still with its surface running along itself, so what spokes, teeth or blades push is not in the answer. Roundness is measured by turning the solid and comparing.

### What it takes

A block in a stream, no heat, three threads, on a 16 GB Apple-silicon Mac, 2026-12-24. The solver before is the one without `detail`; both ran in turn and give the same flow. Quickest to slowest of the runs, some with the machine quiet and some with other work on it; memory is the most seen (30 to 100 steps; a long run keeps up to 1 kB a cell more).

| Cells | A step before | A step now | Memory before | Memory now |
|---|---|---|---|---|
| 27,648 | 0.024 to 0.059 s | 0.015 to 0.038 s | 202 MB | 168 MB |
| 65,536 | 0.072 to 0.163 s | 0.031 to 0.088 s | 352 MB | 264 MB |
| 194,672 | 0.22 to 0.63 s | 0.09 to 0.25 s | 912 MB | 578 MB |
| 432,000 | 1.8 to 3.2 s | 0.30 to 0.55 s | 1.5 GB | 0.95 GB |
| 810,448 | | 0.66 to 0.86 s | | 1.9 GB |
| 1,024,000 | | 0.81 s | | 2.2 GB |

A flow that settles takes some 200 to 1,000 steps; one whose wakes swing takes the most. A car-like trial (a box, two turning wheels, a moving road and one wing of `normal` detail 3 cells thick: 188,000 cells) had not settled after 12 minutes and 1,700 steps, and its answer called no part's force better than 50 %; the same at 32,000 cells settled in 1,400 steps and 111 s, both grids together, with the box's force said to be good to 21 % and the thin wing's and the wheels' not to be used. Heat is solved once at the end, past `time_limit_s`: 40 s at 195,000 cells (0.87 GB), 130 s at 432,000 (1.4 GB).

**The heat solve** is preconditioned by the multigrid the pressure uses (2026-12-31), with incomplete LU factors, the old way, only if that does not settle. Whole runs cut at a set number of steps, before and after, one run each on a shared 4-core Linux machine: 30,450 cells 12.4 to 6.3 s, 107,008 cells 40 to 13–16 s, 195,858 cells 70 to 17–24 s, and 30,450 cells with buoyancy 36 to 13 s. Temperatures moved by at most 2e-8 of their span, 3e-6 with buoyancy.

### The native loops

With the Rust library built (`cargo build --release` in `native/`), `flow_native.py` hands it what the time went on: the momentum balances with their sweeps, and the products and multigrid legs of the pressure equation. Every number is made by numpy's operations in numpy's order, and nothing is summed across threads, so **a flow without buoyancy is numpy's to the last bit, on any number of threads** (x86-64; where numpy's or scipy's compiler fuses a multiply and an add, as on ARM, only close).

**The heat** is solved the same way with or without the library; the library only runs its multigrid and products, so temperatures agree within the solver's tolerance.

The table was measured before the heat solve changed in numpy, so its numpy heat figures are the old ones. A finned block, seconds, on a 4-core Linux container with other work on it, 2026-12-31. The best of six runs (four with buoyancy, two at 195,858 cells):

| Case | Cells | A step, numpy | A step, native | All steady heat solves, numpy | Native | Whole run, numpy | Native |
|---|---|---|---|---|---|---|---|
| Fan, even cells, 200 steps | 30,450 | 0.026 | 0.013 | 5.9 | 0.9 | 11.0 | 3.5 |
| Fan, uneven cells, 300 steps | 30,450 | 0.029 | 0.015 | 4.0 | 1.1 | 12.8 | 5.5 |
| Buoyancy, 175 steps | 30,450 | 0.14 | 0.029 | 3.4 | 0.3 | 28.2 | 5.4 |
| Fan, 100 steps | 107,008 | 0.10 | 0.037 | 29.9 | 2.1 | 39.9 | 5.8 |
| Fan, 40 steps | 195,858 | 0.18 | 0.069 | 78 | 4.2 | 86 | 7.0 |

`AI_CAD_NATIVE=0` runs without it, and so does a machine where it is not built; `AI_CAD_NATIVE_THREADS` states the threads (all the machine has by default). `tests/test_flow_native.py` holds the two against each other. The costs `flow` itself quotes for a large grid are numpy's. Not verified: macOS, Windows, ARM.

### When box cells are not enough

A wing section, NACA 0012 at 4.04 degrees and Reynolds 6 million, 10 chords to each side of the domain, against Ladson's measurements (NASA TM 4074, 80-grit strip: lift 0.4316, drag 0.00823):

| Cells along the chord | Lift coefficient | Drag coefficient |
|---|---|---|
| 50 | 0.071 | 0.089 |
| 100 | 0.302 | 0.057 |
| 200 | 0.310 | 0.041 |
| 400 (still moving 1.5 %) | 0.296 | 0.030 |

**The lift stays about 30 % low and the drag 4 to 11 times too high, and finer cells do not mend the lift.** For the lift, drag or stall of a wing, a propeller blade or any smooth streamlined body, use a method that follows its skin. Box cells suit what has edges that fix where the flow leaves it, what a part does to the air round it, and heat.

## Validation: measured on Linux, 2026-12-24

**Heat solver** (`tests/test_heat_solver.py`, `test_kernel_thermal_more.py`): closed forms for radiation, contact resistance, warming streams, k by temperature and direction, and heating over time.

**Flow** (`tests/test_voxel_flow.py`, no FreeCAD; `test_kernel_flow.py`)

| Case | Published | Measured | Error |
|---|---|---|---|
| Laminar slit, pressure gradient, 16 cells | 54.0 Pa/m | 53.94 | −0.1 % |
| Laminar slit, room to room (Shah and London, developing) | 8.10 Pa | 8.02 | −1 % |
| Laminar slit, Nusselt, even flux | 8.235 | 8.260 | +0.3 % |
| Turbulent slit Re 10⁴, friction (Dean) | 0.0347 | 0.0381 | +10 % |
| Same, Re 4·10⁴ | 0.0246 | 0.0252 | +3 % |
| Turbulent Nusselt Re 10⁴ (Gnielinski, a pipe's) | 29.7 | 36.2 | +22 % |
| Same, Re 4·10⁴ | 87.4 | 101.6 | +16 % |
| Heated cavity Ra 10⁴, 24 cells (de Vahl Davis) | 2.243 | 2.286 | +1.9 % |
| Same, Ra 10⁵, 32 cells | 4.519 | 4.687 | +3.7 % |
| Same, Ra 10⁶, 32 cells | 8.80 | 10.0 | +14 % |
| One fin pitch: base rise against `cooling` | 8.2 °C | 7.4 °C | −10 % |

The turbulent errors make a wall look **better** cooled than it is. Leave a margin.

**Uneven cells and moving walls** (`tests/test_flow_detail.py`, no FreeCAD; `test_kernel_flow.py`; macOS)

| Case | Published | Measured | Error |
|---|---|---|---|
| Cavity with a sliding lid, Re 100 (Ghia, Ghia and Shin 1982), 32 even cells | 15 speeds down the middle | worst 0.004 of the lid's | |
| Same, 29 uneven cells | | worst 0.007 | |
| Same, Re 400, 64 cells | | worst 0.012 | |
| Channel with one sliding wall, even and uneven cells | a straight line | worst 0.00001 and 0.0002 of the wall's speed | |
| Cylinder turning in a still ring, 10 cells a radius: torque | 4.189 | 4.197 | +0.2 % |
| Two square blocks over a moving wall, Re 100, 20 cells a side (Front. Mech. Eng. 2025, 10.3389/fmech.2025.1727981): drag, first and second | 1.92, 0.229 | 1.901, 0.208 | −1 %, −9 % |
| Same: lift, first and second | 0.586, 0.326 | 0.528, 0.310 | −10 %, −5 % |
| Cylinder spinning in a stream, Re 200, rim 3 times the stream (Padrino and Joseph 2006): lift, 20 cells across | 10.34 | 12.95 | +25 % |
| Same, 40 cells across | 10.34 | 11.35 | +10 % |

Ghia's table was read from a copy others typed in, not from the paper.

**Heat topology** (`tests/test_kernel_topology.py`): a bar's resistance is exact; at 30 % of the material a bridge conducts 0.55 of the full block, where the same material spread evenly would conduct 0.03.

**Softening** (`tests/test_kernel_thermal_stress.py`): a held bar whose modulus halves along it carries 86.55 MPa against 86.56.

## Not modelled

- Faces that see each other: radiation is to one surrounding temperature only.
- Boiling, condensation, humidity, compressible flow, two fluids in one domain, fan swirl and noise.
- Flow that changes with time: `flow` is steady, and `transient` holds h still.
- Round and slanted faces in `flow` are staircases, with a larger area than their own.
- Optimizing a shape against moving air: `topology` conducts only. `cooling`'s `vary` and `study` try sizes.

## Not verified

- **Nothing here was compared with a physical measurement** but the wing section above, which failed, or with another CFD program run by us.
- No live agent run has used it. No real server, enclosure or cold plate was modelled, only simple boxes and one fin pitch.
- Turbulence was checked on straight channels, and on one wing section, where it fails (above); not on flow that separates behind blocks. In open air the LVEL model makes the fluid up to 200,000 times too viscous far from the walls.
- No published case of a wheel on a road, of a whole car, or of a part that is not round and turns was compared. The error `convergence.bodies` states was checked against a finer grid on one case only.
- Windows was not tried. `flow` was run on macOS, the rest on Linux only.
