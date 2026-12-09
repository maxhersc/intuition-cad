# Motors, servos and `simulate("drive")`

`SIMULATION_DYNAMICS.md` sections 4.1 and 4.3, the static half. Built 2026-12-04.

## What was built

| File | What |
|---|---|
| `kernel/athena_kernel/motors.py` | Pure arithmetic, no FreeCAD: the DC motor, the hobby servo, gear trains by virtual work, the push range. |
| `kernel/athena_kernel/drive.py` | The `drive` query: reads `mechanics.statics`, compares with the motors, finds the tip's force. Read-only. |
| `motor_settings.py` | The project side: a component of `electrical.json` becomes motor figures before the call reaches the kernel (`llm.measure("drive", ...)`). |
| `mechanics.QUERIES["drive"]`, `llm.measure` | The two hooks. |
| `tests/test_motors.py`, `test_motor_settings.py`, `test_kernel_drive.py` | Hand-worked answers; the kernel one SKIPS without a kernel. |

## Calling it

```python
llm.measure("drive",
    motors={
        "shoulder": {"type": "servo", "stall_torque_kgf_cm": 1.8, "sec_per_60deg": 0.1,
                     "voltage_v": 4.8, "stall_current_a": 0.7, "no_load_current_a": 0.1,
                     "source": "brief: the owner's figures"},
        "elbow": "elbow_servo",                      # a component id of electrical.json
        "lift": {"body": "NemaCan",                  # or the body a component IS
                 "transmission": {"travel_mm_per_rev": 8, "efficiency": 0.4,
                                  "source": "datasheet: leadscrew"}},
    },
    payload={"mass_g": 75, "source": "brief", "body": "Link3Body", "at": [160, 18, 60]},
    sweep=True, mode="grid", steps=8,                # or a pose, or joints with from/to
    tip={"body": "Link3Body", "at": [160, 18, 60], "direction": [0, 0, -1]})
```

(The numbers above are an example of the shape, not data.)

**A motor's fields**, each a number or `{value, source}`; `source` or `<field>_source` stands for those without their own:
`stall_torque_nm` | `stall_torque_kgf_cm`; `sec_per_60deg` | `no_load_speed_rpm` | `no_load_speed_rad_s`; `voltage_v` (what the figures are stated at); `supply_v` (what it is run at; figures are moved by the DC model and called calculated); `stall_current_a`; `no_load_current_a`; `kp_nm_per_rad`, `kd_nm_s_per_rad`; `rotor_inertia_kgm2`.
Beside them: `type` (`servo` | `dc`), `count` (identical motors on one joint), `transmission` (`reduction`, motor turns per joint turn, or `travel_mm_per_rev` for a slider; `efficiency`).

**Components.** The same field names are rating names under `components.<id>.ratings` in `electrical.json`. Kind `servo` reads as a servo and `motor` as a DC motor. A figure stated in the call wins; every other keeps the rating's own source; a rating with none is a guess. A motor component the call assigns to no joint is named in `notes`. A component is never assigned to a joint by guessing.

**Other arguments** are `statics`' (`pose`, `payload`, `force`, `masses`, `extra`) and `sweep`'s (`sweep`, `steps`, `mode`), plus `time_limit_s` (30, at most 100).

## What it answers

