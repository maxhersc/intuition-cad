# Worlds: what is around a design, what it senses there, and a person at the controls

A **world** is a Python file of the project, `worlds/<name>.py`, that the dynamics engine runs beside `motion`. It builds the surroundings in MuJoCo, gives the controller its sensors, pushes on things, and says what counts as working. The same file is a test the agent runs, a requirement `check` measures, and a place a person drives the design on the design page.

```json
{"design": "parts/arm.py", "query": "motion", "args": {"world": "worlds/bench.py"}}
```

It is asked of `run_code`, because it runs the project's own code; `simulate` only reads, and says where to ask. Nothing in it is about a kind of machine: the tests fly a block, float one, and aim an arm with a camera (**Measured**, below). `examples/rc-car` is one whole project: an RC car to drive in a yard, and the same car following a taped line on its own sensors.

## Why a file and not a list of settings

A list of environments and sensors holds only what its author thought of. Here the harness supplies four things and no list: the design as a correct MuJoCo model (masses, inertias and joints from the exact solids), the clock, the wall between what is true and what the controller is told, and an honest account of the run. All the rest is the file's: whatever MuJoCo can model, and whatever Python can compute, can be around the design. A few helpers (`ray`, `place`, `grip`, `push`) save typing and can be ignored for `w.model` and `w.data`.

When rigid bodies in MuJoCo are the wrong model altogether, a script makes its own: see **A simulation of your own**, below.

## The file

```python
# worlds/hill.py
import mujoco
DESIGN = "parts/rover.py"                       # so the design page offers it
MOTION = {"duration_s": 8, "dt_s": 0.001,       # `motion`'s own arguments; the call's win
          "controller": {"file": "controllers/rover.py", "actuators": {...}}}

def build(w):                                   # before the model is made
    w.spec.worldbody.add_geom(name="hill", type=mujoco.mjtGeom.mjGEOM_BOX, size=[1, .5, .01],
                              pos=[1, 0, .1], quat=[.995, 0, -.0998, 0], friction=[.8, .005, .0001])
    w.sensor("front", lambda: min(4.0, sight(w)) + w.rng.normal(0, .01), rate_hz=15, delay_s=.03, unit="m",
             about="a time-of-flight sensor: one ray, 10 mm noise, 4 m at most; no cone, no dark surfaces")

def sight(w):
    hit = w.ray(w.at("Rover", (80, 0, 30)), w.way("Rover", (1, 0, 0)))
    return hit.distance if hit else 4.0

def step(w):                                    # before every physics step
    w.push("Rover", (0, 0.5, 0))                # a side wind, N

def finish(w):                                  # the checks, and any results
    x = w.at("Rover")[0]
    w.check("climbs", x > 1.5, f"{x:.2f} m along")
    return {"x_m": x}
```

`build`, `start`, `step` and `finish` are each optional. `DESIGN` and `MOTION` are read from the text without running it, so they are plain values. The call is `world: "worlds/hill.py"` or `{file, args, inputs, seed, call_limit_s}`.

Units are MuJoCo's (m, kg, s, rad, N) and world axes, except arguments ending in `_mm`, which are the design's own as-built coordinates.

| On `w` | What |
|---|---|
| `spec`, then `model`, `data` | MuJoCo's own objects. The design's parts are bodies by name; the floor is the geom `table`. A body the world adds takes its mass from its shapes and waits where it was put while the design settles |
| `place(at_mm, yaw_deg, turn)`, `geoms(part)`, `body(part)`, `grip(a, b, mu, ...)` | where the design starts, its shapes, and the friction of one pair |
| `t`, `dt`, `at(part, point_mm)`, `way(part, direction)`, `velocity(part, point_mm)`, `touching(part, thing)` | the truth, for the world's file only |
| `ray`, `rays`, `look(origin, forward, fov_deg, width, height)`, `read(sensor)` | what a sensor could see: distance, normal and flat colour; or one of MuJoCo's own sensors |
| `push(part, force, point_mm, torque)` | a force for this step |
| `sensor(name, read, rate_hz, delay_s, unit, about)` | a reading the controller gets |
| `input(name, rest, low, high, keys, pad, script, unit)` | something a person moves, and a script otherwise |
| `command(name, default)` | what the controller returned under a name that is no actuator's |
| `check(name, ok, says)`, `log(name, value)`, `note(text)`, `stop(why)` | the verdicts, traces, what is approximated, the end |
| `arg(name, default)`, `rng`, `seed`, `live` | the call's conditions, seeded noise, whether a person is driving |

## Sensing, not knowing

The controller is another process. Each control step it is sent the last **delivered** value of each sensor and nothing else, so it cannot read where the design is. A sensor is any function of the world, sampled at `rate_hz` and delivered `delay_s` later. Noise, bias, range, dropouts and failure are written in that function, with `w.rng`, so the same seed is the same run. `about` states what the reading leaves out and is quoted in the answer. `motion`'s own `encoder` and `tachometer` work beside them.

## A person at the controls

When the project has a world made for the design, the design page shows **Try it**. Keys, sliders or a game controller move the world's inputs; the engine is the same one, with the same step, controller and figures, held to the wall clock. If the computer cannot keep up the run is slower than life, and the page says by how much. When it ends the inputs are kept in `build/page/<design>.drive.json`, and

