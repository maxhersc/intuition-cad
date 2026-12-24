# Dynamics: a design run forward in time (built 2026-12-04)

The dynamics core of `SIMULATION_DYNAMICS.md` (sections 3.2, 3.3, 3.4, 4.4 and the
dynamics rows of section 8). Motors (`motors.py`), gear efficiency, thrust, drag
and the FEM extensions belong to the other sessions; acceptance kinds and tool text
are added afterwards by the session that started this one.

## What was built

| Piece | File | What it does |
|---|---|---|
| Dependency | `requirements.txt`, `tests/run_tests.py`, `kernel_client.py` | `mujoco` 4.1.0 (Apache-2.0) and `coacd` 1.0.14 (MIT), optional, installed into the harness's Python: python.org 3.14.2 at `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3`. `kernel_client` passes that interpreter to the kernel as `ATHENA_ENGINE_PYTHON`; `AI_CAD_DYN_PYTHON` overrides it. |
| The export | `kernel/athena_kernel/dyn_export.py`, kernel request `dynamics_export` | A design as rigid parts: mass and centre from `mechanics.mass_model` (so exactly `simulate("mass")`'s, kinds and stated masses included), inertia from each exact solid's `MatrixOfInertia`, scaled to its mass and moved to the part's centre (parallel axis). Joints, gear links, loop joints, bases (on the table or fixed, by `held`'s 0.05 mm rule), each body's tessellation. Kept in a folder by a hash of the BREPs, stamps and joint records. Read-only. |
| The engine | `kernel/athena_kernel/dyn_engine.py` | Runs in a process of its own (`python3 -I dyn_engine.py request.json answer.json`), imports no FreeCAD. Builds MJCF, makes collision shapes (a convex hull, or CoACD pieces for a body whose hull is over 1.05 times its volume), settles, runs, and reports. |
| The query | `kernel/athena_kernel/motion.py`; one entry in `mechanics.QUERIES` | `simulate("motion", ...)`: reads the arguments and their sources, exports, runs the engine, re-checks contacts on the exact solids, and writes the answer and the full series. |
| Loads into stress | `kernel/athena_kernel/dyn_loads.py` | A joint's worst instant as `simulate("stress")`'s arguments, on either part, in that part's as-built frame. |
| Closed loops | `assembly.joint(..., loop=True)`, `plus.joint(..., loop=True)` | The joint that closes a loop is recorded with `loop: true`. The kernel's tree pose leaves it out; the dynamics model holds the two parts together at its origin (a MuJoCo `connect`). |

## How to call it

```python
llm.measure("motion",
    drive={"Shoulder": {"path": [[0, 0], [0.5, -60]]},       # deg (mm on a slider) against s
           "Elbow": "hold"},                                  # or {"torque": ..., "source": ...},
                                                              # {"servo": {...}}, "free"
    payload={"body": "Link2", "mass_g": 100, "source": "brief: 100 g", "at": [180, 0, 25]},
    duration_s=0.7,            # default 1
    dt_s=None,                 # default 0.0002 (see the integrator below)
    start={"Elbow": 30},       # the start pose; linked joints follow; default as built
    springs={...},     # see Springs below
    friction={"Elbow": {"value": 0.01, "source": "measured: ..."}},   # N*m (N), Coulomb
    damping={"Elbow": {"value": 1e-4, "source": "..."}},             # N*m per deg/s
    table_friction={"value": 0.5, "source": "guess: PLA on wood"},
    base="auto",               # "auto": free on the table when it stands on it; "fixed"; "table"
    masses={...}, extra=[...], # as for `mass` and `statics`
    tip={"body": "Link3Body", "at": [160, 18, 50]},           # its speed against time
    collisions=True,
    frame_acceleration={"value": [3, 0, 0], "source": "..."}, # m/s2: a machine on a moving vehicle
    gravity=True, samples=21, time_limit_s=30,                # the default; any
    load_case={"joint": "Elbow", "side": "fixed", "instant": "force",
               "faces": 'faces(at="max x")', "body": "Link1", "fixed": 'faces(at="min x")'})
```

