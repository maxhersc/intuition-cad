# Which flow solver: SU2 with gmsh, or OpenFOAM

**Status: trial done on 2026-12-24, no product code written. The owner decides.**
Both programs were run on one Mac (Apple silicon, 10 cores, 16 GB, macOS 27.2.1),
at most 4 cores and 6 GB, on the same shapes with the same turbulence model
(k-omega SST, steady unless said). Other work kept the machine busy
throughout, so wall times are longer than on an idle Mac. Anything marked
**read** comes from the project's own files or pages and was not run here.

## 1. Recommendation

**OpenFOAM, as a separate program the person downloads from its publisher and
we start as a separate process.** Three reasons, in order of weight:

1. **Its mesher took the product's own messy export unaided.** The
   desk-robot-arm example (16 bodies, a 4 mm plate, screws, servos that touch)
   went from the exported STL to a mesh its own checker passes, with wall
   layers, on the first try: 1.5 mm of layer on average. gmsh reached at most
   0.115 mm, after several corrections to our own script, and every layered
   mesh it made failed OpenFOAM's checker (section 5).
2. **A build that runs on an Apple silicon Mac exists.** SU2's released Mac
   programs are Intel only and would not start here.
3. **The stock build already holds the moving parts a later wave needs**
   (section 7).

It is not a win on every count. SU2 is far smaller, has the easier licence,
ships threaded Windows and Linux builds, fails in plainer words, and was
steadier and slightly closer on the Ahmed body at 25 degrees with about a
million cells.

The first reason is a difference of degree. gmsh's thin layers could be made
to work on simpler parts, or by thinning them near gaps ourselves, but that
would be a mesher we write and keep.

