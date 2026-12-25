# Finite elements beyond one static body (2026-12-04)

This covers section 6 of `SIMULATION_DYNAMICS.md`: strength beyond one body. What was built:
- natural frequencies (`modal`);
- linear buckling (`buckling`);
- several bodies bonded where they touch;
- printed parts that are weaker across their layers.

Contact between bodies was not built then. Since 2026-12-23 `stress` takes it, with friction and fits: [fem-contact.md](fem-contact.md). Since the same day all three take a `pose`, and a joint between the bodies can be modelled as one instead of a weld: [fem-joints.md](fem-joints.md).

Everything runs inside the existing boundary. `gmsh` and `ccx` (CalculiX) are separate programs. They run on files: copies of the solids in a temporary folder, removed afterwards. Both are GPL, and the release decision is still the owner's. `fem.py` imports no FreeCAD. Every query reads and never writes: the tests compare the design's fingerprint and the temporary folders before and after.

## How to call it

All of these go through `simulate(query, args)` and the `measure` request, as `stress` does. Every physical number is the caller's, with a tagged source (`datasheet | brief | measured | calculated | guess`). If one is missing, the answer is `{"measured": false, "status": "NOT MEASURED", "reasons": [...]}`, saying which. One that is a guess or has no source is the caller's own estimate: it is SOLVED, listed in `estimates` and named in the assumptions and the summary (since 2026-12-08, `SOURCES_INFORM.md`; before, a guess was NOT MEASURED). Nothing refuses.

### `modal`: natural frequencies and mode shapes (`*FREQUENCY`)

```
modal {body, fixed?, supports?, bodies?, materials?, print_frame?,
       modes (6, 1..30), E_gpa, poisson, density_g_cm3 (each with a source, or one `source`),
       mesh_mm?, converge?, time_limit_s?}
```

The answer gives, for each mode:
- its frequency in Hz;
- where it moves most (`moves_most_at_mm`, `direction`, `mostly_along`, and the face).

It also gives `first_frequency_hz`, the mass, the mesh, the inputs with their sources and the assumptions. With `converge`, the mesh is solved again at half the size and each frequency's change is given.

**Where the density comes from.** It is the stated density with its source. Failing that, each body's material stamp is used, said as citing no datasheet. A guessed density is solved and named (`density_guessed`): a frequency goes as 1/√ρ, so the answer says the frequencies rest on it. Until 2026-12-08 it was NOT MEASURED.

**Rigid-body modes.** A body that nothing holds (no `fixed`, no `supports`) is free, and has up to six rigid-body modes at about 0 Hz. So does a body held in only some directions.
- They are told apart by **shape**, not by a frequency threshold. A mode is rigid when a translation plus a small rotation explains all but 5 % of its motion (`fem.rigid_residual`).
- The analysis asks for six more modes than wanted whenever anything can move freely. The rigid ones are listed apart under `rigid_body_modes`, with their count, their frequencies and how they were told apart.
- Measured: rigid modes come back with a residual below 1e-3 and frequencies of 0 to 0.004 Hz. Every elastic mode's residual is above 0.98.

### `buckling`: linear buckling factors (`*BUCKLE`)

```
buckling {body, fixed, loads, supports?, bodies?, materials?, print_frame?,
          modes (4), E_gpa, poisson (sourced), mesh_mm?, converge?, time_limit_s?}
```

The answer gives:
- `load_factor`: the lowest positive factor. The perfect shape buckles at that factor times the stated loads.
- `critical_load_n`;
- for each mode, its factor, its critical load and where it moves most.

A negative factor means the loads buckle the shape when reversed, and is said so. A factor below 1 is said too.

The answer always says it is an **upper bound**: the perfect shape, elastic only. Imperfections and yielding lower it.

**How the factors are found.** ccx 2.23's eigen-solver shifts about a factor of 1, which caused two failures:
- A column loaded to 2.4 times its critical load came back with its third mode (3.47) and missed the first (0.41).
- At a load a million times too small, the factor was 40 % off.

