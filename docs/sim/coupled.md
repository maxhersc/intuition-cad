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
| `code` | a named link in Python, where a formula is too small (below) |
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
| `motion.Strut.spring`, `.spring_travel` | a joint in `motion.springs` at this instant: the spring's and stop's push toward +axis (N or N*m, damper not in it), and its value from `free_at` |
| `motion.Strut.spring_speed`, `.spring_length` | a spring's travel's speed; the length of one `between` two points (its `.spring` is the push apart) |
| `law.drag` | what `code.law` returned as `drag` at this instant |
| `output.fan` | what the controller last set |

`lag(x, seconds)` is a first-order lag, `seconds x y' = x - y`, starting at x's first value. x and `seconds` are held from each step to the next, and for that it is exact at any step; so like every formula it sees x one step late. One asked only inside a branch of `a if b else c` holds its last input while the branch is not taken. A lag of something that needs the lag itself at the same instant is a ring: break it with `last`.

`hyst(x, on, off)` remembers which side it is on. `last(name, first)` is a value one step ago, and breaks a ring of names that need each other at the same instant (such a ring is refused, naming it).

## What `lag` stands for

A sensor's delay, an actuator's, or the slow build-up of lift on a surface that moves fast. `flow`, `wing` and the like answer for steady air; a surface whose angle changes quickly gets only part of its lift at once. For a thin section in two dimensions after a sudden change, that is Wagner's function (H. Wagner, ZAMM 5(1), 1925). R. T. Jones's approximation of it (Technical Note 667, 1938), with s = time x speed / half the chord, is

    phi(s) = 1 - 0.165 exp(-0.0455 s) - 0.335 exp(-0.3 s)

(quoted as equation 1 of Dawson and Brunton, arXiv:2104.15122, whose reference list gives both citations; the two originals were not read). It is half at once and the rest in two lags, of chord / (0.091 V) and chord / (0.6 V) seconds, so of a steady force F:

    "=0.5*F + 0.165*lag(F, chord/(0.091*V)) + 0.335*lag(F, chord/(0.6*V))"

with `chord` and `V` as numbers or names (in m and m/s). Checked against Wagner's function itself, from Theodorsen's by Garrick's integral (`tests/test_coupled_parts.py`): within 0.7 % of the steady lift at every instant after a sudden turn. The time constants need the speed, so with a speed that changes put it in the formula. One `lag(F, k*chord/V)` with a stated k is rougher. This is the circulatory lift of a flat section in attached, incompressible flow; it has no apparent mass, no stall, no finite span.

## The links that need more than a formula

- **Air to heat:** `heat.air [{run, bodies}]`. The `flow` is asked for its `exchange`: a matrix, W/K, of what every body gives the air for a degree on every other. So a body in another's warm air is cooled by that air, at temperatures the flow was never solved for.
- **Heat to stress:** a `stress` run with `thermal: {field: "=heat.field", expansion_per_k, reference_c, k_w_mk}` reads the temperatures at that instant onto its own mesh. Ask it `at: {"max_of": "=heat.Board.spread"}`: the worst stress is often on the way up, not when hottest.
- **Air to motion:** `motion.loads {joint: "=air.joints.Hinge.load"}` puts the air's torque on the moving part.
- **Motion to air:** `flow`'s `pose` for where a part is. For its speed, give the wind it feels as a fan's `flow_m3_h`; never 0 (start the grid at a small speed for still air).
- **Controller:** a sensor `{kind: "signal", of: formula}` reads any of it; `outputs {fan: 0}` are set by returning `{"fan": {"value": 1}}`.

## A link that is code

```python
# links/cell.py
def link(t, values, state):
    last = state.get("t", t)
    state["used"] = state.get("used", 0.0) + values["amps"] * (t - last)
    state["t"] = t
    return {"volts": 4.2 - 0.3 * state["used"] / values["capacity"]}
```

```json
"code": {"cell": {"file": "links/cell.py", "values": {"amps": "=motion.m1.current", "capacity": 7200},
                  "state": {}, "step_limit_s": 5, "seed": 0}}
```

`def link(t, values, state)` (`function` names another) returns `{name: finite number}`, the same names every time, read as `cell.volts`. `values` are numbers or formulas, read at t. `state` starts as `state` says and is the link's memory. It is called once at each instant, in time order, in a process of its own for each pass, so the half-step run starts from a fresh state; a model that counts calls instead of using `t` changes with the step, and the step check then says TOO COARSE. Its outputs are held for the step as a signal is. The same trust as a controller: the project's own code, not fenced. A link that raises, hangs past `step_limit_s` or returns something else ends the run there (CUT SHORT), with the line.

## A table worked out beforehand, and grids of two or three inputs

