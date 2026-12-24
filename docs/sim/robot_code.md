# A robot's own code drives the simulated machine

A project's programs, in any files, packages, processes and languages, drive the machine in `motion`
(and in `coupled`'s `motion`). The simulation connects to them; it does not say how they are written.
An agent asks it of `run_code` ({query: "motion", args}), never of `simulate`: the code is the
project's own and runs **unfenced**, as any program the person starts would.

The one-file form with `step(t, sensors, state)` ([controller.md](controller.md)) is unchanged.

## The seam, and why it is general

A robot's program meets the world in three places: it reads sensors, it commands actuators, and it
waits. Everything else (its files, classes, threads, messages, language) is its own business. So the
seam is those three things and nothing more, as lines of text over a local TCP socket, which every
language and every process can open:

| The program sends | It gets | |
|---|---|---|
| `hello <key> <name> <pid>` | `ok <t> <dt> held` or `wall` | its turn to begin |
| `read <sensor>` | `ok <value>` | three numbers for an accelerometer or a gyro |
| `write <actuator> <field> <value>` | `ok` | `torque`, `duty`, `volts`, `target_deg`; `value` for an output |
| `sleep <s>` or `wait <t>` | `ok <t>` | answered once the simulation is there |
| `time`, `readings`, `info`, `log <name> <value>`, `note <words>` | `ok ...` | |

`no <why>` refuses a line; `end` in place of any reply means the run is over. The address, the key and
the program's name are in its environment: `INTUITION_SIM` (host:port), `INTUITION_SIM_KEY`,
`INTUITION_SIM_PROGRAM`. A space in a name is `%20`. The rest of the protocol (waiting for a message as
well as for a time) is in the head of `controller_programs.py`.

What follows from choosing this seam:

- **Time is part of it.** The physics takes a step only while every program waits for a later instant.
  So a program may take a microsecond or a second to compute, on a busy computer or an idle one, and
  the run is the same. Programs whose instant has come go one at a time, in the call's order, so what
  they send each other repeats too.
- **The robot's code needs no line for it.** Where a program meets its hardware there is a driver
  (`hardware.py`, `hal.c`). The simulated one goes there: chosen by the program
  (`import intuition_sim` fails on the real machine), linked in its place (C), or put in its place by
  the call (`replace: {"robot.hardware": "sim/hardware.py"}`).
- **A Python program's time needs no line either.** Its `time.sleep`, `time.monotonic`, threads, locks,
  queues, asyncio, sockets, pipes, `subprocess` and `multiprocessing` keep simulated time as they
  stand: `robot_seam/sitecustomize.py`, found through `PYTHONPATH`, does it before the program's first
  line, in its child processes too. That layer is a convenience built on the seam; the seam does not
  need it, and a C program uses none of it.
- **Nothing is refused for being unusual.** What cannot be held to the clock is left to run, and the
  answer says so, with the line it was waiting at (`not_held`). `clock: "wall"` is there for a program
  that cannot be held at all: the physics keeps pace with the computer's clock instead.

Considered and not taken: a `step()` callback per task (it prescribes the program's shape), shared
memory or a C library (one per language and platform), a preloaded library that intercepts the
system's clock for every binary (one per platform, and statically linked programs escape it), and running everything against the wall clock only (no run would repeat).

## Calling it

Each goes in `run_code` as {query: "motion", args: {duration_s, controller: {...}}}. `sensors` and
`actuators` are wired once for the machine; every program sees all of them.

```python
WIRES = {"sensors": {"q": {"kind": "encoder", "joint": "Shoulder"}},
         "actuators": {"shoulder": {"kind": "dc", "joint": "Shoulder", "motor": "electrical:M1"}}}

{"file": "controllers/arm.py", **WIRES}                          # one step() called at its rate
{"programs": {"main": "python -m robot"}, **WIRES}               # a package with its own loop
{"programs": {"main": {"run": "python -m robot.main", "folder": "src", "env": {"MODE": "test"}}},
 "replace": {"robot.hardware": "sim/hardware.py"}, **WIRES}      # its driver swapped for the run
{"programs": {"inner": {"file": "loops/torque.py", "rate_hz": 1000},
              "outer": {"file": "loops/plan.py", "function": "tick", "rate_hz": 50}}, **WIRES}
{"programs": {"sense": "python nodes/sense.py", "drive": ["build/drive"]}, **WIRES}   # C beside Python
{"programs": {"main": "python -m robot"}, "clock": "wall", **WIRES}
```

```python
# src/robot/main.py: the robot's code, the same on the machine
import time
from robot import hardware
while True:
    hardware.drive(0.05 * (30 - hardware.angle()))
    time.sleep(0.002)

# sim/hardware.py: takes the place of src/robot/hardware.py in a run
import intuition_sim as sim
def angle(): return sim.read("q")
def drive(duty): sim.write("shoulder", duty=duty)
```

`intuition_sim` has `read, readings, write, log, info, now, sleep, wait_until`. A C program's whole
simulated driver is about 30 lines (`tests/test_dyn_programs.py`, `firmware/hal_sim.c`).

Fields of a program: `run` (text or list) or `file` + `function` + `rate_hz`; `folder`, `env`;
`connections`, how many of its processes speak to the simulation (1; 0 for a helper that never does and
is not waited for); `on_exit`, `"stop"` (a failure ends the run) or `"go on"`. Fields of the controller:
`programs, clock, replace, python, seed, step_limit_s` (10: seconds a program may compute before the run
says why), `start_limit_s` (60, before its first wait), `sensors, actuators, outputs`.

**Which Python.** `python` in a `run` is the project's `.venv`, `venv` or `env` when it has one, else the
simulation's own; `controller.python` names another (a path, or `"engine"` for the simulation's). The
answer says which ran and why. This holds for the one-file form too, so a project with a `.venv` now
runs its `controllers/*.py` in it. Python 3.9 or later.

**Imports, edits and errors.** A program imports as from its folder in a terminal. A file with `step()`
finds modules beside it, in the project's root and in `src`. Project code is compiled from source at
every run: Python's own cache misses an edit of the same length in the same second. An error names the
file and line in whatever module it was, for a program with its exit code.

**The end.** When the run is over a program gets `KeyboardInterrupt` (like Ctrl-C) and 1 s to finish,
then is stopped, with every process it started. If the engine itself is killed a small watcher stops
them.

## Sensors

| Kind | On | Reads |
|---|---|---|
| `encoder`, `tachometer` | `joint` | deg or mm, and per second; in whole counts with `counts_per_rev` or `counts_per_mm` |
| `accelerometer` | `body` or `part`, `at` | [x, y, z] m/s2, as a real one: +g up at rest, 0 in free fall |
| `gyro` | `body` or `part` | [x, y, z] deg/s |
| `distance` | `body` or `part`, `at`, `along`, `max_mm` | mm to the nearest other part or the table |
| `switch` | `joint` with `above` or `below`; or `part` with `against` | 1 or 0 |
| `force` | `part` with `against`; or `joint` | N of contact; or the joint's load, N*m or N |
| `current` | `actuator` | A in the winding over the last physics step |
| `temperature`, `signal` | `of`, a formula | another simulation's value, in `coupled` only |

`at` and `along` are in the design's axes as built, and so are an accelerometer's and a gyro's: they turn
with the part. Each takes `rate_hz`, `delay_s`, `bias`, `noise_rms`, `resolution`, `range` when stated;
one that states none is exact, and the answer lists it as ideal. A sensor's noise comes from the
run's `seed` and its own name, so adding another sensor does not change it.

## Validation (2026-12-24, macOS on arm64, dt 0.5 ms unless said)

| Case | Against | Measured |
|---|---|---|
| a package; step() as a program; threads and a queue; asyncio with a thread pool; multiprocessing spawn, fork, forkserver; a child read through a pipe; a C program; C beside Python | the same law as one step() file, 500 Hz, 0.5 s | 0 deg apart at every sample |
| two programs over UDP, one blocked in `recv` | the same | 0 deg over 0.5 s; 1e-6 deg over 5 s |
| a package on the real kernel, the two-link arm | the step() file | 0 deg over 0.4 s |
| two rates, 50 and 250 Hz, as threads and as two programs | the recursion by hand | 5e-7 deg (its rounding) |
| the same seed twice; another | | 0 apart; differs |
| 6 UDP and 4 multiprocessing runs with three other processes busy | each other | 0 apart |
| `clock: "wall"`, 0.6 s | the held run | took 0.66 to 0.68 s; settles at the same angle; not repeatable by nature |
| accelerometer held at 0 and 30 deg | g cos, g sin of the joint's own angle | within 1e-4 m/s2 |
| accelerometer 80 mm out, 20 rad/s2 up to 10 rad/s | w² r, a r | -8.0, 1.6 m/s2: exact to 1e-9 |
| gyro at 10 rad/s | 572.9578 deg/s | 572.9578 |
| a 300 mm drop, 0.15 s in, dt 1 ms | 0 m/s2; 189.675 mm | 0; 188.940 (the integrator's g t dt/2 = 0.735) |
| contact force of a 50 g block standing | 0.490333 N | 0.490333 N |
| a held joint's load | m g L = 0.0980665 N*m | 0.0980665 |
| motor current | the answer's own series | the same, one step later |
| noise_rms 0.2, 2000 samples | 0.2 ± 0.0095 | 0.196 |
| rate loop on a wheel, reading 10 ms late: edge of stability | 2 cos(nπ/(2n+1)) J/dt | dies out at 0.98 of it, grows at 1.02 (swing in the last quarter of 3 s over the third: x0.36, x2.75) |
| the same, 40 ms late | the same | x0.75 at 0.98, x1.29 at 1.02 |

Eleven deliberate breaks (centripetal term, gyro unit, distance limit, one step more delay, a noise stream
shared between sensors, contacts not summed; the start of a child not still, the seed, the source cache,
the question before time moves, the watcher) each failed a check of its own.

**Time taken.** A turn (read, compute, write, wait) costs about 0.2 to 0.4 ms. 5 s at 500 Hz: step()
0.4 s, package 0.6 s, C 0.5 s, threads 1.7 s, multiprocessing 1.6 s, two programs over UDP 4.5 s (each
message is given 1 ms of real time to arrive).

## What of a normal program does not keep simulated time

| What | What happens |
|---|---|
| computing | takes no simulated time: a processor that is too slow is not seen. A `sleep` for the time it takes on the real one puts it in |
| waits inside a library's C code: pyzmq, gRPC, uvloop, rclpy, a raw `epoll` or `kqueue` object | time stands still until it ends, or after `step_limit_s` goes on without it: `not_held`, with the line |
| `signal.alarm`, `setitimer`, threads a C library starts | run on the computer's clock |
| another computer, or TLS | time stands still while it waits; the answer is as repeatable as the other end |
| `os.system`, `open()` of a FIFO | time stands still until it returns |
| `os.urandom`, `secrets`, `uuid4`, numpy's `default_rng()` with no seed | not seeded, so the run does not repeat |
| a loop that never sleeps | moved on one physics step after 900 looks at the clock or the machine at one instant (1000 calls from another language) |
| a program not in Python | its own clock and sleeps are the computer's: it asks the seam for time (`time`, `sleep`) |

With `clock: "wall"` a program is also as late as this computer makes it: a `time.sleep(0.002)` loop came
round every 3.3 ms on the Mac used here, and later under load. A loop with little margin at 2 ms went
unstable that way (its limit was 3.5 ms). That is this computer's timing, not the robot's.

An instant asked for falls on the physics step at or after it; 5 % of a step early counts as on it,
because `time.time()` is good to 2.4e-7 s. `time.time()` starts every run at 2026-01-01 00:00 UTC.

## What others would need (not built)

- **C or C++ firmware for a chip.** Compiled for the computer against a simulated driver, as the test's
  C program: works today when the firmware has a hardware layer to replace. Vendor drivers (STM32 HAL,
  Arduino, ESP-IDF) would each need a version of theirs over the seam, with the timer interrupts and
  an RTOS's tick driven by `wait`. The real binary needs an emulator (Renode, QEMU) whose virtual
  time is stepped by `wait` and whose peripherals read and write over the seam: that would also give
  the chip's own computing time, which nothing here does.
- **ROS 2.** One node beside the others, on the seam: it publishes `/clock` and the sensors' topics and
  subscribes to the commands, the nodes having `use_sim_time`. That runs unchanged nodes, but `/clock`
  only tells the time, it does not wait for them: a run repeats only if the bridge holds each step
  until the nodes' answers for it have come. rclpy and rclcpp wait in C, so the Python layer does not
  hold them; use `connections: 0` for the nodes and let the bridge be the one that is waited for.
- **Cameras.** A renderer of the design's shapes and looks at a sensor's pose (MuJoCo has one; it needs
  a graphics context, and only the collision shapes are in its model today), the lens and the sensor
  (field of view, distortion, exposure, rolling shutter, noise), and a way to carry frames: text lines
  are wrong for them, so shared memory or a binary reply. Lighting and texture decide whether vision
  code behaves as on the machine, and nothing here could verify that.

## Not verified

- Nothing has been compared with a real robot, sensor or motor, and no live agent has used it.
- Linux and Windows are untested. On Windows a stuck program's line is not found.
- pyzmq, gRPC, uvloop, rclpy and ROS 2 were not run: that they cannot be held is from how they wait.
- C++, Rust, Go and Node were not run; C was.
- Python 3.9.6, 3.12 and 3.14 were run on macOS; the others not.

## Known limits

- In `coupled` with its step check the programs run twice, so files they write are written twice.
- `distance` and contacts see the convex collision shapes, so not a hole or a hollow.
- A sensor's axes are the design's as built: a tilted chip needs its turn in the program.
- No position, magnetic or pressure sensor; no pins, buses or their timing.
- Processes that a shell script starts are not waited for beyond the first unless `connections` says how
  many. A helper started by a program that never speaks costs up to 3 s of real time, once.
- A `multiprocessing` child may print a `KeyboardInterrupt` traceback when the run ends.
