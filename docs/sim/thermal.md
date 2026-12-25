# Heat: steady temperatures, and the stress they cause (2026-12-21)

What was built:
- `simulate("thermal", ...)`: steady heat conduction in one body, or in several bonded bodies;
- a `thermal` argument to `simulate("stress", ...)`: the stress and growth those temperatures cause, alone or together with mechanical loads;
- the acceptance kind `thermal_max`; `fem_stress` and `fem_displacement` items may carry `thermal` too.

It runs in the same boundary as `stress` ([fem.md](fem.md)). `gmsh` and `ccx` are separate programs that work on files in a temporary folder, which is removed afterwards. Both queries only read.

## `thermal`

```
thermal {body, bodies?, k_w_mk + k_source, materials? {body: {k_w_mk, k_source}},
         temperatures? [{faces, temp_c}],
         heat?         [{faces, heat_w | flux_w_m2} | {body, heat_w}],
         convection?   [{faces, h_w_m2k, h_source, ambient_c}],
         source?, probes? [{point, label}], mesh_mm?, converge?, time_limit_s?}
```

Example: a 3 W chip on a heat sink in still air.

```
simulate("thermal", {
  "body": "chip", "bodies": ["sink"],
  "k_w_mk": 100, "k_source": "datasheet: ...",
  "materials": {"sink": {"k_w_mk": 200, "k_source": "datasheet: ..."}},
  "heat": [{"body": "chip", "heat_w": 3}],
  "convection": [{"faces": "sink:faces()", "h_w_m2k": 100, "h_source": "guess", "ambient_c": 25}]})
```

| Input | Unit | Meaning |
|---|---|---|
| `k_w_mk` | W/(m K) | conductivity; one constant per body |
| `temp_c`, `ambient_c` | °C | |
| `heat_w` | W | the total over the faces, or made evenly inside a body; negative takes heat out |
| `flux_w_m2` | W/m² | per area of the faces |
| `h_w_m2k` | W/(m² K) | film coefficient: heat out = h × area × (surface − ambient) |

Rules:
- **A face nobody names is insulated.** The answer says so.
- `faces()` picks every face of a body. Where entries overlap, the first one counts, and a note says so.
- Convection is left out where a face is bonded to another body, and where it is also held at a temperature. Both are said.
- **A body with no held temperature and no convection has no steady state.** The answer is NOT MEASURED and says what to give. The same goes for a body that touches none of the others and has no sink of its own.
- A material figure or h with no source, or a `guess`, is used and named in `estimates`. A missing one is NOT MEASURED.

The answer gives:
- `hottest` and `coldest`: temperature, place and face (`inside: true` when the point is not on the surface), and each body's own when several are bonded;
- `heat_balance`: heat in and out, their difference, and one row per entry in W;
- `probes`: the temperature at each point, interpolated inside its element. A point outside the mesh reads the nearest node and gives the distance;
- the mesh, the inputs with their sources, warnings and assumptions.

`converge` solves again at half the mesh size. It gives each end's change in °C and as a fraction of the temperature spread. A fraction of a figure in °C itself would depend on where 0 °C lies.

**The heat balance is a real check.** Heat through a held face comes from the solver's nodal flows. Convection is integrated from the solved temperatures. The stated heat is the caller's. If they differ by more than 1 %, the answer warns, and an acceptance item reads NOT MEASURED.

CalculiX's `RFL` at a held node also contains that node's share of any flux, film or source next to it (measured). `thermal.py` works out those shares with the solver's own integration points and takes them off.

## Stress from temperatures

```
stress {..., thermal: {k_w_mk, k_source, temperatures, heat, convection, materials, source,
                       expansion_per_k + expansion_source, reference_c}}
```

- Inside `coupled`, `field: "=heat.field"` takes the place of the heat, films and temperatures: the stress at that instant of a heat run over time ([coupled.md](coupled.md)).
- `expansion_per_k` is in 1/K, so 12 µm/(m K) is `12e-6`. A thermal strain past 5 % is solved and warned of, because it usually means a missing `e-6`.
- `reference_c` is the temperature at which the solid is free of stress. It has no default.
- `materials` inside `thermal` holds each body's conductivity and expansion. `stress`'s own `materials` still holds the moduli.
- `loads` and `gravity` are optional beside it, and add to it.
- For a part that is free to grow, hold it with `supports`, one roller face per direction. `fixed` clamps the face, and a clamped hot part is highly stressed there.
- For a part soaked at one temperature, hold one face at that temperature and state nothing else.
- With `print_frame` or `infill` the answer is NOT MEASURED: how layers and infill conduct and expand is not modelled.

