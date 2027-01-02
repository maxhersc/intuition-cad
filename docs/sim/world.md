# Worlds: what is around a design, what it senses there, and a person at the controls

A **world** is code of the project, usually `worlds/<name>.py`, that the dynamics engine runs beside `motion`, on one clock with any other simulation. It builds the surroundings in MuJoCo, gives the controller its sensors, pushes on things, and says what counts as working. The same file is a test the agent runs, a requirement `check` measures, and a place a person drives the design on the design page.

```json
{"design": "parts/arm.py", "query": "motion", "args": {"world": "worlds/bench.py"}}
```

`run_code` is what runs it, because it runs the project's own code; `simulate` only reads, and says where to ask. Nothing in it is about a kind of machine: the tests fly a block, float one, and aim an arm with a camera (**Measured**, below). Two whole projects use it: `examples/rc-car`, a car to drive in a yard and the same car following a taped line; and `examples/dock-robot`, two designs, a robot and its charging dock, each with its own code, in a furnished room somebody walks through, where the robot finds the dock by camera with a small trained network and is charged.

## Why a file and not a list of settings

A list of environments and sensors holds only what its author thought of. Here the harness supplies four things and no list: the design as a correct MuJoCo model (masses, inertias and joints from the exact solids), the clock, the wall between what is true and what the controller is told, and an honest account of the run. All the rest is the file's: whatever MuJoCo can model, and whatever Python can compute, can be around the design. What is on `w` saves typing and can be ignored for `w.model` and `w.data`. There is no wind, terrain or sky *setting*: there is a part's moving surface, a force on any of its points, and a ray to anything, and [`world_example.py`](../../world_example.py) writes wind with a lee, water, rolling ground, pictures on it and a sky with them in a few lines each, to be changed or thrown away. An agent is given that file by `simulate`, motion, `args: {"help": "world"}`.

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

`build`, `start`, `step` and `finish` are each optional. `DESIGN` is one design or a list; with none, the page offers the world to every design. `MOTION` holds `motion`'s arguments, `world: {args, inputs, seed, limits, designs, values}` among them, and `COUPLED` those of `coupled`, so the file alone is a whole test. Plain values are read from the text; ones worked out (a loop, an import) are found by importing the file in a process of its own before the run.

**It need not be one Python file.** It can import anything beside it, be a folder (`worlds/yard/world.py`), a scene another program made (`.xml`, `.urdf`), or a program in any language (`command`, below). `python: ".venv/bin/python"` runs it with an interpreter of the project's, which needs `mujoco` in it and can hold anything else: PyTorch, OpenCV, a simulator. Weights and data are files (`w.file`). The call is `world: "worlds/hill.py"` or `{file, args, inputs, seed, limits}`, and what it states wins.

Units are MuJoCo's (m, kg, s, rad, N) and world axes, except arguments ending in `_mm`, which are the design's own as-built coordinates.

| On `w` | What |
|---|---|
| `spec`, then `model`, `data` | MuJoCo's own objects. The design's parts are bodies by name; the floor is the geom `table`. A body the world adds takes its mass from its shapes and waits where it was put while the design settles |
| `place(at_mm, yaw_deg, turn)`, `geoms(part)`, `body(part)`, `grip(a, b, mu, ...)` | where the design starts, its shapes, and the friction of one pair |
| `t`, `dt`, `at(part, point_mm)`, `way(part, direction)`, `velocity(part, point_mm)`, `touching(part, thing)` | the truth, for the world's file only |
| `add(source, name, at, yaw_deg, turn, scale, up, moves, solid, mass, density, colour)`, `move(name, at, yaw_deg, turn)` | a thing from a file or from arrays (**Things**, below), and where one moved by hand is now |
| `camera(name, on, at_mm, forward, up, fov_deg, width, height)` | what one would see (**Cameras**, below) |
| `value(name, default)`, `ask(query, **args)` | the other simulations (**With the other simulations**, below) |
| `gravity` | a number (down) or a vector, read or set in any hook, also while it runs. The answer gives it at the start and the end, and the energy balance counts the change |
| `surface(thing, size_m, exact)` | the skin of a part or a thing now, in world axes: `.points`, `.normals`, `.areas`, `.velocities`, no piece larger than `size_m`. `exact` is the design's own solid, else the shapes it collides as |
| `push(part, force, point_mm \| at, torque)` | a force for this step; arrays `[n, 3]` of force and place put a pressure on a surface |
| `ray`, `rays(origins, directions)`, `look(origin, forward, up, fov_deg, width, height)`, each with `reach`, `design`, `but` | what could be seen or reached: distance, normal, the thing, its colour with the picture on it, and the sky where nothing is |
| `read(sensor)` | one of MuJoCo's own sensors |
| `sky` | an array (a 360 by 180 degree picture), a colour, or a function of directions; or MuJoCo's own skybox |
| `sensor(name, read, rate_hz, delay_s, unit, about, every, to)`, `nothing` | a reading the controller gets, a number, a structure or an array; `to` is another design's controller; `delay_s` may be a function, `every=True` hands over all that arrived since the last control step, and returning `w.nothing` loses a sample |
| `file(name)` | the path of a file beside the world or in the project: a picture, a height map, a log |
| `input(name, rest, low, high, keys, pad, script, unit)` | something a person moves, and a script otherwise |
| `command(name, default, of)` | what the controller (*of* another design) returned under a name that is no actuator's |
| `check(name, ok, says)`, `log(name, value)`, `note(text)`, `stop(why)` | the verdicts, traces, what is approximated, the end |
| `arg(name, default)`, `rng`, `seed`, `live` | the call's conditions, seeded noise, whether a person is driving |

