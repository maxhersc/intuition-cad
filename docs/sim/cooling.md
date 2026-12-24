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
- `converge` solves again on cells 1.4 times larger and gives the change.
- **The caller's limits.** `time_limit_s` (90 by default, any), `max_cells` (200,000 by default) and `max_iterations`. Above 200,000 cells the run goes on while the computer's free memory holds it (about 4.5 kB a cell), and `cost` says what to expect. Measured 2026-12-24 on this Mac: 1,000 cells 0.1 s; 30,000 cells 6 s, 0.03 s a step, 200 MB; 200,000 cells 0.26 s a step, 900 MB, not settled in 45 s; 819,200 cells 2.6 s a step, 1.8 GB.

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

**Heat topology** (`tests/test_kernel_topology.py`): a bar's resistance is exact; at 30 % of the material a bridge conducts 0.55 of the full block, where the same material spread evenly would conduct 0.03.

**Softening** (`tests/test_kernel_thermal_stress.py`): a held bar whose modulus halves along it carries 86.55 MPa against 86.56.

## Not modelled

- Faces that see each other: radiation is to one surrounding temperature only.
- Boiling, condensation, humidity, compressible flow, two fluids in one domain, fan swirl and noise.
- Flow that changes with time: `flow` is steady, and `transient` holds h still.
- Round and slanted faces in `flow` are staircases, with a larger area than their own.
- Optimizing a shape against moving air: `topology` conducts only. `cooling`'s `vary` and `study` try sizes.

## Not verified

- **Nothing here was compared with a physical measurement**, or with another CFD program.
- No live agent run has used it. No real server, enclosure or cold plate was modelled, only simple boxes and one fin pitch.
- Turbulence was checked on straight channels only, not on flow that separates behind blocks.
- Windows and macOS were not tried.
