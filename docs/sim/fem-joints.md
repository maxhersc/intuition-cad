# Pose and joints in `stress`, `modal` and `buckling` (2026-12-23)

Until now the three finite-element queries read the shape as built, and several bodies were bonded wherever they touched. Two things followed:
- a linkage could not be checked at the angle where it is loaded;
- a hinge whose halves touch was a weld, so the machine read stiffer, and its buckling load higher, than it is.

`pose` and `joints` fix both. A call that gives neither gets the numbers it got before. If a joint record lies between two of its bodies, its summary now also says that the joint was welded and what to pass instead.

## How to call it

```
stress | modal | buckling {..., pose: {joint: deg or mm},
    joints: {name: "free" | "held" | "welded"
                   | {as, faces, stiffness_nm_per_rad, stiffness_n_per_mm, source}}}
```

### `pose`, and what frame each thing is in

The pose is computed on copies (`mechanics.Scene`, `assembly.pose_state`), as in `statics` and `sweep`. It is never applied to the design. Motion links are followed. A value past a joint's limits is refused in the same sentence as everywhere else.

| Thing | Frame |
|---|---|
| `loads` directions, `supports` directions, gravity | World axes, at the pose |
| Every position in the answer | World, at the pose. `as_built_places` and `moves_most_at_as_built_mm` give them on the body as built too |
| Face selectors | The body **as built**, then carried. `faces(at="min x")` is the face at min x as built, whatever the pose |
| `probes` points | The body as built (the one the point is in or nearest), then carried. The answer gives both points |
| `print_frame.build_axis` | The body as built, then carried: layers turn with the part |

The answer states this in `pose.frame`, and its summary starts with the pose.

### `joints`

A joint record between two of the analysed bodies can be:
- **`free`**: a pin or a slide. A revolute carries everything but turning about its axis, a slider everything but sliding along it. A cylindrical joint lets go of both, a ball of every turn.
- **`held`**: the motor, gearbox or lock holds it. Rigid there, or on a stated stiffness with its source. A stiffness with no source is used and named as the caller's own estimate.
- **`welded`**: bonded where the bodies touch.

**Nothing said means welded, as before.** The summary then says `joint 'x' is modelled as WELDED` and what to pass. If the two sides do not touch, the summary says the joint is not modelled at all.

The bodies of the two parts of a modelled joint are not bonded to each other, even where they touch. Other contacts stay bonded, such as a pin and the part it is filed in.

**The faces that carry a joint** are listed in the answer. They are named by the caller (`faces: ["Arm:faces(...)", "Base:faces(...)"]`) or read off the exact solids:
- Turning: a shaft and a bore on the joint's axis that stand in each other, over the stretch where they do. If none do (two bores and no pin among the bodies), each side's smallest bore, with a note that the pin is taken as rigid.
- Sliding: the pairs of faces along the axis that face each other within 1 mm, over the stretch where they overlap at this pose.
- Ball: the spherical faces centred on it.
- None found is NOT MEASURED, saying what to name.

**What each joint carries** (`stress`): `force_n`, `moment_nm`, `torque_about_axis_nm` (what the motor must hold), `turned_deg`, `slid_mm`.

**When a free joint leaves the machine able to move**, the answer is NOT MEASURED and names the joint. This is counted on rigid bodies before the solver runs. Three pins in a straight line count too: they can move by a hair. `modal` does not refuse it. It sets that many modes apart at zero, and says a hanging arm's swing has no frequency here because gravity's pull is not modelled.

Other things the summary says:
- a joint is **short-circuited** when its two sides are also bonded through another body;
- a joint named but not between two analysed bodies plays no part.

At a pose, a joint marked `loop` must close. If its sides are more than 0.02 mm or 0.06° apart, the answer is NOT MEASURED, with the gap.

## How it is modelled

Each side's motion at the joint is the area average of its faces' displacement and the rotation that best fits it, both linear in the nodes. The difference of the two sides, in the joint's own frame, is up to six linear equations. Each has an own node as its last term.

