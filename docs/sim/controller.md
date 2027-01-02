# The controller in the loop: `motion` with a `controller`

An agent asks it of the tool `run_code` ({query: "motion", args}), not of `simulate`, which only reads ([script.md](script.md)).

`CONTROLLER_SIM.md` steps 1 to 3, level 1 (the person's own Python, run
against the simulated mechanism). Built 2026-12-09. Steps 4 to 6 of the note
(the other sensors, the `electrical.json` pin and rail binding) are not built.
Any other sensor, with its own noise, rate and delay, is a function in a world
file since 2027-01-01 ([world.md](world.md)).

## What was built

| File | What |
|---|---|
| `kernel/athena_kernel/controller_host.py` | The child process. It runs the person's `controllers/<name>.py` under `python -I` and speaks one JSON line each way per control step. The controller's own prints go to stderr, so stdout stays the protocol. |
| `kernel/athena_kernel/dyn_control.py` | The engine side, loaded by `dyn_engine.py` inside the MuJoCo process. `Loop` starts the host and runs `setup`, calls `step` every `period` physics steps and holds the commands in between (zero-order hold), and reads the sensors. `Actuator` turns a command into joint torque, with the motor's limits and its current. It also writes the report and the series. |
| `kernel/athena_kernel/controller_inputs.py` | FreeCAD-free rules. It reads the `controller` argument: file, rate, seed, step limit, sensors and actuators. It also reads the motor figures for `dc` and `servo` (through `motors.py`) and a transmission. It writes the assumptions, the summary lines and the `ideal` list. |
| `kernel/athena_kernel/dyn_engine.py`, `motion.py` | The hooks. An actuator is an MJCF `<motor>` whose `ctrl` is set every physics step. A rotor is reflected through the gear as `armature` = N² J. `motion` refuses a wrongly shaped controller in a sentence, reads a motor that lacks figures as NOT MEASURED, and adds the controller block to the answer. |
| `controller_settings.py` | The project side. `file: "controllers/<name>.py"` (or a bare name) is resolved in the project folder before the call reaches the kernel. A file that is not there is refused, naming the controllers the project has. |
| `motor_settings.py` | `actuators[*].motor` may be `"electrical:<id>"`, `{component}` or `{body}`. These resolve as `drive`'s motors do (`for_call`). |
| `tests/test_dyn_controller.py`, `test_controller_inputs.py`, `test_kernel_controller.py`, `test_motor_settings.py` | Hand-worked answers. The engine test SKIPS without `mujoco`, and the kernel test SKIPS without a kernel. |

## Calling it

```python
# controllers/arm.py, the person's own code
RATE_HZ = 500

def setup(io):
    return {"target": 0.6}           # becomes `state` for every step

def step(t, sensors, state):
    e = state["target"] - sensors["q"]
    log("error", e)
    return {"shoulder": {"duty": max(-1, min(1, 4 * e - 0.2 * sensors["w"]))},
            "wrist": {"target_deg": 30 if t > 0.5 else 0}}
```

```python
llm.measure("motion", duration_s=2, controller={
    "file": "controllers/arm.py", "seed": 1,           # rate_hz would win over RATE_HZ
    "sensors": {"q": {"kind": "encoder", "joint": "Shoulder", "counts_per_rev": 4096,
                      "source": "datasheet: AS5600"},
                "w": {"kind": "tachometer", "joint": "Shoulder"}},
    "actuators": {
        "shoulder": {"kind": "dc", "joint": "Shoulder", "motor": "electrical:M1",
                     "transmission": {"reduction": 20, "efficiency": 0.7,
                                      "source": "datasheet: gearbox"}},
        "wrist": {"kind": "servo", "joint": "Wrist", "motor": {"type": "servo",
                  "stall_torque_kgf_cm": 1.8, "sec_per_60deg": 0.1, "voltage_v": 4.8,
                  "source": "brief"}},
        "elbow": {"kind": "torque", "joint": "Elbow", "max": 0.5}}})
```

There are three commands. `torque` takes `{torque}` in N*m, or N on a slider,
clipped at `max` when one is stated. `dc` takes `{duty: -1..1}` or `{volts}`;
volts are clipped at the motor's voltage. `servo` takes `{target_deg}`.

