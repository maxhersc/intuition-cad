# Simulations that run together (2026-12-24)

`simulate("coupled", ...)`: the agent picks which simulations run, joins them with formulas, and they go forward over one clock, each driving the others. A flap that a servo opens when a board is hot changes the air, the air changes the cooling and the load on the hinge, and the temperature decides the flap.

## The parts

| Part | What it is |
|---|---|
| `heat` | the named bodies' temperatures over time, by finite elements (`coupled_heat.py`, `heat_march.py`) |
| `joints` | joints that follow a formula, at a stated top speed; gear links follow |
| `motion` | in place of `joints`: MuJoCo in step with the rest, with drives, a payload and the person's own controller |
| `runs` | ANY other query (`flow`, `stress`, `drag`, `drive`, `cooling`, `mass`, ...), its arguments holding formulas |
| `states` | a quantity with a rate of change, such as a battery's charge |
| `signals` | a named formula |
| `limits` | what must hold at every instant; the acceptance kind `coupled` is judged on them |

## Formulas

A text that starts with `=`, wherever a number would go: `"=60*hyst(heat.Board, 60, 50)"`. Parsed and walked by `coupled_expr.py`; nothing is evaluated as Python.

| Name | Worth |
|---|---|
| `t` | seconds |
| `joint.Flap`, `joint.Flap.speed` | deg or mm, and per second |
| `heat.Board`, `.mean` `.min` `.spread` | °C; on its own, the hottest point |
| `air.joints.Hinge.load`, `air.bodies.Fin.force_n[0]` | any number in a run's answer; a row is found by its body's, joint's or part's name |
| `motion.Elbow.torque`, `.torque_rms`, `.load` | over the last step |
| `motion.m1.current`, `.heat_w` | a controller's motor: mean current, and I²R |
| `motion.BasePart.x`, `.speed` | a base free on the table: mm, m/s |
| `output.fan` | what the controller last set |

`hyst(x, on, off)` remembers which side it is on. `last(name, first)` is a value one step ago, and breaks a ring of names that need each other at the same instant (such a ring is refused, naming it).

## The links that need more than a formula

- **Air to heat:** `heat.air [{run, bodies}]`. The `flow` is asked for its `exchange`: a matrix, W/K, of what every body gives the air for a degree on every other. So a body in another's warm air is cooled by that air, at temperatures the flow was never solved for.
- **Heat to stress:** a `stress` run with `thermal: {field: "=heat.field", expansion_per_k, reference_c, k_w_mk}` reads the temperatures at that instant onto its own mesh. Ask it `at: {"max_of": "=heat.Board.spread"}`: the worst stress is often on the way up, not when hottest.
- **Air to motion:** `motion.loads {joint: "=air.joints.Hinge.load"}` puts the air's torque on the moving part.
- **Motion to air:** `flow`'s `pose` for where a part is. For its speed, give the wind it feels as a fan's `flow_m3_h`; never 0 (start the grid at a small speed for still air).
- **Controller:** a sensor `{kind: "signal", of: formula}` reads any of it; `outputs {fan: 0}` are set by returning `{"fan": {"value": 1}}`.

## How it runs

Every formula is read at the instant t, what it sets is held for the step, and everything goes on to t + step: first order in the step.

- **The step is checked.** The whole is run again at half the step (and half the dynamics engine's own `dt_s`), and `step_check` says how far each signal's peak, trough and end moved, as a share of its range (or of a tenth of its size, if it hardly varies). Over 5 % is TOO COARSE.
- **A grid is checked.** A run with a `grid` is solved once at each node it needs and read straight between them. Afterwards it is solved at the visited input farthest from a node, and `between_nodes` says how far off the straight line was.
- **`doubts`** lists what makes an answer not to be judged on: cut short, too coarse, heat that does not balance, a flow that had not settled, a grid more than 20 % off. The acceptance kind reads NOT MEASURED on any of them, except that a limit already broken when a run was cut short FAILS.

A slow query with no `grid` is solved at every new value of its inputs, which can take the whole time limit (120 s by default, at most 600).

## Measured

`tests/test_kernel_coupled.py` and `tests/test_coupled_parts.py`:

| Check | Result |
|---|---|
| Block, watts and a film, against the exponential | 0.03 % |
| Heat that falls as the block warms, against its balance point | 0.03 % |
| Constant load on a free joint, against load t²/2I | 0.04 % |
| Load that opposes speed, against the exponential, 2 ms step | 0.6 % |
| Motor's I²R as it runs up, against the hand figure | 0.4 % |
| Two boards in a duct, settled, against `flow` alone | 0.1 % with the flap open; up to 2.5 % of the rise with it closed, where the wake swings |
| Force on two blocks, against the momentum the air lost | 2 % |
| Stress on `heat.field`, settled, against `stress`'s own thermal answer | the same to 5 digits |

## Not modelled

- Air is STEADY at each instant. A part that moves does not drag or pump it, and the air takes no time to change.
- Air that heat alone drives (natural convection) cannot be a `heat.air`: `exchange` needs fans. Use a `convection` with a formula for h.
- Heat is solved on the bodies as built: a part that moves does not make or break contact.
- Bending does not change the air or the motion.
- `heat.field` is one instant's temperatures: no creep, and no stress left from before.
- MuJoCo's steps are a thousandth of a second or so, and one run has at most 120 s of its own computing time. For minutes of heating use `joints`, with `drive` in `runs` for the motors' heat.

## Not verified

- Nothing here has been compared with a bench test, or with another coupled code.
- No live agent has been watched setting one up.