**Why an argument to `stress`, not an option of `thermal`.** What gets judged is a stress: the peak and whether it sits at a constraint, the peak away from them, the safety factor, the reactions, the convergence. All of that already exists in `stress`, with its supports, loads and acceptance kinds. The temperatures are solved first, on the same mesh, and handed over as one more load, so there is no second copy of the stress reading.

## Acceptance

`thermal_max`: `thermal`'s own arguments, `max_temp_c`, `limit_source`, and optionally `of` (one body's hottest point, for a chip and a case with different limits). These read NOT MEASURED: a solve that was not made, a heat balance that does not close, and a mesh that was asked to converge and did not. An estimate is judged and named.

`fem_stress` and `fem_displacement` now also take `thermal`, `supports`, `bodies` and `materials`.

## Units and keywords

The decks are in mm, N, s, MPa. Energy is then N·mm = 1 mJ, and power N·mm/s = 1 mW.

| Quantity | Caller | Deck | Factor |
|---|---|---|---|
| conductivity | 1 W/(m K) | 1 mW/(mm K) | 1 |
| film coefficient | 1 W/(m² K) | 10⁻³ mW/(mm² K) | 10⁻³ |
| flux | 1 W/m² | 10⁻³ mW/mm² | 10⁻³ |
| power | 1 W | 1000 mW | 10³ |