A joint has either a drive or one actuator. A joint with neither is free, as
before. Units, as everywhere in `motion`, are degrees and mm. A sensor reads
in degrees and deg/s (or mm and mm/s on a slider), quantised to the stated
counts.

**It need not be Python, or this Python.** `python: ".venv/bin/python"` beside `file` runs it with an interpreter of the project's, with whatever is installed there, a machine-learning library for one. `command: ["node", "controllers/arm.js"]` with a `rate_hz` in place of `file` is a program in any language. It is started in the project and reads `{"setup": {sensors, actuators, outputs, rate_hz, dt_s, seed}}`, answers `{}`, and then for each `{"t": ..., "sensors": {...}}` writes its commands, or `{"commands": {...}, "log": {name: value}}`. A picture or another large array comes as `{"array": base64 of little-endian bytes, "dtype", "shape"}`. What it writes that is not JSON is something it printed.

**Several.** `controllers: {name: {...}}` runs more than one on a design, each a process with its own rate and sensors, and every other design in a world has its own ([world.md](world.md)).

Inside `simulate("coupled")` only ([coupled.md](coupled.md)), a sensor may also be `{kind: "signal", of: "=heat.Board"}`, any formula there, as a thermistor or a flow sensor would read it; and `outputs {fan: 0}` names what else the code sets, by returning `{"fan": {"value": 1}}`, for the other simulations to read as `output.fan`. On its own, `motion` refuses both and says where they belong.

## How it works, and the decisions