- That node is held for a tied motion, so its reaction is what the joint carries.
- It has a `SPRING1` for a stated stiffness.
- A free motion has no equation.

An average was chosen over a rigid coupling because it does not stiffen the bore. It is the distributing kind of coupling, written out as `*EQUATION` so that one form serves all three procedures. `*EQUATION`, `*BOUNDARY` on the own nodes and `SPRING1` were each run in `*STATIC`, `*FREQUENCY` and `*BUCKLE` on ccx 2.23 first.

Found on the way, on ccx 2.23:
- A spring stiffness written without a decimal point (`500000`) is refused as "*SPRING card without data".
- The printed reaction at a supported node that is also in an equation includes the joint's own force (95.93 N read for 100 N), and an own node's leaves out a load on the eliminated node (1.334 N for 1.386 N). Both are corrected.
- **A ccx before 2.23 prints 0 N at an own node, whatever the joint carries** (2026-12-30). FreeCAD 1.1.4 brings 2.22 on Windows, so until 0.8.5 every joint there read 0 N and 0 N m, and the reaction with it, while the displacements and stresses were right. For such a ccx (`fem.RF_SOUND`) the held node gets a `SPRING1` 10⁵ times as stiff as the joint's own size of the stiffest material, and its printed stretch gives the load. Against 2.24 on the same deck the loads agree to the digits that matter for any factor from 10⁵ to 10¹⁰ (0.1 % off at 100), and all of `tests/test_kernel_fem_joints.py` holds on 2.22. A newer ccx gets the deck it always got.
- Matrix set-up time grows with the cube of the nodes in an equation (0.6 s at 90 a side, 59 s at 430). A side keeps at most 90 nodes, spread evenly.

## Validation

Measured 2026-12-23 with gmsh 4.15.0 and ccx 2.23, 4 mm second-order tetrahedra unless stated. Steel, E 200 GPa, ν 0.3. In `tests/test_kernel_fem_joints.py`.

| Case | By hand | Measured | Error |
|---|---|---|---|
| Column between two pins, L/h 20, Euler | 41,123 N | 40,779 N | −0.84 % (shear alone is −0.64 %) |
| The same, L/h 40 | 10,281 N | 10,259 N | −0.22 % (shear alone −0.16 %) |
| The same, welded by default | — | 20,260 N | 1.97 × the pinned load |
| Toggle at 20°, force in each bar, F/(2 sin a) | 1461.90 N | 1461.87 N | −0.003 % |
| Toggle at 40° | 777.86 N | 777.86 N | under 0.001 % |
| Toggle at 20°, buckling load, 2 sin(a) π²EI/L² | 11,522 N | 11,461 N | −0.53 % |
| Toggle at 40° | 21,654 N | 21,534 N | −0.56 % |
| Crank's slider held: the bars' thrust, F/(2 tan a) | 1373.7 N | 1373.7 N | under 0.1 % |
| Beam under a uniform load, both ends on free hinges | 1.2578 mm | 1.2566 mm | −0.10 % |
| The same beam welded at both ends | 0.2578 mm | 0.2547 mm | −1.2 % |
| Both joints held | 0.2578 mm | 0.2575 mm | −0.12 % |
| Moment in each held joint, wL²/12 | 33.33 N m | 33.31 N m | −0.08 % |
| One end on a 2000 N m/rad spring: its moment | 22.22 N m | 22.19 N m | under 0.5 % |
| Arm turned 30° and 90° with its load, against as built | 0.200528 mm | 0.200528, 0.200524 mm | 0.002 % |
| Pinned-free bar, in the pin's plane | 893.9 Hz | 888.2 Hz | −0.63 % |
| Stiff bar on a 10 N m/rad spring | 10.997 Hz | 10.981 Hz | −0.14 % |
| Pinned-pinned bar | 572.2 Hz | 569.9 Hz | −0.40 % |
| Arm under its own weight, held joints, against `statics` | 0.110464, 0.023795 N m | the same | under 0.001 % |
| Slider on a 100 N/mm spring under 50 N | 0.5 mm | 0.5 mm | under 0.1 % |
| Two unequal bars at two poses, a load along neither: each joint's force, direction and sign | 772 and 1334 N; 644 and 356 N | the same, 0.04 to 0.15 N out of the plane | under 0.05 % |
| Held arm at a pose under a skew force: the whole moment −r × F at each joint | (0.58589, −1.23502, −3.27753) N m | the same | under 0.001 % |
| Cylindrical joint, 10 N at 40 mm: its torque; on a 50 N m/rad spring, its turn | 0.4 N m; 0.4584° | 0.4 N m; within 1 % | — |

