# Topology optimization — design note

*Proposed 2026-12-14. The owner approved the plan in conversation with one
change (no lattice infill as geometry; simulations take a printed part's infill
into account; the feature is for every way of making a part, not printing
alone). Phases 0 to 4 are built (2026-12-15, section 12), and with them the
owner's second request: manufacturability in the tests and simulations for every
process. Phase 5, a measured agent run, is not.*

It replaces section 7 of `GENERATIVE.md` (stage (c), "topology as guidance
only"), whose central rule this note reverses. Read `GENERATIVE.md` sections 3
and 4 and `docs/sim/fem.md` first.

## 1. What it is, in one paragraph

Give the agent a region it may fill, the material that must stay (bosses, bores,
mounting faces), the space that must stay empty, the faces that are held, the
loads, a material and a target, and the server removes every bit of material
that does not carry load. What is left is the organic, branching shape of a
generatively designed bracket or racket throat. It runs locally in the kernel,
in numpy and scipy, and nothing leaves the machine.

## 2. The rule that changes

`GENERATIVE.md` §7 said the result is a picture for the agent to redraw with
ordinary B-rep, "never a solid". That cannot produce the shapes this feature is
for: a redraw gives struts and webs, not grown material. **The result is now a
body of the design.** I made the original call (the owner had left it to me),
so I reverse it here. What stays from that section: the inputs, the method,
the honest limits, and that the solver's own number is never the check on its
result (`stress` is).

## 3. How the agent uses it (no new tool)

The tool list stays at 16. It enters in two places the agent already uses.

1. **A preview, read-only**: `simulate("topology", {...})`. It answers pictures
   of the density (three views and sections), the optimum's compliance against
   the full region's, the volume reached, the share of cells that are neither
   solid nor empty, and the time. It changes nothing in the design, so the
   agent can compare 25 % material against 15 % before committing.
2. **A function in the design program**: `topology(...)`, used as
   `ops.spur_gear(...)` is today. It returns a shape for `add_body`:

   ```python
   P = {"load_n": 800, "volume": 0.25, "min_feature_mm": 3}
   bracket = topology(space=body("Envelope"), keep=[boss_a, boss_b, base],
                      avoid=[body("Clearance")], fixed=faces_of(base),
                      loads=[{"faces": bore_faces, "force_n": (0, 0, -P["load_n"])}],
                      E_gpa=69, E_source="datasheet: ...", poisson=0.33,
                      volume=P["volume"], min_feature_mm=P["min_feature_mm"],
                      process="machined")
   add_body("Bracket", bracket)
   ```

   Because it lives in the file, a number in `P` regrows the shape on `build`;
   an unchanged call is answered from the 0.5.0 caches (`opcache`, the shared
   `diskcache`) by the exact hash of its inputs, so a rebuild costs nothing.
3. **Checking**: `stress`, `mass`, `print`, `held`, `render` and `view` read the
   result like any body. The agent decides whether it is good enough.

The harness informs and never refuses, as everywhere: a load on no face, nothing
fixed, a keep-in outside the region or a figure with no source is said in the
answer, with what was assumed, and the solve still runs where it can.

## 4. Not only for printing

`process` is the caller's statement of how the part is made, and it changes only
what that process makes true:

- `printed`: the material is the printed one, with its infill (section 6), and
  an optional overhang limit (phase 4).
- `machined`, `cast`, `molded` or `any`: fully dense material; the minimum feature
  size is the caller's (a tool radius, a casting wall). Milling-direction and
  draw-direction constraints are NOT built in this series (section 9).

No process is the default in the code: none stated is `any`, and the answer says so.

## 5. Method

- **Grid.** The region (a body, or the box around named bodies) is voxelised at a
  cell size chosen so the run fits its time limit, and the size is stated.
  Keep-in cells are solid in every iteration; keep-out cells empty. Symmetry
  planes may be stated and are then enforced.
- **Solver.** SIMP (penalty 3), a density filter with radius `min_feature_mm`,
  a Heaviside projection for crisp solid and void, optimality-criteria updates;
  8-node hexes, the stiffness assembled in numpy and solved by conjugate
  gradients with a **geometric multigrid** preconditioner (a plain Jacobi
  preconditioner stalls once densities span 1e-9 to 1). Several load cases are
  weighted in one solve (phase 4). No GPL code: neither `gmsh` nor `ccx`.
- **Geometry.** The final density is smoothed and turned into a closed surface
  (surface nets or marching cubes, written in numpy: the kernel's Python has no
  scikit-image), smoothed again (Taubin, which does not shrink), made into a
  solid, and joined to the exact keep-in features so bosses and bores keep
  their exact size. Which join is robust, an OCC boolean of the faceted solid
  with B-rep features or a join in mesh space, is phase 0's question.
- **What the body is.** A solid made of many flat triangles, not smooth CAD
  surfaces. STL and 3MF are natural; STEP works but is large and opens in Fusion
  as a faceted body. Fitting smooth B-spline or T-spline surfaces is not in this
  series.

## 6. Printed strength and infill (in `stress`, for every query)

Today `stress` assumes every body is dense and says "infill is ignored";
`print_frame` already makes a printed body orthotropic and judges the tension
across layers. This adds the rest of a printed part:

- A printed body's **shell** (its perimeters, top and bottom layers, from the
  stated print settings or the `[print]` table in `project.toml`) is the printed
  material; its **core** is the infill.
