# Lifting surfaces and rotors: `airfoil`, `wing`, `propeller`

Three read-only `simulate` queries, in any fluid well under its speed of sound. Files: `kernel/athena_kernel/lifting.py` (the queries), `airfoil_shape.py`, `airfoil_solver.py`, `airfoil_polar.py` ([aero-section.md](aero-section.md)), `wing_solver.py`, `prop_solver.py`. Shapes: [lifting-shapes.md](lifting-shapes.md).

## Which query for which question

| Question | Query |
|---|---|
| Lift, drag, moment and stall of one section; which section is better | `airfoil` |
| Lift, drag, trim, stability, hinge moments and first stall of wings, tails, foils, fins, rudders, sails, spoilers | `wing` |
| Thrust, torque, efficiency of a propeller, fan or marine screw; power of a turbine; which motor suits it; a blade for a thrust | `propeller` |
| A rotor whose maker measured it | `thrust`, from the stated table |
| A bluff body whose drag coefficient is known | `drag` |
| Air through or round any other shape; what a duct, a fuselage or a neighbour does | `flow` |
| Any of them while something moves | `coupled`, with the query in `runs` |

## Call shapes

```json
{"query": "airfoil", "args": {"section": "naca2412", "chord_mm": 150, "speed_m_s": 20, "alpha_deg": 4}}
{"query": "wing", "args": {"speed_m_s": 15, "lift_n": 12, "trim": "elevator", "cg_mm": [55, 0, 0]}}
{"query": "wing", "args": {"speed_m_s": 15, "alpha_deg": 4, "pose": {"hinge_Main.flap.R": 10}}}
{"query": "propeller", "args": {"speed_m_s": 8, "drive": {"kv_rpm_per_v": 1000, "resistance_ohm": 0.1,
    "voltage_v": 9, "no_load_current_a": 0.5, "source": "datasheet: ..."}}}
{"query": "propeller", "args": {"rpm": 7000, "speed_m_s": 8, "design": {"thrust_n": 3, "tip_mm": 100,
    "hub_mm": 12, "count": 2, "section": "naca4412"}}}
```

`args: {"help": true}` lists every argument. `wing` and `propeller` find the bodies `wing(...)` and `blade(...)` made; another solid is sliced, with `body` and its axes; `surfaces` or `blade` states the figures with no body. `hub_mm` and `tip_mm` are radii.

- **Axes.** x downstream, y to the right, z up (`flow`, `up` turn them). Pitch nose up +, roll right side down +, yaw nose right +. A control turned + puts its trailing edge down.
- **`holds`** is false when the answer is not to be used, with why in `not_held`: stalled, not converged, read outside its sections, a liquid that boils. Acceptance kinds `airfoil`, `wing`, `propeller` read NOT MEASURED then.
- **`upper_bounds`** names figures that read high (stall angle, highest lift). Acceptance lets one fail an at-least, never pass it.
- **`joints`** `[{joint, load, unit}]` is what the fluid turns each joint with, as `flow` gives it. **`loads`** `[{body, loads}]` goes into `stress` as it stands: a force and moment at each strip, spread over the faces near it with the total force and moment kept.
- **A formula in `coupled`:** `"runs": {"air": {"query": "wing", "args": {..., "pose": {"Turn": "=joint.Turn"}}, "grid": {"pose.Turn": [-5, 0, 5, 10]}}}`, then `"loads": {"Turn": "=air.joints.Turn.load"}`. Air is steady at each instant: `lag` stands for lift that builds up ([coupled.md](coupled.md)).

## Measured, with the real chain and nothing tuned

Shape, section solver and wing or rotor method together. Every error found is here.

**Wings**: seven tapered wings, NACA Technical Note 1270 (Reynolds number about 3 to 4 million, NACA 44-series sections). The first figure of a name is the taper ratio, then the aspect ratio, then the root's thickness in per cent.

| Wing | Highest lift, computed / measured | Lift slope | Zero lift, deg | Best L/D | Least drag |
|---|---|---|---|---|---|
| 2.5-8-16 | 1.754 / 1.54, +13.9 % | +2.8 % | −3.05 / −2.9 | +9.9 % | −22.8 % |
| 2.5-10-20 | 1.715 / 1.43, +19.9 % | +2.2 % | −3.37 / −3.2 | +5.8 % | −12.9 % |
| 2.5-12-24 | 1.671 / 1.27, +31.6 % | +1.3 % | −3.49 / −3.2 | +6.7 % | −15.9 % |
| 2.5-8-24 | 1.686 / 1.37, +23.1 % | +2.0 % | −3.78 / −3.2 | +15.4 % | −11.8 % |
| 3.5-8-14.7 | 1.727 / 1.54, +12.1 % | +3.0 % | −3.66 / −3.4 | +4.7 % | −9.7 % |
| 3.5-10-18.4 | 1.741 / 1.45, +20.1 % | +3.8 % | −3.66 / −3.5 | +7.8 % | −15.0 % |
| 3.5-12-22.1 | 1.734 / 1.33, +30.4 % | +3.6 % | −3.70 / −3.5 | +9.2 % | −17.5 % |

