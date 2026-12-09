# Transmission efficiency, thrust and drag

Built 2026-12-04 from `SIMULATION_DYNAMICS.md` sections 4.2 and 5 (tiers A and B).
There is no CFD and no flow solver. Every physical number is the caller's, with a
source tagged `datasheet | brief | measured | calculated | guess`; one with no
source, or no tag, is kept as a guess: the caller's own estimate, used as given and
named in the answer (`SOURCES_INFORM.md`, 2026-12-08). All of it is read-only.

**The agents cannot reach `thrust` or `drag` yet.** `one_agent.SIMULATE_QUERIES`
lists the queries `simulate` accepts and does not name them (that file was not
this change's to edit). `llm.measure("thrust", ...)` and `llm.measure("drag", ...)`
work. Efficiency needs no such step: it is in `statics` already.

## Efficiency on gear links

Files: `kernel/athena_kernel/transmission.py` (arithmetic, no FreeCAD),
`gears.motion_link`, `plus.link`, `mechanics.statics`.

```python
link("pair", "Motor", "Out", -1/3, efficiency=0.8, efficiency_source="datasheet: gearbox page")
link("thread", "Screw", "Nut", lead_mm=8, efficiency=0.4, efficiency_source="measured: bench")
```

- The first joint drives the second. The record holds `efficiency` and
  `efficiency_source`; `joint_records` and the state's `motion_links` carry both.
- `efficiency` is above 0 and at most 1. A value that cannot be one (85, 0) is not
  used and the build says so; the link is still made.
- `lead_mm` (mm per turn, negative for the other hand) ties a revolute driver to a
  slider. A belt is a `ratio` and an efficiency.
- `ops.motion_link(...)` takes the same two efficiency arguments. The typed
  catalog action `motion_link` has no slot for them.

In `statics` the driver's row holds its own load plus, for each joint it drives,
`k x driven load / efficiency` (`k` = driven travel per driver travel, in radians
or metres), through any number of stages. So `ratings` and a `joint_torque` item
on the motor joint judge the motor at its own shaft. The row also has `own_load`,
`through_links`, and:

| field | when |
|---|---|
| `efficiency_not_stated` | a link on the way down states none: 1 is taken, said in the summary |
| `opposed_load_abs` | terms of opposite sign cancel through a lossy link; the larger side is given |
| `guessed` | gets `the efficiency of link X` for a guessed one |
| `complete`, `missing` | a body with no mass anywhere down the train makes the driver INCOMPLETE |
| `link_notes` | a loop of links, two drivers of one joint (each is given all of it), a doubled link |

The driven joint's row stays the load at that joint, with `driven_by`.

## `simulate("thrust", ...)`

Files: `kernel/athena_kernel/aero.py`, `aero_inputs.py`.

```python
llm.measure("thrust",
    table={"rows": [{"throttle": 0, "thrust_g": 0, "current_a": 0},
                    {"throttle": 50, "thrust_g": 50, "current_a": 2},
                    {"throttle": 100, "thrust_g": 150, "current_a": 8}],
           "source": "datasheet: ...", "voltage_v": 11.1, "disc_diameter_mm": 127},
    motors=[{"name": "m1", "body": "Plate", "at": [45, 45, 2], "axis": [0, 0, 1],
             "faces": "faces(+z)"}, ...],
    setting=75, air_density_kg_m3=..., air_density_source="measured: ...")
```

- A row is `throttle` or `rpm` (the table's own unit, whatever it is) with
  `thrust_g` (grams-force) or `thrust_n`, and optionally `current_a`.
- A motor's `table` overrides the shared one. `at` and `axis` are as built and move
  with the body under `pose`. `axis` is the way the thrust pushes the body.
- `masses`, `extra` and `pose` are `mass`'s own (a battery is an `extra`).

Answer: `highest` (every motor at its table's most thrust), `thrust_to_weight`
(upward thrust over weight; `upper bound` when a mass is missing), `hover` (the one
setting at which upward thrust equals weight, current by interpolation, what is
left over sideways and about the centre of mass; `lower bound` when a mass is
missing), `at_setting`. Each motor has `at_mm`, `force_n` and, when it names
`faces`, `stress_load` ready for `stress`'s `loads`. With `disc_diameter_mm` and a
stated air density, `hover.ideal_power_w` is momentum theory's ideal, a lower bound.

NOT MEASURED, never extrapolated: a setting or a hover outside the table, a current
a needed row lacks, an unreadable table, an unknown body, no mass at all.

## `simulate("drag", ...)`

```python
llm.measure("drag", direction=[1, 0, 0], cd=1.1, cd_source="datasheet: ...",
    speed_m_s=10, speed_source="brief: ...",
    air_density_kg_m3=..., air_density_source="measured: ...")
```

- `direction` is the way the air moves past the design; the drag pushes that way.
- `bodies` (default every body that is not of kind `reference`), `pose`,
  `deflection_mm` (default 0.02).
- The area is the silhouette of the bodies along the flow: each solid tessellated,
  its front faces projected and united. Hidden things count once; a hole seen
  through does not count.
- Answer: `area_mm2` with `area_within_mm2` (outline length x deflection), each
  body's own area, `drag_n`, `force_n`, `power_w`, `silhouette_centroid_mm`. Without
  `cd`, `speed_m_s` or density: the area, and `status: NOT MEASURED`.

## Measured against known answers (FreeCAD 1.1.4, this Mac)

| case | by hand | got |
|---|---|---|
| 3:1 at 0.8, 100 g at 100 mm on the output | motor -0.040861 N*m | within 1e-6 |
| two 3:1 stages at 0.9 (arithmetic test) | 0.9 / 9 / 0.81 | within 1e-9 |
| 8 mm leadscrew at 0.4 holding 1.0576 N | F x 0.008 / 2 pi / 0.4 | within 1e-6; one turn moved the nut 8 mm |
| hover, four motors under 157 g | throttle 39.25, 6.28 A | within 1e-4 |
| ideal hover power, 127 mm discs, 1.2 kg/m3 | 4 x T^1.5 / sqrt(2 rho A) | within 1e-4 W |
| silhouette of a 100 x 50 x 20 box, five directions | exact | within 1e-6 relative |
| cylinder r 10 h 40 along its axis | 314.159 mm2 | 314.029 (-0.041 %) |
| across it | 800 | 799.751 (-0.031 %); 799.991 at another angle across |
| at 45 degrees | 787.830 | 787.562 (-0.034 %) |
| tube r 10 / 8 end on | 113.097 | within 0.2 % |
| 40 spheres r 15 apart | 28274.3 | 28234.2 (-0.14 %), 2.9 s |

Time: the drag area of a three-gear train (2,330 faces) took 0.6 s; of 40
overlapping spheres 3.0 s. The first version unioned every triangle and took 41 to
55 s on the spheres.

Tests: `tests/test_transmission.py`, `test_aero_inputs.py` (no kernel);
`test_kernel_transmission.py`, `test_kernel_thrust.py`, `test_kernel_drag.py`
(real kernel). The expected values are worked out in each module, not read off the
answers.

## Not verified

- No live agent run, and no model has seen any of these answers. `simulate` does
  not accept `thrust` or `drag`, and no description or prompt mentions any of the
  three. No acceptance kind (`thrust_to_weight`) exists.
- `acceptance.py` does not read `efficiency_not_stated` or `opposed_load_abs`: a
  `joint_torque` item on a train with no stated efficiency can PASS on the lossless
  figure, which is a lower bound. A guessed efficiency is used and named in the
  verdict (it read NOT MEASURED until 2026-12-08, `SOURCES_INFORM.md`).
- Back-driving is not computed: the efficiency is applied in the driving direction.
- Tooth, belt and screw-thread forces are not in a joint's `carried`, and the
  stress of a gear under them is not a case anything builds.
- A motor's own internal gearbox that is not a link stays the caller's.
- `sweep`, `held` and the benchmark scorer know nothing of efficiency. The scorer's
  torque check still assumes direct drive.
- Efficiency through a train of real `spur_gear` gears was not separately tested
  (the link record is the same; `test_kernel_gears` still passes).
- No real thrust table was fetched or compared with a flight or a bench. Prop
  reaction torque, airspeed, ground effect, battery sag and interference are not
  modelled. `thrust` does not write into `electrical.json`; the hover current is
  copied by whoever wants a flight time.
- No Cd was compared with anything; drag is arithmetic on a stated one. No lift,
  side force or moment, and the silhouette's middle is not a centre of pressure.
- The silhouette on large imported or non-solid shapes, a body whose solid is
  invalid, and designs far larger than those timed above. `drag` has no time limit
  of its own.
- The Mac app and the release bundle (its `numpy` and `shapely`) were not run with
  any of it. `CLAUDE.md` was not updated.