- The core's stiffness and strength are the **caller's figures**, each with its
  source (a datasheet for that material and infill, a test, or `guess`). When
  only the infill percentage and pattern are stated, an estimate from a named
  scaling law (Gibson-Ashby, with the exponent stated) is used, labelled an
  estimate in the answer, never silently.
- `topology` with `process="printed"` uses the same model, so the optimizer and
  the check agree on what the material is.

No infill figure is written in the code.

## 7. Phases

0. **Spike (no product code).**
   - Solver: multigrid CG matching the published 3D cantilever and MBB-beam
     benchmark compliance and shapes; time at 40×20×20, 60×30×30 and 80×40×40
     with real density contrast.
   - Geometry: a result smoothed into a solid and joined to exact bosses;
     validity, time, face count, STL and STEP sizes; both join methods tried.
   - Output: numbers in this note's section 10 and a go or stop.
1. **Preview**: `simulate("topology")`, read-only, with its tests.
2. **The program function**: `topology(...)` returning a body, cached, keep-ins
   exact; `build` and `simulate` descriptions gain a few lines.
3. **Checks at speed on faceted bodies**: `stress` (gmsh from the surface
   triangles rather than from thousands of planar B-rep faces), `print`,
   `measure`, `held`.
4. **Printed infill in `stress`** (section 6), an overhang limit for `printed`,
   several load cases.
5. **Measure it**: a bracket brief run with and without `topology`, comparing
   mass at equal stiffness and stress, scored by code that shares nothing with
   the solver.

## 8. Tests, and how each is broken on purpose

- The uniform region's compliance against `stress` or the closed form on the same
  loads.
- The cantilever and MBB problems against published compliance.
- Keep-out cells empty and keep-in cells solid in every iteration; symmetry in,
  symmetry out.
- Broken on purpose: the keep-out ignored; no filter (the test counts
  checkerboards); penalty 1 (no solid/void separation); the load on the wrong
  face; the multigrid turned off (the time limit must say so, not hang).

## 9. Deliberately not built

Lattice infill as geometry (the owner, 2026-12-14); milling, casting and molding
direction constraints INSIDE the optimizer (the result is measured for its process
afterwards, section 12, not shaped by it); stress-constrained optimization; smooth B-spline or
T-spline output; a gallery of outcomes; a cloud solve; a materials table.

## 10. Numbers so far (2026-12-14, Apple M4, kernel Python: numpy 1.26, scipy 1.16)

One stiffness solve on a uniform density (0.3), Jacobi-preconditioned CG,
8-node hexes:

| Grid | Elements | DOF | Assemble | First CG solve |
|---|---|---|---|---|
| 40×20×20 | 16,000 | 52,920 | 0.15 s | 0.44 s |
| 60×30×30 | 54,000 | 172,980 | 0.54 s | 2.2 s |
| 80×40×40 | 128,000 | 403,440 | 1.5 s | 7.3 s |