```json
{"world": {"file": "worlds/bench.py", "inputs": "build/page/parts__arm.drive.json"}}
```

makes the same run again for the agent on the same computer (measured below). So "it spun when I braked there" is a run the agent can repeat, measure and fix.

A recorded run (the agent's last) plays on the page under **Run**, with the surroundings, the sensors and logs as readouts, and the verdicts.

## The answer

`motion`'s own, with `world` in it: each check `PASS`, `FAIL` or `NOT MEASURED`, `results`, each sensor's rate, delay, range seen and what it stands for, what touched what and how hard, the `args` used and any never read, commands nobody read, and the notes. The traces are in the series file.

* One `False` decides a check, and the first time it was is kept. In a run cut short, or ended by an error, a check that held until then is **NOT MEASURED**.
* An error in the file says the hook, the line, its code and the time. A call that never returns is stopped after `call_limit_s` (20) with the line it was on.
* As a requirement: `kind = "world"` in `project.toml` or `accept`, with `world` and any of `motion`'s arguments. It passes when every check the world makes does (or those named in `checks`). Editing the world, its controller or anything beside it has it measured again. A world that makes no check is NOT MEASURED.

## What is simulated, and what is not

| | |
|---|---|
| **Simulated** | rigid-body motion, joints, contact and friction in MuJoCo at the stated step, with the design's own masses and inertias; motors by their torque-speed line, current and voltage; the controller's real code at its real rate, its commands held between steps; sampling and delay of every sensor |
| **Approximated** | contact is soft and friction a cone: a tyre is a cylinder with a coefficient, with no carcass, slip curve or tread. Bodies collide as convex pieces. Gears are ratios. `ray` and `look` see flat colour: no light, shadow, blur or lens. Wind, water and ground are the forces the file writes |
| **Not measured** | anything the file does not state. The harness cannot tell that a wrong coefficient is wrong: figures with no source are named as the caller's own estimates. The time `step()` takes says nothing about a microcontroller |

`convex: [bodies]` (or `true`) collides hollow bodies as one hull each. Splitting one into pieces can take seconds; the pieces are kept by shape, so four equal wheels are split once.

## A simulation of your own

`run_code {file}` runs any script, and two names in its scope make it a simulation a person can watch ([script.md](script.md)):

* `design(**motion args)` gives the design's parts, masses, centres, inertias, joints and meshes, and `.spec()`, a MuJoCo model of it. Use them in MuJoCo, in another engine, or in your own equations.
* `show(frames, things, checks, follow, title)` plays what was worked out on the design page. A frame moves parts, bodies and things, and can also colour them and change a thing's size, so heat, wear, growth or a level plays as motion does.

The answer says that these are the script's own numbers, checked by nobody.

## Measured

`tests/test_dyn_world.py` (no kernel), against answers worked by hand:

| Check | Result |
|---|---|
| 2 N on a 1 kg block with no friction | F t² / 2 m to 1 % |
| 8 N against a grip of 0.5 | (F / m - mu g) t² / 2 to 2 % |
| a clock sensor, 100 Hz and 50 ms late | 50 to 60 ms old, never fresher |
| a drive of 0.8 s made again from its kept inputs | the same position to 0.002 mm (the trace's rounding) at every instant the person saw |

`tests/test_kernel_world_kinds.py` holds the same mechanism to problems unlike each other, each through the real server:

| Case | Result |
|---|---|
| flies: a body with no joints, thrust lag and a noisy, late barometer written in the world | holds 1 m within 50 mm after 5 s |
| floats: a liquid written as a force, no floor | 66.7 mm under, as its weight says |
| looks: an arm fixed to a bench, with a camera 64 pixels wide | points at the red ball and not the green to 3 degrees, at either of two places |
| no motion at all: a script's own heat balance on the design's mass | the closed form to 0.1 deg C, played as colour and size |
| inside `coupled`, with a state on the same clock | both run, and the world's own lines are in the answer |

`tests/test_kernel_world.py` does the same through the server and the page. On `examples/rc-car`, in this repository's Linux container: a lap of the line, 7.4 s, takes about 4 s to run, and the energy balance closes to 0.07 %. With `args: {"grip": 0.3}` the car leaves the line after 0.35 of a lap and the answer says where.

Inside `coupled` a world's `duration_s` is not used: the clock is `coupled`'s, and a world that ends itself sooner (`w.stop`) makes the answer NOT MEASURED.

## Not verified

* Nothing was compared with a real machine, sensor or floor. Every motor, tyre and sensor figure in the example is an estimate and says so.
* No agent has written a world unprompted: the example was written with this feature.
* The page was driven in headless Chromium on Linux, by keyboard. A real game controller, Safari, Firefox and Windows were not tried, nor the view inside a chat client.

## Left for later

* A person driving is one run of at most five minutes, on one computer, with no sound or force.
* Light, shadow and a rendered camera; a tyre model; deformable ground. MuJoCo's own flexes, height fields and tendons can be added in `build`, but the page does not draw a flex or a tendon.
* Sweeps of a world over many seeds or conditions are a loop in a script (`query("motion", world=...)`), not a tool.
* Running the same controller on a real board, and replacing estimates with a log from the real thing.