A `grid` is solved lazily: only the corners of the cells the run passes through, so a tensor grid costs less than the product of its sizes. (A run that stayed within one cell of a 5 x 5 grid solved 5 times: the 4 corners and the between-nodes check.) To have every position solved ahead of the clock, or many roughly and a few finely, a script does it and a code link reads the table: [`few_fine.py`](scripts/few_fine.py) and [`table_link.py`](scripts/table_link.py) (see [script.md](script.md)).

**Leaving combinations out of a grid is not safe in general**, so `grid` does not. Worst error over the whole grid, as a share of its range, from 5 nodes an input (measured 2026-12-24):

| The answer | Only the lines through the middle, added / multiplied (9 or 13 nodes) | Every other node, straight between (9 or 27 nodes) |
|---|---|---|
| a sum of one-input terms | 0 / 4 to 6 % | 7 to 13 % |
| a product, as speed² x area x a factor of angle | 18 to 24 % / 0 | 5 to 8 % |
| inputs that act on each other | 60 to 71 % | 15 to 19 % |
| a jump whose place moves (as stall does) | 45 to 50 % | 23 to 25 % |
| the drag of a block, two inputs, box cells | 1 to 2 % | 3 to 4 % |

The lines are exact when the structure is the one assumed, and the nodes they solve cannot show whether it is. A table that skips needs to be checked at combinations it did not solve.

## Limits a call raises

| Argument | Default | Above it |
|---|---|---|
| `time_limit_s` | 120 | any |
| `max_steps` | 4,000 | refused only if the kept instants would not fit in free memory (about 1.5 kB an instant and 150 B a name, measured about 930 and 110); `cost` says seconds a step |
| `history` | 25 points a signal | any |
| `max_formula_chars` | 2,000 | any; one that nests too deeply says so |

## How it runs

Every formula is read at the instant t, what it sets is held for the step, and everything goes on to t + step: first order in the step.

- **The step is checked.** The whole is run again at half the step (and half the dynamics engine's own `dt_s`), and `step_check` says how far each signal moved: the largest of its peak's, its trough's, its end's and its mean distance over the whole time, as a share of its range (or of a tenth of its size, if it hardly varies). The mean distance is what sees a signal that comes late with the same peaks; a mean, so that a switch one step late is not a doubt. Over 5 % is TOO COARSE (`step_tolerance`).
- **A grid is checked.** A run with a `grid` is solved once at each node it needs and read straight between them. Afterwards it is solved at the visited input farthest from a node, and `between_nodes` says how far off the straight line was.
- **`doubts`** lists what makes an answer not to be judged on: cut short, too coarse, heat that does not balance, a flow that had not settled, a grid more than 20 % off (`grid_tolerance`).
- **A doubt counts against the limits it bears on.** Each row of `limits` has its own `doubts`, found by following every name its formula reads through signals, states' rates, a run's bound inputs, code links' `values`, joints' formulas, and the whole of `heat` or `motion` (within those two, everything is taken to depend on everything). A coarse signal nothing in a limit rests on does not block it; a run cut short counts against all, heat that does not balance against whatever rests on heat. The acceptance kind reads NOT MEASURED for a limit with a doubt, except that one already broken when a run was cut short FAILS; a FAIL on one limit is a FAIL whatever the others' doubts. A doubt that bears on no limit is named in the verdict.
- **Changed tolerances are said.** `tolerances` in the answer and the verdict's own words state them, and `set_aside` lists what would have been a doubt at the defaults.

A slow query with no `grid` is solved at every new value of its inputs, which can take the whole time limit.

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
| `lag` of a step, against 1 − exp(−t/T), steps 0.5 and 0.01 s | 1e-15 |
| The same in a run, steps 0.5 and 0.05 s (6 figures kept) | 5e-8 |
| Sprung slider under `loads` = F sin Ωt, against the forced oscillator | 2.0 % at a 2 ms step, 0.9 % at 1 ms (first order) |

The step check compared only peaks, troughs and ends until 2026-12-24, and in the forced oscillator above moved 0.005 % while the error against the exact solution was 2 %, a phase lag. It now takes the mean distance over time as well.

## Not modelled

- Air is STEADY at each instant. A part that moves does not drag or pump it, and the air takes no time to change.
- Air that heat alone drives is a `heat.air` when its `flow` is given `temperatures` with a `grid` over them ([links.md](links.md)); without them `exchange` is NOT MEASURED.
- Heat is solved on the bodies as built: a part that moves does not make or break contact.
- Bending does not change the air or the motion here (`stress` follows it for a wing or a blade: [links.md](links.md)).
- `heat.field` is one instant's temperatures: no creep, and no stress left from before.
- MuJoCo's steps are a thousandth of a second or so, so minutes of motion cost minutes of computing. For long heating, `joints` with `drive` in `runs` for the motors' heat is far cheaper.

## Not verified

- Nothing here has been compared with a bench test, or with another coupled code.
- No live agent has been watched setting one up.