These are the easy case. Real iterations have density contrast and need the
multigrid; 50 to 100 iterations suggest 2 to 10 minutes for a 60×30×30 bracket,
a guess until phase 0 measures it.

### Phase 0, first spike (2026-12-14, same machine)

`simp.py` (scratch, not product code): 8-node hexes, a density filter, Heaviside
projection, optimality-criteria updates, CG preconditioned by a node-based
geometric multigrid (Galerkin coarse levels, damped Jacobi smoothing, a direct
solve at the coarsest).

- **The element is right.** A solid 48×16×8 cantilever under a unit tip load:
  tip deflection 53.72 against 55.17 from beam theory with shear (0.974; 8-node
  hexes are slightly stiff in bending).
- **The optimizer works.** The same cantilever at 30 % volume: 0.4 % grey cells
  at the end, symmetric to 0.0 about its mid-plane, 38 s for 120 iterations.
- **Multigrid is needed.** At 64×32×16 with real contrast, CG took 961
  iterations a solve with Jacobi and 46 with multigrid: 4.2 s against 1.5 s an
  iteration.
- **Time per optimization iteration, multigrid** (late iterations, densities
  well separated):

| Grid | Elements | Per iteration | Assembly share | 100 iterations |
|---|---|---|---|---|
| 64×32×16 | 32,768 | 1.5 s | 0.37 s | about 2.5 min |
| 64×32×32 | 65,536 | 2.2 s | 0.75 s | about 3.6 min |
| 96×48×48 | 221,184 | 9.0 s | 3.1 s | about 15 min |

Assembly is a third of the time and is rebuilt from scratch each iteration; a
fixed sparsity pattern scaled in place should cut most of it (not tried).
Not compared yet: the published 3D benchmark compliances.

### Phase 0, the two showcase runs and the geometry (2026-12-14)

Code in `tools/topology_spike/` (`simp.py` the solver, `mesh.py` the mesher,
`show.py` the two problems, `present.py` the project brought through the real
server). Both runs were made side by side on the same machine.

| Run | Grid | Material | Iterations | Time | Grey at the end |
|---|---|---|---|---|---|
| Cantilever (held on one face, tip load) | 64×32×32, 2 mm cells | 12 % | 150 | 623 s | 0.8 % |
| Bridge (two bottom supports, load mid-top) | 96×24×32, 2 mm cells | 10 % | 150 | 507 s | 0.6 % |

The shapes are the expected ones (four arms converging on the load for the
cantilever; an arch, diagonals and a tie for the bridge). Iterations hit the
cap of 150 rather than converging on change; a convergence rule is phase 1's.

**Geometry.** Surface nets on the density smoothed once or twice, Taubin
smoothing: 17,208 and 19,848 triangles. FreeCAD's mesh checks: closed,
manifold, no self-intersection. Through the server, `import`, `build`,
`measure wall_thickness` (sampled: 4.41 mm and 4.61 mm thinnest), `render` and
`view` all work on them. What phase 0 found:

- **Pinched edges.** Surface nets joins two cells that touch only along an edge
  with an edge shared by four faces, which FreeCAD reads as open. Fixed by
  filling one corner of every diagonal 2×2 square before meshing (`unpinch`).
  Corner-only contacts still need a second blur pass to pass as a valid solid.
- **The import limit.** `imports.MESH_MAX_FACETS` is 20,000 triangles; a finer
  result would exceed it. The product's own `topology()` body needs either a
  higher limit for its own bodies or decimation (phase 2 decides, with times).
- **`render` draws every facet edge,** so a faceted body looks dark and busy.
  Phase 2: draw only sharp edges (by dihedral angle) on mesh bodies.
- **Mesh volume is 12-23 % below the voxel volume** (smoothing and the iso level).
  The volume target should be met on the final body, not on the voxels.
- **Grid-boundary faces are cut flat and ragged,** and one hair-thin strut survived
  in the cantilever. A one-cell void border around the design space and a
  minimum-member check belong in phase 2.
- Not tried: the join with exact B-rep keep-in features (a boss through the mesh).