So `fem.solve_buckling_scaled` solves twice. The first solve, at a 1 N reference, locates the critical load. The second solve, at half that critical load, gets the factors, which are then scaled back to the stated load.

### `stress`: new arguments (the old ones unchanged)

- **`bodies`** (a list): other bodies bonded to `body` where they touch.
  - A selector names its body as `Name:faces(...)`. A selector with no name means `body`.
  - The answer lists each body's peak and material.
- **`materials`** `{body: {E_gpa, E_source, poisson, poisson_source, density_g_cm3, density_source, source}}` gives one body its own material. A body not named takes the top-level one.
- **`supports`** `[{faces, directions: "yz"}]` holds faces in those directions only, like a roller or a pin. The other directions move freely. `fixed` is still required; it may be `[]` when `supports` hold the body.
- **`print_frame`** `{build_axis: "z" | [x,y,z], E_across_gpa, E_across_source, interlayer_mpa, interlayer_source, G_across_gpa?, G_across_source?}` makes the body orthotropic in its print frame. The direction, the strengths judged, the closed forms, infill and `orientations` are in `layers.md` (2026-12-23).
  - `E_gpa` is the modulus along the layers, and `yield_mpa` the strength along them.
  - The answer's `print` block gives the **tension across the layers** (n·σ·n, positive pulling layers apart). It is judged against `interlayer_mpa`.
  - It gives the **stress within the layers** (the von Mises stress of P σ P) apart. That is judged against `yield_mpa`.
  - It gives the **shear on the layer plane**, judged only against a stated `interlayer_shear_mpa`.
  - Each figure comes as the peak and as the figure away from the constraints. Each says which strength judged it, with that strength's source.
  - If no shear modulus across is stated, it is calculated as E_across / 2(1+ν), and the answer says so.
  - The same `Poisson` value is used in every plane.

`modal` and `buckling` take `bodies`, `materials`, `supports` and `print_frame` too.

### Bonding: shared nodes instead of `*TIE`

The note named `*TIE`. What was built instead: the copies are **fragmented together** with FreeCAD's general fuse, so a face two bodies share becomes one face in the BREP. gmsh then meshes both sides of it with the same nodes.

That is the exact bonded answer, which a tie only approximates, and it needs no tie tolerance chosen.

The consequences, each said in the answer:
- A body that does not touch the others is not joined. If nothing holds it, the answer is NOT MEASURED: "touches nothing that is held … bonded only where they touch".
- Overlapping bodies are meshed once, with the overlap taking the first body's material. The overlap's volume is given.

`*TIE` would still be needed for bodies a small gap apart; it is not built.

### Load cases from the dynamics session

`stress` and `buckling` take a peak joint reaction today as `loads: [{faces, force_n: [fx, fy, fz]}]`. That is a total force, spread evenly over the named faces.

### Forces and moments at points

`stress` also takes `loads: [{faces, point_loads: [{at_mm, force_n, moment_nmm}]}]` (2026-12-24, `load_spread.py`): each point's force and moment goes to the nodes of the named faces near it, weighted by area and by distance, and is corrected so that the total force and moment are exactly the ones stated. It is what `wing` and `propeller` answer as `loads`, what a joint's reaction is (a force and a moment at the joint's origin, on a bore's face), and how a spring's pull goes on its mount. How the load lies close to the point is the spreading's, not the real contact's: read the stress a patch's width away. The air itself, from `flow`, `wing` or `propeller`, is a load too: [links.md](links.md).

## Validation: every number measured on this Mac

Measured 2026-12-04 with gmsh 4.15.0, ccx 2.23, second-order tetrahedra (C3D10). Steel is E 200 GPa, ν 0.3, 7.85 g/cm³ unless stated. Each test's tolerance is the smallest round number above the worst error its series showed.

**`modal`** (`tests/test_kernel_modal.py`): a bar 200 × 10 × 10 mm