**The drives are the interface a motor model plugs into** (`motors.py` is another
session's). Per joint:

| Drive | Meaning | What it reports |
|---|---|---|
| `"hold"` | held where it starts (an equality constraint) | `drive_*`: the torque the hold gave |
| `{"path": [[t_s, v], ...]}` | made to follow it, minimum-jerk between points (rest to rest) | `drive_*`: the torque it took (what a motor must give); `tracking_error_peak` |
| `{"torque": v or [[t_s, v], ...], "source": ...}` | a stated torque (N·m, or N on a slider), linear between points | `drive_*`: the same torque, echoed |
| `{"servo": {"target": v or [[t, v]], "kp": {value, source}, "kd": {value, source}, "max_torque": {value, source}}}` | a position loop: `kp (target - q) - kd q'`, clipped to ±max | `drive_*`: the torque it gave |
| `"free"` or not named | swings free | nothing |

To drive a joint from a datasheet, a motor model gives either a torque against time
(open loop) or a servo (target, gains, torque limit). A DC motor's speed-dependent torque
(a straight line from stall torque at rest to zero at no-load speed) is NOT a drive kind
yet; adding it is a few lines in `dyn_engine.build_xml` and `apply_controls` (a `general`
actuator whose force is limited by speed).

**Sources.** Every physical number may be `v` or `{value, source}`. No source, or one not
starting with a tag (`datasheet | brief | measured | calculated | guess`), is KEPT as a
`guess` and named in `guessed` and `warnings`, and in the summary as the caller's own
estimate; it no longer changes the status (until 2026-12-08 the status read `GUESSED`;
`SOURCES_INFORM.md`).

**The answer** (summary and warnings first):

- `status`: `measured` only when the mass is complete, the run is not cut short and the energy closes within 1 %; otherwise `INCOMPLETE`, `CUT SHORT` or `COARSE STEP`. A guessed figure is used and named, never a status. No engine or a crash: `{"measured": false, "status": "NOT MEASURED", reasons}`.
- `joints[]` per degree of freedom: `start`, `end`, `min`, `max`, `speed_peak` (deg or mm, per second); `load_start`, `load_end`, `load_peak` and `load_peak_t_s` in **statics' sign** (the torque or force the joint must hold against everything outboard of it, gravity and inertia together, read about the joint's origin); `carried_peak` and `carried_end` (force along and across the axis, moment across it: what the shaft or bearing carries); `drive_*`; `worst` (the two worst instants, whole, for a load case).
- `bases`: per base, `mode` (table or fixed), the reaction (start, end, peak, vertical min and max). A base on the table also gets `lifts_off` and its time, `rise_peak_mm` and `tilt_peak_deg`. It lifts off when a support point rises more than 0.1 mm off the table.
- `contacts`: every contact the engine saw between two parts, re-judged on the exact solids at that pose (`collision`, `touch`, `hull only`, or NOT MEASURED when the pose cannot be made). Table contacts are judged on the exact lowest point. `collisions` is the subset that is real. `excluded` lists the pairs not tested: those joined by a joint or a link, and those whose shapes touch at the start.
- `energy`: start, end, the work of every non-conservative force, the residual, and `drift_fraction` (the residual over the run's energy scale).
- `series_path`: the full series (JSON, up to 20,000 points per quantity) beside the export; `samples`: a short table.

## How it works, and why

- **Frames.** Every MuJoCo body sits at the world origin at the as-built pose, joints at their stated origin and axis. So the kernel's sign holds: positive turns the moving part right-handed about the axis, or slides it toward +axis.
- **Loads** are read from MuJoCo's `cfrc_int` of the moving body, moved to the joint's origin (`M_p = M_c + (c - p) × f`, c being the subtree centre of the tree's root), and split along and across the axis. At rest they equal `statics` to 1e-6.
- **The integrator is semi-implicit Euler, not RK4.** RK4 conserved a free pendulum's energy to 1e-9, but with MuJoCo's soft constraints (holds, links, contacts) it gave the elbow of an arm raised along a path 2.4 times the inverse-dynamics load at 1 ms and 8.8 times at 0.2 ms: the error grew as the step shrank. Semi-implicit Euler gave 0.1471 N·m at both steps, against MuJoCo's own inverse dynamics' 0.14698. `integrator: "RK4"` is still accepted in a run.
- **The default step is 0.2 ms.** Euler's energy error is proportional to the step (table below); 0.2 ms is the first step that meets the note's 0.1 % over 100 periods.
- **Constraint time constant: 10 steps** (holds, links, contacts, loops and the path loop). At 4 steps a light arm raised along a path went unstable below 0.5 ms (errors of 16 N·m).
- **A path is a stiff position loop with the path's speed fed forward.** Its gains: ω = 1 / (10 dt) on the joint's own inertia at the start, critically damped. A path was first an equality whose target jumped every step, and its forces grew as the step shrank.
- **Settling.** Every run starts from rest in equilibrium. Before t = 0, 250 steps let the holds, the path loops and the table take the weight. Free, torque and servo joints are locked meanwhile, then put back exactly where they start, and every speed is set to 0. Without it a held arm read 0.026 N·m at t = 0 where statics says 0.103: the soft hold had not yet taken the weight. A base that cannot stand starts to tip during settling, and the answer says it lifts off at t = 0.
- **Instability is caught.** MuJoCo resets a model whose acceleration is not finite and carries on as if nothing happened; the engine reads MuJoCo's own warning counter and cuts the run there (CUT SHORT, with the reason). It runs in its temp folder, where MuJoCo writes `MUJOCO_LOG.TXT`.
- **Collision shapes.** A body's hull, or CoACD pieces (threshold 0.05, at most 24) when the hull holds over 1.05 times its volume. The pieces are kept beside the export. Without `coacd`, a concave body collides as its hull, and the shape notes say so.

## Every measured validation number

All runs are on this Mac: MuJoCo 4.1.0, CoACD 1.0.14, FreeCAD 1.1.4 kernel, semi-implicit Euler at 0.2 ms unless stated. Each test's tolerance is set from these measured numbers, with room.

| Case | Known answer | Measured | Test |
|---|---|---|---|
| Box 10×20×30 steel, inertia | m(b²+c²)/12 etc. | equal to 1e-6 relative (3 axes, products 0) | `test_kernel_dyn_export` |
| Cylinder r5 h40 | m r²/2, m(3r²+h²)/12 | equal to 1e-6 | " |
| Box and cylinder in one part | parallel axis by hand | equal to 1e-6, Ixy included | " |
| Box turned 30° | R I Rᵀ | equal to 1e-6, sign of Ixy right | " |
| Export mass and centre against `simulate("mass")` | identical | identical to `mass`'s 1e-4 rounding | " |
| Pendulum 2° (100 g at 100 mm) | elliptic exact 0.634534 s | 0.634534 s | `test_dyn_engine` |
| Pendulum 90° | 0.748909 s | 0.748909 s; swings to 180° within 2.6e-5° | " |
| Pendulum 170° | 1.547740 s | 1.547741 s | " |
| Energy, 100 periods at 30° | drift < 0.1 % | 0.49 % at 1 ms, 0.24 % at 0.5 ms, **0.097 % at 0.2 ms**, 0.049 % at 0.1 ms (13 s wall at 0.2 ms) | " |
| Held level pendulum | m g L = 0.0980665 N·m | 0.0980665 (load) and −0.0980665 (hold) | " |
| Gear link r = 1/9 and r = −9, torque on A | α = τ/(J_A + r² J_B) | 2.0e-4 relative (RK4 gave 7.5e-8 and 6.1e-6); B turns r times as far to 1e-4 | " |
| Arm raised along a path, elbow held | closed form m(d−0.1)(g cos φ + α d) + I α, peak 0.113 N·m | worst error over 4 instants: 6.0e-4 N·m at 0.5 ms, 8.0e-5 at 0.2 ms, 2.3e-5 at 0.1 ms | " |
| Servo holding the level pendulum, kp 0.1 N·m/deg | sags until kp e = m g L cos e, e = 0.98052° | 0.98052°, gives 0.098052 N·m | " |
| Same servo limited to 0.05 N·m | settles where m g L cos q = 0.05, q = 59.35° | 59.346°, never over 0.050000 N·m | " |
| A gain of 1e3 N·m/deg on a light arm at 5 ms | unstable | cut short with "went unstable", `ok` false (MuJoCo resets an unstable model and carries on, so its own warning is read) | " |
| Block 40×40×80 in an accelerating frame | tips at a/g = 0.5 | tips between 0.4922 and 0.4938 (step load, soft contact) | " |
| `_arm_fixture` held at rest | statics 0.124711 / 0.024634 N·m | 0.124711168 / 0.024634305 | `test_kernel_dyn_motion` |
| Same, 100 g at the tip | by hand 0.301233 / 0.103088 | 0.301230867 / 0.103087504 | " |
| `_robot_arm_fixture` (PLA, 9 g servos, 75 g) | statics 0.121178 / 0.030482; scorer 0.12122 / 0.03049 | 0.121177865 / 0.030482259 (statics agrees with the scorer to 4.2e-5, the scorer's own STEP-reading code) | " |
| `_arm_fixture` standing on the table | `balance` margin −12.4 mm (tips) | lifts off at t = 0 (during settling) | " |
| Link2 driven down into the table | first contact at 14.597° (geometry) | 14.598°; exact solids confirm 0.024 mm below the table | " |
| Elbow path 0 → −60° in 1 s, in the clear | ends at −60° | −59.979°, lag 0.043°, no collision | " |
| Free steel bar 100×10×10, 2° | T = 2π√(I_p/(m g L/2)) = 0.518700 s (small angle) | 0.518739 s (the 2° correction is 7.6e-5); energy 1.2e-3 | " |
| Cradle (a cup), CoACD | concave | hull 1.88 × its volume; 13 pieces in 1.6–1.9 s; kept for the next run | " |
| Arm raised 60° in 0.5 s, elbow's worst force onto Link1 | about 2.25 N by hand at the path's peak acceleration | 2.241 N at t = 0.104 s; the real `stress` applies exactly it and balances it | " |
| Kernel with no engine | NOT MEASURED | NOT MEASURED, "could not be started" | " |
| Four-bar 30/90/60/100, crank 0 → 90° | analytic position equation | worst rocker error 2.6e-5° over 200 samples; 41.229619° at the end, both | `test_kernel_dyn_loop` |

Each test was broken on purpose and fails:
- `test_kernel_dyn_export`: density × 1.001 and the parallel-axis term dropped, 11 checks fail.
- `test_dyn_engine`: the load's sign flipped and the link ratio × 1.01, 5 checks fail.
- `test_kernel_dyn_motion`: the exact re-check posed at rest, 1 check fails.
- `test_kernel_dyn_loop`: the loop's `connect` dropped, 4 checks fail.

## Springs, dampers and stops (`springs.py`)

Any revolute or slider joint, or `"J:turn"` / `"J:slide"` of a cylindrical one:

```python
llm.measure("motion", springs={
    "Strut": {"stiffness": 25, "free_at": 10, "preload": 40,      # N/mm, mm, N
              "damping_compression": 1.2, "damping_extension": 3.0,   # N*s/mm (or `damping` for both)
              "stop_low": -30, "stop_high": 45, "stop_stiffness": 200,  # mm, N/mm
              "source": "datasheet: ..."},
    "Lid": {"stiffness": 0.01, "free_at": 100, "stop_high": 95},   # N*m/deg, deg
    "Latch": {"curve": [[-5, -2], [0, 0], [1, 6]]}})               # [travel from free_at, force resisting]
llm.measure("statics", springs={...})                              # where it settles
```

- **Sign.** The spring's push toward +axis on the moving part is `preload - stiffness x (value - free_at)` (or `preload - curve(value - free_at)`). `damping_compression` acts while the value rises, `damping_extension` while it falls; turn them round if the joint's axis points the other way. Each figure is a number or `{value, source}`, with `source` on the spring for those without their own; one with no tagged source is used and named in `guessed`.
- **What it is.** A spring between the joint's two parts, along (about) its axis. A spring mounted elsewhere is this only at its motion ratio, and the pulls on its mounts are not in `carried`, a load case or `stress`: state it `between` two points for those (below).
- **A force law.** `force: "=formula"` of `travel`, `speed`, `t`, `u`, `length` in place of `stiffness` and `curve`, for either kind of spring: the push it adds to `preload`. The engine reads it at each of its steps (`coupled_expr.py`; `hyst` and `lag` work, `last` does not). `u` is a number, or in `coupled` a formula held for the step. Its work is in the energy balance. `statics` asks it at speed 0 and t = 0 and integrates it from `free_at` for the energy.
- **In the engine.** A linear spring is MuJoCo's own joint `stiffness` and `springref` (the preload a shifted rest), and damping is its joint `damping`, integrated implicitly (`dof_damping` is set each step to the direction's). A curve, a preload with no stiffness and an elastic stop are explicit joint forces; the step is warned about when a spring turns more than 0.2 rad of its own swing in one. A stop with no `stop_stiffness` is a joint limit (MuJoCo's soft constraint, 10 steps): it keeps none of the impact's energy and its peak force depends on `dt_s`.
- **Energy.** What springs and elastic stops store is in the potential energy and out of the work; a damper's work is lost. A rigid stop's work is taken as the force at the step's start on the mean of the two speeds (the trapezoid read 18 % drift for an arm hitting one; now 0.4 % in the slider case below).
- **The answer** has `springs[]` per sprung joint: `units`, `stated`, `force_start/end/peak` (and `force_peak_t_s`; the spring alone, push toward +axis), `damper_peak`, `stop_force_peak`, `value_min/max`, `travel_min/max` (from `free_at`), `travel_used`, `share_of_stop_to_stop`, `reached_stop {low: t_s | null, high}`. The full series has `springs.<joint>.force/damper/stop/travel`. A travel outside a curve holds the end's force and is warned.
- **Where it settles** (`statics`, `settles`): the least potential energy of the springs, the weights and the stated force, from the pose given, by Newton's method going downhill, with rigid stops and the joints' limits as bounds. Gear links tie their joints (lossless). Joints with no spring are held; the grounded part is fixed. `found: false` with `why` when nothing holds it; `stable: null` for neutral balance. `statics`' rows are unchanged but for a `spring {force, travel, load_left}` on sprung joints. A cylindrical joint's slide is not posed, so not settled.
- **Starting at rest.** A run starts at the pose in `start`, not at the settled one: give `statics`' `settles.pose` as `start` to begin there.

### Measured (0.2 ms; `test_dyn_springs`, `test_kernel_springs`)

| Case | Closed form | Error |
|---|---|---|
| Mass on a spring, period (100 g, 0.1 N/mm) | 2π√(m/k) = 0.198692 s | 1.7e-6 |
| Released unloaded, lowest point and peak force | twice mg/k | 2.5e-6 |
| Damped ζ = 0.1, log decrement | 2πζ/√(1−ζ²) | 3.2e-4 |
| Damped, rest | mg/k | 3.3e-6 |
| Torsion spring on a hinge, period; peak torque | 2π√(I/k); kθ | 9.6e-6; 2.9e-5 |
| Preload, rest | free_at + preload/k | 2.4e-7 |
| Preload alone, travel after 0.1 s | ½(F/m)t² | 2.0e-3 (the Euler step, dt/t) |
| Elastic stop after a 10 mm fall: depth, peak force; time reached | ½Kd² = mg(h+d); √(2h/g) | 2.2e-5, 2.1e-5; 8.8e-4 (one step) |
| Rigid stop: rest; time reached | the stop; √(2h/g) | 4.4e-4 (soft constraint); 8.8e-4 |
| Different damping each way, each half cycle's decay | exp(−πζ/√(1−ζ²)) of that direction | 4.3e-4 and 2.5e-5 |
| Two sprung sliders in series, lower mode's period | ω² = (k/m)(3−√5)/2 | 6.4e-7 |
| Bilinear curve, rest | where the curve carries mg | under 1e-6 |
| `statics`: two blocks in series; elastic and rigid stops | by hand | to the 5 places kept |
| `statics`: arm on a torsion spring; spring geared 2:1 to the arm | k(θ−free) = mgL cos θ; kr²θ = mgL cos θ | 9.2e-6 (rounding to 1e-5°); 2.8e-7 |
| `motion`, damped arm, rest | the same balance | 1.4e-6 |

Energy drift in those runs is about ω·dt/2: 0.3 % for the 32 rad/s mass, 1.4 % for the 141 rad/s elastic stop (over the 1 % the answer calls COARSE STEP, so a stiff bump stop may ask for a smaller `dt_s`).

Each was broken on purpose and fails: the preload dropped from the native spring, the two dampers swapped, the rigid-stop work and the stored energy left out, the stop 10 % soft, a hinge's per-degree unit not converted, the link ratio or the stop dropped from `statics`.

### Between two points

```python
llm.measure("motion", springs={
    "Strut": {"between": [{"body": "Arm", "at": [100, 0, 0]},   # mm, as built
                          {"at": [100, 0, 80]}],                # no body: the ground
              "stiffness": 0.02, "damping": 0.002, "source": "..."},
    "Strap": {"between": [...], "stop_high": 90}})              # a length
```

The same fields, with the **length** between the ends as the value: `free_at` is the free length (default: the length as built, and said), travel = length − `free_at`, the push is apart (+), `damping_compression` acts while it shortens. A massless straight line: no solid length, no buckling, no coil's own surge.

- **In the engine** the force is put on the body at each end (`xfrc_applied`, from the ends' places at that step), explicitly, so a joint's `load`, `carried` and a load case's joint force include it; the step is warned about when it is stiff or damped for `dt_s`. A rigid stop is a MuJoCo tendon limit (soft, 10 steps). MuJoCo versions differ in whether `cfrc` counts a tendon limit's force, so it is asked on a one-mass model at the start. A spring on a base free on the table is taken out of what the table pushes.
- **The answer** adds `between`, `length_built/start/end`, and `at_peak` / `at_end`: `{t_s, total_n, ends: [{body, at, point_mm, force_n (world), force_body_n (the body's as-built axes)}]}`. `stress` takes it as `{faces: <the mount's>, point_loads: [{at_mm: at, force_n: force_body_n}]}`; a load case does not add it by itself, so a body with a spring's mount on it needs both.
- **`statics`** gives `springs_between` (length, force, ends) at the pose and at rest, and settles the joints that move one end and not the other as well as the sprung ones. A rigid stop is settled as 10,000 N/mm and said so.

| Case (arm on a hinge, spring from its far end to a ground point) | Closed form | Error |
|---|---|---|
| `statics`: the angle, length, pull | torque balance with dL/dθ | 3e-7, 3e-9, 5e-7 |
| `motion`: small swing's period, ±1° | 2π√(I/V″) | 4e-5 |
| End forces, in body axes | the same pull along the line | 1e-6 |
| Rigid stop (strap): angle; pull | L(θ) = 90; moment balance | 7e-4 (soft constraint); 2e-6 |
| The same spring as a `force` law: rest; `coupled` with `u` | the same angle and length | 2e-8; 4e-7 |

| Case (`tests/test_kernel_springs_more.py`) | By hand | Error |
|---|---|---|
| A hull on four sprung legs, free on the table: the ride | M g / 4 k | 6e-5 |
| The same with springs between points of the hull and of each leg, all free | M g / 4 k | 6e-5; the force 4e-4 |
| A controller's constant torque on a sprung hinge | k θ = m g L cos θ − T | 5e-9 |
| A cylindrical joint sprung along and about its axis | m g / k; the turn spring's free angle | 0; 4e-3 (still dying away) |
| One spring on a closed parallelogram of links | k θ = g cos θ (2 m L/2 + M L) | 9e-9 |

**A machine that stands on its legs or wheels** (2026-12-24): every part of a free base's machine that touches the table at the start is held up by it, whatever `collisions` says, its push is in the base's reaction, and it leaves the table when its lowest point does. Before, only the base itself was: a machine on its legs fell freely and the answer said it stayed on the table. With no table friction stated the contact has no friction directions (`condim` 1); a friction of 0 in MuJoCo's cone threw the four-legged hull off the table.

**`statics`** takes one `force` or a list of them. It holds the grounded part fixed, so it does not find the ride of a base standing free on its supports: run `motion` until it rests.

**Not verified:** no spring against a bench; a point spring on a closed loop; a vehicle that rolls. Rigid stops and design joint limits are soft constraints: at rest they sag a little.

## Loads into stress: the argument shape

`simulate("stress")` today takes `stress(body, fixed, loads=[{faces, force_n: [fx, fy, fz]} | {faces, pressure_mpa}], gravity, E_gpa, poisson, yield_mpa (each sourced), mesh_mm, ...)`. That is in the AS-BUILT frame of the body, with forces only. A motion's load case (`dyn_loads.load_case`, or `simulate("motion", load_case=...)`) fills in:

```json
{"stress_args": {"body": "Link1", "fixed": "faces(at=\"min x\")",
                 "loads": [{"faces": "faces(at=\"max x\")", "force_n": [-0.0292, 0.0, -2.2413]}],
                 "gravity": true},
 "force_n": [...], "moment_nm": [...], "moment_along_axis_nm": 0.0,
 "moment_across_axis_nm": 0.0, "origin_mm": [...], "turned_deg": 0.0,
 "t_s": 0.1038, "pose": {...}, "ready": true, "missing": [], "not_carried": [...]}
```

- `force_n` is the force the other part puts on this one at the joint, at the worst instant, turned into this part's as-built frame (Rᵀ F). It includes the inertia of everything outboard.
- `faces`, `body` and `fixed` are the caller's; nothing guesses a face. Without them the case is not `ready` and `missing` names them.
- **What `stress` would need to take the rest** (for the stress session):
  - **The moment.** `load_case(..., moment=True)`, or `"moment": true` in `simulate("motion", load_case=...)`, already puts it on the load in the shape the FEM session proposed: `{faces, force_n, moment_nmm, about_mm}` (N·mm, about the joint's origin in the part's frame, carried by a CalculiX distributing coupling). It is off by default because `stress` reads a moment as NOT MEASURED today.
  - **The part's own inertia,** as a body force: its acceleration and angular acceleration at the instant (the engine has them, `cacc` of the body).
  - **`gravity` as a direction** rather than a boolean, for a part that is turned at the instant (`gravity_direction` is given).

## Not verified

- **Bundle and release:** mujoco and coacd in the release bundle (`tools/stage_bundle.py`, `gui/make-release.sh`), and the engine started from `Intuition CAD.app`'s Python.
- **Live use:** any live agent run, the MCP server or the app calling `simulate("motion")` (only the kernel request and `llm.measure` paths are tested), and the tool text and acceptance kinds (not written here).
- **Drives:**
  - A servo against a real datasheet servo. The servo is tested only on the hand-made pendulum (its sag and its torque limit, below).
  - A torque profile on a real design. Only the gear test uses a constant torque.
  - Friction and damping at joints. They are accepted and passed to MuJoCo (`frictionloss`, `damping`), but no test checks a known answer.
- **Joints:** a cylindrical joint, a ball joint, a slider in motion (only revolute joints are tested dynamically), and joint limits being reached.
- **Gear trains:** a gear train on a real gearbox design; the link test is hand-built.
- **Contacts:** contacts between two moving parts that are not joined. Only part-against-table contacts were seen. The pair re-check is code-reviewed, not exercised by a test.
- **Energy:** a run with contacts has a meaningless `drift_fraction` (contact dissipates, and the answer says "or a contact dissipates it"). There is no separate contact-dissipation term.
- **Loops:**
  - A loop joint other than revolute (`connect` holds a point only, so a revolute loop pin does not stop the parts from turning about other axes; a planar linkage is fine).
  - A spatial (non-planar) loop.
  - `sweep`, `statics` and `held` with a loop joint: they still read the loop's record as an ordinary joint, which in `statics` makes the outboard set include the loop's part twice. The note's "the sweep says it ignored the loop" is not built, because those functions belong to `mechanics.py`, which other sessions are editing.
- **Speed:** each run builds the MJCF twice (once to find the pairs that touch at the start) and loops in Python per step: about 40 µs a step, so 10,000 steps take 0.5 s. A design with thousands of mesh vertices per body, and CoACD on a gearbox, were not timed.
- **Long runs:** `time_limit_s` cutting a run short is not exercised by a test (an unstable run's CUT SHORT is). An oscillation that stays finite (a loop too stiff for the step, but not divergent) is not caught as unstable; only the energy balance (COARSE STEP) would say it.
- **Tipping:** a base on the table whose centre of mass sits exactly at the edge. The "lifts off" threshold (a support point 0.1 mm up) is a stated number, not a measured one.