**What would change this:** an arm64 SU2 release together with a mesher that
makes wall layers on real CAD; or the OpenFOAM Mac app being dropped or
blocked by macOS (it is one person's packaging, ad-hoc signed, not notarised);
or the owner deciding that a GPL program may not be used even as a separate
download. That last one would also rule out gmsh, and so the SU2 route as
tried here.

## 2. Comparison

| | SU2 8.6.0 with gmsh 4.15.0 | OpenFOAM v2612 (gerlero app 2.3.1) |
|---|---|---|
| Released build runs on this Mac | **No.** Intel only; "Bad CPU type in executable" without Rosetta | Yes, arm64 |
| What was tested | our own arm64 compile of its 8.6.0 source | the released build |
| Real product solid, wall layers | made only up to 0.115 mm thick, with faulty cells (section 5) | made, 1.5 mm on average of the 1.9 mm asked: 352,224 cells, 3.26 of 4 layers on average, "Mesh OK" |
| Same solid, no layers | 177,078 cells in 6.5 s, solved | not needed |
| NACA 0012, 10 degrees, same mesh | lift -2%, drag **+32%** against NASA's SST result | lift -0.1%, drag **+3%** |
| Ahmed 25 degrees, finest solved | drag 0.301: +1% to +5% (975,257 cells) | drag 0.279: -3% to -6% (1,091,501 cells, half body), wandering 0.267 to 0.286 |
| Ahmed 35 degrees | drag 0.360: **+29% to +39%** | drag 0.377: **+35% to +45%**, wandering 0.361 to 0.389 |
| Mesh, about 1 M cells | 18 s, 0.7 GB | 275 s, 2.4 GB, one core |
| Solve, about 1 M cells, 4 cores | 821 s for 1300 steps, about 3 GB | 814 s for 800 steps, about 2.4 GB |
| Moving ground | run | run |
| Turning wheels | read | read |
| Small cells where asked | run (size fields) | run (refinement boxes) |
| Restart from a neighbour | run, same mesh; other mesh read | read |
| Driven from files, no window | yes | yes |
| Failure messages | plain sentences | settings errors excellent; a diverged run is a stack trace |
| Licence, as stated by the project | LGPL 2.1; gmsh is GPL | GPL 3 or later |
| Download | Mac 22.6 MB (one core), 29.4 MB (MPI) | Mac 264.7 MB |
| On disk | 57 to 73 MB, plus an MPI for the parallel Mac build | about 1.2 GB |

Cell counts for the two Ahmed columns are not like for like: OpenFOAM solved
half the body with a symmetry plane, SU2 the whole of it, because gmsh's
extruded layers do not stay in the plane.

## 3. NACA 0012, against NASA

Reynolds number 6 million, one gmsh mesh for both solvers (56,222 cells, first
cell about y+ 0.5, made in under a second). References from the NASA
turbulence modelling resource (tmbwg.github.io/turbmodels): Ladson's
experiment (NASA TM 4074, tripped, three grits, interpolated by us to the
angle) and CFL3D with SST.

| | lift | drag | time, 4 cores |
|---|---|---|---|
| 4 degrees, experiment | 0.427 to 0.430 | 0.0081 to 0.0088 | |
| 4 degrees, OpenFOAM | 0.443 | 0.00799 | 116 s |
| 4 degrees, SU2 | 0.438 | 0.00861 | 175 s |
| 10 degrees, experiment | 1.059 to 1.067 | 0.0115 to 0.0119 | |
| 10 degrees, CFL3D SST | 1.0778 | 0.01236 | |
| 10 degrees, OpenFOAM | 1.0763 | 0.01277 | 148 s |
| 10 degrees, SU2 | 1.0551 | 0.01634 | 174 s |

- **A finer mesh did not help either.** With 204,750 cells at 4 degrees
  OpenFOAM gave 0.419 and 0.0091 after 3000 steps (903 s), further from the
  experiment in lift, and still creeping. SU2 had not settled after about 4450
  steps (lift 0.444 to 0.456). Not understood; neither is a converged answer.
- **First tries failed in both.** OpenFOAM diverged with its usual relaxation
  of 0.9 and needed 0.7. SU2 diverged at CFL 40 to 50 and without a limiter,
  and its drag depends on the limiter: 0.0186 with the default, 0.0163 with
  the one shown. A user would have met all of these.

## 4. Bluff body and ground

### Ahmed body

Reynolds number 2.78 million, 50 mm above the ground, wall functions, no
stilts. **The references are secondary and disagree.** The ERCOFTAC pages for
AC 1-05 give the conditions and no drag table. For 25 degrees: 0.298 (Ahmed,
quoted in MDPI Fluids 6(11):407) and 0.2875 (read off figure 4 of SAE 840300
by SimScale). For 35 degrees: about 0.26 and 0.28, seen only in a search
summary of MDPI Energies 13(24):6592, whose table we could not open. ERCOFTAC
itself says steady models do not reproduce this flow well at 25 degrees.

| | cells | mesh | solve, 4 cores | drag | lift |
|---|---|---|---|---|---|
| OpenFOAM 25 | 206,285 half | 110 s, 0.5 GB | not solved | | |
| OpenFOAM 25 | 556,080 half | 434 s, 2.5 GB | 793 s, 1.5 GB | 0.267 | 0.116 |
| OpenFOAM 25 | 1,091,501 half | 275 s, 2.4 GB | 814 s, 2.4 GB | 0.279 | 0.269 |
| OpenFOAM 25 | 1,935,575 half | 1328 s, 4.9 GB | stopped at step 78, 4.7 s a step, 2.7 GB | | |
| SU2 25 | 323,639 whole | 9 s, 0.3 GB | 317 s after a 2500-step start, 1.7 GB | 0.350 | 0.314 |
| SU2 25 | 975,257 whole | 18 s, 0.7 GB | 821 s, 3.0 GB | 0.301 | 0.236 |
| OpenFOAM 35 | 556,783 half | 262 s, 1.2 GB | 1434 s, 1.5 GB | 0.377 | 0.243 |
| SU2 35 | about 0.32 M whole | seconds | 739 s, 1.4 GB | 0.360 | 0.257 |

Solve memory is the largest process times four, so it is an upper figure.
Forces are averages over the last 300 steps (200 for OpenFOAM at 35).
OpenFOAM's still wandered at the end: at 25 degrees on the finer mesh, drag by
0.019 and lift from 0.22 to 0.30. SU2's moved by less than 0.005 in drag.

- **Steady-looking drag is not proof.** OpenFOAM's drag at 25 degrees moved
  about 5% between meshes while its lift went from 0.12 to 0.27.
- **Both get 35 degrees badly wrong**, and both say 35 has more drag than 25
  when the experiment says less. A tool built on either would rank these two
  designs the wrong way round.
- **Two million cells: meshed, not solved.** OpenFOAM made 1,935,575 cells for
  half the body, which its checker passed, in 22 minutes and 4.9 GB. Solving
  fitted in memory, but at 4.7 s a step 800 steps would have taken about an
  hour, on a Mac others were loading heavily, so we stopped it at step 78. It
  has no force result. gmsh made 1,728,535 cells in 39 s and 1.2 GB; SU2 was not
  run on them (estimated 5 to 7 GB). The largest cases solved are the two of
  about a million.

### Inverted wing near a moving ground

**Zerihan and Zhang could not be reached** (their figures and the section's
coordinates were refused by both sites that hold them), so there is no error
figure here. Instead both solvers ran one shape of ours: an inverted NACA 4412
at 6 degrees, Reynolds number 460,000, same 2-D meshes.

| height / chord, ground | OpenFOAM lift, drag | SU2 lift, drag |
|---|---|---|
| 1.0, moving | -1.122, 0.0194 | -1.093, 0.0195 |
| 1.0, fixed | -1.174, 0.0210 | -1.122, 0.0220 |
| 0.3, moving | -1.418, 0.0325 | -1.339, 0.0331 |
| 0.3, fixed | -1.409, 0.0344 | **-1.001**, 0.0267 |

A moving ground is one line of settings in either. Both show downforce rising
near a moving ground. SU2's runs were poorly converged, and the fixed-ground
row at 0.3 is a real disagreement.

## 5. The messy solid

The desk-robot-arm example, exported by the product.

- **OpenFOAM (snappyHexMesh), straight from the STL, first try:** 352,224
  cells, 133 s, 0.9 GB; solved in 143 s (400 steps). Drag coefficient 0.411 on
  0.01 m2. No reference exists for it.
- **gmsh without layers:** joining the 16 solids took about a second, 177,078
  cells 6.5 s. SU2 solved it in 63 s: 0.446. Without layers the skin
  friction and any separation from a curved face are not to be trusted.
- **gmsh with layers, from the exact solid: only very thin ones.** It grows
  one uniform thickness from every face and does not thin it where two faces
  are close, so the tightest gap on the part sets the limit for all of it.

| total thickness | layers | result |
|---|---|---|
| 0.005 mm | 1 | meshed; 22 open cells, no negative volumes |
| 0.045 mm | 2 | meshed, 239,594 cells in 9 s; 20 cells of negative volume |
| 0.100 mm | 1 | meshed; 22 open cells |
| 0.114 mm | 3 | meshed; 43 cells of negative volume |
| 0.115 mm | 4 | meshed, 271,187 cells in 8 s; 73 cells of negative volume |
| 0.15 to 0.82 mm (six tries) | 1 to 5 | failed: the layer tops run into each other |

  None passed OpenFOAM's checker. SU2 warned that 42 and 76 prisms were
  "distorted", ran anyway, and gave 0.497 (0.045 mm) and 0.480 (0.115 mm)
  after 400 steps.
- **gmsh with layers, from the exported STL:** failed in all four setups
  retested, "Wrong topology of boundary mesh for parametrization".

**An earlier version of this note said gmsh failed in every setup. That was
wrong.** Those tries had two mistakes of ours in them: a gmsh loop written on
one line, which runs once, and the wrong face taken as the top of each layer.
The table is from runs where each top was checked.

gmsh can also write a broken mesh without saying so. A mistake in our script
left gaps in the layer tops; gmsh reported nothing and OpenFOAM's checker
passed it, while SU2 refused it with "The surface element (0, 3999) doesn't
have an associated volume element".

## 6. Licence, builds and fit

**In the projects' own words**

- SU2, `LICENSE.md`: "GNU LESSER GENERAL PUBLIC LICENSE Version 2.1, February
  1999". Download page: "available freely for use under the GNU Lesser General
  Public License, version 2.1." Its source tree also carries METIS and
  ParMETIS (University of Minnesota copyright, no licence file found in those
  folders) and Tecplot's TecIO under its own agreement.
- OpenFOAM, `LICENSE.md`: "You may use, distribute and copy the OpenFOAM CFD
  Toolbox under the terms of GNU General Public License version 3 [...] or (at
  your option) any later version."
- The Mac app's README: "This offering is not approved or endorsed by OpenCFD
  Limited, producer and distributor of the OpenFOAM software via
  www.openfoam.com, and owner of the OPENFOAM(R) and OpenCFD(R) trade marks."
- gmsh 4.15.0 reports "GNU General Public License".

**Fit with `CAD_BACKEND.md`.** Its rule is "The process boundary is the licence
boundary", with GPL items left out of the bundle. A solver the person
downloads from its publisher and we start as a separate program with files in
and out follows that, for either choice. It is the pattern already used for
gmsh and ccx, whose question `ENGINEERING_MCP.md` still leaves open for the
owner. This is a reading, not legal advice.

**Builds** (Windows and Linux were read about, not run)

| | SU2 | OpenFOAM |
|---|---|---|
| Mac, Apple silicon | none; Intel build needs Rosetta | the app, macOS 15 or later |
| Mac, Intel | yes; one core, or MPI with MPICH installed separately | last supported by app 2.1.2 (OpenFOAM v2506) |
| Linux | threaded 31.6 MB; MPI 39.0 MB | openfoam.com packages for the main distributions; conda-forge 2412, x86-64, 126 MB |
| Windows | threaded 29.4 MB; MPI 30.3 MB needs Microsoft MPI | OpenCFD's installer for v2606, 203 MB; parallel runs need Microsoft MPI (administrator) |

- **Rosetta is not a way out.** Apple says it is available "for any Mac with
  Apple silicon using macOS 27 or earlier", and from macOS 28 only "for
  certain older, unmaintained games".
- `PLAN.md` says OpenFOAM has no simple Windows route. It has an installer,
  one release behind when looked at, and it "does not support compilation of
  OpenFOAM or dynamic code."
- **First opening of the Mac app is unsolved.** Its README warns that macOS may
  refuse it until the person allows it. We never opened the app: we attached
  its read-only disk image inside the trial folder and ran the programs from
  there. The product would need to settle which of these it does.

## 7. Moving parts, for the later wave

| | SU2 | OpenFOAM |
|---|---|---|
| Whole mesh moving | run (below) | run, no usable answer (below) |
| Sliding interface | read | read |
| Deforming mesh | read | read |
| **Overlapping meshes** | **none found** in its settings template | run: a shipped example, in the stock build (below) |
| Movement from a table | not found | read (`tabulated6DoFMotion`) |
| Movement driven step by step from outside | read: only through its Python wrapper, **which is not in the released builds** | read: `externalCoupled` and `lumpedPointMotion` exchange files with an outside program |
| Forces each step | run | run |

**Overlapping meshes, OpenFOAM's own `simpleRotor` example** (2-D, a rotor mesh
turning inside a fixed one), with our addition of forces written each step:
half a turn, 249 steps, in 25 s on one core with the released build. It shows
the machinery works, not that its forces are right.

