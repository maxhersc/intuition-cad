# Running a project's control code on the simulated hardware

Status: **steps 1 to 3 built** (2026-12-09; `docs/sim/controller.md`): the controller
process, `encoder` / `tachometer` sensors and the `torque`, `dc` and `servo`
actuators, with the surface lines of step 6. Steps 4 and 5 (the other sensors, the
`electrical.json` binding) are not built. The owner approved the note with its own
defaults for section 10 (questions 1 to 3).

## 1. What this is for

A person building a robot, a gripper, a balancing thing or a pan-tilt camera
with Claude Code designs the parts here and writes the code that moves
them. Today the code is first tested when the parts are printed and wired up,
and that is also when it fails. The simulator can already move a design in time
(`simulate("motion")`, MuJoCo), but only with drives it chooses itself: a hold,
a path, a stated torque, or its own built-in position loop. There is no way to
put the person's code in charge, and no sensor for code to read.

The proposal is that the person's control code runs IN THE LOOP: at its own
control rate it reads simulated sensors, commands simulated motors, and the
physics answers. The answer is what `motion` already gives (each joint against
time, loads, the base leaving the table, collisions on the exact solids, the
energy balance), plus what the code commanded against what happened, where a
motor ran out of torque, and the current each motor and each rail drew.

The client's agents then do what they already do with `stress` or `print`:
change the design or the code, run again, compare. Nothing here judges whether
the behaviour is right; the answer states what happened.

## 2. Three levels, and the one to build

1. **A Python controller in the loop (build this).** The person's
   `controllers/<name>.py` is a plain function called at a stated rate. It is
   the logic of the firmware, not the firmware.