**On Linux** (gmsh 4.15.2, ccx 2.24, 2026-12-23) every case above holds the same tolerance. The column at L/h 20 reads 40,786 N.

**Calls without `pose` or `joints`** were compared with the commit before (`e803b24d`), 13 calls of `stress`, `modal` and `buckling`: every number is identical. The answer differs only by the `joints` rows and the sentence about a welded joint.

## Found in review (2026-12-23)

The review was of the first version of this, by a session that had not written it. Each has a test that fails without its fix.

- **A stiffness against a motion the joint lacks** (N m/rad on a slider) was dropped and the joint solved as FREE, while the summary said "held by a spring". Now NOT MEASURED, naming the figure to state.
- **Two bodies that meet only along an edge**, which a pose easily brings about, share nodes there but no face: a hinge with nothing against it. `stress` answered 1.5 × 10⁹ mm. Now it is counted like a free joint: NOT MEASURED naming the bodies and the joint, and set apart at zero by `modal`. This also holds without `pose` or `joints`.
- A probe inside one body but near the surface of another was given to the other (a distance is to a solid's surface, from inside too), so under a pose it was carried with the wrong part. One on a pin or its hole could also read the other body's node in the same place.
- A cylindrical joint with one motion on a stated spring is free in the other: the summary now says so.
- A shaft much smaller than its bore (more than 1 mm in radius) is still used, and the summary now says the gap is taken as rigid.
- A joint that turns more than 5.7° under the load is said to be past what a small-displacement solve means.
- A slide's faces could include the back of a thin wall.
- A stretch of a shaft shorter than a mesh triangle fell back to the whole shaft; now to the triangles that cross it. No test reaches this one.
- The summary printed the reaction as `np.float64(...)`.

A toggle free to go sideways buckles sideways first, at 0.66 (20°) and 0.38 (40°) of the in-plane load. That is real: a chain on parallel pins has nothing else to stop it there.

## Not verified, and not built

- **Stress near a joint's faces is not a pin's pressure on its hole.** The average spreads the load evenly and pulls as well as pushes. The joint's faces count as constraints, so `peak_away_from_constraints` is read away from them.
- **No play and no friction** in a joint. A single off-centre lap carries its moment through the joint, as a pin that cannot tilt would.
- **A joint's second-order moment in buckling** (a moment that follows the turning joint) is not modelled. The cases above load their joints with forces.
- **Motion links carry no force.** A linked joint is held only if `joints` says so.
- **`thermal` with a modelled joint** is NOT MEASURED: how heat crosses a pin is not known.
- **No large assembly.** The most was six bodies and four joints.
- **No live agent run** has used any of it.

## Where it lives

| File | What |
|---|---|
| `kernel/athena_kernel/fem_joints.py` | No FreeCAD: `parse_joints`, a side's average motion, the equations, the count of free motions |
| `kernel/athena_kernel/fem_pose.py` | `Placing` (as built and posed), `Joint` (its faces), `Joints` (who is bonded, what the answer says) |
| `kernel/athena_kernel/fem.py` | `Boundary.ties` in the deck, `joint_loads`, the corrected reaction |
| `kernel/athena_kernel/stress.py` | `_Model(pose, joints)`, `Setup._join`, `in_body_axes` (a print's stresses in the body's own axes) |
| `acceptance.py` | `fem_stress` and `fem_displacement` items may carry `pose` and `joints` |