So lift and its slope are good, drag is flattered, and **highest lift is 12 to 32 % high**.

**Propellers**: wind-tunnel data of the UIUC propeller database. The makers' sections are not published exactly: they were drawn as Eppler 63 blending to NACA 4412, scaled to each station's thickness, by the maker's geometry file and by UIUC's own measurement. J is the advance ratio.

| Propeller | J | Thrust | Power | Efficiency |
|---|---|---|---|---|
| APC 10x7E, maker's geometry | 0.18 / 0.29 / 0.44 | +2 / −2 / −10 % | +1 / 0 / −8 % | 0 / −2 / −2 % |
| the same, UIUC's geometry | 0.18 / 0.29 / 0.44 | −1 / −5 / −11 % | −1 / −2 / −9 % | 0 / −3 / −3 % |
| the same, only the thickness scaled (both geometries) | 0.18 to 0.44 | +7 to −3 % | +5 to −2 % | +2 to −1 % |
| APC 10x4.7SF, maker's geometry | 0.18 / 0.45 | −6 / −34 % | −7 / −24 % | – / −13 % |
| the same, UIUC's geometry | 0.18 / 0.45 | −16 / −54 % | −19 / −38 % | – / −26 % |

The slow-flying one is poor at speed: its thin, cambered section separates on the lower side below about 0 deg at these Reynolds numbers, and small errors of pitch are large shares of a small angle.

**Turbine**: NREL Phase VI, two blades of 10 m across, 71.63 rpm, S809. Measured torque read off a chart to about ±20 N m.

| Wind | Torque, computed / measured | With MEASURED section data in place of the solver's |
|---|---|---|
| 7 m/s | 798 / 800, 0 % | within 10 % |
| 10 m/s | 1680 / 1340, +25 % | within 10 % |
| 13 m/s | 2295 / 1310, +75 %, 17 of 40 rings outside | 21 to 50 % low |
| 15 m/s | 2524 / 1170, +116 %, 23 of 40 rings outside | 21 to 50 % low |

**Past the first stall a rotor's torque and thrust are not to be used**, and the answer does not hold. The solver has S809's highest lift 1.27 against 1.03 measured.

**Hinge moments**: NACA 0009 with sealed plain flaps, NACA Report 721 figure 2, read off the chart.

| Flap, share of chord | Per degree of flap | Per unit of lift |
|---|---|---|
| 0.2 | +6 % | +35 % |
| 0.3 | 0 % | +8 % |
| 0.4 | −5 % | not read |
| 0.5 | −8 % | −7 % |

A real gap, a nose balance and friction in the hinge are not in it.

**Water's boiling pressure**: the equation of Wagner and Pruss (1993), to its printed check values.

**A vane on a spring** moved by its own lift (`tests/test_kernel_lifting.py`): `coupled` settles where the hand calculation says within 1 %, with Tuck's exact slope (1993) for a flat rectangle of its aspect ratio, 8.

## Limits

- A vortex lattice: attached flow, small angles, thin sheets. No body, no rotor's stream over the wing, no free water surface, no ground but a flat one (`ground_mm`), no flow after separation.
- Blade element theory: each ring alone, the stream along the shaft. No duct, no second rotor, no stream across the shaft, nothing for stall delayed by turning. A rotor's stations' `rake_mm` and a wing's `roll_deg` are not used, and the answer says so.
- `loads` are the fluid's: a spinning blade's own pull is not in them.
- A new section takes seconds to a minute at each Reynolds number, kept afterwards; a wing about half a minute, a rotor several, the first time. `friction: false` answers a wing in seconds with no profile drag and no stall.

## Not verified

- No bench test, flight or water test of anything built with this. No marine propeller, sail, hydrofoil or fan was compared with a measurement; no swept wing's stall; no tail's downwash against a measured aeroplane.
- The comparisons above were run by hand on 2026-12-24 and take hours; the test suite holds shorter ones (`test_airfoil_solver.py`, `test_wing_solver.py`, `test_prop_solver.py`).
- No live agent run has used these queries.