| Case | Theory | 4 mm | 2.5 mm | 2 mm | Tolerance |
|---|---|---|---|---|---|
| Cantilever f1 against Euler-Bernoulli (1.8751²/2π)√(EI/ρAL⁴) | 203.845 Hz | +0.09 % | +0.07 % | +0.05 % | 0.2 % |
| Free-free f1 against Euler-Bernoulli (4.7300²/2π)… | 1297.12 Hz | −0.88 % | −0.88 % | −0.88 % | must be outside 0.5 % |
| Free-free f1 against Timoshenko's correction (−0.96 %) | 1284.6 Hz | +0.08 % | +0.08 % | +0.08 % | 0.2 % |
| Rigid-body modes found | 6 | 6 | 6 | 6 | all under 0.01 Hz |

On the free-free bar, the gap from Euler-Bernoulli is the beam's shear and rotary inertia, so the test demands that it is there.

More measured facts:
- Doubling the modulus raises f1 by √2 (within 0.1 %).
- Four times the density halves it.
- Clamping the other end gives the same f1.
- Run time: 1 s at 4 mm (1,811 elements), 3.4 s at 2.5 mm, 6 s at 2 mm (12,814 elements). The free-free case takes about 1.6 times as long.

**`buckling`** (`tests/test_kernel_buckling.py`): Euler's load is taken from `structural.buckle`, through the `buckle` query.

| Case | Euler | Errors | Tolerance |
|---|---|---|---|
| Fixed-free, 200 mm, 10 × 10 | 10,280.8 N | +0.08 / +0.06 / +0.05 % (4, 2.5, 2 mm) | 0.2 % |
| Pinned, L/h 20 (the half model 100 mm) | 41,123.4 N | −1.62 / −1.59 / −1.56 % | 2 % |
| Pinned, L/h 40 (3 mm mesh) | 10,280.8 N | −0.60 % | 1 % |
| Pinned, L/h 80 (3 mm mesh, measured once, not in the test) | 2,570.2 N | −0.25 % | — |

A pinned column is modelled as its **half, by symmetry**. A full column held in y and z at both ends has no axial support. So:
- the loaded end is held in y and z;
- the middle face is held in x only.

The pinned error falls with slenderness. It is the solid's shear and loaded end, which Euler leaves out; Engesser's shear correction alone is −0.64 % at L/h 20. The test demands that trend.

Other measured facts:
- A column loaded to twice its critical load returns 0.51 and says it is below 1. Before the two-pass solve, it returned 4.56.
- Doubling the load halves the factor and leaves the critical load where it was.
- Doubling the modulus doubles the factor.
- Run time: two solves per call; 1 to 8 s on these meshes.

**Bonded bodies** (`tests/test_kernel_fem_bodies.py`): two bonded halves (50 + 50 mm) against the whole 100 × 10 × 10 mm bar, with 100 N at the tip.

| Case | Result | Tolerance |
|---|---|---|
| Tip deflection, 4 mm mesh | −0.199809 against −0.199796 mm (+0.007 %) | 0.05 % |
| Tip deflection, 2 mm mesh | −0.200019 against −0.200018 mm (+0.0005 %) | 0.05 % |
| Reaction | equals the load to 0.001 N | — |
| Modal f1, 3 mm mesh | 813.264 against 813.266 Hz (−0.0002 %) | 0.05 % |
| Steel + aluminium (outer half 70 GPa, ν 0.33), against two rigidities in series plus each segment's shear (0.24949 mm) | −0.89 % (4 mm), −0.78 % (2 mm) | 1.5 % |

The steel and aluminium errors match the all-steel cantilever's own −0.87 % and −0.76 %.

**Printed anisotropy** (`tests/test_kernel_fem_print.py`): a bar 100 × 10 × 10 mm pulled by 1000 N along x. E along is 3.5 GPa, across 2.0 GPa, ν 0.35.

| Case | Expected | 4 mm | 2 mm | Tolerance |
|---|---|---|---|---|
| Layers along z: pulled along them, F L/(A E_along) | 0.28571 mm | −0.35 % | −0.33 % | 0.6 % |
| Layers along x: pulled across them, F L/(A E_across) | 0.5 mm | −0.22 % | −0.20 % | 0.6 % |