## Things

`w.add` puts in anything that is a shape: a `.glb`, `.gltf`, `.obj`, `.stl` or `.ply` with its pictures, downloaded or made by any program; arrays `{v, f, uv, picture, colour}` made in Python; or a whole MuJoCo scene or URDF robot. Trees, houses, furniture, people and vehicles are all this one call, and there is no list of them. It stands, falls and is pushed (`moves=True`), or goes where the file puts it each step (`moves="by hand"`: somebody walking). Each separate piece collides as itself, split where it is hollow. Anything else MuJoCo holds (height fields, cloth, tendons, motors) goes in through `w.spec`.

A moved-by-hand thing is not stopped by what it meets: a person walks through the robot's path as written. Write what they would do, if that matters. A glTF's animation and skin are not played (it stands as drawn), and Draco or meshopt compression is not read; both are said.

## Several designs

```python
MOTION = {..., "world": {"designs": {
    "dock": {"design": "parts/dock.py", "at_mm": [0, 0, 0], "motion": {"base": "fixed", "controller": {...}}},
    "left": "parts/chair.py", "right": {"design": "parts/chair.py", "at_mm": [0, 900, 0], "yaw_deg": 90}}}}
```

Each is a design of the project, built in a kernel of its own, with its own masses, joints, motors, springs and controller. Its parts, bodies and joints are `dock/Base` everywhere, in the world's file and in the answer, and `w.place(..., design="dock")` moves it. One design may be there many times. No controller sees another's readings or commands: what they say to each other is a sensor of one that reads a `command` of the other, with the delay and loss written in it. `controllers: {name: ...}` gives one design several. A design that changed is built again for the next run, and a kept pass is measured again.

## Cameras

```python
eye = w.camera("eye", on="Rover", at_mm=(91, 0, 55), fov_deg=70, width=64, height=48)     # in build
w.sensor("eye", lambda: blur(eye()), rate_hz=30, delay_s=0.05)                            # a numpy picture
```

It is drawn by MuJoCo's own renderer from the model that is being simulated, so that what is seen is what is touched: light, shadow, pictures, the sky, the designs as they look. `eye.distances()` is a depth camera, `eye.things()` which thing is at each pixel (labels to train on), `eye.pixel(point)` where a point lands. Where it looks and its lens can change as it runs. What each camera saw is played on the page beside the run, and live under **Try it**. It has a perfect lens and no exposure of its own: grain, blur, distortion and glare are functions round it. Where the computer has no OpenGL the same picture is made by rays, shaded and with no shadow, slowly, and the answer says so.

three.js draws the page and not the cameras, because it runs in a browser: a requirement would need one open, and its scene would be a copy of the one that is simulated.

## With the other simulations

Run as `coupled`, the world is one of the simulations on that clock ([coupled.md](coupled.md)), and numbers go both ways at every step of it:

```python
MOTION = {..., "world": {"values": {"volts": "=volts", "hot": "=heat.Motor"}}}
COUPLED = {"step_s": 0.05, "heat": {...},
           "states": {"volts": {"start": 3.6, "rate": "=(4*world.charging - abs(motion.left.current))/10"}}}
```