## 11. Not verified

Whether a model given this function uses it well (no live agent run, phase 5);
the optimizer on anything but the test problems and the bracket; designs larger
than 160,000 cells; `make` on curved inside corners (only flat ones are judged
sharp) and against a real machinist's or toolmaker's opinion; the infill model
against a printed coupon.

## 12. What was built (2026-12-15)

**The solver** (`kernel/athena_kernel/topopt.py`, numpy and scipy only): SIMP,
penalty 3, a density filter, Heaviside projection stepped 1, 2, 4, 8, 16,
optimality-criteria updates, 8-node hexahedra, CG with a geometric multigrid
preconditioner on a fixed sparsity pattern. A 48 x 16 x 16 cantilever at 30 %
solves in 36 s with 0.1 % grey cells.

**`topology(...)` in a program and `simulate("topology")`**
(`kernel/athena_kernel/topology.py`): the region, `fixed`, `loads`, `keep`,
`avoid`, `volume`, `min_feature_mm`, `process`. The answer is the solid and its
numbers (stiffness against the full region, the volume reached, the limits:
these loads only, stiffness not strength, no manufacturing constraint applied in
the optimizer, features under two cells not resolved). The preview is read-only
and changes no fingerprint. A load on no material, nothing held, a zero force or
an unknown process is NOT MEASURED with the reason.

**Heat** (2026-12-24, `docs/sim/cooling.md`). Every load `{at, heat_w}` in place of
`force_n` finds the shape that carries that heat best to `fixed`, held at one
temperature: the same optimizer with one unknown a node, an empty cell conducting
1/1000 of a solid one. `k_w_mk` only scales the answer's temperatures. Air on the
shape's own sides is not in it.

**The surface.** The filtered density is sampled three times finer (cubic),
blurred, unpinched, meshed by surface nets and Taubin-smoothed. Where it meets a
keep, an avoid or the region's wall it is first extended two cells by the
NEAREST inside value (dilation flared lips at the walls), then cut exactly: common
with the region, fused with the keeps, the avoids cut. So a bore stays an exact
cylinder. Decimated to 20,000 triangles. The bracket: solve 65.6 s at the default
2.3 mm cells (224 s at 1.5 mm), the solid about 14 s, the trims about 7 s, about
17,000 faces. A render shades it smooth and draws no facet edges
(`model.is_faceted`, `mesh._soft_facet_edge`).

**Kept.** Solve and solid are kept on disk by a key computed ONCE, before
anything tessellates: a shape's BREP text gains its triangulation when it is
tessellated, so a key taken later changed and a kept rebuild took 19.6 s. It now
takes 0.7 s. The server's kernel timeout grows by each `topology` call's limit
(`llm.response_timeout`).

**Checks on a faceted body.** `stress` meshes it with straight mid-side nodes
(ccx refused curved ones as non-positive Jacobians), finds loaded faces by corner
nodes, and caches the face list (326 s became 14 s). The bracket: 500 N reaction
balanced; peak 87.7 MPa at a constraint (a singularity, said); 6.7 MPa away from
the constraints; 0.82 mm largest displacement.

**Infill in `stress`** (`kernel/athena_kernel/infill.py`, section 6): `infill
{percent, wall_mm | perimeters x line_width_mm, E_gpa + E_source, yield_mpa +
yield_source, pattern}`. Points within the wall of the surface are solid, deeper
ones the infill; an element takes a modulus mixed by its share of the wall, in
six steps. Figures not stated are Gibson-Ashby estimates (E x rho^2, 0.3 x yield x
rho^1.5), and every answer names them as estimates. The answer gives the wall's
peak and the core's peak apart, the core with its own safety factor. The core is
read one mesh size inside the wall: nearer, the node average carried the wall's
stress into it (10.9 MPa against 0.65). A 20 % sandwich cantilever bends within
12 % of the hand figure (1.648 times the solid beam), and 100 % infill is the
solid beam. Not with several bodies (NOT MEASURED, said); with `print_frame`, see `docs/sim/layers.md`.