Per motored joint: `demand_joint` (N·m, or N for a slider, `statics`' own load carried through the links), `demand_motor_nm`, `stall_motor_nm`, `of_stall`, margins at the motor and at the joint, `verdict`, `worst_pose`, `current_a` / `current_total_a` / `heat_w`, and for a servo `tracking` (the holding error under that load, with the gains and which are guessed).

| `verdict` | When |
|---|---|
| `holds` | demand within stall on the numbers stated; a guess among them is named in `why` |
| `cannot_hold` | demand over stall on the numbers stated; an unstated efficiency (taken as 1, said) only reads the demand low, so it can still fail |
| `incomplete` | a missing mass or a cut sweep; `would` says what the numbers as given show (nothing for a missing mass). Since 2026-12-08 (`SOURCES_INFORM.md`) a guess or an unstated efficiency no longer makes a verdict incomplete: both are named |
| `not_measured` | no stall torque, an unresolved component, a rotary motor on a slider with no lead |

`holds` (top level) is `true` only if every motor holds and no loaded joint lacks a motor; `false` if any cannot; else `null`.

**Rules of the numbers.**
- Efficiency is applied as the motor lifting the load (demand divided by it). That gear friction helps hold a load still is not claimed.
- A gear link's `efficiency` is read from the link record (a number or `{value, source}`, plus optional `efficiency_source`). None is 1 and said.
- Motors on one linked train share its load in proportion to their stall torques.
- Holding current is shaft torque / Kt plus the no-load current. Without a stall current it is NOT MEASURED.
- The guessed gains are: full stall torque at 5° of error (`motors.GUESS_ERROR_DEG`), and no velocity gain beyond the motor's own torque-speed slope.
- **The tip's force** is the most the stall torques allow along each direction (the six axes unless given), with gravity and the stated loads already carried, at `pose` only. `force_n: null` means no joint on the way has to turn for it. `least_n` above 0 means the motors cannot hold the pose with the tip free. A joint on the way with no motor makes it NOT MEASURED. With a guess or an unstated efficiency it is measured and the estimate named (an unstated efficiency makes it an upper bound, said; until 2026-12-08 both made it `incomplete`).

## The actuator interface for the dynamics session

`motors.py` loads by path (it needs only `structural.py` beside it). Everything is at the motor's **output** shaft, in SI; apply any transmission outside.

```python
m = motors.motor(spec)                 # never raises; m.notes says what could not be used
m.stall_torque, m.no_load_speed        # N*m, rad/s, at the run voltage; None if not had
m.damping                              # Ts / w0 = Kt Ke / R, N*m*s/rad
m.torque_envelope(w)                   # (least, most) N*m at speed w
m.torque_at_speed(w, drive=1.0)        # drive in -1..1 of the voltage
m.gains()                              # {kp_nm_per_rad, kd_nm_s_per_rad, guessed, sources}
m.servo_torque(target, angle, w)       # PD clipped to the envelope (rad, rad/s)
m.current_for_torque(tau)              # |tau| / Kt + i0, or None
m.electrical_input(tau, w)             # volts, winding current, PWM supply current, power
m.time_constant(J)                     # J R / (Kt Ke), s
m.step_response(t, J, drive=1, load=0) # (speed, angle) from rest: the known answer
motors.train(root, motions, links)     # gain and efficiency of every linked joint
```

**For a MuJoCo actuator.** The line is a force limit that depends on speed. Either a `general` actuator whose control is computed each step by `servo_torque`, or a `position` actuator with `kp`, `kv = kd`, plus joint damping `m.damping` and `forcerange = ±stall_torque`. The second is looser: it allows more than the envelope at speed. A transmission of reduction N multiplies torque by N·η and reflected inertia by N². The motor's own rotor inertia is the caller's (`rotor_inertia_kgm2`), never assumed.

**Any tracking, overshoot or settling figure must name `m.gains()["guessed"]`.** Whether it can hold or lift does not depend on them.

## What `power` would need to take a measured duty

`electrical.power` today takes each load's `typ`, `max` and `duty`, typed. A motion gives, per motor, supply current against time. To use it:

1. **A way in that does not edit the file:** `power_report(rec, measured={component_id: {avg_a, peak_a, source}})`. For a load whose pin belongs to that component, `typ = avg_a`, `max = peak_a`, `duty = 1` (the average already holds the duty), the source `calculated: motion <name>`. A figure the person typed should be shown beside it, not silently replaced.
2. **The right current.** `drive`'s `current_a` is the winding current. A PWM driver draws less from the supply while holding: `electrical_input(tau, w)["supply_current_a"]`. Report the duty from the supply figure, and size drivers and wires on the winding figure.
3. **Guesses must travel.** A current that rests on a guessed gain or mass has to arrive tagged `guess`, so the rail names it as the caller's own estimate (it read INCOMPLETE until 2026-12-08, `SOURCES_INFORM.md`).
4. **Count.** `current_total_a` covers `count` motors on one joint. A component's own `count` is not read by `drive`.
5. **Idle current** of a servo's electronics is in no motor figure. It stays a stated load.

Until then, `electrical set rails.<r>.loads` can carry the numbers by hand.

## Not wired up (files this session was not to edit)

- **The agent cannot call it yet.** `one_agent.SIMULATE_QUERIES` needs `"drive"`, and `SIMULATE_HELP` words such as: "drive: motors {joint: figures with source, or a component of electrical.json}, pose or sweep, payload, tip {body, at, direction} - whether each motor holds and lifts its load (stall torque through gear links and a stated transmission), the current to hold, a servo's sag on its GUESSED gains, and the force the tip can push with; a guess or a missing number is INCOMPLETE or NOT MEASURED." `tests/test_one_agent.py` pins the query list, and the MCP description caps apply.
- The `motor_margin` acceptance kind (`acceptance.py`).
- `power` taking the current (above), and `CLAUDE.md`'s bullet.

## Not verified

- No live model has used it, and it has not been seen in the Mac app, through the agent's `simulate` tool or over MCP.
- No motor figure in it or its tests comes from a datasheet that was read. The tests' servos are inputs chosen to have hand answers.
- The DC model against a real motor or servo: no bench measurement. Real servos have dead band, current limits and friction at rest that it does not have.
- The 5° guessed gain is a placeholder, not an estimate of any servo.
- The link `efficiency` field is read as described; the session adding it had written nothing when this was built.
- Trains with several motors on **different** joints through lossy meshes share load only approximately. No test covers two motors on different joints of one train; two on one joint is tested.
- A cylindrical joint is driven about its axis only. A ball joint gets no motor torque.
- A sweep's worst is the worst sample; nothing refines between samples. Speed on a large assembly is not measured (each pose is a full `statics` call).
- The tip force ignores moments, contact friction, structural strength and whether the base tips (`balance`).