Checked against the CalculiX manual ([\*DFLUX](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node188.html), [\*FILM](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node203.html), [\*HEAT TRANSFER](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node211.html), [\*EXPANSION](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node201.html), [\*TEMPERATURE](https://web.mit.edu/calculix_v2.7/CalculiX/ccx_2.7/doc/ccx/node250.html)). That is the 2.7 manual; the program here is 2.23, and the validation below ran on it.
- Tetrahedron faces are 1-2-3, 1-4-2, 2-4-3, 3-4-1.
- A positive flux enters the solid.
- A film line gives the sink temperature, then h.
- A temperature is degree of freedom 11.
- The thermal strain is α(T − reference), because the initial temperature is set to the reference.

## Validation: measured on this Mac

2026-12-21, gmsh 4.15.0, ccx 2.23, second-order tetrahedra. The bar is 100 × 10 × 10 mm. A temperature error is a fraction of the problem's temperature spread. The tolerances are the test's.

**Temperatures** (`tests/test_kernel_thermal.py`)

| Case | Expected | Measured | Error | Mesh | Tolerance |
|---|---|---|---|---|---|
| Bar, 20 to 100 °C, k 50 | 4 W; 60 °C half way | 4.000; 60.000 | 0 | 4, 2.5 mm | 0.001 % |
| Bar, 2 W into one end | 60 °C | 60.000 | 0 | 4 mm | 0.01 % |
| Wall k 0.5 and film h 25 in series | 33.333 °C, 33.333 mW | 33.3333, 33.333 | 0 | 4, 2.5 mm | 0.001 % (heat 0.005 %) |
| 5 W made evenly inside, k 10 | 82.5 °C middle, 66.875 quarter | 82.500, 66.875 | 0 | 4, 2.5 mm | 0.001 % |
| Fin k 200, h 50, tip | 71.844 °C | 71.874 | +0.037 % | 4, 2 mm | 0.05 % |
| Fin, heat into its base | 12.1855 W | 12.1817, 12.1816 | −0.032 % | 4, 2 mm | 0.05 % |
| Tube r 10/20, 30 long, k 15, 80 °C across | 326.330 W | 326.427, 326.354, 326.335 | +0.030, +0.007, +0.002 % | 5, 3, 2 mm | 0.05 % |
| Tube, temperature at r 15 | 53.203 °C | 53.233, 53.222, 53.203 | +0.037, +0.023, +0.000 % | 5, 3, 2 mm | 0.3, 0.12, 0.05 % |
| Same, on Linux (gmsh 4.15.2) | 53.203 °C | 53.368, 53.262, within 0.05 % | +0.206, +0.073 % | 5, 3, 2 mm | 0.3, 0.12, 0.05 % |
| Tube, 50 W into the bore, film 200 outside | 103.572 °C bore | 103.591, 103.580 | +0.024, +0.010 % | 3, 2 mm | 0.05 % |
| Ribbed slab, 645 faces (straight-sided elements), k 5, 60 °C across | 57.6 W | 57.600 | 0 | 3 mm | 0.01 % |
| Two bonded bars, k 50 and 200 | 36 °C joint, 6.4 W | 36.000, 6.400 | 0 | 4 mm | 0.001 % |

"0" means the difference is within the result file's rounding (six digits). The fin's error does not move with the mesh: the formula treats each cross-section as one temperature, and the solid's axis is slightly warmer than its skin.

**Stress** (`tests/test_kernel_thermal_stress.py`): E 200 GPa, ν 0.3, α 12e-6 /K, 100 °C above the stress-free temperature

| Case | Expected | Measured | Error | Mesh | Tolerance |
|---|---|---|---|---|---|
| Held along x at both ends | −240 MPa | −239.998 | 0.001 % | 4, 2.5 mm | 0.01 % |
| Free to grow | 0.12 mm, 0 MPa | 0.120000, under 0.001 | 0 | 4, 2.5 mm | 10⁻⁶ mm |
| Clamped solid, 100 / 200 / 400 long | −240 plus an end effect that halves with length | −247.18, −243.58, −241.78 | an endless bar: 239.99 | 4 mm | 0.02 % on that |
| 20 to 120 °C along it, held | −120 MPa | −119.999 | 0.001 % | 4, 2.5 mm | 0.01 % |
| Parabola 62.5 °C high, 2 × 2 bar, held | −100 MPa | −100.046 | +0.05 % | 1 mm | 0.1 % |
| Two bonded strips, α 12e-6 and 24e-6 (Timoshenko) | −2.25 mm tip | −2.2634, −2.2624 | +0.60, +0.55 % | 2, 1.5 mm | 0.7 % |
| Free and hot, pulled by 1000 N | 10 MPa, 0.125 mm | 9.9999, 0.125 | 0 | 4 mm | 0.01 % |

Gravity and temperatures together give the sum of each alone.

A bar clamped solid at both ends does **not** carry E α ΔT exactly: its ends cannot narrow, which adds stress all along it. The rollers case is the closed form; the clamped one is tested by its trend.

**Broken on purpose** (each restored): wrong factors for W/m², W/(m K) and W; the film's sign; h and the sink temperature swapped; the flux's sign; two face numbers swapped; the nodal shares not taken off; the initial temperature not set. Each made one or both modules fail.

## A fault found in `stress` on the way

The reaction was read short whenever a supported face shared an edge with a loaded one, because CalculiX's `RF` includes the load put on a held node. A 1000 N pull with roller supports read 915.86 N back and warned that the reaction did not equal the load. It reads 1000.000 N now. `tests/test_kernel_stress.py` pins it. The gravity part of the same effect (about 0.5 % on a 4 mm mesh) is unchanged.

## Not modelled

By the plain problem on this page. Time, radiation, contact resistance, air that warms, airflow itself, conductivity that varies and softening were added on 2026-12-24: [cooling.md](cooling.md). So was cooling that differs from place to place, from `flow`: [links.md](links.md).

- **Creep and yielding when hot.**
- **`print_frame` or `infill` in a `stress` with temperatures.** `thermal` alone takes `infill`.

## Not verified

- No live agent run has used any of it, and nothing has been compared with a physical measurement.
- Only simple shapes were solved: no real enclosure or finned heat sink, and nothing with more than two bodies.
- A body of very many tiny faces is slow: a 700-sided prism (0.18 mm wide sides) ran out of time and read NOT MEASURED. No topology result or imported mesh was tried.
- Measured on macOS; on Linux only the release suite's run (gmsh 4.15.2), where a probe on a coarse mesh reads further off. Windows was not tried.