`w.value("hot")` is the formula's number now. `world.charging` is the last `w.log("charging", ...)`, in any formula: a state's rate, a heat source, a run's argument, a limit. So heat, airflow, wings, propellers, stress, a battery and code of the project's own act on the world, and it on them, and nobody listed which.

`w.ask("propeller", ...)` asks any simulation or measurement outright and waits. What is needed every step is asked once in `build`, over a grid, and read between. And `motion`'s `load_case` takes the worst instant of a run in a world to `stress`.

## In any language

`world: {command: ["node", "worlds/yard.js"]}` starts a program of the project and speaks to it over its stdin and stdout, a JSON object a line. It has the same four hooks and the same `w`:

```
-> {"hello": {"parts": ["Body"], "args": {}, "dt_s": 0.001, "duration_s": 2, "seed": 0}}
<- {"hooks": ["build", "step"]}                             those it has
-> {"hook": "step", "t": 0.01}
<- {"do": "at", "args": ["Body"]}                           a method of w; -> {"got": [x, y, z]} or {"error": "..."}
<- {"set": "gravity", "to": [0, 0, -1.62]}                  an attribute; {"get": "data.qpos"} reads one
<- {"done": null}                                           the hook returns
```

Where a method takes a function, give `{"call": "name"}`: the engine then says `{"call": "name"}` when it wants it. A camera comes back as `{"ref": n}`, and `{"do": "", "on": n}` calls it. Large arrays are `{"array": base64, "dtype", "shape"}` both ways. A controller ([controller.md](controller.md)) and a script ([script.md](script.md)) can be such a program too. A line that is not JSON is taken as something it printed.

## Sensing, not knowing

The controller is another process. Each control step it is sent the last **delivered** value of each sensor and nothing else, so it cannot read where the design is. A sensor is any function of the world, sampled at `rate_hz` and delivered `delay_s` later. Noise, bias, range, dropouts and failure are written in that function, with `w.rng`, so the same seed is the same run. Samples a slow controller never saw, and ones that were lost, are counted in the answer. `about` states what the reading leaves out and is quoted in the answer. `motion`'s own `encoder` and `tachometer` work beside them.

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
* An error in the file says the hook, the line, its code and the time. A call that never returns is stopped with the line it was on.
* Nothing is dropped in silence: a trace that was thinned, a thing the page cannot draw, a reading that is only in the series file and text cut from the answer are each said.

## Limits

They are defaults, `limits: {...}` changes them, and the answer lists those that were changed.

| | Default | What |
|---|---|---|
| `call_s`, `build_s` | 20, 120 | one call into the file; `build` and making the model |
| `drive_s` | 300 | how long a person may drive |
| `frames_hz`, `frames` | 30, 1800 | where everything is, kept for the page |
| `film_hz`, `film`, `film_px` | 10, 600, 320 | pictures kept of what each camera saw |
| `trace_numbers` | 200,000 | numbers kept of each log and sensor; past it one sample in 2, 4, 8 ... over the whole run |
| `shape_numbers`, `picture_px` | 1,000,000, 2048 | the largest shape and picture sent to the page |

## As a requirement

Acceptance kind `run`, in `project.toml` or `accept`, is **anything `run_code` can run**: a world, the project's own script, or any query.

```toml
[[requirement]]
id = "climbs"
says = "it climbs the hill by itself"
design = "parts/rover.py"
kind = "run"
query = "motion"
args = {world = "worlds/hill.py"}
```

It is judged on the checks the code makes (`checks` names some of them) and on `limits = [{of = "world.results.x_m", min = 1.5}]` on any number in the answer. Code that makes no check, with no limit stated, is NOT MEASURED, and so is a pass resting on a run that was cut short. **A pass is kept with every file the run opened**, wherever it is (the world, what it imports, a picture, a data file, the controller), and is measured again when one changes; `project` says which. What a run took from the network, a device or another program it started is not followed.

## What is simulated, and what is not