2. **The real firmware in an emulator (later, not in this note's steps).** An
   AVR, RP2040 or STM32 build runs in simavr or Renode as a separate program,
   as `gmsh` and `ccx` are run (simavr is GPL, Renode MIT; the release decision
   is the owner's, as for those two). Its GPIO, PWM, ADC and I2C are mapped to
   the same sensors and actuators as level 1. The hard part is keeping the
   emulator's clock and the physics in step; it is a large build, and it is
   only worth starting once level 1 shows people use this.
3. **A MicroPython shim (a possible middle step, not proposed yet).** A
   MicroPython or CircuitPython program is real firmware AND Python. A `machine`
   module whose `Pin`, `PWM`, `ADC` and `I2C` talk to the simulation, and a
   `time.sleep` that waits for simulated time, would run such a program's
   `while True:` loop almost unchanged. Worth a look after level 1, because the
   sensors and actuators would be the same.

The boundary that matters is the same for all three: **named sensors and
actuators**. Level 1 fixes that boundary, so the other two can be put behind it
later without changing what the answer says.

## 3. The controller

```python
# controllers/arm.py
RATE_HZ = 200                      # how often step() is called, simulated time

def setup(io):                     # once, before t = 0; io lists the names
    return {"i": 0.0}              # any state the controller keeps

def step(t, sensors, state):
    err = 30.0 - sensors["shoulder_enc"]
    state["i"] += err / RATE_HZ
    return {"shoulder_motor": {"duty": 0.02 * err + 0.001 * state["i"]},
            "gripper": {"target_deg": 40 if t > 0.5 else 0}}
```

- `sensors` is `{name: value}`, the readings at the start of this control step
  (after any stated latency, section 4).
- The return value is `{actuator: command}`. An actuator not named keeps its
  last command. A command it cannot take (a `duty` above 1, a name that is not
  an actuator) is clipped or ignored and SAID in the answer, with the first
  time it happened; the run goes on.
- `log(name, value)` (in scope) adds a trace to the series file, so the code's
  own internal numbers (an error, an integrator, a state machine's state) sit
  beside the physics.
- The commands are held constant between control steps (zero-order hold), as on
  a microcontroller.
- A controller that RAISES stops the run there. The answer is everything up to
  that instant, plus the error, the line and the simulated time. That is a
  result, not a refusal.

**Where it runs.** In a process of its own, started by the engine with
`python -I`, talking over a pipe: one round trip per control step. The engine
already loops in Python at about 40 µs a step. A control step at 1 kHz for 2 s
is 2,000 round trips, roughly 0.1 to 0.2 s more. Running it in its own process
means a controller that hangs or crashes never takes the engine or the kernel
with it, and it gets a time limit of its own. It is the person's own code in the
person's own project, so it is NOT fenced the way an agent's kernel script is
(`sandbox.py`); it may import what the project's Python has. This is the
person's code on the person's machine, as `python controllers/arm.py` would be.
It is not a security boundary, and the note says so.

How long `step()` took on this Mac is reported. It says nothing about how long
it takes on a microcontroller, and the answer says that too.

## 4. Sensors

Each one is named in the call (section 6) and reads the simulation through
MuJoCo's own sensors or the engine's state:

| kind | reads | stated by the caller |
|---|---|---|
| `encoder` | a joint's angle (deg) or travel (mm) | `counts_per_rev` (quantised) or none (exact) |
| `tachometer` | a joint's speed | as `encoder` |
| `imu` | acceleration (m/s², gravity included, as a real one) and angular rate (deg/s) on a body, in a frame at a point on it | the point and the frame |
| `switch` | true while a joint is past a value, or while two named parts touch | the joint and value, or the two parts |
| `distance` | the distance along a ray from a point on a body to the first other body (or the table) | point, direction, range |
| `force` | the load a joint carries along its axis (the existing `drive_*` / load series) | the joint |
| `current` | an actuator's current (A), when its motor model gives one | the actuator |

Every sensor takes optional `noise` (standard deviation, in the sensor's
units), `latency_s`, `bias` and `rate_hz`, each with a source. **None stated
means ideal**: no noise, no delay, read every control step. The answer says
which sensors were ideal, because an ideal sensor is the biggest reason a
controller works in simulation and not on the bench. Noise is drawn from a
seeded generator; the seed is stated and in the answer, so a run repeats
exactly.

## 5. Actuators

These are the drives `motion` already has, plus the one its note lists as not
built:

| kind | command | model |
|---|---|---|
| `torque` | `{"torque": N*m}` (N on a slider) | as stated, clipped to a stated `max` |
| `dc` | `{"duty": -1..1}` or `{"volts": V}` | `motors.py`'s DC motor at the joint's speed: torque = Kt (V − Ke ω)/R − friction, through the stated transmission; gives current. This is the "DC motor's speed-limited torque as a `motion` drive" that `docs/sim/dynamics.md` lists as not built. |
| `servo` | `{"target_deg": x}` | `motors.py`'s hobby servo: its own position loop (gains stated, else the guess `motors.GUESS_ERROR_DEG`, named), its stall torque and speed as limits; gives current when a stall current is stated |

A DC motor or servo is a `motors.py` figure set: from the call, or from an
`electrical.json` component through `motor_settings.for_call`, exactly as
`simulate("drive")` gets one today.

## 6. The call

`simulate("motion", {...})` with one new argument. A joint's existing `drive`
still works; a joint named by a controlled actuator must not also have one.

```json
{"controller": {
   "file": "controllers/arm.py",
   "rate_hz": 200,
   "seed": 1,
   "sensors":   {"shoulder_enc": {"kind": "encoder", "joint": "shoulder",
                                  "counts_per_rev": 4096, "source": "datasheet: AS5600 p.1"},
                 "tilt":         {"kind": "imu", "body": "Base", "at": [0, 0, 20],
                                  "noise": {"value": 0.02, "source": "guess"}}},
   "actuators": {"shoulder_motor": {"kind": "dc", "joint": "shoulder",
                                    "motor": "electrical:M1"},
                 "gripper":        {"kind": "servo", "joint": "jaw",
                                    "motor": {"stall_torque_nm": ..., "source": ...}}}},
 "duration_s": 2.0}
```

The file is read from the project. `rate_hz` in the call wins over `RATE_HZ`
in the file. A sensor or actuator can instead name a component pin in
`electrical.json` (`"pin": "M1.A"`), and then its rail is known, so the rail's
current against time and its peak go into the answer beside `power`'s static
sum. That binding is step 5; the call works without it.

As everywhere: a figure with no source is kept as a `guess`, used, and named.
Only a name that is not there (a joint, a body, a file, a component) or a wrong
shape is refused, in a sentence naming what exists.

## 7. The answer

Summary and assumptions first, then the numbers, whole over MCP (FULL_ANSWERS.md):

- what `motion` already answers;
- per actuator: command against time, delivered torque, **the fraction of the
  run it was saturated** (a duty at ±1, a servo at stall, a torque at its max)
  and when it first was, peak and mean current;
- per sensor: what it read (into the series file);
- per rail (with the `electrical.json` binding): current against time, peak,
  mean, against the supply's stated maximum;
- the controller: how many steps, how long `step()` took on this Mac, every
  clipped or ignored command, an exception with its line and time, the `log()`
  traces (in the series file);
- what is IDEAL: each sensor with no noise or latency stated, gear links as
  couplings rather than teeth, MuJoCo's soft contact, no backlash or deadband
  unless stated, the controller's timing being the host's.

No verdict. `motion` has no acceptance kind yet, and this adds none. A kind
such as "joint X within Y of target after Z s" is a later question for the
owner.

## 8. Steps (each its own commit, with tests)

1. **The controller process and protocol**, with `torque` actuators and
   `encoder` / `tachometer` sensors only. Test: a PD controller on the
   hand-made pendulum gives the same series as the existing `servo` drive with
   the same gains, to the step's precision; a controller that raises at t = 0.3
   returns the run up to 0.3 with the line; a controller that hangs is cut by
   its time limit and said.
2. **The `dc` actuator** (the missing DC drive), from `motors.py`. Test: a free
   wheel at full duty reaches the no-load speed with the motor's own time
   constant J R / (Kt Ke); held stalled, it gives the stall torque and current.
3. **The `servo` actuator** through `motors.py`. Test: the existing sag case
   (settles where m g L cos q = limit) through a controller that only sets the
   target.
4. **The other sensors**: `imu`, `switch`, `distance`, `force`, `current`;
   noise, bias, latency, rate, quantisation. Tests: an IMU at rest reads g; an
   IMU on a pendulum against the analytic acceleration; a bang-bang controller
   between two limit switches has the hand-worked period; a seeded noisy run
   repeats exactly.
5. **The `electrical.json` binding** (`pin`, the rail's current over time).
   Test: two motors on one rail, peak = the sum at the instant both peak, not
   the sum of their peaks.
6. **The surface**: `simulate`'s one line, `SIMULATE_DETAIL`'s help for
   `controller`, `docs/sim/controller.md` with the validation table and "Not
   verified", the CLAUDE.md line. `tests/test_athena_mcp.py` keeps every
   description in bounds; `test_contracts` keeps the prose true.

Steps 1 to 3 are the minimum that is useful (an arm moved by its own code with
real motor limits). Step 4 is what makes balancing or reacting to the world
possible.

## 9. Not verified, and will not be by these steps

- That simulated behaviour matches a bench: no comparison with a real motor,
  servo, IMU or build. Friction at rest, backlash, a servo's deadband, a
  motor driver's current limit and a battery's sag are not modelled unless
  stated.
- Gear trains are couplings at a ratio, not teeth in contact, so chatter and
  backlash in a geared joint are not seen.
- A controller's timing on a microcontroller: only the host's is measured.
- Any live agent run using it.

## 10. For the owner

1. Level 1 first, with the steps above? Or a different first slice (for
   example step 1 with the `servo` actuator before `dc`, since hobby servos are
   the common case in the benchmark arms)?
2. `controllers/` as the folder in a project (beside `parts/` and
   `assemblies/`), and should `init` make it?
3. The controller runs unfenced in its own process, as the person's own code
   (section 3). Agreed, or fence it as an agent's script is fenced?
4. Is the MicroPython shim (level 3) worth a spike after step 4, and is the
   firmware emulator (level 2) wanted at all?