- **One process each.** MuJoCo runs in its own process (`dyn_engine.py`, as
  before). The controller runs in a second process, started by the first.
  There is one pipe round trip per control step, read with `select` and a
  time limit.
  - `setup` gets `START_LIMIT_S` (20 s) and each `step` gets `step_limit_s`
    (default 1 s, the caller's to raise). A step past its limit kills the child.
  - The answer is the run up to that instant, `stopped` with the limit, and
    "nothing after it is known".
  - A raise gives the same: the controller's line, the error, the stage
    (`import`, `setup` or `step`), the time and the traceback.
- **The rate.** The period is `round(1 / (rate * dt))` physics steps. When
  that does not hit the asked rate exactly, `rate_note` says which rate ran.
  Commands are held between calls (zero-order hold), as a microcontroller's
  PWM register holds them.
- **Unfenced.** This is the owner's decision (`CONTROLLER_SIM.md` §10.3). The
  controller is the person's own code, as `build` runs their parts, and it is
  not the agent's sandbox. It runs with `-I`, in the controller's own folder,
  with `random` and `numpy` seeded from `seed` (default 0).
- **The DC motor** is `motors.py`'s linear model at the joint's speed:
  - τ_motor = duty·Ts − (Ts/ω0)·ω_motor, which is `torque_at_speed`;
  - joint torque = N·η·τ_motor;
  - current = |τ_motor|/Kt + i0, which is `current_for_torque`.
  - Saturated means |duty| = 1.
  - There is no inductance (`motors.NO_INDUCTANCE` is said). A rotor inertia
    is reflected as N² J.
- **The hobby servo is voltage-driven.** duty = clip((kp·e − kd·ω)/Ts, ±1)
  and τ = `torque_at_speed(ω, duty)`. The gains are the stated ones, else
  `motors.GUESS_ERROR_DEG`, named as a guess. Saturated means the unclipped
  duty is past ±1.
  - This differs from `motors.servo_torque`, which clips torque to the
    envelope and has no damping until it saturates: stated gains on a
    pendulum oscillated under it.
  - Driving the duty lets the motor's own back-EMF slope damp the loop at
    every speed. It matches how a servo's H-bridge works.
  - `motors.py` is unchanged.
- **Source tags as everywhere.** A motor figure, a gain or a reduction with no
  source is used, kept as a `guess` and named. A transmission with no
  efficiency is taken as 1 and said. A motor that lacks its stall torque or
  no-load speed, a dc motor with no voltage, or a component that does not
  resolve makes the run NOT MEASURED, naming what to add. Refused, in a
  sentence naming what exists:
  - an unknown actuator, sensor or joint;
  - two drivers on one joint;
  - an efficiency above 1;
  - a controller file that is not there.
- **The answer is whole** (FULL_ANSWERS.md): summary and assumptions first.
  - `controller` holds the file, rate, period, step count, seed, and
    `host_step_us` (mean, median, max) with `round_trip_us` and the sentence
    that this timing says nothing about a microcontroller.
  - It also lists every clipped or ignored command with its first time and
    count, the `log()` names, what the controller printed (2000 characters),
    and `ideal`.
  - Each actuator in `table["actuators"]` gets the torque's peak, mean and end
    values, `saturated_fraction` and `saturated_first_t_s`, and the current's
    peak, mean and end values. A `torque` actuator has no current, and
    `current_why` says so.
  - The series file adds `controller` (the sensors as read, the commands, the
    logs) and `actuators` (the torque, the saturation and the current at each
    sample).

## Validation (measured on this machine, Linux, MuJoCo from `tools/cloud_setup.sh`)

| Case | Expected | Measured |
|---|---|---|
| PD controller vs the `servo` drive, same gains, hand-made pendulum, control at 5 kHz (= every physics step) | same series | difference 0 at every sample |
| the same with control at 1 kHz (held 5 steps) | close, not equal | worst 0.0037 deg |
| PD vs `servo` on `_arm_fixture`'s two-link arm (real kernel, elbow held) | same series | worst 1e-6 deg, elbow 5.7e-8 deg, torque 2.5e-7 N*m (solver tolerance of the held joint) |
| controller that raises at t = 0.3 | run to 0.3, line 5 | stopped at t = 0.3, line 5, `step` |
| controller that hangs, `step_limit_s` 0.5 | cut, said | cut at the limit, about 0.76 s of wall time |
| free wheel at full duty: no-load speed, time constant J R / (Kt Ke) = 0.01 s | ω0, τ = 0.01 | continuous-time error 0.371 rad/s (under 0.5 %); against the discrete recursion 8.7e-9 |
| wheel held stalled at full duty | stall torque, stall current | 0.01 N*m, 1 A |
| `{volts: 3}` on a 6 V motor | ω0 / 2 | ω0 / 2; `{volts: 9}` clipped, first at 0.15 s |
| 10:1 at 80 %, rotor 4e-7 kg m² reflected | τ = 5.125e-3 s | 63.2 % of the end speed at 0.0052 s |
| servo sag, stall 0.05 N*m, target only | settles where m g L cos q = limit, q = 59.3456 deg | 59.3456 deg, torque 0.05000001 N*m, saturated from 0.046 s (0.9923 of the run) |
| servo with stated kp 0.1 / deg | sags by the stated gain | 0.98052 of the hand-worked sag |
| dc actuator from `electrical.json` M1 on the arm (20:1, η 0.7, real kernel) | runs, motor from the component | shoulder ends -25.12 deg, mean current 0.719 A |
| servo S1 found by its `body` (real kernel) | settles against its stall | 35.713 deg against 35.720 hand-worked, end current 0.7 A |

Four mutations were each caught by `test_dyn_controller`:
- the hold removed: 12 failures;
- the armature dropped: 2;
- the DC motor's back-EMF term removed: 11;
- the servo driven by torque clipping instead of duty: 1.

## Not verified

- **No bench comparison.** Nothing here has been compared with a real motor,
  servo, encoder or build.
- **Not modelled:**
  - friction at rest, backlash, a servo's dead band, a driver's current
    limit, a battery's sag and the motor's inductance;
  - a servo's travel limit, beyond the joint's own limits.
- Gear trains are couplings, so a geared joint shows no chatter.
- The efficiency is applied the same way when the load backdrives the motor.
- **Sensors are ideal** apart from quantisation: no noise, bias, latency or
  rate of their own. `imu`, `switch`, `distance`, `force` and `current` are
  step 4 and are refused, saying so.
- **No `electrical.json` binding.** There are no pins, and no rail current
  over time (step 5). A motor's current is per actuator only.
- **`dc` and `servo` are revolute only.** A cylindrical joint with a
  controller is untested.
- **Timing is the host's.** `host_step_us` is this computer's time for
  `step()` and the pipe. It says nothing about a microcontroller's.
- **No security boundary.** The controller is unfenced: it is the person's
  code, run as `build` runs theirs.
- **No live agent run** has written or used a controller through Claude Code.