The isotropic tension bar reads −0.34 %; the difference is the clamped root.

What else was measured:
- Tension across the layers in the middle: 10 MPa when pulled across them, and under 0.2 MPa when pulled along them.
- Interlayer safety factor: 20 MPa / 10 = 2.0, with the strength named.
- The stress within the layers against a 40 MPa yield: 4.0.
- Bending frequency with the layers across the bar's length: below 0.85 of the isotropic bar's.

**Which triangles lie on a picked face (corrected 2026-12-21, all in `stress.Setup`, so for `stress`, `modal`, `buckling` and `thermal` alike):**
- A flat face no longer takes in another face in the same plane inside its box. A cup's rim used to load and hold the post in its middle too: 624.0 mm² for 549.8, and a first frequency of 21 682 Hz for 15 407. `topology` finds its faces another way and never had this.
- A pressure pushes in on every triangle of a curved face. On a mesh coarse against the radius some triangles were pulled outwards: 1 MPa round a rod of radius 10 on a 4 mm mesh left 58 N over and −0.85 MPa in the middle. Now 0 N and −0.997 MPa. The outward side is read off the element behind each triangle, not asked of the solid.
- `time_limit_s` holds here too. On a top of hundreds of edges, asking the solid took milliseconds a triangle and no limit covered it.

**At the time (2026-12-04):** `tests/test_kernel_stress.py` passed all 101 assertions after the refactor (`Setup`), and so did `tests/test_stress_inputs.py` (90). The FreeCAD-free decks, parsers and rigid-mode fit are in `tests/test_fem_solver.py` (23).

## Where it lives

| File | What |
|---|---|
| `kernel/athena_kernel/fem.py` | Writes the decks: `procedure` static / frequency / buckle; `Boundary.held`; `Mesh.regions` with one material per region; `Material.ortho` / `axes`. Reads the results: `parse_dat_frequencies`, `parse_dat_buckling`, `parse_frd_modes`. Holds `rigid_residual` and `solve_frequencies`, `solve_buckling`, `solve_buckling_scaled`. |
| `kernel/athena_kernel/stress.py` | `_Model` (bodies, fragmenting, `Name:` selectors), `Setup` (mesh, supports, loads, connected pieces), `parse_supports`, `body_materials`, (`parse_print_frame` and `layer_stresses` are in `layers.py`) |
| `kernel/athena_kernel/fem_modes.py` | `modal`, `buckling` |
| `kernel/athena_kernel/mechanics.py` | one `QUERIES` line (`modal`, `buckling`); `stress`'s wrapper gained `bodies`, `supports`, `print_frame`, `materials` |

## Not verified

- **Contact** was not built here. It is now, in `stress` only: [fem-contact.md](fem-contact.md).
- **`*TIE` is not built.** Bodies a small gap apart are not joined (bonding is by shared nodes only).
- **A real design:** no assembly larger than two boxes has been bonded. The general fuse of many bodies, or of curved ones, has not been timed. Neither has gmsh on the fragmented result.
- **Higher modes:** the second bending modes were not compared with theory, and neither was a torsion mode. Only the first was.
- **Buckling of a thin wall or shell:** only bar columns have been tested. Thin shells are where imperfection matters most, and the answer says so.
- **The shear stiffness across the layers (G13)** is checked by a twisted bar and a short beam (`layers.md`), not against a printed part.
- **Shear on the layers is judged only against a stated `interlayer_shear_mpa`**, and no combined criterion is used.
- **Buckling with gravity:** not taken. Buckling under a pressure has one test, of the load it applies, and none of the factor.
- **Partial supports in `stress`:** tested only through buckling. Since 2026-12-21 `tests/test_kernel_thermal_stress.py` and `test_kernel_stress.py` check the reaction of a bar on rollers against its load (it was read short where a held face shares an edge with a loaded one; [thermal.md](thermal.md)).
- **No acceptance kinds and no tool text:** both are for the session that integrates this.
- **No live agent run** has used any of it.
