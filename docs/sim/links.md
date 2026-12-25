# One simulation's answer as another's input

Added 2026-12-24. What air does to a body, taken by the simulation that asks what the body does.

| From | To | How it is asked |
|---|---|---|
| `flow` (box or fitted engine) | `stress`, `buckling` | `loads: [{"from": "flow", "job"?}]` |
| `wing`, `propeller` | `stress`, `buckling` | `loads: [{"from": "wing", "ask": {…the query's own arguments…}, "follow"?}]` |
| `flow` with heat (box engine) | `thermal`, `stress`'s `thermal` | `convection: [{"from": "flow"}]` |
| bending | `wing`, `propeller` | the same load with `"follow": true` or `{passes, within}` (`stress` only) |
| `propeller`, or a stated push | `flow` | `discs: [{"ask": {…}}]` or `[{at, direction, tip_mm, hub_mm, thrust_n, torque_nm, hand}]` |
| `flow` that heat drives | `simulate("coupled")` | `temperatures: [{body, temp_c: "=heat.<body>.mean"}]` in the run, with a `grid` over it |
| joints between bodies | `stress`'s `thermal` | `contacts`, as `thermal` takes them |

"The last flow" is the last one this CAD kernel solved. The answer says when the design has changed since. A finished fitted run is also there by its `job`.

## Pressure on the skin (`surface_map.py`, `air_load.py`)

Every face of the flow's cells has a force. Each is laid on the finite elements' triangles near it that face the same way, shared so that each face gives all it has and an even pressure stays even. What that leaves of the whole force and moment is put right by an even and a turning push, and `fluid_load.added_to_keep_the_moment` says how large it was as a share. A half solved beside a `symmetry` side is laid on both halves.

The fitted engine's friction, summed off its written skin, came out under its own `forces` figure on a coarse block (2.1e-7 against 2.9e-7 N; the pressure was the same). The run's own total and moment are what is kept.

## Cooling by place

Each face has its own W/K and its own air temperature: what it gives more when its body is a degree warmer, and the air it is then left with. At the temperatures the flow was solved at, the heat is the flow's. Farther from them it is the same flow at other temperatures: at twice the heat a heated plate read 4 % high.

## `wing` and `propeller` as loads (`bending.py`)

The sections are read off the stressed body. A wing's strip keeps the lattice's lift and twist and is spread round the section as a frictionless flow presses it at that lift; drag is laid evenly. A body with no nose and tail is taken as a flat panel. A blade's rings are laid by `load_spread` with their force and twist.

`follow` puts the bending back into the sections and solves the air again. `bending.passes` has each pass: how far it is bent, how far its air bends it, and `share_given_back`: how much of any bending returns as more. Under 1 it settles. At 1 or more, twice running, it DIVERGES: that is a finding, and the stresses are then the first pass's. For a wing at a stated angle `divergence_near_m_s` follows from the share.

- The solver's own doubts come along: past a first stall blades read far too high, and the load says it does not hold.
- The body is linear. Bent past about a tenth of its length, near the divergence speed, which side of it a case lies on is not sure: the answer says so.
- A rotor's own mass pulls its blades straight and is not in it. A blade's rake is not in the flow.
- A panel in `flow` does not take `follow`: its cells are larger than most bending, so the staircase would not move.

## A propeller's disc in `flow` (`air_disc.py`)

Each ring's thrust and turning push are put on the cells round the disc's plane, whole force and moment kept. No speed is set. `discs` answers `through_m_s`, beside `alone_m_s`: what that push draws through it in a clean stream. The push is not made anew for the flow it stands in; a difference over 15 % is warned of, with the speed to ask again at. Give 12 cells or more across it. Box engine only.

## Air that heat drives, in `coupled`

`flow` with `temperatures` holds a body at a temperature and says what that takes. With `exchange` it answers W/K at that temperature. `coupled` solves it at the grid's nodes and goes straight between them; `runs.<name>.between_nodes` says how far that is from the flow itself. Start the grid a few degrees off the room. The warm film is only a few mm thick, and cells thicker than it read LOW; the answer warns.

## Checked

| Check | Against | Off |
|---|---|---|
| Force and moment, flow to stress | the flow's own | rounding |
| Plate in a stream: correction needed for the moment | 0 | 0.3 % |
| Uneven pressure on a ball, 10, 20, 40 cells across | the pressure itself, range 2.25 | rms 0.18, 0.07, 0.03 |
| Slit with even walls, cooling by place | Stephan's fit (from a review, original not seen) | +0.9 % |
| Heated plate, temperatures by place | the flow's own, 29.0 to 37.0 °C | 0.3 °C at most (one average h: 5 °C) |
| Bars with a joint of 2e-4 m²K/W, 2 W | −44 MPa by hand | 0.02 % |
| Weight of a spline-sided solid | its mesh's | 0.01 % (was 13 % light) |
| Wing: lift; pitching and rolling moment on the skin | `wing` | rounding; 0.01 and 0.05 % |
| Flat strip's divergence speed, 1.2 m x 60 mm x 2 mm | 101.7 m/s: lifting line with thin-strip twisting (104 with the clamp's stiffening) | +5 % (+3 %) |
| Disc in a stream, thrust coefficient 0.5: speed at it, far behind | momentum theory, 11.12 and 12.25 m/s | −0.7 %, +0.1 % |
| The same, 2.0 | 13.66 and 17.32 m/s | −1.7 %, +0.7 % |
| Its swirl behind at half radius | the torque's angular momentum | −2 % |
| Hover | momentum theory, 4.87 m/s | −3 to −5 % |
| Upright plate in still air, Rayleigh 9e5 and 3.5e6 | Churchill and Chu 1975 (coefficients from a secondary source) | −0.1, +4 % (+0.7 % on finer cells) |
| Block cooling in `coupled`, 3000 s | its cooling law by hand | under 1.5 % of the rise |
| Block in still air: cells of 8, 5, 4 mm | cells of 2 mm | −30, −12, −4 % |

## Not verified

Nothing here has been compared with a bench test. Divergence was checked for a flat strip only, not for a swept wing or a blade. Wash on a body was not compared with a measured one.
