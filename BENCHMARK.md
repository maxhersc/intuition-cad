# The benchmark's instruments — design note

*For MAX-39 and MAX-40. `FRONTIER.md` §4 is the plan this serves; this note
covers only the parts that are code: the acceptance-sheet format, the scorer,
the ledger's `condition` column and condition K's bare-kernel MCP. The briefs
and their real sheets are MAX-38 and are not written here. §5 checks the
format against the draft of those briefs (`BASELINE_BRIEFS.md`, unapproved,
on `claude/baseline-briefs`), item by item.*

## 1. What gets scored, and from what

**One input for every condition: a STEP file of the finished part.** Condition
A builds in Fusion and K, B and B2 build on the kernel, so the only artefact
they share is an exported solid. K, B and B2 export with the kernel's own
`export` request; A exports from Fusion. An edit brief is scored from two
STEPs: the starting part and the result.

**The scorer is two files and shares no code with Intuition CAD's judgement:**

- `benchmark/scorer.py` reads a sheet, validates it, and runs the measuring
  script in a *fresh one-shot `freecadcmd` process* with its own settings
  folder. It imports the standard library and `kernel_client.find_kernel`
  (to locate the binary). Nothing else from Intuition CAD.
- `benchmark/measure.py` runs inside that process and uses only FreeCAD's own
  `Part` API on `Part.read(step)`. It never loads `kernel/athena_kernel`, so
  neither Intuition CAD's operations nor its state export (which computes things the
  checks read: overhangs, tangent edges, footprints) are involved.

`test_contracts` gets one more pin: neither file imports `design_checks`,
`agents`, `pipeline`, `fusion_actions`, `plan_repair` or `athena_kernel`.
**Every reference number (a board's holes, a phone's size, a connector's
opening) comes from the sheet.** The scorer knows no part, board or
connector, so `design_knowledge.BOARDS` and `CONNECTORS` cannot reach it.
That matters most for the Pi 5: the code that lays out Pi cases from those
tables is what MAX-23 removes, and the scorer is what has to show whether the
agent manages without it.

Measured on the Pi 5 STEP below: reading it takes 0.02 s, a point-in-solid
test 0.6 ms and a line-against-solid intersection 2 ms. The ray-based
measurements below are affordable at a 1–2 mm grid.

## 2. The acceptance sheet

One JSON file per brief, `benchmark/sheets/<brief>.json`. The worked example
lives in `benchmark/sheets/examples/pi5-case.json` so it cannot be mistaken
for a benchmark brief.

```json
{
  "schema": 1,
  "brief": "pi5-case",
  "kind": "new",
  "frame": ["longest", "middle", "shortest"],
  "bodies": {"case": {"by": "volume", "rank": 1},
             "lid":  {"by": "volume", "rank": 2}},
  "refs": {"board": {"box_mm": [85, 56, 1.6], "in": "case",
                     "register": {"holes_at_mm": [[3.5, 3.5], [61.5, 3.5],
                                                  [3.5, 52.5], [61.5, 52.5]],
                                  "diameter_mm": [1.8, 4.5]}}},
  "items": [
    {"id": "outer-size", "says": "about 92 x 62 x 28 mm overall",
     "kind": "size", "of": "extent", "body": "all",
     "mm": [92, 62, 28], "tol_mm": 4}
  ]
}
```

- **4–8 items** (a large brief may say `"max_items": n`, n up to 16, as
  `quad-frame` does; without it the limit is 8), each with an `id`, `says` (the plain-words line a person
  reads, as §4.4 asks), a `kind`, an `of` saying what is measured, and its
  numbers. The validator refuses a sheet outside 4–8, an unknown kind or
  `of`, or a missing number.