**Since 2026-12-30**: loads may name a `case` (each acts alone; the sum of their
compliances is least); `max_stress_mpa` finds the volume from a strength
(`GENERATIVE_DESIGN.md`); the solve runs in a process of its own
(`topopt_host.py`) and starts on coarse cells; struts flare into the kept bodies.

**Manufacturability** (`kernel/athena_kernel/manufacture.py`), for every process:
`add_body(..., process=printed | machined | cast | molded)` stamps a body, `state`
shows it, and `simulate("make")` measures what the process needs from the exact
solid, sampled:

- *molded, cast*: the undercut area along the pull (stated, else the least of x,
  y and z first) and the area under a stated draft (else draft bands);
- *machined*: the area no tool axis reaches (a wall parallel to the tool counts as
  reached, by the tool's side) and the flat inside corners no flat-ended tool can
  cut sharp: a corner is fine when some axis square to it has one face as its
  floor and a clear line out (a pocket's floor edge), and sharp when not (its
  vertical corners). Inside radii under a stated tool radius are listed;
- *printed*: left to `simulate("print")`.

`check` reports these unasked for every body that states a process, and the
acceptance kinds `make_undercut`, `make_draft`, `make_unreachable` and
`make_sharp_inside` judge them. A body with no process is named, never judged;
nothing refuses. `tests/test_kernel_make.py` checks a block, a grooved block, a
pocketed cup with and without fillets, and a closed void against hand figures.
Breaking the ray test on purpose fails seven of its checks.

Tests: `tests/test_kernel_topology.py`, `test_kernel_infill.py`,
`test_kernel_make.py`, and additions to `test_measured_facts.py`,
`test_acceptance_machines.py` and `test_one_agent.py`.

## The native solver (2026-12-31)

`topopt.Solver` runs in Rust when the native library is built (`native/src/topopt.rs`,
`cargo build --release` in `native/`; `AI_CAD_NATIVE=0` turns it off). numpy and scipy stay
as the reference and take over whenever the library is missing or gives no answer.

**What was slow.** Of 33.1 s (under a profiler) on 64 x 32 x 40 cells (30 % filled, 52 iterations; x86-64 with 4
cores, one BLAS thread as in `topopt_host.py`): SuperLU's factor of the coarsest level
7.4 s, the matrix-free product 7.1 s, scipy's sparse products 4.1 s, making the coarse
matrices about 7 s, the direct solves 1.5 s, the filter 1.6 s. The whole solver was moved;
the coarsest level is now a Cholesky factor inside the matrix's envelope.

| Problem | Cells | numpy | Rust, 1 thread | Rust, 4 threads |
|---|---|---|---|---|
| Arm | 12,288 | 17.1 s | 5.3 s | 4.6 s |
| Arm | 81,920 | 30.7 s | 10.0 s | 5.9 s |
| Arm, three load cases | 81,920 | 31.3 s | 14.6 s | 7.2 s |
| Heat | 81,920 | 8.9 s | 4.5 s | 3.0 s |
| Arm, sized for its strength | 81,920 | 75.7 s | 23.1 s | 15.7 s |
| Arm | 221,184 | 99.8 s | 38.4 s | 17.0 s |
| Three arms side by side | 3 x 81,920 | 39.3 s | 11.6 s | 10.8 s |

The best of one to six runs. With other programs busy, three side by side at 4 threads each
took 15 to 16 s against 12 s at one, so `topology._apart` gives each process its share of the
cores; `AI_CAD_NATIVE_THREADS` states the number for each instead.

**The answer.** The filter's product is numpy's to the last bit. The solver's sums are made
in another order, so a design differs by rounding: every problem above took the same
iterations, no cell changed side of 0.5, the densities differ by at most 5e-7 (1.1e-5 when
sized for strength) and the compliance by 2e-10 (1e-8). numpy differs from itself as much,
or more, on another of OpenBLAS's kernels (1.2e-3 when sized for strength). The four decimals
the disk cache keeps were the same in every cell, so its key does not say which solver ran. No
answer depends on the thread count. `tests/test_native_topopt.py` holds densities to 1e-5.

**Not verified:** macOS, Windows and Arm; a processor without AVX2.
