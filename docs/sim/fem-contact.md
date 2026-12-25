# Contact in `stress` (2026-12-23)

Bodies that touch are bonded, unless a call says otherwise. `contact` says that two faces press on each other, may part, and may slide with friction. It is static only.

**Built:** contact without friction, contact with a stated friction, and a stated gap or interference for a fit.
**Not built:** a bolt with a stated preload (measured below: right, but too slow).

## How to call it

```
stress {..., contact: [{between: ["Shaft:faces(dia=20)", "Hub:faces(dia=20)"],
                        friction?, friction_source?,
                        gap_mm? | interference_mm?, fit_source?,
                        mesh_mm?}]}
```

- **`between`** names the faces of one body and the faces of another. Those two bodies are then not bonded to each other. Every other pair stays bonded where it touches.
- **`friction`** is a coefficient. None stated is frictionless, and the summary says so.
- **`interference_mm`** and **`gap_mm`** are along the normal: half of a difference in diameters. They come on top of how the faces are drawn, so draw them touching. With neither, the gap or overlap is as drawn.
- **`mesh_mm`** makes the mesh finer where the faces are near each other, and nowhere else.
- A friction or a fit with no source is used, listed in `estimates` and named in the summary.

For each contact the answer gives `closed`, `normal_force_n`, `friction_force_n`, `friction_used` (the share of what friction can hold), `contact_area_mm2`, `mean_pressure_mpa`, and `peak_pressure_mpa` with where it is.

- Forces on a curved face are added up over the face, not a resultant: over a whole shaft the resultant is zero.
- A peak at the rim of a face is said to grow with a finer mesh.
- A peak over fewer than 20 pressed triangles is NOT MEASURED. The force still is.

## It needs ccx 2.24, and FreeCAD 1.1.4 brings 2.23

Measured on a Mac on 2026-12-23 with the ccx 2.23 of FreeCAD 1.1.4, on the first case below (1000 N down on a block):

| | Block on top | Base under it |
|---|---|---|
| Force through it, expected | 1000 N | 1000 N |
| ccx 2.23, surface to surface | 1000 N | **3736 N** |
| ccx 2.23, node to surface, or mortar | 1000 N | 1000 N |
| ccx 2.24 (Linux) | 1000 N | 1000 N |

It said it had converged. More increments, tighter controls, one thread, stronger or no weak springs, a softer contact and the two sides swapped did not put it right. Whether 2.23 does the same on Linux and Windows was not looked at.

So below 2.24 `contact` is NOT MEASURED, saying so. `AI_CAD_CCX` names another ccx. **With the kernel Intuition CAD installs today, `contact` therefore gives no answer.** Whatever the version, an answer whose supports do not carry the load to 2 % is NOT MEASURED too. On a curved face the force pressed together is added up over the face, not taken from the printed resultant, which is close to zero round a whole shaft.

## When there is no answer

| What happens | What it says |
|---|---|
| A body that only contact holds comes away, slides past its friction or turns | NOT MEASURED, naming the body and the way it goes |
| Pressed faces slide farther than this solve covers | NOT MEASURED, with the distance |
| The solver gives up, or the time limit passes (45 s unless `time_limit_s` says) | NOT MEASURED, never a number from part of the load |
| Two bodies in contact are also bonded through a third | NOT MEASURED, naming them |
| `modal` or `buckling` with `contact` | NOT MEASURED: both are linear, about one stiffness, and faces that open or slide have none |
| `contact` with `thermal`, `print_frame`, `infill`, or a joint modelled as free or held | NOT MEASURED: never checked together |

## Validation

Measured on Linux with gmsh 4.15.2 and **ccx 2.24**, second-order tetrahedra, E 200 GPa, ν 0.3. In `tests/test_kernel_fem_contact.py`, except the rows marked *once*. **It needs ccx 2.24:** see below.

**Hertz: a ball of radius 50 mm on a flat** (a quarter model; load chosen for a contact radius a)

| a | Contact mesh | Peak pressure, expected | Measured | Error | Approach, expected | Measured | Error |
|---|---|---|---|---|---|---|---|
| 1 mm (*once*) | 0.3 mm | 1399.2 MPa | 1411.1 | +0.8 % | 0.019677 mm | 0.019767 | +0.5 % |
| 1 mm (*once*) | 0.2 mm | 1399.2 MPa | 1397.6 | −0.1 % | 0.019677 mm | 0.019733 | +0.3 % |
| 2 mm | 0.5 mm | 2798.3 MPa | 2815.2 | +0.6 % | 0.077413 mm | 0.078103 | +0.9 % |
| 4 mm (*once*) | 0.8 mm | 5596.7 MPa | 5603.9 | +0.1 % | 0.29930 mm | 0.30565 | +2.1 % |

The approach is a²/R less what 45 mm blocks leave out of a half space. At a = 4 mm the blocks are too small for that correction.

**Lamé: a ring 10/20 mm on a shaft 5/10 mm, 0.01 mm of interference** (whole rings, meshes that do not match, nothing else holding the ring)