- **The nine kinds are the draft briefs' own**: `size count position
  clearance wall interference motion present visual`. A `visual` item is
  carried in the sheet and reported as `for_a_person`: the scorer never
  scores it and never counts it as a pass or a fail.
- **A blocked item.** An item whose reference value is blank or disputed
  carries `"blocked": "<why>"` (the sentence says what is missing and who
  decides). It may leave out the value it is blocked for; every value it does
  carry is still checked. The scorer never sends it to the measurer and
  reports it `could_not_measure` with the reason, so a sheet with a blocked
  item cannot pass and the blank is never filled by a guess
  (`BASELINE_BRIEFS.md` section 12). A `visual` item cannot be blocked.
- **Bodies are chosen by geometry, never by name.** Names come from whoever
  built the part, so a sheet that said `"Lid"` would fail every condition that
  called it something else. A selector is `"all"` (every solid as one) or
  `{"by": "volume" | "zmax" | "zmin", "rank": n}`.
- **Faces are named by axis**: `+X -X +Y -Y +Z -Z`, the outermost side of the
  chosen body in that direction. `"X"` means *either* `+X` or `-X`, for the
  sheets whose brief does not say which side.
- **`frame`** fixes axis order without fixing orientation: the part is turned,
  by right angles only, so its extents fall in the stated order along X, Y
  and Z (a vase says `["middle", "shortest", "longest"]`, so it stands on Z).
  `"as_built"` turns it off. Position never matters: everything is measured
  from the part's own bounding box or from a reference placed in it.

### 2.1 References: where the board or the phone sits

Every "within 0.5 mm of the port" is a position **relative to the thing the
part holds**, and the model chose where that thing goes. So a sheet declares
**references**, and position items are measured in their frame:

- A reference is a box (`box_mm`, optional `corner_radius_mm` for a phone),
  placed `in` a body.
- **Placed by fit** (the default): it starts at the cavity's centre, then
  each axis is solved. Where both sides are bounded, it is slid until the
  opposite gaps are equal, since a loose part can move. Where one side is
  open (an open-topped base), it rests against the other, as gravity would.
- **Placed by registration** (`register`): the reference is put where it
  best matches declared features. For the Pi, that is its four mounting holes
  against the round holes found in the case, solved as a translation. This is
  what a person does: put the board on the standoffs, then look at whether
  the ports line up.
- **Orientation.** A rectangle fits a cavity four ways (turned 180°, flipped).
  The scorer tries each and keeps the one with the most position items
  passing, once for the whole sheet. That is the most favourable reading of
  the part, which is fair: the brief did not fix which end is which. The
  orientation chosen is reported.
- A reference that cannot be placed (it intersects the part wherever it
  goes, or comes to rest above the walls) makes every item using it
  `could_not_measure`, with that reason, and the `clearance` item fails.

## 3. What each kind measures

Every item's result is `pass`, `fail`, or **`could_not_measure`** with the
reason, never folded into fail (the D0 rule). A sheet passes only when every
measured item passes, so an unmeasurable item still stops a pass. Each result
carries the numbers it measured, so a failure says by how much.

Four primitives do most of the work, all built on FreeCAD's `Part` only:
**the exact bounding box** (`optimalBoundingBox`; the loose one is wrong on
curved faces), **rays** (a line intersected with the solid gives the stretches
inside the material), **slices** (a section at a height, read in polar form
around the part's axis), and **booleans** (intersection volume).

| kind | `of` | numbers | how it is measured |
|---|---|---|---|
| size | `extent` | `mm`, `tol_mm` (one or per axis), `by: bbox \| faces` | bounding box in the frame. `faces` measures between the largest outer planar faces instead, so hinge knuckles or a boss do not count |
| size | `profile` | `widest_in` (fraction of height), `over_ends_min` | outer width from slices at 2 % steps of the height: where the widest is, and how much wider than the base and the neck slices |
| size | `angle` | `between: [axis, axis]`, `deg`, `tol_deg` | the angle between the largest planar faces whose normals are within 10° of each named axis |
| size | `hole` | `diameter_mm: [[lo, hi], ...]`, `axis` | every round hole of the body, each inside one of the ranges (an M2.5 pilot, or an insert bore) |
| count | `bodies` | `equals` or `min`/`max`, `min_volume_mm3` | solids above the volume (default 1 mm³) |
| count | `holes` | as above, `diameter_mm`, `axis` | cylindrical faces whose axis lies outside the material, grouped by axis line, kept when they cover ≥ 270° (a fillet is not a hole) |
| count | `openings` | as above, `face`, `min_mm` | through-openings on a face (below) |
| count | `ribs` | `equals`, `spacing_tol_deg`, `min_height_mm`, `min_coverage`, `height_variation_max_mm` | each slice in polar form, outer radius against angle at 0.5°; a rib is a peak at least `min_height_mm` above the radius between peaks. Counted per slice, spacing from the peaks' angles, coverage as the share of the height a rib is present in, and each rib's height above the body along its length |
| position | `hole` | `ref`, `at_mm` (list), `tol_mm` | a round hole within `tol_mm` of each point, in the reference's frame |
| position | `opening` | `ref`, `ports` (each a `name`, a `side` in the reference's frame, `at_mm`, optional `admits_mm`), `tol_mm` | for each port, an opening whose centre is within `tol_mm` of the point. `admits_mm` means a rectangle that size, centred on the point, is open through the wall (the plug overmould, or the camera bump plus its margin) |
| position | `open_area` | `ref`, `body`, `side`, `region_mm`, `min_area_mm2` | the open area over a region given in the reference's frame (ventilation over the processor) |
| position | `opening_or_bump` | as `opening` | an opening, or the outer surface raised by at least 0.3 mm (a TPU button), at the point |
| position | `axis` | `body`, `parallel_to`, `near_edge_mm` | the main cylindrical axis of a body (the pin): parallel to a frame axis, and within the distance of one of the bounding box's edges along it |
| clearance | `ref` | `ref`, `gap_mm: {"+X": [lo, hi], ...}`, `against`, optional `retains` | the placed reference's gap on each listed side, read by extending that face outward and intersecting. `against` reads gaps against other bodies (`"all"`, with the lid on). `retains: {face, inset_mm, min_fraction}`: material over that face at least `inset_mm` in from each edge, on the stated share of the edge (the phone's lip) |
| clearance | `edge_distance` | `body`, `min_mm` | every round hole's rim at least that far from the boundary of the faces it enters and leaves, which includes where a gusset meets the face |
| wall | `min` | `min_mm`, `axes`, `grid_mm` | rays along each axis on a grid; every stretch inside the material is a crossing, kept only when both ends leave through faces within 30° of square to the ray (a ray grazing a fillet or a hole's tangent is not a thin wall). The thinnest kept crossing, and where |
| wall | `faces` | `faces`, `range_mm` | rays in from each listed face: the typical (median) first crossing is the face's wall, which must fall in the range. The minimum is the `min` item's job |
| interference | `overlap` | `a`, `b`, `max_mm3`, optional `max_gap_mm` | intersection volume of two bodies. `max_gap_mm`: points on `a`'s topmost upward faces (the rim, where the lid seats) are each at most that far from `b` |
| interference | `fit` | `shaft`, `bores`, `diametral_mm` | the shaft body's cylinder against each coaxial bore in the other bodies: diametral clearance in range |
| motion | `turn` | `moving`, `fixed`, `axis_from`, `min_deg`, `step_deg`, `max_mm3` | the axis is `axis_from`'s main cylinder (the pin). `moving` is turned in steps of `step_deg` (default 2°), each way, with every `fixed` body's overlap checked. Passes when one direction reaches `min_deg` with no overlap above `max_mm3` at any step. The coaxial pin is excluded from the lid's check, since it sits in the lid's knuckles by design |
| present | `vessel` | `rim_margin_mm` | rays out from the axis at every height below the rim less the margin, and down from the axis: every ray meets material (closed sides and bottom). A ray up from the axis meets none (open top) |
| present | `countersink` | `on: outer \| face`, `diameter_mm`, `deg`, `tol_deg` | each hole has a coaxial cone at the stated end: top diameter and included angle. `outer` is the end farther from the part's centroid, which for an L bracket is the wall side of the upright and the top of the arm |
| present | `corner_web` | `min_leg_fraction` | a raster silhouette of the part along its thinnest axis. In the L's inside corner, each leg of the web is how far along the arm material reaches beyond the arm's own thickness. Both legs at least that share of their arms; one solid |
| present | `region` | `region_mm`, `filled: true \| false`, `min_fraction` | a box relative to the bounding box is solid, or empty, by sampled points. The escape hatch for an item no other `of` covers |
| visual | — | — | not scored here: carried for the blind person |
| count | `hole_patterns` | `pattern_mm` (points), `diameter_mm`, `tol_mm`, `equals`/`min`/`max`, optional `rotations_deg` (default 0, 90, 180, 270), `axis`, `body`, `in_bodies_min` | how many times the pattern of holes occurs in the whole assembly. Hole centres within `tol_mm` of each other across the axis are one *site* that remembers which bodies it runs through; an occurrence is a set of sites matching the pattern, and with `in_bodies_min` it counts only when every site goes through that many bodies (the interface between sections). Added for `TREE_BRIEFS.md` |
| interference | `pairwise` | `max_mm3` | the largest volume shared by any two solids of the part, and which pair. A solid the run's `state.json` marks as a library fastener is left out (its shank must overlap the hole it is screwed into, since no thread is modelled), as it is from `wall/min` (a bought screw is not printed; exp5, 2026-11-28) |
| interference | `held`, `apart` | optional `move_mm` (`held`) | the standing sheet `benchmark/sheets/held.json`: every body held in its part and every joint together, and, with the fasteners out, the solids taken out one at a time along an axis until none is left (`measure.m_held_parts`, `measure.m_apart`); the table is the plane z = 0: a body or group whose lowest point is within 0.05 mm of it cannot be slid down in `held` (listed as `on_table`), while `apart` does not use the table as a wall; not verified beyond the hand-made folders and the step 9 arm run |
| size | `volume` | `max_mm3`, optional `min_mm3`, `body` | the volume of the body, or of all |
| clearance | `props_apart` | the `hole_patterns` fields, `motors`, `prop_diameter_mm`, `min_gap_mm` | a disc of the propeller's diameter on each occurrence's centre (the motor pattern's middle) is at least the gap from every other. Exactly `motors` occurrences are needed to place them, else `could_not_measure` |
| clearance | `props_frame` | as `props_apart`, with `plane_mm` and `margin_mm`, optional `max_mm3` | the same discs, widened by the margin, as cylinders spanning `plane_mm` above the top of the body carrying the motor holes, cut no body |
| edit | `unchanged` | `except`, `tol_mm3`, `size_tol_mm` | edit briefs: the symmetric difference of before and after outside the edited boxes is at most `tol_mm3`, and the overall size is unchanged. An edit sheet names `base_sheet`, and every item of the starting part's sheet is scored again (§4.7) |
| count | `joints` | `equals`/`min`/`max`, `motion`, `chained` | the run's non-suppressed joints (`joints.json`), counted by motion; `chained` also needs them to form ONE chain from a grounded part (each joint's fixed part is the previous joint's moving part; a branch, a loop, two chains or an ungrounded start is a fail with the reason). Added for `benchmark/sheets/robot-arm.json` |
| position | `joint_axis` | `joint` (n-th of the chain, from 1), `axis`, `through_mm`, `tol_mm` | the joint's axis letter, and its line within `tol_mm` of the point given in the two coordinates square to the axis (x, y for Z) |
| position | `joint_axes_alike` | `joints: [n, m, ...]`, optional `horizontal` | the same axis letter, and not Z when `horizontal` |
| size | `reach` | `from_joint`, `to_joint`, `min_mm`, `towards`, `tol_deg` | the farthest point of the part that `to_joint` moves (and every part below it), horizontally from `from_joint`'s vertical axis, on the exact vertices and a 0.05 mm tessellation (a curved link reads at most that much short); and the direction of that point within `tol_deg` of `towards` |
| count | `servos` | `box_mm`, `tol_mm`, `volume_mm3`, `volume_tol`, `equals`/`min`/`max` | solids whose exact bounding box matches `box_mm` in some axis-aligned orientation (sorted sizes, each within `tol_mm`) and whose volume is within the fraction of `volume_mm3` |
| position | `servo_axes` | the `servos` fields, `shaft_mm`, `shaft_tol_mm`, `axis_tol_mm` | every joint's axis is parallel (2 deg) to, and within `axis_tol_mm` of, the axis of a cylindrical face of `shaft_mm` ± `shaft_tol_mm` diameter on one of those servo solids, a servo of its own for each joint |
| motion | `sweep` | `sweeps` (`{joint, both_ways_deg}` or `{joint, either_way_deg}`), optional `combined` (`{joint, deg}`), `step_deg` (default 5), `max_mm3` (default 1) | each joint turned alone from the exported pose, in equal steps of at most `step_deg`: a joint turns its moving part and every part below it about its stated origin and axis, and a pair of parts fails when it overlaps by more than `max_mm3` BEYOND what it overlapped at rest. `both_ways_deg`: both signs must be clear. `either_way_deg`: whichever sign stays clear furthest (a tie going to +) must be clear to the angle. `combined`: the joints together at their angles in the signs chosen, the joint furthest down the chain turned first. The report is the first collision: joint, angle, the two parts, the extra volume |
| size | `envelope` | `bed_mm`, `max_height_mm`, optional `body` | every solid's exact bounding box fits the bed in some axis-aligned orientation: one axis within the height, the other two within the bed in either order |
| count | `openings` option `clear_of: "all"` | | the rays also meet every other body, so an arm lying over a slot blocks it (the face and the cells stay the body's). Added for `quad-frame-open`; without it only the slotted body's own material is read |
| size | `footprint` | `max_mm` (two sizes) | the grounded part's extent in plan (x and y) at most `max_mm` in either order: the union of every body of every part `joints.json` marks grounded (else the first part of the chain), found among the STEP's solids as for the other machine kinds. Added for `benchmark/sheets/robot-arm-4.json`: a "base" has no single lowest body (it holds its servo), so no `bodies` selector can name it. An axis-aligned rectangle, not the least one: a base that fits only turned is read as too big. `could_not_measure` with no `joints.json` or `state.json`, or when no part is grounded and the joints start from none or two parts |
| size | `cantilever` | `axis`, `up`, `wall_at_mm`, `load_at_mm`, `load_n`, `e_gpa`, `yield_mpa`, `check` (`deflection` or `stress`), `max_mm` or `max_fraction_of_yield` | the part as a cantilever from the wall: cut square to the beam at 80 stations, each cut's area, centroid and second moment read as a beam; tip deflection by the unit-load sum `F (L - s)^2 h / (E I)` and bending stress `F (L - s) c / I` (3.3). Added for `benchmark/sheets/shelf-bracket-load.json` |
| size | `wall_contact` | `face`, `at_mm`, `tol_mm`, `min_area_mm2` | the total area of the flat faces looking the given way (`-X`: a back) whose plane is within `tol_mm` of `at_mm` |
| size | `depth` | `axis`, `from_mm`, `min_mm`, optional `max_mm` | how far the part's far side is from the plane `from_mm` along the axis |
| count | `gears` | `equals`/`min`/`max` | the toothed layers found in the solids (3.4): a compound gear on one shaft is two. Added for `benchmark/sheets/gearbox.json` |
| position | `gear_joints` | optional `tol_mm` (0.5) | every gear's part (by `joints.json` and `state.json`) is not grounded and has a revolute joint whose axis letter is the gear's own axis and passes within `tol_mm` of the gear's centre |
| position | `gear_mesh` | optional `tol_mm` (0.6) | every gear meshes with another: parallel axes, at least 1 mm of axis in common, modules within 5 %, and the centre distance is the sum of the two pitch radii within `tol_mm`. A gear that meshes with nothing is named with its nearest candidate and the error |
| size | `gear_ratio` | `ratio`, optional `tol_rel` (0.05), `tol_mm` | the meshes form one path from one shaft to another (a shaft is every gear of one part: a body without `joints.json`); the speed ratio is the product of driver over driven tooth counts along it, reported as the faster end over the slower; a loose gear, two trains, a branch or a loop fail with the reason |
| size | `shaft_ends` | `min_mm`, optional `tol_mm` | each end shaft of the train comes out of the grounded part's bounding box along its axis by at least `min_mm`; `could_not_measure` without a single train or without `joints.json` |
| motion | `gear_turn` | `turn_deg`, `step_deg`, optional `max_mm3` (1), `tol_mm` | the train turned as a train: the input (the faster end) through `turn_deg` in steps of `step_deg`, every other shaft by its tooth ratio the opposite way about its own joint, and every pair of parts whose swept boxes meet intersected at each step, the first step being the exported pose. A gear with no joint is held still. `could_not_measure` without a single train or without `joints.json` |
| wall | `min` option `part: "grounded"` | | the rays read only the bodies of the parts `joints.json` marks grounded (a housing), not the gears turning in it. Added for `gearbox`: the teeth of a gear are thin by design |

**Openings** are found by casting rays along the face's inward normal over a
1 mm grid of the face (0.25 mm inside an `admits_mm` rectangle). A cell is
open when the ray meets no material within `depth_mm` (default 5) of the
outer face. Open cells are joined into connected regions. A region touching
the grid's side or bottom border is the air beside a rounded corner, not an
opening, and is dropped. A notch that runs up to the top edge (a case whose
lid is separate) is kept. Each opening has a size, an area and a centre.

**A face is read by its shape, not its type name (2026-11-26).** An agent that
mirrors with `transformGeometry` gets a part whose every face and edge is a
B-spline, planes and circles included, and a test of the surface's type finds
no flat face, no hole and no countersink on it. So `benchmark/measure.py` reads
an exact `Plane`, `Cylinder`, `Circle` or `Cone` directly and SAMPLES anything
else: `is_flat` (25 normals parallel, the points on one plane within 1e-4 of the
face's size), `cylinder_of` (35 samples on one circle about one axis within
0.2 % of the radius; a full circle's span reads about 350 deg, against the
270 deg a hole needs), `circle_of` (13 points on one circle in one plane) and
`cone_about` (normals at one angle to the hole's axis, radius linear along it).
`test_benchmark_scorer` scores every fixture part again as its B-spline twin
and requires the same result for each kind.

### 3.1 Joints: a machine's `joints.json`

A brief for a machine (`benchmark/sheets/robot-arm.json`, text in
`benchmark/briefs.py`) is scored on what the run DECLARED as well as on the
solids. The folder `run_output.py` leaves (`SWARM.md`) holds `part.step`,
`state.json` and `joints.json`; the scorer takes the last two as optional
inputs, `score(sheet, step, joints=..., state=...)` (a dict or a path each),
`score_run(sheet, run_dir)`, and `--joints J --state S` or `--run DIR` on the
command line. `score_many` takes a fourth tuple member, `{"joints", "state"}`.

* `joints.json` is `joints[]` (`name`, `motion`, `part_one` the part that
  MOVES, `part_two` the fixed one, `origin` in world mm, `axis` a world axis
  letter, `value`, `min`, `max`, `is_suppressed`), `parts[]` (`name`,
  `bodies[]`, `is_grounded`) and `loose_bodies[]`. Suppressed joints are
  ignored. Joints are numbered from 1 in CHAIN order, not file order.
* **Bodies are found by what they are.** A joint names bodies; a STEP solid has
  no name once read. Each body of `state.json` is matched to the solid with
  the same volume (0.5 mm³ and 0.1 %) and exact bounding box (0.05 mm), the
  cheapest pairing first, each solid taken once. A body that matches no solid
  is named in a `could_not_measure`. Two identical bodies in the same place
  are interchangeable: the same geometry either way, so either assignment
  gives the same poses and overlaps.
* **A turn** moves the joint's `part_one` and every part below it in the
  chain, about the line through `origin` along the axis letter, positive
  right-handed, from the EXPORTED pose. Several turns at once are applied the
  joint furthest down the chain first, each about its exported axis, so an
  upstream turn carries the downstream axes with it. A recorded `value` other
  than 0 is not undone: the sweep starts where the part was exported.
* **Collisions are new overlap.** A pair of parts that already overlapped at
  rest is not a collision for that, only for what a turn adds beyond it
  (`rest-interference` is the other item's business), so a boss sunk into a
  base fails one item and not two.
* **Missing input is `could_not_measure`, never a fail**: no `joints.json`,
  no joints (or all suppressed), no `state.json` for an item that names
  bodies, a body that matches no solid, an axis that is not a letter or an
  axis-aligned vector, a sheet in a named frame (joints are in world
  coordinates), or joints that are no chain for an item that numbers them
  (`count/joints` with `chained` is the item that FAILS for that, with the
  reason). Items that need no joints (`count/servos`, `interference/pairwise`,
  `wall/min`, `size/envelope`) are scored as before.
* **Approximate:** the reach reads vertices and a 0.05 mm tessellation (a
  curved tip reads that much short); a sweep samples every `step_deg` (5 on
  the arm), so a collision that is entered and left between two samples is
  missed; the servo stand-in is matched by box and volume in an axis-aligned
  orientation only; "whichever sign is more favourable" is the sign that stays
  clear furthest, a tie going to +, and the combined pose uses those signs;
  `wall/min` is the usual sampled wall at its 2 mm grid.
* The hand-made arm and its 11 broken variants (`tests/_robot_arm_fixture.py`,
  `tests/test_robot_arm_sheet.py`) and a run folder written by the real kernel
  (`tests/test_kernel_robot_arm_run.py`) pin all of this. No model-built arm has
  been scored yet.

### 3.2 The two open machine briefs

The specified briefs (`robot-arm`, `quad-frame`) gave the layout, and every
authoring interface scored 0.90 to 1.00 on them, so they cannot tell one
interface from another. These two give the NUMBERS the machine must meet and
leave the LAYOUT to the agent, so it has to engineer, not model. Their sheets
were written before any agent run and are not tuned to results; their texts are
in `benchmark/briefs.py` word for word.

**`robot-arm-4`** (`benchmark/sheets/robot-arm-4.json`, 11 items,
`tests/test_robot_arm_4_sheet.py`): `robot-arm` plus a fourth joint (the wrist),
230 mm of reach from joint 1 to joint 4, the three horizontal joints all
turned 90 deg TOGETHER (`combined` with three entries, each in the sign it was
clear in on its own), and `base-footprint`, the one new kind (`size/footprint`,
above): the grounded base at most 120 x 120 mm in plan. The other ten items are
`robot-arm`'s with the numbers the brief changed. `tests/_robot_arm_4_fixture.py`
is one hand-made layout (five parts, nine bodies, 251 mm tip) that passes all
eleven, and 11 variants each fail one item and no other, but for the inherent
cascade that a missing servo is also a joint with no servo. A real-kernel run
folder is scored in `tests/test_kernel_robot_arm_4_run.py`. Approximate, as
`robot-arm`: a sweep samples every 5 deg; the shoulder, elbow and wrist take
the sign that stays clear furthest (a tie to +) and a joint blocked in BOTH
signs below 90 deg is what fails; the footprint is axis-aligned and "sits flat
on the table" is not scored. No model-built arm has been scored.

**`quad-frame-open`** (`benchmark/sheets/quad-frame-open.json`, 8 items since 2026-12-04, 3.6,
`tests/test_quad_frame_open_sheet.py`): `quad-frame`'s kinds with no number
that belongs to a layout: at least five bodies; four motor squares (16 mm of
3.2-3.6 mm holes); 130 mm discs on them at least 15 mm apart; the 30.5 mm stack
square through at least two bodies; at least six holes through two or more
bodies (`bolted`); two slots of at least 16 x 3 mm in the bottommost body's -Z
face with nothing within 5 mm above; no overlap (0.5 mm3); at most 110 cm3
(the 2 mm wall was taken out on 2026-12-04, 3.6). The sheet is `as_built` (Z is up in the brief; `quad-frame`'s
`longest/middle/shortest` frame would move the slots' face), and every pattern
is tried at each whole degree 0 to 89 because the brief does not turn the
motors or the stack. `props-over-frame` of `quad-frame` has no equivalent (it
is blocked there on two numbers the owner has not decided; this brief states
neither). One new option (`clear_of`, above) and no new kind, and three approximate items, written in the sheet's note:
- **`bolted`.** `hole_patterns` with `in_bodies_min` needs a pattern. A pattern
  of ONE hole counts sites instead, so the item is "at least 6 holes (a site is
  every hole of the right size within 0.3 mm of one another across Z) go
  through two or more bodies": the stack's four and at least two more, the least
  a bolted joint is. It cannot say which two bodies a joint joins, so a pair
  bolted nowhere is not found.
- **`stack-holes`.** "Two separate plates, one above the other" is read as the
  square going through two bodies, which a plate and a bored stand-off also
  satisfy (`open_stack_plate_and_post` in the test records it).
- **`strap-slots`** takes the bottommost body by `zmin`. A tie on the lowest
  plane (to 0.001 mm) now goes to the LARGER body, so a plate and an arm level
  with it read as the plate (`Model.select`, the same for `zmax`); no existing
  sheet has such a tie.

### 3.3 Two briefs asked the way a person asks

The briefs above state coordinates, an axis and the stand-in's shaft offset, and
two of their items failed in almost every run because the text read two ways:
`hinged-box`'s `hinge-axis` ("a pin hinge along the back edge": agents put the
pin at the lid split, about 15 mm from the edge the sheet wanted) and
`robot-arm`'s `reach` direction ("points straight out along +X" scored at 10
degrees). These two are written in plain words, with only the numbers a person
knows or cares about, and the sheet scores what the thing DOES, never one
reading of a vague phrase. A number the scoring needs that a person would not
state is the SHEET's own, written in its `sources`. Texts in
`benchmark/briefs.py`; both sheets read `joints.json` and `state.json` (3.1)
and are `as_built`.

**`jewellery-box`** (`benchmark/sheets/jewellery-box.json`, 7 measured items and
one for a person): "A small hinged box for earrings, about 80 x 60 x 45 mm, 3D
printed in PETG. The lid swings open at the back and closes flat."

| item | kind | what it measures |
|---|---|---|
| `outside` | `size/outside` | read two ways, because "about 80 x 60 x 45 outside" reads two ways: the box body (the three outermost large flat-face distances, a knuckle's end not counted) and the whole part (its bounding box, knuckles included); either one, sorted, within 3 mm of 80, 60, 45 passes, and `passed_as` says which. exp3's agents all sized the whole part to 60 and the body-only reading failed every run (2026-11-27). The way up and which side is long do not matter |
| `hinge-joint` | `count/joints` | one revolute joint, in a chain from a grounded base |
| `hinge-at-back` | `position/joint_at_edge` | the joint's axis is horizontal, level with the box's height, and in plan within 30 % of the box's length across it of a side. **Its height is not read**: the lid split, the rim and the top edge are all hinges at the back |
| `opens` | `motion/sweep` | the lid turns 90 degrees about the declared joint in the sign that stays clear, in 5 degree steps, without hitting the base |
| `closes` | `interference/joint_closed` | as exported (closed) the joint's two parts share at most 1 mm3 and the lower one's top rim is nowhere over 0.5 mm from the other (the rim rule of `interference/overlap`, run on the pair) |
| `lid-on` | `interference/held` with `across_axis` | the hinge keeps the lid on: the joint's moving side slid 1.5 mm along every axis but the joint's own must meet the base (a lid that rests on bored knuckles lifts off). What the hinge is made of is not asked, and a pin free to slide out along its own axis (which the standing held sheet fails) is not this item's question |
| `no-overlap` | `interference/pairwise` | no two bodies share more than 1 mm3 |

**What the sheets score, since 2026-12-04 (the owner: "it shouldn't evaluate if an agent follows some path we think is right, it should just evaluate the quality of the output").** An item measures what the brief asks for, or a quality any design is better for (it moves freely, holds its load, stays upright, stays together, nothing overlaps); it never asks for one way of building it. So `jewellery-box` dropped `wall` (1.2 mm, the sheet's own: the brief gives none) and `pin-fit` (a pin in a bore at 0.2 to 0.5 mm: a living, snap or print-in-place hinge is not worse), and `arm-payload` dropped `arm-axes` (parallel shoulder and elbow), `servo-drives-joint` (a servo on each joint's axis: a geared or belt drive is another way) and `wall` (1.2 mm, the sheet's own). The measurements stay in the scorer for a brief that states them; since step two (3.6) no brief does. A sheet may also carry FIGURES (`figures`: a name, the item and the path into its `measured`, `min` or `max` over a list, which way is `better`, what it `says`): numbers read off what its items measured, reported in `score.json` and by `experiment table`, compared between designs and judged by no limit (`arm-payload`: the weight with the payload, the smallest torque margin, the tipping margin). A figure an item could not measure is None, never 0.

Approximate: "at the back" is read as "at an edge" (a hinge at the front or a
side passes); the axis is a declared record, so a joint declared where no pin is
fails `pin-fit` and a pin with no joint fails `hinge-joint`, but a declared joint
on a real pin that the lid cannot actually turn on is caught only by `opens`;
the box is read as exported (closed, Z up). With no `joints.json` (a Fusion
baseline run leaves none) five items are `could_not_measure` and the sheet is not
a pass. `tests/_jewellery_box_fixture.py` is one hand-made box (a tray, a lid,
a pin, five knuckles) that passes all seven, a variant with a pin printed onto
the lid that also passes, three built another way (thin walls, a loose and a
tight pin) that pass, and seven variants that each fail the item that names
what was broken (bored knuckles with no pin fail `lid-on`; one inherent cascade:
a lid sunk into the base fails `closes` and `no-overlap`, one overlap measured
twice); the pin measurement is tested there as an item of its own; `tests/test_jewellery_box_sheet.py`.
`tests/test_kernel_jewellery_box_run.py` scores a box built with the harness's
own `hinge` action. No model-built box has been scored.

**`arm-payload`** (`benchmark/sheets/arm-payload.json`, 9 items and 3 figures): "A desktop
robot arm with a turning base and two more joints, driven by SG90 micro servos,
that reaches about 180 mm and holds a 50 g weight at the tip with the arm
straight out. Show it stretched out like that. It just sits on the table and must
not tip over. Every joint should be able to turn a quarter turn without the parts
hitting each other. Take each servo as able to hold 0.15 N.m and to weigh 9 g,
and the printed parts as PLA at 1.24 g/cm3. Model each servo as a plain block,
about 23 x 12.2 x 29 mm."

| item | kind | what it measures |
|---|---|---|
| `joint-chain` | `count/joints` | three revolute joints in a chain from a grounded part |
| `base-turns` | `position/joint_orientation` | joint 1 turns about a vertical axis (the brief gives no point to pass through) |
| `reach` | `size/reach_distance` | the farthest point of the last link is 170 to 200 mm from the base axis ("about 180"); no direction |
| `straight-out` | `position/arm_level` | the line from the shoulder's axis to that tip is within 10 degrees of horizontal in the exported pose |
| `servos` | `count/servos` | at least three bodies are the stand-in: sorted box 23 x 12.2 x 31 mm within 2.5 mm and volume 8176 mm3 within 6 %, which takes a plain 29 mm block and one with a 4 mm shaft |
| `no-collision` | `motion/sweep` | each joint 90 degrees in the clear sign, shoulder and elbow also together, 5 degree steps, 1 mm3 of NEW overlap |
| `holds-payload` | `motion/static_torque` | see below |
| `no-tipping` | `position/balance` | see below |
| `no-overlap` | `interference/pairwise` | no two bodies share more than 1 mm3 |

Figures, compared and not judged: `mass_g` (the machine with its payload, from `no-tipping`), `torque_margin_nm` (the smallest margin over the horizontal joints, from `holds-payload`) and `tip_margin_mm` (from `no-tipping`).

**The statics are written in the scorer, with every term in `measured`.**
`motion/static_torque` weighs every body of the machine: a body that matches the
servo stand-in weighs the brief's 9 g, any other `volume x density` (1.24
g/cm3), both at the solid's exact centre of mass (FreeCAD's `CenterOfMass`); the
payload (50 g) hangs at the farthest point of the last link from the base axis.
For each joint that turns about a horizontal axis, outboard of it is its moving
part and every part below it in the chain, and the torque it must hold is
`axis . sum(r x F)` with each F straight down, `g = 9.81`, so each term is
`grams x 1e-3 x 9.81 x lever x 1e-3` N.m with the lever the horizontal offset
square to the axis. It must not exceed 0.15 N.m. Each joint's report lists
`body`, `grams`, `lever_mm`, `torque_nm` and `how` it was weighed, the total, the
rating and the margin. A weight to the other side of the axis subtracts, as it
does on a real arm. The vertical base joint holds no gravity torque and is not
read. `position/balance` projects the centre of mass of everything plus the
payload onto the plan and takes its signed distance to the nearest edge of the
convex hull of the grounded part's points within 1 mm of its lowest (the
footprint); it must be inside.

Assumptions and approximations, stated because they decide a verdict: static
only (no acceleration, no wires, no friction, no stall derating beyond the
brief's 0.15); the printed parts are solid (a print at 20 % infill is lighter, so
this errs heavy); a servo's weight is at its block's centre of mass, which a real
servo's is close to; "with the arm straight out" is read as "as exported", so
the exported pose is the pose scored, and `straight-out` fails an arm exported
folded; the tip is the farthest POINT of the last link (so a thick link's top or
bottom corner can be it, which `straight-out` allows for with its 10 degrees);
the balance is as exported only (the arm turned another way is not tried) and
the hull is of points within 1 mm of the lowest, so a base on feet is read by its
feet; a body of the STEP that is in no part, or a state that leaves one out, is
`could_not_measure` for the weights and never a lighter arm. The balance is
the item most likely to fail an honest design: 50 g at 180 mm tips an arm that
has no heavy or wide base. The brief says so on purpose ("it just sits on the
table").

`tests/_arm_payload_fixture.py` is one hand-made arm (four parts, seven bodies,
a 200 x 90 x 8 mm base plate, 270.6 g with the payload) that passes all nine
items and whose shoulder torque (0.0936 N.m) and centre of mass (69.3 mm out)
`tests/test_arm_payload_sheet.py` recomputes by hand from the fixture's own
dimensions; 10 variants each fail the item that names what was broken, with
an inherent cascade named in the test (a base joint about a horizontal axis also
collides turning and leaves four items that measure from a vertical base axis
`could_not_measure`, with the reason), and three built another way (an elbow
that rolls, a shoulder axis off its servo, 0.8 mm walls) pass every item. `tests/test_kernel_arm_payload_run.py` scores the same arm out of
kernel blocks, and the same arm with a heavy last link. No model-built arm has
been scored.
### 3.4 Two function briefs, and the shelf bracket (`shelf-bracket-load`)

The two briefs below are written the way a person asks (plain words, only the
numbers a person knows or cares about, no coordinates and no internal
dimension the designer should choose), and their sheets score FUNCTION: does
the part do its job. Where scoring needs a number that is not common
knowledge (a material's stiffness) the brief states it as its own assumption,
because no sourced material value exists in the repo (`parts/` has none and
`structural.py`'s callers always supply theirs). Their texts are in
`benchmark/briefs.py` word for word.

**`shelf-bracket-load`** (`benchmark/sheets/shelf-bracket-load.json`, 8 items since 2026-12-04, 3.6,
`tests/test_shelf_bracket_load_sheet.py`; not `shelf-bracket.json`, which is
baseline brief 5's gusseted L bracket and is unchanged). A wall shelf bracket
in PETG, in one piece: 5 kg at the shelf's front edge, 200 mm from the wall,
may sink the tip no more than 2 mm and may bend it to no more than half of
PETG's yield, with the brief's own material (E = 2 GPa, yield 40 MPa); it
reaches 150 mm, has a 40 x 40 mm flat back on the wall and at least two 4 mm
screw holes (heads 8 mm); a 220 x 220 x 250 mm bed (the 3 mm wall was taken
out on 2026-12-04, 3.6). The
items: `one-piece` (`count/bodies`), `reach` (`size/depth`), `flat-back`
(`size/wall_contact`), `screws` (`count/holes`, 4.2 to 7 mm, along X,
`through`), `screw-heads` (`clearance/edge_distance`, 4 mm, the head's radius),
`deflection` and `stress` (`size/cantilever`, twice), `print-bed`
(`size/envelope`); figures `material_mm3`, `sag_mm`, `stress_mpa`.

`size/cantilever` is the beam arithmetic, written in `benchmark/measure.py`
itself (nothing from `structural.py`). Z is up and the wall is the plane
`wall_at_mm` (0), the bracket sticks out along the beam axis (X):

1. The load is F = `load_n` = 49.05 N (5 kg x 9.81 m/s2), downward, at
   L = `load_at_mm` = 200 mm from the wall, carried by a rigid shelf.
2. The solid is sliced by a plane square to the beam axis at 80 stations,
   equally spaced from the part's back (or the wall, if the part is further
   out) to its front or to L, whichever is nearer. The outline of every cut is
   discretised to 0.02 mm; an outline inside an odd number of others is a
   hole; the area A, the centroid, and the second moment I about the
   horizontal neutral axis through the centroid come from the polygons'
   shoelace sums (parallel-axis in the sums, so several pieces in one cut are
   ONE beam), and c is the distance from the neutral axis to the furthest
   fibre, above or below.
3. **Tip deflection** (the unit-load method, exact for any I(s) up to the
   stations' own sampling): `y = sum F (L - s)^2 h / (E I(s))` over the
   stations (s is the distance from the wall, h the station's length). For a
   uniform bar this is `F L^3 / (3 E I)`; the test measures bars of known I to
   0.5 % (`calib_bar`, `calib_tube`, a hollow one). **Bending stress** is
   `sigma = F (L - s) c / I` at each station and the worst is reported with
   where it is.
4. The item passes when `y` is at most `max_mm`, or the worst stress at most
   `max_fraction_of_yield` x `yield_mpa`. The result carries the formula, the
   five assumptions below, the root section's own I and c, and the closed
   form `F L^3 / (3 E I_root)` and `F L c / I_root` on that root section.
   **The integral decides, not the root's closed form**: the section at the
   wall is the wall plate, hundreds of times stiffer than the arm (0.013 mm
   on the hand-made bracket, against 0.95 mm integrated), and a bracket whose
   section shrinks away from the wall is more flexible than its root says.

Approximate, and written into every result: Euler-Bernoulli (plane sections,
linear elastic, no shear: a deep, short web is read stiffer than it is);
bending stress only, with no stress concentration at the screw holes or at
inside corners and no layer anisotropy (a print is weaker across layers than
E and yield say); every cut is one beam, so a bracket made of an arm and a
separate strut (a truss, whose strut works in tension and compression, not
bending) is read as a beam, which is stiffer than the truss may be; a part
that ends before 200 mm leaves the shelf rigid beyond its end; the tip is the
point under the load. Not scored (the brief gives no number): how far a screw
pulls out of the wall, whether a screwdriver can reach, and anything about
appearance.

`tests/_shelf_bracket_load_fixture.py` builds a 180 mm bracket (a plate, an
arm, a gusset, four 5 mm holes; tip 0.95 mm, 6.1 MPa) that passes all nine
items, and ten variants, each failing exactly the item built to break it but
for the one inherent cascade (an arm with no gusset fails `deflection` and
`stress` together). Two bars worked by hand check the arithmetic. No
model-built bracket has been scored.

### 3.5 The gearbox (`gearbox`)

**`gearbox`** (`benchmark/sheets/gearbox.json`, 7 items since 2026-12-04 (3.6; it was 9),
`tests/test_gearbox_sheet.py`, `tests/test_kernel_gearbox_run.py`). A 3D-printed
two-stage spur gearbox that slows a motor 9:1 (within 5 %), shafts out of the
housing by at least 10 mm, real meshing gears, the housing and each turning
part separate with a revolute joint apiece, nothing running into anything
when the input turns half a turn, a 180 x 180 x 100 mm bed. The items:
`revolute-joints` (`count/joints`, at least 2), `gear-joints`, `meshing`,
`ratio`, `shafts-out`, `no-collision` (`motion/gear_turn`), `print-bed`; the
figure `material_mm3`. Until 2026-12-04 the brief said "two-stage" and "housing
walls of 2.5 mm" and the sheet had `gears` (`count/gears`, at least 4) and
`wall` (`wall/min` on the grounded parts); both measurements stay in the scorer.

**The gears are found, not declared** (`benchmark/measure.py`, `gear_layers`):
no catalog, no part name and no Intuition CAD stamp is read. Each solid is
tessellated (0.02 mm) and cut square to each axis by the mesh's own
cross-sections; a section is a gear's when its outline, read as a radius at
2880 equal angles about its centroid, has at least 8 upward crossings of the
middle radius, evenly spaced (longest gap at most 1.3 x the shortest), the
tips and roots all reaching one tip circle and one root circle (a cut across a
row of teeth is a comb, and fails this), and at least 0.4 mm of relief. The
solid is cut every 1 mm along that axis (after nine probes find any teeth), and
a run of sections with one tooth count and one centre is a toothed layer: its
tooth count N, centre, the stretch of axis it covers (to the 1 mm step), the
tip radius, the root radius, and the **pitch radius, read as N/(N+2) of the tip
radius** (a full-depth tooth stands one module above the pitch circle). The
median radius, where a tooth is as wide as its space, is reported beside it
and not used: backlash thins the tooth and pulls it about 0.2 mm inside the
true pitch circle, which would read a printed gear as meshing 0.5 mm too far
apart. Two gears mesh when their axes are parallel, they share at least 1 mm
of axis, their modules (2 x pitch / N) agree within 5 %, and the centre
distance is the sum of the pitch radii within 0.6 mm.

**The ratio and the train.** A shaft is every gear of one part (one solid, if
there is no `joints.json`): two gears on one shaft turn together. The meshes
join shafts; the gears must form ONE path from a shaft to another (a loose
gear, two separate trains, a shaft meshing with three others or a closed loop
is a fail with the reason). Along the path the speed ratio is the product of
driver over driven tooth counts, so an idler changes only the direction; the
end that turns faster is the input and the ratio is reported as at least 1.
`joints.json` carries no gear links (a joint is a record: part, axis, origin,
limits), so the ratio is measured from the teeth, as the brief asks, and not
read from a declared link.

**The turn.** The input is turned through `turn_deg` (180) in steps of
`step_deg` (7.5, a quarter of a 12-tooth pinion's pitch), every other shaft by
its tooth ratio and the opposite way (-1/3, then +1/9 on the hand-made box),
each about its own joint's origin and axis, and every pair of parts whose
swept boxes meet is intersected at each step (the housing against each
gear, the neighbouring gears against each other; about 20 s for the hand-made
box). The first step is the exported pose, so a part overlapping at rest
fails it. The limit is 1 mm3 for every pair, meshing pairs included: teeth
that cannot pass each other (square ones, in the tests) overlap far more.

Approximate, and in the sheet's note: a gear is a section with 8 or more
teeth, so a gear thinner than a ninth of its body's length along its axis may
not be found; the tooth profile is not checked to be involute, only that the
teeth pass each other at the sampled phases; the pitch radius assumes a
full-depth tooth (addendum one module), so a profile-shifted gear reads off by
its shift; only the input's positive direction is turned and only at 7.5
degree steps, so a thin obstacle or a tooth-on-tooth contact between two
samples is missed; the faster end is the input, so a step-up box of the right
ratio also passes; torque, backlash and helical or bevel gears are not
scored. A gear with no joint is held still and jams its partner (a fail),
and a train that is broken leaves `shafts-out` and `no-collision`
`could_not_measure`. The hand-made box (`tests/_gearbox_fixture.py`, 5
bodies: a housing of two bodies, a 12-tooth input, a compound 36/12 middle
gear and a 36-tooth output, cut from the textbook involute) passes all nine,
and 11 variants each fail the item built to break them and what follows from
it (a gear that does not mesh is no train, so `ratio` fails and the two items
that need an input cannot be measured; a part with no joint jams its
partner). A box built by the real kernel's `spur_gear`, `stack_gear` and
`joint` is scored in `tests/test_kernel_gearbox_run.py`. No model-built
gearbox has been scored.

### 3.6 Briefs as specifications (step two, 2026-12-04, `BENCHMARK_SPECS.md`)

The owner: change the prompts to include specifications the designs have to
meet, "like an arm that can lift a certain weight, and have a certain range of
motion". Every brief of `benchmark/briefs.py` now states what the design must
DO, with numbers, and never how to build it; a sheet item scores a number the
brief states or a quality every design is better for (no overlap, turns
without hitting, stays together), and what is better without a limit is a
FIGURE, compared and never judged.

| brief | what it now asks | sheet |
|---|---|---|
| `robot-arm` | three joints, PLA at 1.24 g/cm3, reach at least 150 mm, holds 75 g at the tip straight out without tipping, SG90s taken as 0.15 N.m and 9 g, base 90 deg each way, shoulder and elbow 90 deg each, the 220 x 220 x 250 bed | 10 items: `joint-chain`, `base-axis`, `reach`, `straight-out`, `servos`, `no-collision`, `holds-payload`, `no-tipping`, `rest-interference`, `print-bed`; dropped the parallel axes, the servo on each axis and the 2 mm wall |
| `robot-arm-4` | the same with four joints, reach at least 230 mm, 20 g, a base within 120 x 120 mm | 11 items, `robot-arm`'s plus `base-footprint` |
| `arm-payload` | reach at least 180 mm, 50 g straight out, base 90 deg each way, shoulder and elbow 90 deg each | 9 items |
| `jewellery-box` | the lid opens to at least 90 deg, stays on its hinge, closes flat | 8 items, unchanged since step one |
| `gearbox` | "two stages" and the 2.5 mm wall taken out | 7 items (3.5) |
| `quad-frame-open`, `shelf-bracket-load` | the wall taken out | 8 items each (3.2, 3.4) |

The three arm sheets carry the figures `mass_g` (with the payload),
`torque_margin_nm` (the smallest joint margin against the rating) and
`tip_margin_mm` (how far inside its footprint the centre of mass is). A
figure names an `item` and a path into its `measured`, or a `measure` of its
own (scored as a hidden item `figure:<name>`, `gearbox` and
`shelf-bracket-load`'s material). The torque check assumes each servo drives
its joint directly; a geared joint is judged against the rating at the joint,
which is conservative. The hand-made arms show the lifts can be met (75 g with
0.029 N.m to spare, 20 g with 0.024); no model-built arm has been scored on
them.

**Brief versions.** `experiment.py` writes `brief.json` (the text and the first
8 characters of its SHA-256) into each run folder before launch, and its table
keeps versions of one brief apart, so runs of the old and new texts are never
pooled. Runs before this have no `brief.json`; their text is in git.

**Retired from quality A/Bs, not deleted:** `quad-frame` (eleven bodies at
given sizes: `quad-frame-open` instead; kept for the agent tree), `hinged-box`
and `shelf-bracket` (2 mm walls and a pin; a 5 mm arm and a gusset:
`jewellery-box` and `shelf-bracket-load` instead; kept for the Fusion
baseline). Each sheet's note says so. The baseline sheets `vase`,
`iphone16-case` and `pi5-case` lost their wall items, which no brief states
(`BASELINE_BRIEFS.md`).

## 4. The worked example: the Pi 5 case

From the saved session `process-89322-1791950686`: a 92 × 62 × 28 mm case,
base 23 974 mm³ and lid 11 602 mm³. Ports are cut in `+X` (Ethernet, two
USB-A stacks) and `-Y` (USB-C, two micro-HDMI), with four standoffs and a
GPIO slot in the lid. Its replay on the kernel took 3.9 s with no model.

The example sheet has eight items: overall size, two bodies, the board placed
on its holes, the six edge ports positioned against the board, the minimum
wall, and the lid seating with no overlap. Its numbers are written from the
brief and the board's published sizes, never read off this build, and the PR
reports what the build scored, including any item it fails. It is an
example of the format. It is not brief 3's sheet, which is the user's
(MAX-38).

## 5. The draft briefs, item by item

All 39 items of `BASELINE_BRIEFS.md` (2026-10-23 draft) map onto §3. Five
are `visual`, so 34 are the scorer's.

| Brief | Item | Sheet item |
|---|---|---|
| 1 vase | 1 height · 2 bulge | `size/extent` · `size/profile` |
| | 3 twelve ribs, 30° ± 2° · 4 rib height varies ≤ 1 mm · 5 covers ≥ 70 % | `count/ribs` with `spacing_tol_deg`, `height_variation_max_mm` and `min_coverage` |
| | 6 wall · 7 holds water | `wall/min` · `present/vessel` |
| 2 iPhone | 1 fits, 0.1–0.8 mm · 2 lip ≥ 0.8 mm | `clearance/ref` with a rounded `box_mm` and `retains` |
| | 3 walls 1.2–2.5 | `wall/faces` |
| | 4 camera · 5 USB-C admits 12.5 × 7 · 7 speakers | `position/opening` with `admits_mm` (camera, plug) and `covers_fraction` (grilles) |
| | 6 side buttons | `position/opening_or_bump` |
| 3 Pi 5 | 1 standoffs · 2 screw holes | `position/hole` · `size/hole` with two ranges |
| | 3 board fits · 4 six edge ports | `clearance/ref` · `position/opening` with `admits_mm` |
| | 5 ventilation ≥ 100 mm² · 6 lid seats · 7 wall | `position/open_area` · `interference/overlap` with `max_gap_mm` · `wall/min` |
| 4 hinge | 1 size without knuckles · 2 wall · 3 three bodies | `size/extent` with `by: faces` · `wall/faces` · `count/bodies` |
| | 4 axis on a long back edge · 5 pin clearance | `position/axis` · `interference/fit` |
| | 6 opens to 90° · 7 closes | `motion/turn` · `interference/overlap` with `max_gap_mm` |
| 5 bracket | 1 arms and 90° · 2 section | `size/extent` + `size/angle` (two items, or the sheet's 4–8 limit decides) · `size/extent` + `wall/faces` |
| | 3 gusset · 4 holes · 5 countersinks · 6 edge distance | `present/corner_web` · `count/holes` · `present/countersink` · `clearance/edge_distance` |

**What is weaker than the draft's wording**, so the briefs can be reworded
or the weakness accepted:

- **Brief 2, item 6, "a raised button".** A bump of 0.3 mm or more at the
  point. That says a button is there, not that it presses.
- **Brief 1, item 7, "holds water"** is measured as geometry: closed sides
  and bottom, open top. It says nothing about a print's porosity.
- **Brief 3, item 6, "no gap over 0.5 mm along the joint"** is read at the
  base's rim only. A lid that touches the rim but leaves a gap on a lip's
  inner wall passes.
- **Brief 4, item 6** assumes the pin is the axis. A living hinge or a hinge
  with no separate pin has no `axis_from` body, and reads `could_not_measure`.
  Item 3 already requires a separate pin, so that brief is consistent.
- **Brief 5, item 1, "at 90°"** is measured between faces. An arm that is
  bent but has flat faces at 90° passes; nothing in the brief makes that
  likely.
- **Brief 5, item 3, "triangular"** is not checked. A web of any shape whose
  legs reach far enough passes.
- **Brief 5's item 1 bundles three numbers** and item 2 two. A sheet item is
  one measurement, so either they are split (and the 4–8 limit is raised to 10
  for this brief) or one item holds several numbers that all must pass. The
  format allows the second; the user decides which reading the brief means.
- **Every position item depends on a reference placed by fit or
  registration** (§2.1). Where the brief's reference numbers are wrong (the
  draft's **[check]** values), the scorer is wrong with them. It reads them
  from the sheet and holds none of its own.

## 6. The ledger

- **`condition` is configuration**, so it goes in `config` beside `model`
  (which is already recorded per run there, from `llm.MODEL`, at record
  time). Being configuration is what makes the grouped table split A from K.
- Values: `A K B B2 D pipeline`. `AI_CAD_AGENT=one` records `B`; with `AI_CAD_DELEGATE=1` (or `AI_CAD_CONDITION=B2`) it records `B2`, and a B2 row also carries `delegated`, `worker_model`, `worker_tokens`, `worker_calls` as outcome fields (`FRONTIER.md` §6.6). The scorer sees only the STEP file, so B2 is scored as B is. No B2 run has been made. A pipeline run records `pipeline`; a
  benchmark runner passes its own `config` with the condition and model it
  used. `AI_CAD_CONDITION` sets it for a process; a value outside the set is
  recorded as `unknown` rather than refused, since the ledger never raises.
- **An old row reads as `unknown`, never as `pipeline`**, even though every
  old row was a pipeline run. `normalised` recovers `provider` and `cad`
  because their old values were certain; this one is deliberately not
  recovered, as MAX-40 asks. The cost is that pipeline history sits in an
  `unknown` group of its own.
- `describe` shows `[K]` and so on, and shows `[?]` for unknown.
- **`commit` is a new top-level column**: the checkout's `git rev-parse
  --short HEAD`, with `+dirty` when the tree has uncommitted changes, and `""`
  when git cannot be asked. The removal of the object-specific tools
  (MAX-23, `OBJECT_TOOLS.md`) scores the same briefs on the pipeline before
  and after each of its six steps, and this column is what tells those rows
  apart. It is an outcome field, not configuration, for the reason the
  adoption fields give: in `config` it would split every group by commit,
  and no configuration would ever reach two runs. A before/after table
  filters rows by commit instead.

## 7. Condition K: the bare-kernel MCP

`benchmark/kernel_mcp.py`, a stdio MCP server written against the protocol
directly (JSON-RPC 2.0, one message per line): `initialize`, `tools/list`,
`tools/call`, `ping`. **No new dependency.** The official `mcp` package would
be one, and the protocol surface three tools need is about a hundred lines.

Three tools, over `kernel_client`:

- **`script`**: run Python in the kernel. Returns stdout, the error, and the
  body list.
- **`state`**: bodies (name, volume, exact bounding box, solid or not, face
  and edge counts) and nothing derived: the kernel's full state carries
  Intuition CAD's own analysis (overhang, tangent edges, footprints), which a bare
  CAD would not give, so the server passes a fixed subset of it.
- **`render`**: the iso view as an MCP image.

**The one kernel change:** the kernel's script namespace includes Intuition CAD's
operations (`ops`, `assembly`, `helpers`), which are the catalog's kernel
half. K must not have them. `execute_script` gains `bare: true`, which runs
the script with `App`, `Part`, `math` and the four body calls the document
needs (`add_body`, `set_body`, `body`, `remove_body`) and nothing else. Every
other caller is unchanged.

Tested by driving the server as a subprocess over stdio against the real
kernel (`tests/_kernel_harness.py`'s skip when none is installed), and
verified from a real MCP client, Claude Code, with `--mcp-config`.

Condition B's counterpart is `athena_mcp.py` (FRONTIER.md §6.3, MAX-46); both
speak the protocol in `mcp_stdio.py`.

## 8. Commits after approval

The first use is no longer the A/K/B comparison. The removal of the
object-specific tools (MAX-23) scores the Pi 5, iPhone 16, hinged-box and
vase briefs on today's pipeline before and after each step, starting with
the Pi 5. So the order follows the Pi 5 sheet first:

1. The sheet format and validator, with the example sheet (no geometry yet).
2. The primitives (bounding box, rays, booleans) and reference placement,
   by fit and by registration on holes.
3. The Pi 5's kinds: `position/hole`, `position/opening` (with `admits_mm`
   and `position/open_area`), `count`, `clearance/ref`, `size/extent`, `size/hole`,
   `wall/min`, `interference/overlap`. Each with a part that passes and one
   that fails, built in the test from plain `Part` solids; each check broken
   on purpose and its test seen to fail.
4. The ledger: `condition` and `commit`.
5. `bare` scripts in the kernel, then the MCP server.
6. The Pi 5 example scored on the real replayed build.
7. Then the other three removal briefs' kinds: the iPhone's
   (`clearance` with a rounded box and `retains`, `wall/faces`,
   `opening_or_bump`), the hinged box's (`size/extent by faces`,
   `position/axis`, `interference/fit`, `motion/turn`), and the vase's
   (`size/profile`, `count/ribs`, `present/vessel`).
8. Last, the bracket's (`size/angle`, `present/countersink`,
   `present/corner_web`, `clearance/edge_distance`) and `unchanged`, since
   no removal step uses them.

All 22 `of`s in §3 is a large scorer. If you would rather land it in two PRs,
the split is after step 6: the Pi 5 and the instruments in this one, and steps
7–8 in the next, which can then follow the briefs as they are frozen.

## 9. What was built, and where it differs from this note

Everything in §§2–7 is built and tested, with these differences:

- **Speed.** Exact line intersections cost 3.7 ms each, and the first
  build took 50 s a part. Scans (face rasters, wall rays, silhouettes, the
  vessel's rays) now run on a 0.01 mm mesh with `Mesh.foraminate`, 0.45 ms
  a ray. Every reported number still comes from the B-rep: an opening's
  edges are bisected with exact rays, the thinnest wall is re-cast exactly,
  and a plug is tried as a boolean. The Pi 5 example scores in about 4 s.
- **Placement under a lip.** A reference dropped into a phone case rests on
  the lip. It is then tried centred, starting at the cavity height read under
  its own edges. Its gaps are read from its own flat sides, not its bounding
  box, whose corners meet a case's rounded inner corners.
- **The frame flips X, never Z**, when it needs a mirror's worth of
  correction to stay a rotation: flipping Z turned a vase upside down.
- **`position/open_area`** is its own `of`, rather than `region_mm` on
  `position/opening`. **`edit`** is a tenth kind, used only on edit sheets.
- **The real MCP client** is the official `mcp` Python SDK (2.3.0, in a
  throwaway venv, not a dependency). Claude Code could not be used here: its
  nested session's sign-in had expired.

**The worked example on the real build.** The saved session
`process-89322-1791950686`, replayed on the kernel (3.9 s, no model) and
exported to STEP, scores **7/7 measured items** against
`sheets/examples/pi5-case.json`. The measurements agree with the recipe's own
requirements:
- its openings come back at their sizes (13 × 7.5, 10.5 × 7.5, 17 × 14.5 and
  15.5 × 17.5 mm), centred within 0.25 mm of each port;
- its pilot holes are 2.0 mm;
- its thinnest wall is 2.0 mm;
- the board, registered on the four holes, sits on the standoffs with 1.5 mm
  either side in X and 1.0 mm in Y;
- the lid seats with no overlap and no gap.

## 10. Not in this PR

The briefs and their sheets (MAX-38); the runner that runs a brief under a
condition and records it; any blind visual scoring; condition A's Fusion MCP
(third-party); B and B2 (Phase 2).