**A pitching aerofoil in both:** the NACA 0012, 2 degrees about its quarter
chord, reduced frequency 0.1, against Theodorsen's closed form (lift amplitude
0.186, lagging 2.6 degrees).

- **SU2:** 0.180, lagging 4.1 degrees, 80 steps in 62 s. A good match.
- **OpenFOAM: no usable answer in five tries.** The first was too slow and we
  stopped it at a quarter of the run. The second finished in 27 s and reported
  success with lift swinging between -53 and +18. Two more diverged within a
  few steps, and one stopped on a mistake of ours in its settings file. We
  think our settings are at fault, on a mesh with very thin wall cells, but
  did not show it. Whoever takes the moving wave should start from a shipped
  example, and budget time for this.

## 8. What the product must not promise

- **Drag of a blunt body with separated flow.** 35 degrees was 29% to 45% off
  in both, in the wrong order against 25 degrees.
- **Which of two blunt designs is better,** unless the difference is far larger
  than those errors.
- **Lift of a car-like body.** It more than doubled between two meshes.
- **An answer from one mesh,** or that a finished run is a converged one. One
  run here finished cleanly with nonsense in it. Settling of the forces has to
  be checked by us and shown.
- **Wall layers everywhere asked.** The good mesh still had 77% of the thickness.
- **Stall, or agreement with Zerihan and Zhang.** Neither was tested.
- **Two million cells in minutes.** The mesh alone took 22, and nearly 5 GB.
- **That it works first time.** Both needed their settings changed by hand.
- **Intel Macs,** with a current OpenFOAM.

## 9. Not tried

SU2's released Mac build; any Windows or Linux build; a finished 2 million cell solve;
Zerihan and Zhang; turning wheels; restarting on a different mesh; overlapping,
sliding or deforming meshes in either beyond the example above; driving either
from outside step by step.

SU2's numbers come from our own compile, with CGNS and Tecplot output off and
typed-in output formulas stubbed out. Its speed says nothing certain about the
released build.