| | Expected | Error on five meshes, 1.5 to 5 mm |
|---|---|---|
| Hoop stress at the bore | 100 MPa | −1.1 to −0.5 % |
| Growth of the outside | 4.00 µm | −0.9 to +0.4 % |
| Pressure between them | 60 MPa | −6 to −3 % (a surface stress read at the nodes, so it reads low) |

That series was run once, by driving ccx from a script with a contact stiffness of 2 to 5 E per mm. The test runs the 3 mm mesh through the query, with the fit stated and with it drawn.

A push on a lug at 0.6 of what μpAr holds is held. At 1.5 of it, NOT MEASURED.

**Blocks: 10 × 10 mm face, 1000 N down, μ 0.3**

| Case | Expected | Measured | Error |
|---|---|---|---|
| Mean pressure | 10 MPa | 10.00 | under 0.1 % |
| 200 N across: sticks, friction | 200 N | 199.98 N | −0.01 % |
| 400 N across, caught by a bar: slides, friction at μ × the push | 299.6 N | 298.5 N | −0.4 % |
| 400 N across, nothing to catch it | no resting shape | NOT MEASURED | — |
| Pulled apart: what crosses | 0 N | 0 N | — |
| A 0.01 mm gap closes, then a column shortens | 0.0600 mm | 0.05997 mm | −0.04 % |
| A stated 0.05 mm gap on top of it | 0.1100 mm | within 0.3 % | — |

A stuck block moves 7 % more than a bonded one: sticking friction gives a little.

## How it is modelled

ccx `*CONTACT PAIR, TYPE=SURFACE TO SURFACE`, a linear pressure against penetration of 10 E / the contact's mesh size, the whole load in one step.

**Bodies that float before the contact closes** get very weak springs to the ground. Without them the solver loses the body: a ball on a flat left in the first iteration and never came back, and a block with no sideways support drifted 240 mm and was still answered. What the springs carry is read back. Over 1 % of the load, it is solved again with springs a hundred times weaker; still over, there is no answer. The answer states the share.

**Only triangles near the other side are in the contact.** A whole ball on a whole table is 115,000 contact points and did not finish in 100 s. Every triangle left out is checked against the solved shape. One that would have touched is put in and it is solved again.

## What was tried and dropped

- **`*CLEARANCE` for a fit.** It was exact on meshes that match node for node (−0.1 % on the hoop stress). On meshes that do not match, the ring grew 1.7 to 2.7 times as much as the same fit drawn into the solids. The mesh's face nodes are moved instead.
- **`NODE TO SURFACE`.** A uniform 10 MPa read 5.3 to 10.0 MPa at the nodes.
- **`MORTAR`.** Exact on the blocks, but 12 s on 1,200 elements against 3 s. The next case did not finish in 100 s.
- **A stiffer contact.** At 50 to 100 E / mesh size, single points read up to twice the pressure.
- **Judging a slipping body by the springs alone.** A ring pushed past its grip turned 34 mm, jammed on its own straight-line motion, and read as held. The slide limit is there for that.

## A bolt with a preload: right, but too slow

One M8 bolt through two 6 mm plates, 3 mm mesh (4,174 elements), three contacts, μ 0.3, 10,000 N of preload put across a cut through the shank.

| | Expected | Measured |
|---|---|---|
| Force between the plates | 10,000 N | 9,999.5 N |
| 1,500 N across: what crosses between the plates | nearly all | 1,477 N, the rest through the bolt |
| 4,500 N across: friction between the plates | μ × 10,000 = 3,000 N | 2,998 N, the other 1,501 N through the bolt |

The 1,500 N case took **91 s** and the 4,500 N case **136 s**, on the smallest joint worth asking about, when the time limit was at most 100 s. This ccx does not get faster with more threads. ccx's own `*PRE-TENSION SECTION`, as tried here, put 1,262 N across the joint for 10,000 N asked; the figures above come from a cut made by hand, its two sides tied by equations.

So it is left out. A faster contact solver would be needed, not a more accurate one.

## Not verified

- **ccx 2.24 on a Mac or on Windows.** The tolerances are at least twice the errors measured here.
- **Pressure of a pin in a loose hole.** It solves and the force balances. The pressure was compared with nothing.
- **More than one contact at once,** in the query. The bolt trial had three.
- **Contact at a pose:** one pin in a lug turned 180° moved 0.0619 mm against 0.0616 mm.
- **Large faces.** The time goes with the triangles that touch.
- **Friction that depends on the order of loading.** The load goes on once, from nothing.
- **No live agent run** has used it.

## Where it lives

| File | What |
|---|---|
| `kernel/athena_kernel/fem_contact.py` | No FreeCAD: what `contact` may say, the deck, the pressures, how far faces slid |
| `kernel/athena_kernel/stress_contact.py` | Which bodies and faces, the solve and its checks, what the answer says |
| `tests/test_fem_contact.py` | The arithmetic, no kernel |
| `tests/test_kernel_fem_contact.py` | The cases above |