| | |
|---|---|
| **Simulated** | rigid-body motion, joints, contact and friction in MuJoCo at the stated step, with the design's own masses and inertias; motors by their torque-speed line, current and voltage; the controller's real code at its real rate, its commands held between steps; sampling and delay of every sensor |
| **Approximated** | contact is soft and friction a cone: a tyre is a cylinder with a coefficient, with no carcass, slip curve or tread. Bodies collide as convex pieces. Gears are ratios. A camera has light and shadow and a perfect lens; `ray` and `look` see colour and pictures only. The other simulations take turns with this one at `step_s`, each held still for the others between, and the answer says how far half the step moved it unless that check is turned off. Wind and water are the forces the file writes: the worked file's wind is a stated coefficient on each facet with no wake or suction, and its water has no waves or added mass |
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
| a part's skin: area, outward normals, speed while it moves and turns | the closed forms |
| wind written with `surface` and `push` on a flat face | 1/2 rho C v² A; none behind a wall, half behind half of one |
| water written the same way, a block of half its density | half under, to 2 mm |
| gravity of 1.62, turned sideways after 0.3 s | both paths, energy balance within 1 % |
| a drive of 0.8 s made again from its kept inputs | the same position to 0.002 mm (the trace's rounding) at every instant the person saw |

`tests/test_dyn_scene.py` holds what a ray, and the page, see of a picture (on every kind of shape, repeated or by the metre, on a mesh, a cube of six, a skybox) to what MuJoCo's own renderer draws.

`tests/test_kernel_world_kinds.py` holds the same mechanism to problems unlike each other, each through the real server:

| Case | Result |
|---|---|
| flies: a body with no joints, thrust lag and a noisy, late barometer written in the world | holds 1 m within 50 mm after 5 s |
| floats: a liquid written as a force, no floor | 66.7 mm under, as its weight says |
| looks: an arm fixed to a bench, with a camera 64 pixels wide | points at the red ball and not the green to 3 degrees, at either of two places |
| no motion at all: a script's own heat balance on the design's mass | the closed form to 0.1 deg C, played as colour and size |
| inside `coupled`, with a state on the same clock | both run, and the world's own lines are in the answer |

`tests/test_kernel_world.py` does the same through the server and the page. On `examples/rc-car`, in this repository's Linux container: a lap of the line, 7.4 s, takes about 4 s to run, and the energy balance closes to 0.07 %. With `args: {"grip": 0.3}` the car leaves the line after 0.35 of a lap and the answer says where.

`tests/test_kernel_world_open.py` joins the pieces, through the real server and the page:

| Case | Result |
|---|---|
| a cart that follows somebody walking by what its camera sees, through a gate that is another design with a controller written in JavaScript | close behind and facing them at the end; the gate opened by its own motor |
| a charge that a world drains and that weakens what the world does | exp(-0.2 t) to 0.4 % |
| a world that asks the kernel for the design's mass before it starts | the mass |
| the worst instant of a run in a world, given to `stress` | solved |
| a world and a script in JavaScript | the closed form of a fall to 1 %, and a requirement that passes |
| a world that is a folder, and one in JavaScript, run live on the page | with the camera's pictures |

`tests/test_dyn_assets.py` holds every file format to shapes of known volume and place. On `examples/dock-robot`, with a camera at 10 Hz, a second camera for the person, four designs and the charge on the same clock, 18 s take about 25 s here. From five of six starting places the robot gets home and is charged; from the sixth it runs into the person, and the answer says so.

Inside `coupled`, `w.stop` ends every simulation on the clock.

## Not verified

* Nothing was compared with a real machine, sensor or floor. Every motor, tyre and sensor figure in the example is an estimate and says so.
* No agent has written a world unprompted: the example was written with this feature.
* Cameras were drawn with software OpenGL on Linux only; macOS, Windows and a graphics card were not tried, nor a real photograph beside one.
* One machine-learning library was run, once and by hand: the example's network as an ONNX file in ONNX Runtime 1.32, installed only in a `.venv` of the project and named with `python`; the robot got home as it does with numpy. PyTorch, a large model and a graphics card were not tried.
* No downloaded model file was tried: those in the tests are written by the tests.
* The page was driven in headless Chromium on Linux, by keyboard. A real game controller, Safari, Firefox and Windows were not tried, nor the view inside a chat client.

## Left for later

* **What a script's `show` can show** is rigid movement, colour and size; **a person's controls** are keys, sliders and a game controller; **the person's own view** follows one thing. All three are to be opened to the file.
* A person driving is on one computer, with no sound or force.
* Animated model files (a walking figure is moved by hand); sound; a tyre model; deformable ground. MuJoCo's own flexes, height fields and tendons can be added in `build`, but the page does not draw a flex or a tendon.
* Sweeps of a world over many seeds or conditions are a loop in a script (`query("motion", world=...)`), one after another, not side by side.
* Running the same controller on a real board, and replacing estimates with a log from the real thing.
