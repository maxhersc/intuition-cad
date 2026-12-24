# The section solver behind `airfoil`, `wing` and `propeller`

Files: `kernel/athena_kernel/airfoil_solver.py` (one angle), `airfoil_polar.py` (a polar, kept; tables of
them over a span), `polar_host.py` (one polar in a process of its own, so that several are solved side by
side: `AI_CAD_POLAR_WORKERS`, half the processors and at most 6 unless set, 1 for one by one). Which query to ask: [aerodynamics.md](aerodynamics.md).

## Method

An inviscid outer flow (linear vorticity and constant sources on 200 panels) and the integral boundary
layer of each side and of the wake, all solved at once by Newton's method, so that a separation bubble and
the approach to stall are part of the answer. The layer turns turbulent by the e^N rule (`ncrit`, 9 unless
stated) or where it is `trip`ped. Compressibility is the Karman-Tsien correction. It follows the equations
printed in Fidkowski 2022 (AIAA J. 60(5)); where it differs from that print, and why, is said at the top of
the solver. No program's source was read.

`polar` walks angles 1 deg apart from about zero until the lift has peaked on both sides. An angle that does
not converge has no figures. Outside what converged an estimate for stalled sections (Viterna and Corrigan
1982) lets an iteration pass through, marked as outside; no query gives it as an answer that holds.

**A liquid that boils.** `cp_min` is the least pressure coefficient on the section. At speed V in a liquid of
density rho, absolute pressure p and vapour pressure pv, boiling starts when (p - pv) / (rho V^2 / 2) is
under -cp_min.

## Measured

Nothing is tuned to these. Errors are the solver's against the source's figure.

| What | Against | Error |
|---|---|---|
| Lift and pressure, no viscosity | exact Karman-Trefftz sections | 0.05 %; 0.002 rms |
| Laminar layer: thickness; friction | exact similar flows (Falkner-Skan) | 0.5 %; 0.1 to 1.4 %, and 10 % next to separation |
| Turbulent plate, friction | Karman-Schoenherr | -4 to -5 % |
| NACA 2412, Re 1e6, Mach 0.4, 2 deg: lift, drag, moment | the paper's own table | +0.2, -0.3, -2 % |
| NACA 0012 tripped, Re 6e6, 0 to 12 deg | Ladson, NASA TM 4074 | lift +5.5 to +7.5 %; drag -6 to +7 % |
| Eppler 387, Re 2e5, 0 to 6 deg | McGhee and others, NASA TM-4062 | lift +0.04 to +0.06; drag -6 to -8 %; the laminar bubble's ends within 0.04 chord |
| Pressures on NACA 0012, Re 6e6, ten taps, at equal lift | NASA TM 100526 | within 0.07 |
| Least drag of smooth sections, Re 3e6 to 9e6 | three measured sections, compared when the solver was built; their source was not written down with the figures, and no test repeats it | -10 to -19 % |
| Lift of cambered sections before stall | the same | up to +11 % |

### Highest lift reads high, so it is an upper bound

Against NACA TN 1945 (Loftin and Smith 1949, figure 22, smooth sections in the Langley low-turbulence
pressure tunnel; read off the chart to about 0.01), computed / measured:

| Re, million | NACA 0012 | NACA 4412 | NACA 4415 | NACA 23012 |
|---|---|---|---|---|
| 0.7 | 1.29 / 1.06, +22 % | 1.55 / 1.375, +13 % | 1.56 / 1.42, +10 % | 1.475 / 1.175, +26 % |
| 1.0 | 1.37 / 1.16, +18 % | 1.62 / 1.39, +16 % | 1.62 / 1.395, +16 % | 1.54 / 1.30, +18 % |
| 1.5 | 1.48 / 1.24, +19 % | 1.70 / 1.44, +18 % | 1.69 / 1.42, +19 % | 1.61 / 1.43, +13 % |
| 2.0 | 1.56 / 1.335, +17 % | 1.75 / 1.49, +18 % | 1.74 / 1.465, +19 % | 1.66 / 1.505, +10 % |
| 3.0 | 1.65 / 1.525, +8 % | 1.82 / 1.505, +21 % | 1.80 / 1.425, +26 % | 1.73 / 1.615, +7 % |
| 6.0 | 1.79 / 1.595, +12 % | 1.93 / 1.63, +19 % | 1.90 / 1.575, +21 % | 1.83 / 1.745, +5 % |
| 9.0 | 1.85 / 1.59, +16 % | 1.99 / 1.665, +20 % | 1.96 / 1.635, +20 % | 1.89 / 1.795, +5 % |

Against NACA Report 586 (1937, at its effective Reynolds numbers) 18 of 19 cases were 6 to 29 % high and
one, NACA 0012 at 0.87 million, 48 %. That one is about half the source's: Report 586 has 0.91 there, from a
turbulent tunnel with its Reynolds number corrected for it, where the low-turbulence tunnel has about 1.1.
The solver gives 1.35, about 20 % over the better measurement, as it is on the other sections.

The stall angle is late for the same reason. A section's stall that starts at the nose is not foreseen.

## Limits

- Made for Reynolds numbers of 3e4 to 1e7 and compared with measurements from 1e5 to 9e6; outside, it says so.
- Attached flow, short bubbles and up to about the highest lift. Nothing deep into stall is an answer.
- Under the speed of sound everywhere on the section: `mach_max` says how near it is.
- One element: no slotted flap, no slat. A plain sealed flap is a bend in the section.
- 5 to 60 s a polar the first time, then kept. Four side by side took 67 s against 128 s one by one, to the same
  last figure.

## Not verified

- No measurement under Reynolds 1e5, at a Mach number above 0.3, with a flap, or in a liquid was compared.
- Roughness is not a thing it knows: TN 1945's rough sections lose a sixth to a third of their highest lift.
  `trip` near the nose gives the turbulent drag, not that loss.
