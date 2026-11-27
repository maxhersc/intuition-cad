# Intuition CAD design notes — assemblies-and-hinges

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

Sections in this file:
- The first assembly anyone asked for — 20260910_130331, "a small hinged box with a lid that opens"
- Fifteen hinge plans, none right — the hinge became an action
- The planner's three repeating mistakes were three things it was never shown — 2026-09-11
- The design gate had never seen the action catalog — and invents actions
- The first live run on the reviewer's catalog view — 20260912_002353
- The builder sends `0..110` out of habit, and it is right half the time
- The hinge opened backwards, and the sign had only ever been checked against itself
- The planner was told the opposite of the builder — 20260918_192916
- Parts that drive each other: gear trains and motion links — 2026-09-23
- The inspector read a hinged box as a mug with no base — 20261002_071405, 20261002_095255


## The first assembly anyone asked for — 20260910_130331, "a small hinged box with a lid that opens"

`CONSTRUCTION_STRATEGY` and `_STRATEGY_LADDER` landed 2026-09-05 and no run had
ever exercised either on an object that needed taking apart: every plan in the
record (80 of them, median 6 steps, range 3–12) is a vessel, a cube, a coaster
or a lemon squeezer, and **none had ever named `[make_component]` or
`[joint]`**. So this run was chosen to be the first, on the configuration the
ledger already favours (`nvidia/nemotron-3-super-120b-a12b` +no_think), with
the brief answered — when `requirementsAgent` paused for a size — as a user
would: 80 × 60 × 45 mm, earrings and small jewellery, 3D printed.

**The planner DID reach for the decomposition vocabulary**, which is the half
of the question that had never been measured: its first plan filed a box and a
lid as two components, joined them revolute, and bounded the joint at 120°.
Three plans later it had built something else entirely, and every step of how
it got there is a mechanism in this repo telling it something false or telling
it nothing. Five causes, each found in the run's own log and each fixed at the
root rather than at a threshold.

### A joint builds no material, and the catalog said it was the hinge

`joint`'s planner note read *"a revolute joint is a hinge"*. Its template adds
two construction points and a Fusion joint and **no body**. The first plan took
the note at its word: a box, a flat lid, a revolute joint — and no knuckle, no
pin, no socket. The design gate's model half rejected it for exactly that
(*"No hinge geometry is present"*), and **`check_plan` returned one advisory
note about an empty `archetype` and nothing else.** This is the defect class
this file already records for revolve_curved_profile and `loft` — a note
promising more than its template builds, with no failure when the promise is
taken up — found on the assembly side for the first time. The note and
`ASSEMBLY_FIT` now say a joint is the MOTION and the hinge is geometry with its
own steps, and `test_actions` pins the note against the template the way loft's
is pinned against its frustum formula: while the template adds no body, the
note may not claim one.

### The planner's numbered order contradicted CONSTRUCTION_STRATEGY, and the gate enforced the wrong one

`designPlannerAgent`'s MODELING ORDER — the list it is told to "follow" — ended
at *"FINISHING — fillets and chamfers LAST"* and never mentioned filing a part.
`CONSTRUCTION_STRATEGY` says *"file parts LAST OF ALL"*, because
`make_component` moves a body out of the root where every fillet looks. The
first plan followed the numbered list: filed at steps 6–7, filleted at 10 — a
step that cannot run. Worse, `_step_findings`' D1 note read the literal last
line of a plan, so a CORRECTLY ordered assembly plan (fillet, then file, joint,
limit) was told to move its finishing after the filing, and since a replan now
sees the gate's notes with the instruction to fix rather than weigh them, that
advice would have been acted on. The order now carries a step 7 for assembly
after finishing, and the note skips trailing steps that move no material —
**derived from the catalog** (assembly-tagged actions whose templates call no
feature collection), because the tag alone would include `pin_socket`, which
extrudes a pin and bores a socket and so still has to come before the fillet.
Prose steps are read too, and only ever to make the note quieter; a prose step
that names a component and CUTS still counts as geometry. 5 mutations fail
`test_design_checks`, including that last one, which was missed on the first
pass.

### Three agents reached for a printed living hinge, because nothing said how a printed hinge is made

`requirementsAgent` chose *"a living hinge ... 0.8 mm (minimum printable)"*,
the gate's first rejection offered it back as one of two fixes, and the replan
fused the lid to the box on a 0.8 mm web — rejected the next round as a lid
printed over air, and answered in the third plan by adding a print
orientation to the stance while every step stayed the same design.
`PROCESS_RULES`, which `requirementsAgent` reads, had no word about hinges; it
now says a printed hinge is knuckles and a pin, and **invents no number** —
pin Ø3–5 is the Hinge row's, 0.35 per side is `ASSEMBLY_FIT`'s free fit "for a
hinge pin", and 3 : 2 knuckles is `SIGNATURE_MOVES`' hinge move.
`test_knowledge_consistency` holds each to the figure it repeats; all 4
mutations fail.

### And nothing in the catalog could lie on its side

Asking for knuckles and a pin is knowledge that asks a planner for something
nothing can make, which this file calls worse than silence — **every
body-maker sketched on xY and ran up Z, or revolved about Z**. `rod` is a
cylinder along X, Y or Z from a stated start point, as a new body, a join or a
cut: a hinge pin, a knuckle, an axle, a dowel, a bore through a side. It
MEASURES the two things the catalog has paid for assuming — which side of the
base plane an offset lands on (it rebuilds the plane on the side that holds the
start point) and which way +axis runs along the sketch (`face_pocket`'s
live-verified idiom) — and checks its own length, direction, section, name and
body count. 14 mutations fail `test_actions`; the stub models an offset normal
pointing the other way, a Fusion that extrudes backwards, and a thinner
section than asked for, since a template guard no test can trip is a branch no
test can fail on.

### `combine` had no way to name its result, and plans always give it one

Found in the record rather than this run, and it is decomposition's own
failure: **13 of the 21 `[combine]` steps in the logged record** write "join
'Base' and 'Cup' into one body 'BaseCup'", 9 of those names are used by a later
step, and the template left the survivor called 'Base'. `20260905_205055`
batched that combine with a clear_void on 'BaseCup', died on `no body named
'BaseCup'`, and spent its next step hand-writing a rename; `20260827_133857`
and `20260818_183101` hand-renamed too. `result_name` renames the survivor and
reads the name back, refusing a name another body holds before assigning it,
since Fusion disambiguates silently. The stacked-vessel self-test group now
names its result and SHELLS it under that name, so a rename that only printed
success fails the group. 5 mutations fail `test_actions`.

### What the run showed and this did not fix

- **The gate's model half did all the catching.** Two rejections, both real,
  both beyond any arithmetic here — this file records 12 of 12 approvals
  before the first rejection, and on the first assembly it found the missing
  hinge and the overhang. What that says about the reviewer is one run; what
  it says about `check_plan` is sharper: on a hinged box it has nothing to
  measure.
- **Every assembly check is scoped to marked steps, and the first assembly plan
  carried no markers.** Eleven steps of prose, where every plan from
  `20260821_121808` onward had marked every step. `_filing_order_findings`,
  `_body_order_findings` and `_assembly_findings` were therefore silent on the
  file-then-fillet ordering they exist to catch. Not changed: reading
  "Make component: convert 'X'" out of prose is the vocabulary guess this file
  has reverted before, and one unmarked plan is one plan.
- **`_mechanism_findings` was silenced by the word "hinge" on a plan that
  unions every piece into one body.** Plans 2 and 3 join base, lid and web into
  'Box'; the brief asks for a lid that opens; `_DECOMPOSED` carries "hinge"
  and "clearance", both in the plan. That is the wide-on-purpose silencing
  vocabulary working as designed — a living hinge IS one body — so the fix
  went upstream into the knowledge instead of into the detector.

### What the build then did, and what measured none of it

The gate's third rejection hit `MAX_DESIGN_REVISIONS` (then 2, now 1) and the builder built
the last plan: a shelled base, a flat lid, a 0.8 mm web, unioned into one 'Box'.
The plan was prose, and the builder prompt said — falsely since `20260821_121808`
— that *"No plan in this system's logged history has ever written one"* marker,
so it hand-wrote every operation the catalog covers. Two of those scripts
reported success having built the wrong thing:

- **The union fused nothing.** The plan gave the web no Y, so it was built
  down the MIDDLE of the box, and at z 43.1–43.9 it sat 0.1 mm above a base
  ending at 43.0 — touching only the lid. The script printed `Bodies after
  union: 2 | Box | Base (1)`: the base alone had been renamed 'Box' and the lid
  and web had become a second body that Fusion silently named 'Base (1)'.
  `combine`'s count guard refuses exactly that.
- **The fillet collapsed the part.** An R2 fillet on EVERY edge of a
  2 mm-walled shell took 'Box' from 43 mm tall to **3.303 mm** and from 31.9
  to 9.86 cm³, and printed `Fillet applied to Box`.

**`check_geometry` on the final state returns 0 findings.** The floating lid
held the combined bounding box at 45.2 mm, so the envelope matched; and the
word "lid" silenced `_body_count_findings`, the one BLOCKING check that counts
bodies — although the plan's own step 8 says *"combine 'Base', 'Lid', and
'Hinge' into one body 'Box'"*. Replayed over the whole record, 5 of the 15
multi-body plan-states were exempted by that vocabulary; the 2 whose steps
union into one body are both real defects (this run and `20260905_205055`),
and the 3 water bottles keep their lid as a separate solid. The exemption now
stops at a plan that unions into one body, **advisory** because a mechanism
whose parts are each built by joining sub-pieces "into one body" would read
identically and be right. The stale claim is in `FALSE_CLAIMS`, and the
builder is now told to use a covering action on an unmarked step.

The build then stalled on its LAST step, a 0.5 mm bottom chamfer, and that is
**the first time `_STRATEGY_LADDER` ever reached a live builder** — the prompt
was reconstructed from the log and carries it. It did not help, and could not:
`chamfer_edges` had said *"The distance is probably larger than an adjacent
face — reduce it, or narrow `where`"*, and the escalation above the ladder said
*"the problem is the API call itself, not the values"*, then asked four
questions about taking a SHAPE apart. The builder re-sent the identical call
twice, both refused, and the stall guard ended a build whose every other step
had run. A failing script that calls `filletFeatures` or `chamferFeatures` now
gets the size-or-edges ladder the builder's own rules 7 and 10 already state,
with the rule-10 exit; every other failure keeps the strategy ladder. 5
mutations fail `test_retry_escalation`, which drives the real `run_builder`.

Cost, from `summary.txt`: 26 calls, 735,291 tokens, 2763 s working, ended
cancelled at geometry. `designPlannerAgent` averaged **496 s a call** — three
plans took 25 minutes of a run whose whole build took 14.

### EXECUTED AGAINST REAL FUSION — 2704.1.53, 2026-09-10

`python fusion_selftest.py`, with the add-in installed from this checkout and
loaded at Fusion's start. Every group passes except the 2 checks
`pattern_rectangular` has always failed here (6 elements for a 2×1 request),
and the two new groups pass on their first live run:

- *"a hinge: a knuckle along an edge, a bore through it, a pin in it"* —
  `rod` as a join, a cut and a new body, each `rod built`, and the group left
  the **2 bodies** it declares: the leaf with its bored knuckle, and a pin
  standing free in the bore at 0.35 per side.
- *"a stacked vessel: a body, a neck standing on it, joined"* — `combine` with
  `result_name: 'Vessel'`, then `shell_body` on 'Vessel', leaving **1 body**:
  the renamed body is reachable by the next action, not merely reported.

A discarded attempt at run 2, `20260910_151012`, is in the record: it was
launched a moment before the builder-prompt fix landed, so its configuration
was ambiguous, and it was stopped at the requirements stage.

### Run 2 — the same brief on the fixed code, 20260910_151335

Launched on `d11dbc1` with every fix above except the three this run then
prompted. `requirementsAgent` did not pause this time and chose 60 × 60 × 40
itself, so the size differs from run 1; the brief is identical.

**The spec changed where the knowledge changed.** Run 1's spec had
`features: []` and *"a living hinge ... 0.8 mm (minimum printable)"*. Run 2's
lists `hinge_knuckle` (3, 10 long), `hinge_pin` (Ø4 × 30) and `lid_lip` 1.5,
with the constraint *"pin clearance 0.35 mm per side in knuckles"* and the
assumption *"3 on one side, 2 on the other"* — every figure the new
`PROCESS_RULES` sentence states. That also arms a check run 1 left idle:
`_dropped_requirement_findings` now has a hinge to hold the plan to.

**The plan stopped being flat.** Three plans, and against the record's median
of 6 steps and maximum of 12:

| | steps | marked | gate arithmetic | gate verdict |
|---|---|---|---|---|
| plan 1 | 17 | 17/17 | `[join]` invented (BLOCK), two phantom bodies, geometry after finishing | 6 issues |
| plan 2 | 25 | 25/25 | nothing, on run 2's code — see below | 5 issues |
| plan 3 | 30 | 30/30 | nothing, on run 2's code — see below | 1 issue, built |

All three reach for `[rod]` for the knuckles and the pin, file three parts
after the geometry, joint them rigid and revolute, and bound the hinge at
0–110°. Run 1's first plan, on the same brief, was 11 steps and marked none.
`_body_order_findings` fired live for the first time, on plan 1's
`pattern_rectangular` steps writing into 'BodyKnuckles' and 'LidKnuckles',
which nothing makes — correctly.

**Three defects no measurement caught, each fixed at its source:**

- **The knuckle was drawn at its bore.** Every plan sized the knuckle at Ø4.7 —
  the hole a Ø4 pin needs at 0.35 per side — as a solid rod. Plans 1 and 2 had
  no bore at all; plan 3 cut one at the pin's own Ø4, leaving a 0.35 mm wall
  and a pin that welds. The reviewer caught the missing hole in plan 2; nothing
  arithmetic did. `PROCESS_RULES` now says a knuckle is a boss round the pin at
  the boss rule's OD = 2 × its bore, joined to its part with the bore cut
  through it, and `rod`'s note says a knuckle is two rods, a join at the OD and
  a cut at the bore. Pinned to the boss rule the knowledge already states; 3
  mutations fail. Landed after run 2 loaded its prompts.
- **`[hole]` was asked to bore sideways.** Plan 3 bored its X-axis knuckles
  with five `[hole]` steps *"through the axis of 'Knuckle1_Body'"*. The template
  sketches on xY and drills along Z — across a knuckle lying on its side. The
  note never said which way it runs. It now says so and routes a bore along X
  or Y to `[rod]` cut, pinned against the template; 2 mutations fail.
- **Finishing after filing, and the reviewer asked for it.** Plan 2 cut a
  pocket and filleted "the body and lid" after filing all three parts at steps
  18–20, and `_filing_order_findings` returned nothing — it read quoted names
  only. The reviewer then told the planner to *"remove the fillet commands from
  steps 4 and 6 and keep only the final filleting step 25"*, and plan 3 did:
  its only fillet is step 30, after filing at 24–26. **The model half of the
  gate gets the filing order backwards**, which is exactly why this has to be
  arithmetic. A root-scoped geometry step after `make_component` that names no
  body still in the root is now reported. Replayed over the record's 85 plans
  it fires on run 2's plans 2 and 3 — three real steps — and nothing else.
  Advisory, since only two assembly plans exist. 5 mutations fail, and the
  `joint_limit` one was MISSED first: the test's joint_limit step quoted a
  joint name and so passed on the unfiled-name exemption rather than the guard.

### What run 2's build met: a plate with no bottom

The builder took the 30-step plan as catalog actions from its first step —
parameters, the body block, its shell, and the lid extruded at z 38–40 through
`base_z_mm`, all four clean. Step 5, `shell_body` on the lid with `open_face:
bottom`, answered *"'LidBlock' has no flat 'bottom' face to remove"*. The
builder re-sent the identical action twice more, both refused as repeats, and
the stall guard ended the build at 9 steps; the inspector then reported the
lid sealed and the knuckles and pin never built — true, and all downstream of
that one refusal. So none of the plan's six `[rod]` steps ran in the pipeline
(the self-test had already run `rod` live, above). Cost, from `summary.txt`: 18
calls, 487,444 tokens, 1596.8 s of model time, ended cancelled at geometry.

**A plane's own normal is not the way a face looks**, and it took a live probe
to say so rather than a guess. Two 60 × 60 × 2 plates in a scratch document on
Fusion 2704.1.53, one sketched on xY and one off a z = 38 offset plane:

| face | plane `normal.z` | `isParamReversed` | evaluator normal z |
|---|---|---|---|
| top | +1 | False | +1 |
| bottom | **+1** | **True** | **−1** |

The same on both plates. An extrude's bottom face lies on its sketch plane and
keeps that plane's normal, pointing UP, with the face's parameterisation
reversed — and the add-in's own state export had flipped it all along
(`_overhang`), while `shell_body`, `face_pocket` and `angled_cut` read it raw
and both cheatsheets taught the raw pick as RIGHT. `top` worked by luck: both
caps then read +Z and the highest one is the top. All five now use the
outward normal (plane normal, negated where `isParamReversed`), which the table
shows is exactly Fusion's own evaluator normal. The stubs model a reversed
face; each cheatsheet's taught `looks()` is executed on one rather than grepped
for; 5 mutations fail.

### EXECUTED AGAINST REAL FUSION — 2704.1.53, 2026-09-10, on the final templates

`python fusion_selftest.py` after every fix in this section: every group passes
except the 2 checks `pattern_rectangular` has always failed on this
installation. Three of the groups are this work's, and each is the case that
used to fail:

| group | declares | result |
|---|---|---|
| a lid plate extruded at `base_z_mm` 38, shelled from below — run 2's own failure | 1 body | pass |
| a hinge: knuckle joined, bore cut, pin free in it — `rod` | 2 bodies | pass |
| a stacked vessel, joined, renamed, then shelled under the new name — `result_name` | 1 body | pass |

**And the Case group's underside recess, measured directly** in a scratch
document, because the self-test only counts bodies. With the outward-normal
pick, the real bottom face at z = 0 reads **4221.5 mm²** — 6000 less the
recess's 1778.5 — the recess floor at z = 4 faces down, and the shell count is
1. Under the old pick the same face read **6000.0** after the "99%" pocket.
The volume removed was **7114.2 mm³ both times**, which is the whole reason
nothing had ever noticed: the one number every cut guard reads is identical for
a recess on the underside and a cavity sealed inside the part.

### Run 3 — the same brief on the final code, 20260910_181603

Launched on `3d1673c`, with every fix above except the three this run then
prompted. `requirementsAgent` paused, and got run 1's answer word for word;
it had asked for INTERNAL dimensions, so the box came out 84 × 64 × 49 outside.
The spec carried `hinge_pin` Ø4 × 84 and knuckles 10 long, "per hinge rule".

**The knowledge was in the prompt and was not followed.** Every sentence this
work added reached `designPlannerAgent` — "A HINGE ON A PRINTED PART",
"OD = 2 × its bore", "A knuckle is TWO rods", "A JOINT MAKES NOTHING YOU CAN
PRINT", "7. ASSEMBLY" — in a 102,798-character prompt. Plan 1 still drew each
knuckle at the BORE (`hole_dia`) as a solid rod, ran it along Y while the pin
ran along X, and tried to "insert" the pin with a `combine`. Plan 2 dropped the
knuckles and bored a Ø4 pin through a 2 mm wall. Across run 2's three plans and
run 3's, the knuckle came out wrong five times and two different ways. A
detector was considered and not built: each wrong knuckle was wrong in its own
vocabulary, and a check keyed to one of them is the vocabulary guess this file
has reverted before. What did reach the plans is the order (plan 1 filleted at
step 13 and filed at 14) and the marking (17/17, 15/15).

**Two of the gate's own findings were false, and one of them blocked.**

- `_OPENING_PARAM` matched the bare word `finger`. Plan 1's signature was a
  thumb notch — `finger_notch_radius` 2, `finger_notch_depth` 5 — and both came
  back BLOCKING D3 against the 25 mm floor for an opening fingers pass
  THROUGH. Replayed over the record, the pattern matched 8 parameters: 6 real
  openings, all at or above the floor, and these two — the only blocking
  firings in the record, both wrong. The reviewer then repeated it as an
  instruction, *"increase ... finger_notch_depth to at least 25 mm"*, a 25 mm
  notch in a 2 mm lid, and plan 2 dropped the notch. A finger word now counts
  only with an opening noun attached (`finger_gap`, `finger_loop`, ...), the
  narrowing **A grip is not a loop** records for `grip`. 2 mutations fail.
- `_body_order_findings` read a `combine` step's RESULT — *"Join 'LidKnuckle'
  into 'Lid' → body 'LidWithKnuckle'"* — as a body no step makes, which
  `result_name` makes backwards. Fixing that exposed the same shape older in the
  record: `20260820_170655` wrote *"-> hollow bottle 'Bottle'"* in both its
  plans. A name after an arrow is now the step's result whatever words sit
  between; after "as" the form stays tight, since "as well as 'Lid'" is not a
  result. The check went from 4 firings in 88 plans, 2 of them false, to 2 —
  run 2's real phantom knuckles. 4 mutations fail.

**And one it missed.** Plan 2 jointed at steps 10–11 and filed at 14–15, though
`joint` connects COMPONENTS and refuses loose bodies. `_joint_order_findings`
reports a `[joint]` or `[joint_limit]` before any `[make_component]`. Replayed
over 88 plans it fires on that plan's two steps and nothing else. Advisory. 3
mutations fail, one of them deleting the call site from `check_plan`.

**The plan got shorter and worse across the replans: 17 → 15 → 12 steps,
fully marked every time.** The rejections walked it off its knuckles — first
the false finger-notch block, then the reviewer's objections that the pin had
no axial retention and that a fillet overwrote the signature chamfer. The plan
that was built has no knuckles at all. Its hinge is a tunnel cut through the
rear walls for a Ø4 pin in a Ø3.8 hole, the reviewer's "light press-fit",
placed at y = 1 inside a 2 mm wall and at z = 47, below a lid that starts at
z = 49. And it has **no `[make_component]` step**, while still jointing the
parts at steps 10 and 11. The current `check_plan` reports those two joints
(`_joint_order_findings`); run 3's gate, on `3d1673c`, could not. Its signature
had become *"a light press-fit hinge pin"* — the mechanism itself, which
`SIGNATURE_MOVES` says is never a signature. That is one plan, so it is
recorded here rather than given a check.

### What run 3's build met

The build ran the final plan as catalog actions from its first step, and it
is the most live evidence this work has.

- **The face-orientation fix worked inside a pipeline run.** Step 5's
  `shell_body` on the lid, open at the bottom, found the bottom face — the
  step that stopped run 2 with "no flat 'bottom' face". Fusion then failed the
  shell itself, *"Shell2 / Compute Failed // ASM_RBI_INTERNAL"*, because the
  plan shelled a 2 mm plate with a 2 mm wall, which leaves no cavity at all.
  Run 2's plans carried the same `lid_thickness 2`, `wall 2` pair. `shell_body`
  now refuses that before Fusion is asked, naming the body's size, with
  0.01 mm of slack: the stub's 2 mm plate read 2.000000000000002 mm, and a bare
  `>=` let it through. 3 mutations fail. The builder, on the older template,
  re-sent the identical shell and got the same opaque error back.
- **`rod` built live inside a pipeline run for the first time**, twice —
  'PinClear' along X, *"volume 952.7 of 952.7 mm3"*, and then the pin — and
  the first live `combine` with `result_name` cut the clearance out of the base
  as 'BaseWithHole'.
- **`combine` refused the plan's geometry error in its own words.** The pin's
  tunnel sat at z = 47, below a lid starting at z = 49, and the batched cut
  into the lid came back *"the cut removed nothing: 'LidOuter' weighs 10752.0
  mm3, unchanged. 'PinClear' does not overlap it"*. The batch stopped at that
  element and kept the rod before it. That is the outcome guard earning its
  place: a cut that removes nothing is this catalog's most expensive shape,
  and here it was named on the spot rather than three steps later.

**How it ended.** The builder went back to the impossible shell, and the stall
guard stopped the build after 16 steps (15 scripts, 7 failures) on *"the same
error came back 4 times"*. The inspector then reported 7 issues: no finishing,
the lid "TOP SEALED", `disjoint_lumps = 4`, no flat base under the two rods, no
joint in the timeline, and the built width at 126 mm against 84 declared. Every
one is true, and every one is downstream of a lid shell that cannot exist.
Cost, from `summary.txt`: 25 calls, 675,347 tokens, 1060.0 s of model time,
ended cancelled at geometry. The planner averaged **58.8 s a call**, against
run 1's 496 on the same brief — the free tier's spread, not a property of
anything here, and exactly the 24x this file warns against reading into.

**Across the three runs, none built a working hinged box, and the reason moved
each time.** Run 1 stopped on a chamfer, after a union and a fillet had already
broken the part silently. Run 2 stopped on a face the catalog could not find.
Run 3 stopped on a shell that cannot exist. Each of those is now either fixed
in the catalog (the face, the shell) or reported before the build (the union
into one body, the filing and joint order). What is not fixed is the planner's
hinge: it had the knowledge, did not use it, and the gate's rejections walked it
further away each round.

### EXECUTED AGAINST REAL FUSION — 2704.1.53, 2026-09-10, the shell guard

Run 3's own failure, reproduced in a scratch document and closed unsaved:

| plate at z = 38 | shelled open at the bottom, wall 2 | result |
|---|---|---|
| 60 × 60 × 6 | builds | 21600.0 → 9056.0 mm³, 1 body — the bottom face found, the shell sound |
| 60 × 60 × 2 | **refused by the template** | *"a 2.0 mm wall leaves no cavity in 'Plate': it is 60.0 x 60.0 x 2.0 mm ... resending this cannot succeed"* |

The second is the call that came back from Fusion as *"Shell2 / Compute Failed //
ASM_RBI_INTERNAL"* in run 3, four times over. Then `python fusion_selftest.py`
on every template in its final state: 250 PASS lines, and the only failures
are the 2 checks `pattern_rectangular` has always failed on this installation.
The lid plate, the hinge, the renamed-then-shelled vessel and the Case group
all pass, so the guard refuses nothing a real group asks for.


## Fifteen hinge plans, none right — the hinge became an action

PR #172 left one thing unsolved and said so: across its three hinged-box runs
the planner had the knuckle knowledge in its prompt — a knuckle is a boss round
the pin at OD = 2 × its bore, 0.35 per side on the pin, 3 : 2 alternating — and
still drew the hinge wrong every time, a different way each time. It declined
to add a detector, because a check keyed to either failure's words would be the
vocabulary guess this file has reverted before. The question it left was which
of two problems this is: the planner not UNDERSTANDING the rule, or composing a
correct knuckle from primitives being unreliable however well it is understood.
Two more live runs were made to tell them apart, on the unchanged code of
`c960656`, same configuration (`nvidia/nemotron-3-super-120b-a12b` +no_think):

- **Run A, `20260910_192750`** — the same brief, *"Design a small hinged box
  with a lid that opens."*, answered as run 1 was: 80 × 60 × 45 outside,
  jewellery, 3D printed.
- **Run B, `20260910_195431`** — a variant, *"Design a hinged pencil case, 180
  mm long, with a lid that opens on a pin hinge along its long back edge."*, to
  see whether a different span, a different object and a brief that NAMES the
  pin hinge moves the failure.

### Every attempt, laid out against the six facts a pin hinge needs

A working printed pin hinge needs six things right at once: (1) knuckle OD =
2 × bore; (2) bore = pin + 2 × 0.35, cut ALONG the hinge axis; (3) knuckles
alternating between the parts with a running gap, never overlapping; (4) the
axis outside the back faces at the lid line, so neither part's knuckles hit the
other part; (5) each knuckle fused to its own part; (6) a pin, free in the
bores. Across all five runs:

| run / plan | what the hinge was | facts right |
|---|---|---|
| `130331` p1 | a revolute `[joint]` and nothing else | 0 |
| `130331` p2, p3 | a 0.8 mm living-hinge web fusing lid to box | 0 |
| `151335` p1 | Ø4.7 (the BORE) solid rods, patterned into phantom bodies | 1 |
| `151335` p2 | Ø4.7 solid rods, body and lid knuckles overlapping 5 mm, axis on the back face | 1 |
| `151335` p3 | "knuckle_od 4.7 = pin + 2c", bored at Ø4 with `[hole]` — which drills along Z, across it | 1 |
| `181603` p1 | knuckles run along Y under a pin along X, pin "inserted" by `combine` | 0 |
| `181603` p2, p3 | no knuckles: a Ø4 pin tunnelled through a 2 mm wall, below the lid | 0 |
| **A** p1 | a revolute `[joint]`; the spec's five Ø4 hinge "holes" became decorative holes through the FRONT face | 0 |
| **A** p2, p3 | solid Ø4 pegs (the PIN's size) along −Y into Ø4 sockets, no pin, no clearance | 0 |
| **B** p1 | two Z-bosses at the case's ends, drilled along Z, under an X-axis joint, no pin | 1 |
| **B** p2, p3 | the same bosses, OD 6 = 2 × the PIN; a `[rod]` bore at mid-height that never reaches the lid | 1 |

**Fifteen plans, zero hinges.** And the failures do not cluster. The knuckle
came out at the bore's diameter, at the pin's, and at twice the pin's; the bore
was missing, drilled across the axis, too tight and at the wrong height; the
axis was buried in a wall, on the front edge, at mid-height and along the wrong
direction. No two runs shared a failure set.

**It is not comprehension, and the evidence for that is specific.**
`PROCESS_RULES`' hinge paragraph was in the planner's prompt on every run from
`181603` on, and run B's planner *applied* it — its parameter reads *"Outer
diameter of each hinge boss: 2×hinge_pin_dia per printed-part boss rule"*. It
had the rule and the numbers, and then applied the boss rule to the pin instead
of the bore, stood the bosses up along Z under an X-axis joint, and bored them
at a height the lid never reaches. Knowing the rule did not help it compose the
thing. Composing it means about six coupled numbers spread over ten to thirty
steps (five knuckle positions, two diameters, an axis point, a leaf per knuckle,
a bore, a pin), with the axis direction threaded through every one. That is the
composition-reliability case, and it is the case this catalog was built for:
`flute_band`, `groove`, `pin_socket` and `rod` each exist because "tell the
planner how in prose" kept failing on arithmetic spread across steps.

**And the gate cannot be the backstop, because its reviewer composes it wrong
too.** Run A's first rejection told the planner to *"model five cylinders of
diameter hinge_pin_diameter_mm (4 mm) on the lid and corresponding sockets on
the base"*, and the next plan did exactly that. Its last one asked for a 4.2 mm
socket, 0.1 per side on the DIAMETER, where `ASSEMBLY_FIT` gives 0.35 per side
for a hinge pin. Run B's first rejection correctly spotted the axis mismatch,
then prescribed the bore at *"Z = case_height/2 + lid_thickness/2 (≈16 mm)"*,
the case's mid-height rather than the lid line, and the plan took that too.
`DESIGN_REVIEW_RUBRIC` carries `ASSEMBLY_FIT` but not `PROCESS_RULES`, so the
stage prescribing hinge geometry had never been shown how a hinge is made.

`check_plan` returned **zero** findings on run A's first plan and on its third,
the one that was built.

### The fix: `hinge`, the thirty-fifth action

One step, `[hinge]`, takes the two FINISHED bodies and builds the whole thing.
It reads both bounding boxes, puts the hinge line at the base's top, and stands
the axis **outside** the chosen side by a knuckle radius plus the running gap.
It sizes every knuckle as a boss at **twice its bore** round a bore of **pin +
2 × clearance** (0.35 was the default, `ASSEMBLY_FIT`'s free fit; since
2026-11-26 `clearance_mm` has no default for a new call and only a replay of
a recipe saved before gets 0.35, `Slot.replay_default`). It alternates the
knuckles with the base taking both ends, joins each one to its own part with a
leaf sunk half a wall into that part's face, cuts one bore through all of them,
and adds the pin as its own body. Then it prints the axis point and direction
for the `[joint]` that follows filing. The planner states four things: the two
body names, which side, and the pin diameter.

Seven outcome guards, each built on a failure that has actually happened:

- **The lid must stand ON the base.** Run A's plans extruded the lid from z = 0,
  inside the box it was meant to close. There is no hinge line on that geometry,
  so it is refused, naming both z ranges and the fix (`base_z_mm`).
- **Both parts flush on the hinge side**, or there is no shared edge to hinge on.
- **Each knuckle must FUSE**: the body count holds, and the volume gained must
  sit inside the band a knuckle plus its leaf can add. The band is computed from
  the circle, the leaf rectangle and the quarter-disc they share, less the
  embed. A knuckle that landed somewhere else adds the wrong amount.
- **Each part gains exactly one hole through it per knuckle** once the bore is
  cut. This one guards the defect the record is full of: a knuckle that is a
  solid peg (run A), or a bore that missed the axis (run B), leaves the part's
  genus unchanged. Nothing else measures it.
- **The bore severs nothing**, and is scoped to the two parts only.
- **The pin is exactly one new body** of Ø pin × span, carrying the name asked
  for. A pin that fused to anything, or that Fusion renamed, is refused.
- **Knuckle count odd, ≥ 3, each at least as long as the pin is thick; the
  span no longer than the shared edge.**

Every sketch plane and extrude direction is **measured**, not assumed, with
`rod`'s idiom (live-verified): the offset plane is rebuilt on the side that holds
the axis point, and +axis is read off `modelToSketchSpace`.

**Pinned against an independent stub**, the idiom `rod` and `groove` use: the
stub measures each knuckle's cross-section by SAMPLING a grid, treats the part
as solid across its bounding box, and adds a hole to a part only where its bore
actually pierces one of that part's knuckles. So the checks read where material
LANDS, not what the template printed.

**One trap, and it was live.** The stub first gave its bodies `faces` as a plain
list, so `.count` was a bound method. `GENUS_FN`'s arithmetic raised inside its
own `try`, it answered `None`, and the template's hole-count guard **skipped
itself**. The genus assertion still passed, because it read the stub's own
counter. The "bore missed the knuckles" case was the only one that failed, and
that is how it was found. The stub's faces are a counted collection now, and
deleting the guard fails the suite.

**14 of 14 mutations fail `tests/test_actions.py` / `tests/test_design_checks.py`**:
knuckle at the bore, no clearance, axis on the face, hole-count guard deleted,
bore unscoped, lid taking the ends, fuse guard deleted, lid-on-base guard
deleted, volume band deleted, no running gap, and the three `_pivot_findings`
mutations below. One more covers the rubric routing.

### The knowledge routes to it, and the gate's rubric learns it too

`PROCESS_RULES`' hinge paragraph ends by naming `[hinge]` and saying why:
composed by hand, a hinge has come out wrong every logged time, differently each
time. `rod`'s note routes a whole hinge to `[hinge]`, and so does `joint`'s,
which already said a joint builds no material. `ASSEMBLY_FIT` now says a pin
hinge is ONE `[hinge]` step, and that its knuckles are **never pegs at the pin's
own size pushed into sockets**. That line is aimed at the reviewer:
`ASSEMBLY_FIT` is in `DESIGN_REVIEW_RUBRIC`, and the reviewer is the stage that
prescribed the pegs. `pipeline._TOPICS` keeps the attachment, assembly and
cutting sections for a plan that marks it, and `test_contracts`' tag containment
holds that.

### `_pivot_findings`: a revolute joint over nothing

The one shape a marker CAN see. A step marked `[joint]` that names the catalog's
own enum value `revolute`, in a plan where no marked step runs `[hinge]`, `[rod]`
or `[pin_socket]`, has nothing to turn on, and its lid prints loose. **Markers
only, never vocabulary.** What silences it is a marked pivot-building step, not
the words "knuckle" or "pin", which run A's plans used freely about pegs that
could not turn.

**Replayed over all 95 logged plans: it fires on 4**, run A's three and run B's
first. Each one builds nothing for the joint to turn on. It is silent on the
other 11 hinge plans, which use `[rod]` or `[pin_socket]` and are wrong in ways
no marker can see. That is the argument for the action, stated as a limit of the
check. **ADVISORY**, because not one plan in the record builds a CORRECT hinge,
so its false-positive rate on a correct plan has never been measured.

### Two contracts moved, on purpose

A 35th action adds a line to the builder's index, and the index is never
trimmed, so `test_actions`' marked-plan bound went 54,000 → 55,000 with the
reason in the comment. The action's purpose line was cut to 76 characters
first, and the sheet was still 61 over. The prompt-size table above is
re-measured at 68,488 / 94,302 / 73,982 and 49.3%. The fully-marked figure had
drifted past its 5% pin, and part of that drift predates this change.

### EXECUTED AGAINST REAL FUSION — 2704.1.53, 2026-09-10

With the add-in installed from this checkout and Stopped/Run in Fusion,
`python fusion_selftest.py` passes every group except the 2 checks
`pattern_rectangular` has always failed on this installation. The new group,
*"a hinged box: a lid on a shelled base, knuckles, bore and pin, jointed"*,
passes on its first live run: `hinge built`, then the pin as the 1 loose body,
2 parts, 1 joint and 2 bodies inside the parts. The joint is stated at the axis
the action computes, (0, −35.1, 45) along X, and passes its own
neither-part-moved check.

Counts are not geometry, so the same box was built again in a scratch document
and measured:

| | result |
|---|---|
| the action's own lines | `5 knuckles (3 on 'Box', 2 on 'Lid'), 12.48 mm long, OD 9.40 round a Ø4.70 bore; pin 'HingePin' Ø4.0 x 64.00 mm` and `HINGE AXIS along x through (0.00, -35.10, 45.00)` |
| holes through each part (`through_holes`) | Box **3**, Lid **2**, HingePin 0 |
| shared volume (temporary B-rep booleans) | Box∩Lid **0.0000**, Box∩Pin **0.0000**, Lid∩Pin **0.0000** mm³ |
| swing, filed and jointed, min_y side | +45°, +90°, +110°: lid rises to z 94 / 110 / 108 and shares **0.000** mm³ with the box; **−45° drives it 1,396 mm³ into the box** |

**Which way is open depends on the side, and every logged plan bounded its
hinge 0..90 by habit.** Swinging all four sides live, with the base as the
joint's first part: min_y and max_x open at POSITIVE angles, max_y and min_x
at NEGATIVE ones. At ±90°, the lid tops read 110.1 / 49.7 (min_y), 49.7 /
110.1 (max_y), 49.7 / 130.1 (min_x) and 130.1 / 49.7 (max_x), with 0.00 mm³
shared on every opening side. That is the right-hand rule about +axis, and
the action now prints it: *"THE LID OPENS at NEGATIVE angles ... bound it with
[joint_limit] -110 to 0 degrees"*. On two of the four sides, a plan bounding
0..90 would have given a lid that can only swing into its own box. Pinned per
side in `test_actions`, and flipping the rule fails the suite.

### Run C, `20260910_204238` — the same brief on the fixed code, and it still did not build a hinge

On `e1bd463` (the action, the routing and `_pivot_findings`, but not yet the
requirementsAgent change below). Round by round:

- **The spec broke the hinge up again.** requirementsAgent did not pause. It
  chose 60 × 40 × 30 and listed the hinge as two bosses, OD 6 = 2 × the Ø3
  PIN, plus two Ø3 holes. `PROCESS_RULES`' new routing sentence was in its
  prompt and did nothing, because requirementsAgent has no catalog to route to.
- **Plan 1 built exactly those features**: vertical `[revolve_profile]` bosses
  and `[hole]`s along Z, a lid lifted with an invented `[translate]`, and a
  revolute `[joint]` over nothing. `check_plan` blocked the invented action and
  gave the new D5 note, naming `[hinge]`. The reviewer asked for "a
  [pin_socket] or [hinge] step" — the first time a reviewer in the record has
  asked for the right geometry, because `ASSEMBLY_FIT` now tells it.
- **Plan 2 adopted `[hinge]`** between the shelled body and the lid, the first
  plan in the record to do so. It also kept the spec's bosses and holes, still
  extruded the lid from z = 0 (which the action refuses by name), and filleted
  after filing.
- **Plan 3 dropped `[hinge]` again.** The gate's second round asked only about
  the lid's position and the fillet order, so the planner rewrote around those
  and lost the one step nobody was defending. The D5 note had been satisfied
  by plan 2, so round 3 carried no finding about it. The revision cap was
  reached and plan 3 was built.
- **The builder never called `[hinge]`.** It built the spec's bosses by hand,
  failed the invented lid move (`RuntimeError: 3 : invalid transform`), and
  died on the pipeline's 90-second IPC timeout during an all-edges fillet on a
  six-body design. That is the second of the three builds here to die that way
  (run A's was a hand-written knuckle script that took Fusion 5 m 44 s).

What run C shows about the fix: the action works whenever it is called, and
the gate note does get it called. But an advisory note does not survive a
replan that drops the step it asked for, and the spec's decomposition keeps
pulling the plan back to bosses and holes. **The hinge has still not been
built end to end by a pipeline run.**

### requirementsAgent lists a hinge as ONE feature

Three specs in three runs broke the hinge into parts before the planner saw it:
run A's five Ø4 `hole`s at mid-height, run B's bosses at OD = 2 × the pin at
the case's ends, and run C's bosses and holes. In run C the planner built those
features even alongside `[hinge]`. The features contract now says a hinge is
one feature, `{"type": "hinge", "edge": "back", "pin_dia_mm": 4}`, and gives
the reason: the planner builds exactly what the spec lists.
`test_knowledge_consistency` pins the sentence, and drives
`_dropped_requirement_findings` both ways on that shape — a `[hinge]` step
satisfies it, a plan with no hinge is still told it dropped it — so the new
feature form is enforced rather than merely allowed. Removing the rule fails
the suite. **It had not been through a live run when it landed** — it came
after run C had loaded its prompts. **SUPERSEDED: it has now, twice, and it
held** — see **The requirements change, tested live** below.

### What was NOT fixed

- **The hinge is not yet proven end to end in a pipeline run.** The action is
  proven live in isolation (above). The pipeline's planner used it once in
  three plans, then lost it on a replan.
- **`_pivot_findings` stays advisory,** though it now has six firings across
  three runs, every one true, and silence on the one plan that used `[hinge]`.
  Blocking would not have changed run C: the reviewer rejected every round
  anyway, and at the revision cap a blocking finding reaches the builder the
  same way a note does. What would change it is a replan being unable to lose
  a step the previous round needed, which is a different mechanism from a tier.
- **The design reviewer invents actions.** Run C's gate asked for
  `[translate]` twice and `[cylinder]` once. None exists, and the planner
  followed with `[manual]`. `DESIGN_REVIEW_RUBRIC` carries no catalog view.
  One run; worth fixing once a second shows it.
- **Two of three builds died on the 90-second IPC timeout** while Fusion
  computed a single script (a hand-written knuckle; an all-edges fillet on six
  bodies). Both times Fusion was on another macOS Space. Whether that
  matters (App Nap) or the scripts were simply slow is not established.
- **No check can see a COMPOSED hinge that is wrong.** Plans that still
  hand-build a hinge from `[rod]`s get no finding. The hope is that they stop
  doing it; nothing enforces that.

### The requirements change, tested live — 2026-09-11

PR #173's change to `requirementsAgent` had never run against the real model:
it landed after run C had loaded its prompts. Two live runs on `bfabc83`
(`main`, with PR #174's throttling and `messageBox` fixes merged), the same
typed brief, the same configuration (`nvidia/nemotron-3-super-120b-a12b` +no_think):

- **Run 1, `20260911_101623`** — *"Design a small hinged box with a lid that
  opens."* `requirementsAgent` paused for internal dimensions and was answered
  *"80 x 60 x 45 mm on the outside. It holds earrings and small jewellery, and
  it will be 3D printed."*
- **Run 2, `20260911_131053`** — the same brief typed, run with `caffeinate -i`.
  The orchestrator's triage REWORDED it before any stage saw it: the ledger and
  `summary.txt` carry *"Design a small hinged box consisting of a base and a lid
  attached via a hinge, allowing the lid to open and close."* Run C's brief was
  reworded the same way (*"... a lid that is attached via a hinge ..."*); run
  1's was not. `requirementsAgent` did not pause: it chose 60 × 40 × 30 mm
  itself, the size run C chose.

**The spec held, every time it was asked.** Across the six hinge runs before
the change, not one spec listed the hinge as a hinge:

| run | what the spec listed for the hinge |
|---|---|
| `130331` | nothing at all (`features: []`) |
| `151335` | `hinge_knuckle` ×3 and a `hinge_pin` |
| `181603` | a `hinge_pin` only |
| `192750` | a Ø4 `hole` |
| `195431` | two `boss`es and two Ø3 `hole`s |
| `204238` | a `boss` and a Ø3 `hole` |

After it:

| run | what the spec listed for the hinge |
|---|---|
| run 1 | `{"type": "hinge", "edge": "back", "pin_dia_mm": 4}` and nothing else hinge-shaped |
| run 2 | `{"type": "hinge", "edge": "back", "pin_dia_mm": 4}`, with the assumption *"No internal bosses or mounting features required beyond the hinge"* |
| 4 sampled specs, no Fusion | one `hinge` feature each (pin 4, 4, 3, 4) |

The samples are supplementary, not a substitute for the runs: the exact prompt
`stage_requirements` sends for this brief, rebuilt from the real
`_instructions`, `_hr` and `_qa_block` (the brief triggers no research, so the
research block is empty), called through `pipeline.get_agent_decision`.
Three first-turn samples returned one spec and two pauses for dimensions;
three second-turn samples, given run 1's own question and answer, returned
three specs. **0 of 6 before, 6 of 6 after** (run 1, run 2, and the four
specs the sampler drew).

Run 2 against run C is the closest thing to a controlled comparison in the
record: the same typed brief, reworded the same way by the orchestrator, the
same configuration, the same 60 × 40 × 30 chosen without a pause — and run C, on the prompt before the change, listed two `boss`es at
OD 6 = 2 × the Ø3 PIN plus two Ø3 `hole`s, where run 2 lists one hinge.

**One caveat, and it cuts against the result rather than for it.** Most of
those specs are the rule's worked example verbatim — `"edge": "back"`,
`"pin_dia_mm": 4`. This is the transcription pattern this file records for
`EXAMPLE_PLAN`. Here it is harmless, because the example is also a correct
answer for this brief; one sample chose a 3 mm pin, so it is not purely a
copy. A brief whose hinge belongs on a different edge would show which it is.

### Downstream of a correct spec

**Run 1's planner adopted `[hinge]` on its first plan and kept it through
both replans**, which run C did not: the gate's three rejections were all
about a front lip-and-groove (twice that the lip and groove did not meet, once
its clearance) and a chamfer written as "45 mm × 45°", and none of them
touched the hinge. `check_plan` returned one advisory on plan 1 (an unmarked
step) and nothing on plans 2 and 3. So the thing PR #173's own run C flagged —
a replan dropping `[hinge]` once nobody defends it — did not recur in either
run.

**Run 2 kept `[hinge]` through all three plans too, and its gate walked the
order wrong before the arithmetic walked it back.**

- **Plan 1** (11 steps) put `[hinge]` at step 9 and bounded it with
  `[joint_limit]` 0–110°, but filed no part; `check_plan`'s one advisory said
  so.
- **The reviewer's fix was the wrong order**: *"add [make_component] for Base
  and Lid after they are created, then perform [hinge], then [joint_limit]"*.
  `[hinge]` fetches both bodies with `root.bRepBodies.itemByName` and refuses a
  filed one by name, so that order cannot run.
- **Plan 2** (13 steps) did exactly what it was told — `[make_component]` at
  steps 4 and 10, `[hinge]` at 11 — and `_filing_order_findings` reported both
  hinge bodies and the fillet after them as unreachable, advisory. Its fifth
  finding, on step 8's `[cut_pocket]`, is a false positive: that step works on
  'LipBlank', still in the root, but names it without quotes, so the check
  sees no root body in it. Recorded, not changed.
- **The reviewer then caught the order** (those findings reach it) and asked
  for `[unfile_component]` round the hinge. **Plan 3** (14 steps, built at the
  revision cap) ignored that and simply reordered: bodies, `[hinge]` at step 9,
  fillet, `[make_component]` ×2, `[joint]`, `[joint_limit]` — the knowledge's
  own MODELING ORDER. `check_plan` returned nothing on it.

So on a spec that names the hinge, both runs' planners reached for `[hinge]`
on the first plan and neither lost it. What still went wrong upstream of the
build is the lid's height (below), and in run 2 a reviewer prescribing an
order the arithmetic then had to reject.

Four planner-level defects the arithmetic did not see in run 1, recorded and
not fixed:

- **The lid is extruded at z = 0, inside the box, and "positioned" by a prose
  step** (`[manual]` on the replans). `extrude_rectangle` has `base_z_mm` for
  this and `[hinge]` refuses a lid that does not stand on the base. Run C's
  plans had the same defect, and so did all three of run 2's.
- **`[groove]` — a ring turned about Z — was used to cut a lip on a flat front
  face** (plans 1 and 2).
- **Plan 3 asked for a shell "keeping all faces"**, a sealed box, which
  `shell_body`'s `open_face` (`top` | `bottom`) cannot express.
- **No run 1 plan filed a part or stated a joint.** `[hinge]` builds the
  knuckles, bore and pin, but the lid still has to be filed and jointed to
  open. Run 2's plan 3 did both, after the hinge.

### What the build met, none of it the hinge

**Run 1 never reached its `[hinge]` step.** The builder spent 43 steps (41
scripts, 12 failures; 27 of its 43 decisions were hand-written scripts) on
plan steps 2–7: a hollow box, a lid, and a front lip. The clock reserve then
stopped the build at 1:03:54 of build time ("3 min of the run budget is
left, and reviewing this part needs about 3 min"), so `analysisAgent` ran —
the second time this project's record shows it reached — and failed the part
on D1 (no fillet or chamfer in its 13-entry timeline). I answered the
end-of-build prompt with `abort`; the ledger reads `ended: cancelled`,
`reached` 4, 54 calls, 1.79 M tokens, 5241 s working. By then the lid did sit
on the box (z 45–47, flush), which is the precondition `[hinge]` checks — it
was three plan steps away.

**Run 2 never reached its `[hinge]` step either, and stopped two steps short
of it.** Its builder did what run 1's could not: plan 3 still extruded the
lid plate from z = 0, and the builder put it on the base anyway with
`extrude_rectangle`'s `base_z_mm` (z 30–32 on a base of 0–30), so `[hinge]`'s
precondition held five steps early. It then stalled on plan step 7, the lid's
lip: `[cut_pocket]` was asked for a pocket as deep as 'LipBlank' is thick,
which is a through cut, and refused it three times (*"the pocket opened 1 new
hole(s) through 'LipBlank' (0 -> 1)"*) — the genus guard doing its job on a
wrong operation choice. Between those, `check_script` stopped the builder's
hand-written lip script three times for the same misspelling
(`lip_lip_depth` for `lid_lip_depth`). Five failed scripts in a row ended the
build at 27:44 as `stalled`; `analysisAgent` ran and failed the part with 7
issues; I answered `abort`. Ledger: `ended: cancelled`, 16 steps, 15 scripts,
9 failures, 26 calls, 728 k tokens, 2098 s working. Across both runs' 59
builder decisions, **no catalog `[hinge]` call and no hand-written hinge** —
so the action itself is still proven only by `fusion_selftest.py`.


- **The hand-written scripts put millimetres into `adsk.core.Point3D.create`,
  which takes centimetres.** Step 4 built the lid 800 × 600 × 2 mm and printed
  *"LidBlank created: 80.0 x 60.0 x 2.0 mm"*; the hollowing scripts built their
  cutter at 760 × 560 × 410 mm. `llm.check_script` returns nothing on either:
  the value reaches the call through a variable computed as `.value * 10.0`,
  which no existing check follows. **Fixed in PR #175**, which cites this run —
  see **And the reverse: the builder converted correctly, then handed Fusion
  the millimetres** further down. The sibling
  route IS covered, and fired live: step 37 read `box_height`'s `.value`
  (4.5, centimetres) into `mm()`, which would have moved the lid 4.5 mm
  instead of 45, and `_parameter_value_into_helper` rejected it before
  Fusion saw it — a true positive on a real run.
- **`except: ... print(...)` without a re-raise reported failures as
  successes.** Step 5's lid move printed *"Failed: in method
  'MoveFeatures_createInput' ..."* and was recorded `success`; so was a later
  combine. Combined with deleting and rebuilding bodies (a shorter timeline
  reads as progress), that loop is invisible to every guard in
  `_stall_reason`.
- **Twice a single body went where Fusion wants an `ObjectCollection`**
  (`CombineFeatures.createInput`, `MoveFeatures.createInput`), and the builder
  guessed at members that do not exist (`setStartExtent`, `ExtentOffsets`,
  `ExtentStartDefinitions`).
- **PR #174's dialog guard fired live:** step 3's `except` called
  `ui.messageBox`, and stdout carries `[messageBox not shown: nobody watches
  Fusion during a run]` instead of a frozen bridge.

**The run was frozen twice by the laptop lid, not by the bridge.** `pmset -g
log` shows `Clamshell Sleep` from 10:28:57 to 11:12:10 and again from 11:58:12
(28 s after step 31) to 12:46:51, on battery. The pipeline sat at 0.1% CPU on a
dead socket to the gateway and resumed on its own after the wake. The budget
meter uses `time.monotonic()`, which stops during sleep on macOS, so the run
did not blow its budget; it just waited. `caffeinate -i` covers idle sleep and
not a closed lid.


## The planner's three repeating mistakes were three things it was never shown — 2026-09-11

Both runs above adopted `[hinge]` and kept it, and neither build got to it.
What stopped them was the planner making the same few mistakes before the
hinge step. Read against the text the planner actually receives, none of the
three is a composition failure of the kind **Fifteen hinge plans** records,
where the knowledge was in the prompt and the model could not put it together.
**Each is something the planner was never told, or was told wrongly.** That
changes the fix: this is knowledge and catalog text first, with a check behind
it, not a new action.

### 1. The lid at z=0: the planner cannot see slots, so it could not see `base_z_mm`

`planner_view()` shows each action's purpose and `planner_note`, **never its
slots**, by design (see **The action catalog**). `extrude_rectangle` has had
`base_z_mm` since PR #172. Its note never mentioned it, and neither did
revolve_profile's, `extrude_outline`'s or `extrude_ellipse`'s. The only place
the planner met the idea was one clause in `hinge`'s note ("its base_z at the
base's top"), which is in a step that comes *after* the lid is made and names no
action. So the planner built every lid from the origin and wrote a separate
step to put it on the base, a step no action performs.

**It is not only hinge plans.** Replayed over all 104 logged plans, **19 steps
in 14 plans across 6 runs** make a body and then move it: a lid inside a bottle
(`20260819_185559`, `20260820_170655`), a neck under its body, a juicer cup
under its base (`20260905_205055`), and every hinged-box run. The builder then
has to hand-write a `moveFeatures` call, and the record shows what that costs:
`20260819_185559` spent five scripts on one move; `20260911_101623` six, two of
them printing "Failed" and recorded as successes; `20260910_204238`'s died on
`invalid transform`.

- **`planner_view()` prints `fusion_actions.STANDS_AT_LINE` under every
  body-maker with a `base_z_mm` slot**, derived from the slot so a body-maker
  that gains one later is covered. `designPlannerAgent` gains a paragraph,
  NOTHING HERE MOVES A BODY AFTER IT IS MADE, with the form a maker step should
  take ("... standing from z=45 -> solid 'Lid'").
- **`_move_step_findings`** is the backstop: a move verb followed by a quoted
  body name. The verb has to be followed by the NAME. That is what keeps it
  silent on "holes positioned 15 mm from the corner" and on "[rod] ... Position
  its centreline". The record uses "positioned" in that sense constantly.
  **ADVISORY:** a move is expensive, not impossible. The builder can write one,
  and eventually has. Replay: fires on exactly the 19 move steps, every one
  checked by hand, and on none of the other 90 plans.

### 2a. `[groove]` on a box: its own note offered it for a box lid

`groove` turns a ring about the Z axis at the body's diameter. Its note opened
with *"The lip-and-groove joint that makes a lid self-locate"* and never said
the body had to be round. `SIGNATURE_MOVES` then offered "a lip-and-groove
joint" to the **Enclosure** family, which is a box. `20260911_101623`'s first
two plans did what they were told: a `[groove]` cut into "the front face
(Y = 0) of 'Box'" and a raised one on the lid. This is the defect class
**A vase came out a lens** records for revolve_curved_profile and `loft`: a
note that promises more than its template builds.

- The note now leads with A RING TURNED ABOUT THE Z AXIS, says it is only ever
  right on a round body, and names what a rectangular box needs instead: an
  `[extrude_rectangle]` lip standing down from the lid, inset by the clearance,
  joined with `[combine]`. `ASSEMBLY_FIT`'s lip-and-groove line says the same,
  and the Enclosure move is now "an inset lip 1.5 deep standing down from the
  lid". `test_knowledge_consistency`'s phrase-to-action table maps it to
  `extrude_rectangle`.
- **`_ring_on_square_findings`, BLOCKING.** It covers a `_ring_actions()` step
  (derived: every action taking the body's surface DIAMETER, which today is
  `groove`, `flute_band`, `radial_ribs` and `perforate_surface`) on a body whose
  lineage traces to `extrude_rectangle`, `extrude_outline` or
  `extrude_ellipse`. Lineage runs through a step that PRODUCES a new name from
  square inputs only ("Shell 'BoxBase' → solid 'Box'"). A mixed or unknown
  lineage is not square, and neither is a maker step that quotes a neighbour
  without stating a result, so every doubt makes the check quieter.
  `extrude_polygon` is deliberately not square: a twelve-sided knob is round
  enough for a band. Blocking because the claim is certain: the template builds
  a ring about Z and nothing else, so the step cannot make what it says. That is
  `_action_findings`' footing. Replay: **4 findings, all in run `101623`'s
  first two plans**, silent on `20260827_133857`'s correct label band on a
  bottle and on every other plan.

### 2b. `[cut_pocket]` through the part: the note never said a pocket is blind, and the guard had a float hole

`20260911_131053`'s plans made the lid's lip as a 2 mm `LipBlank` and asked
`[cut_pocket]` to cut a 2 mm pocket in it. The intent was a rim, which is a
through cut. The note said only "for a recess, a battery bay, a lid rebate".
Three things were wrong, and one was a bug:

- **The height guard let the through cut past.** The plate stood at z 28..30,
  and read back through floating point it is (3.0 − 2.8) × 10 =
  **2.0000000000000018** mm tall. So a bare `depth >= span` judged a 2 mm
  pocket *shallower* than the plate. It cut through and was refused by the
  genus guard instead. `shell_body` already carries 0.01 mm of slack for the
  same reason, and this guard now does too. The stub test puts the plate at
  exactly 28..30, so the float is the real one.
- **Both refusals routed a rectangular through-opening to `hole`**, which is
  round, so the builder had no usable alternative. They now name the
  construction that works: the opening as its own `extrude_rectangle` body,
  removed with `combine` cut. They also say resending cannot succeed.
- The note says A POCKET IS BLIND and gives the same construction.

### 2c. And the builder sent the identical failing call three times

The "EXACT script that just failed" guard compared against
`_scripts(steps)[-1]`. In run `131053`, a preflight-rejected hand-written
script sat between each resend (steps 18, 20, 23), so the last entry was never
the identical one. The guard now compares against **the last script that
reached Fusion**. A script check_script rejected, or one this guard refused,
never ran and changed nothing, so the "nothing has changed" claim stays exact.
A heuristic-rejected script is compared against the last script that RAN,
which is never itself, so `PREFLIGHT_OVERRIDE_AFTER` stays reachable. A script
that failed before a later success is still sent: the design has moved since.
`test_pipeline_flow` drives the real `run_builder` through that exact
interleaving.

### 2d. `[cut_pocket]` reaches only the top, and its note never said so

Replaying the record for 2b turned up the bigger half of it. **Of the 35
`[cut_pocket]` steps in the logged record (30 plans), 23 asked for something the
action cannot make.** It sketches a rectangle on a plane below the body's top and cuts
UP through that top, so it opens only into the top face. The steps asked for
the base face (every recessed-foot mug from 20260820 to 20260826), the bottom
face of a lid, a front face, the outer surface of a mug, and a dozen asked for
a circle. The note invited it: *"For a recess, a battery bay, a lid rebate"*,
and a lid rebate is on a lid's underside. Most of those plans predate
`face_pocket` (2026-08-29) and had no other action to name. Five steps in four
runs came after it and did not pick it: `20260910_151335`, `20260910_181603`,
`20260910_192750` twice, and `20260911_143823`'s first plan.

- The note leads with CUTS A RECTANGLE DOWN INTO THE TOP FACE, and nowhere else,
  and sends the underside, a side, an end or a round pocket to `[face_pocket]`.
  "Lid rebate" is gone. `face_pocket`'s note and its through-refusal gain the
  same BLIND clause and the same routing for an opening that goes through.
- **`_pocket_reach_findings`, BLOCKING:** a marked `[cut_pocket]` step naming
  a face other than the top, or a circle. Two direct phrases only. Blocking on
  `_action_findings`' footing: the step cannot make what it says. Replay:
  **23 findings in 23 plans, every one a real wrong-face or round request**.
  It is silent on the two genuine top-face pockets in the record
  (`20260911_101623`, `20260911_131053`). It misses side slots stated only by
  coordinates, on purpose.
- **`_through_pocket_findings`, ADVISORY:** a `[cut_pocket]`, or a
  `[face_pocket]` on the top or the underside, whose depth reaches the thickness
  of the block a marked extrude made under that name. Both are read off the
  plan's own words and resolved through its parameter table with
  `_eval_coord`. The depth is "depth X", else the third of "A × B × C"; the
  height is the maker's own triple, else "extrude upward X". **Only a chain of
  three counts:** run `131053`'s maker says "length × width × lid_lip_depth ...
  offset downward by wall", and reading the lone "by wall" as the height calls a
  1.5 mm block 2 mm thick and passes the plan. A `[combine]` touching the block
  in between, an unresolvable name, or a side face keeps it silent. Replay:
  **5 findings**, run `131053`'s rim cuts in all three plans and run
  `143823`'s first plan, all real.

**Why this one is composition and 2a–2b were not.** `143823`'s first plan cut a
`finger_notch_depth_mm` = 2 pocket into a `lid_thickness_mm` = 2 lid, and it
did so with the BLIND sentence already in the prompt. The knowledge was there
and the sum was not done. So the answer is the arithmetic at the gate, not a
louder note. The same planner then moved the notch to the right face and cut
its depth to 1 on its own in the next round, which is what a finding in hand
is for.

### Run A, `20260911_143823`: the first pipeline run to build a hinge

Run on `e4472f5` with the add-in Stopped/Run on this checkout (14:37:54), same
configuration and brief as PR #176. `requirementsAgent` paused for a size and
got run `101623`'s answer word for word (80 × 60 × 45 outside, jewellery, 3D
printed). The spec listed the hinge as one feature,
`{"type": "hinge", "edge": "back", "pin_dia_mm": 4}`. This run loaded the
first commit's fixes only: the start-height line, the groove and pocket notes
and the two checks from 1–2c. The 2d checks were written during it.

**Against the three defects, plan by plan:**

| plan | lid at z=0 / move step | wrong action | files before `[hinge]` | gate |
|---|---|---|---|---|
| 1 (10 steps, all marked) | no — "positioned with its bottom face at Z = height_mm − lid_thickness_mm" | `[cut_pocket]` on the lid's **bottom face**, 2 mm deep in a 2 mm lid | **yes, on its own** — steps 6–7 file, 8 hinges | rejected: the filing order (right) and a pin clearance `[hinge]` already applies (wrong) |
| 2 (8 steps) | no | none: moved the notch to `[face_pocket]` and cut its depth to 1 | no; dropped filing entirely | rejected: the notch should be on the top face (a judgement) and its edges filleted |
| 3 (9 steps) | no | none | no | **approved, no issues** — the first approval of a hinge plan on record |

- **Defect 1 did not recur in any of the three plans**, and there was no move
  step at all. The builder then built the lid with `base_z_mm` 43 on its first
  call (z 43..45 on a base of 0..43). Before this, the builder had to work that
  out alone, when it managed at all.
- **Defect 2 recurred once, in a new form**: plan 1's `[cut_pocket]` on an
  underside, as a through-cut. The running process could not see the 2d checks.
  The planner fixed both itself in round 2, with nothing telling it to.
- **Defect 3: plan 1 filed before `[hinge]` with no reviewer prompting.** It
  had the hinge note ("before filing the parts") and MODELING ORDER step 7 in
  front of it. The reviewer caught it correctly, and so did
  `_filing_order_findings`, advisory. The planner then **complied with the
  reviewer twice** where the reviewer was wrong: it wrote a "+0.4 mm bore" into
  the `[hinge]` step, which the action ignores since it applies 0.35 per side
  itself, and it moved the notch to the top face on the reviewer's reading of
  the intent. No sign in this run of the planner pushing back on advice that
  contradicts what it was told. In this run the wrong advice happened to be
  harmless.

**The build reached `[hinge]` at step 18 and it built**, which no pipeline run
had done before. The builder ran:
- steps 1–4 as catalog actions: parameters, an 80 × 60 × 43 block, the shell
  open at the top, the lid at `base_z_mm` 43;
- the notch as a `[face_pocket]`. The first try used the plan's corner-origin
  coordinates on a body centred on the origin; the pocket's own
  cutting-air guard caught it at 50%, and the second try cut 100%;
- a hand-written rename of `BaseOuter` to `Base`, because `shell_body` keeps
  the name and the plan's later steps used `Base`;
- two fillets.

Then `[hinge]` printed, verbatim:

    hinge on the max_y side: 5 knuckles (3 on 'Base', 2 on 'Lid'), 12.48 mm long, OD 9.40 round a Ø4.70 bore; pin 'HingePin' Ø4.0 x 64.00 mm
    HINGE AXIS along x through (0.00, 35.10, 43.00) — state the [joint] revolute there, axis x
    THE LID OPENS at NEGATIVE angles (joint base first, lid second): bound it with [joint_limit] -110 to 0 degrees

The state after it reads **`through_holes` Base 3, Lid 2, HingePin 0**, the same
counts the isolated live test of **Fifteen hinge plans** measured. So the
action behaves in a real pipeline build exactly as it did alone.

**Then the build stalled on the last step, and the hinge note is why.** Plan
step 9 was "fillet all outside vertical edges of 'Lid'", after the hinge. The
builder had already done the base's fillet out of order, before the hinge, and
it held; the hinge built on the filleted base without complaint. The lid's
failed four ways:
- a script typo;
- a hand-written edge search, which looked for corner edges spanning the
  body's height. After `[hinge]` the lid's bounding box includes its knuckles
  (z 38.3..47.7 instead of 43..45), so no 2 mm corner edge matched;
- `fillet_edges` with `where: all` at R2 and then R1. Its `where` offers only
  `all`, `top` and `bottom`, so "vertical edges" was not expressible, and
  "all" now had to run round the knuckles.

Five failed scripts ended the build as `stalled` at 15:10, with the hinge
intact. **`[hinge]`'s own note had told the planner to call it "before the
finishing pass"**, which put the finishing at the one moment it is hardest. It
also contradicted MODELING ORDER, which puts finishing (6) before assembly (7).

- The note now says BREAK BOTH PARTS' EDGES FIRST, then `[hinge]`, then file.
  MODELING ORDER step 7 starts with the `[hinge]` step, and `_pivot_findings`'
  message says the same.
- `_step_findings`' D1 "finishing is not the last geometry step" note skips a
  trailing `[hinge]` the way it skips filing steps, so the new order is not
  told to move its fillet after the hinge. A hole after the fillet still earns
  the note. Its knuckles are cylinders round a bore and want no fillet.
- **Evidence for the new order is one run**: the base filleted before the hinge
  and still hinged, and the lid failed to fillet after it. What has not been
  shown live is a LID filleted before the hinge, whose top edge meets the leaf.
  The hinge's flush-side guard reads bounding boxes, which a fillet does not
  move, so it should pass. Read that as a prediction, not a measurement.

**And the run finished: `ended: completed`, `reached: finished`**, the first
hinged box in the record to do so. It left 3 bodies (base, lid, pin) in PLA.
The end-of-build prompt was answered `accept` both times. The ledger row reads
9 of 9 plan steps marked, 9 catalog actions, 14 labelled scripts, 20 scripts
with 6 failures, 34 calls, 729,751 tokens, and 2,473 s working against 176 s
waiting on the user. By agent: `geometryAgent` 16 calls at 52.5 s,
`designReviewAgent` 3 at 233.4 s, `designPlannerAgent` 3 at 130.8 s.

The materials stage ran: `materialsPlanningAgent` chose PLA, and
`materialsAgent` searched the libraries for it. It was then stopped as
"5 scripts in a row succeeded without changing the timeline". **Applying a
material adds no timeline entry**, so `_no_progress_scripts` reads a materials
build as a stall by construction. That guard gap is now FIXED — see **The
materials phase is not a stall**, under Builder reliability. The analysis after the geometry
build came back degenerate: its repair pass looped one sentence dozens of times
and called the lid "not standing" (a lid does not stand). That is
`analysisAgent`, not the planner, and it is left for the reviewer round.

### Run B, `20260911_152344`: the planner complied with a reviewer the harness had misled

Run on `d1b574c`: every fix above, including the pocket checks and the hinge
order, but before the two below. Same configuration and typed brief.
`requirementsAgent` did not pause and chose 54 × 34 × 26 mm itself, so the two
runs are not size-matched. The spec again listed the hinge as one feature.

**Plan 1 got all three defects right.** The lid starts at `Z=height_base`; there
is no groove, no `cut_pocket` and no move step; all 11 steps are marked. And it
used the order the notes now ask for: fillets (5–6), `[hinge]` (7), file (8–9),
`[joint]` (10), `[joint_limit]` (11).

**Then the gate walked it backwards, and the harness started it.** The joint
step read "along the hinge axis (as generated by the [hinge] action)", which is
the wording `hinge`'s note asks for. `_filing_order_findings` took every
bracketed id in a step as that step's action, so it read the joint as a HINGE
working on filed parts and reported it. The reviewer turned that false note into
three instructions, all wrong:
- move `[joint]` before `[make_component]`, which cannot run, because a joint
  connects components;
- fillet AFTER the hinge, the order that stalled run A;
- add 0.35 mm of clearance, which `[hinge]` already builds in.

**Plan 2 did all of it.** It jointed before filing and filleted after the hinge,
with BREAK BOTH PARTS' EDGES FIRST in its own prompt. That is the clearest
answer this investigation has to question 3: **no sign of the planner weighing
an instruction against what it was told; pure compliance, including an
instruction that makes a step impossible.**

**Plan 3 then followed the arithmetic back.** `_joint_order_findings` flagged the
joint-before-filing, and plan 3 filed before jointing again, while keeping the
fillets after the hinge. The reviewer's last round repeated the false
filing-order advice verbatim, since this run still carried the old check, and
the revision cap sent plan 3 to the builder.

Two changes came out of it, both mutation-checked:
- **`_filing_order_findings` judges a step by its FIRST marker**, which is its
  own action, never by a word in its prose. Replayed: 19 findings in the record
  become 17, the 2 removed being run B's. The 17 left are geometry steps after
  filing, all real.
- **`_finish_after_hinge_findings`, ADVISORY:** a fillet or chamfer, judged by
  first marker, on a body a `[hinge]` step has already put knuckles on. It is
  the harness's own statement of the order, and it reaches the planner on a
  replan beside whatever the reviewer says. Replayed: **34 findings in 11
  plans**, every hinge plan in the record except the one that finished first.
  Those plans followed the old note. Only run A's was ever built, and its lid
  fillet failed.

**The build reached `[hinge]` too: the second pipeline run to**, at builder
step 15, after the base, its shell and the lid at `base_z_mm` 24. The builder
hand-wrote a rename (`BaseExt` to `Base`) because `shell_body` keeps the name
the plan changed; that is the same friction as run A, and it is open.
`[hinge]` printed 5 knuckles, 10.48 mm long, OD 9.40 round a Ø4.70 bore, and a
Ø4 × 54 pin. `through_holes` read Base 3, Lid 2, pin 0, the same shape as run A
and the isolated live test.

Then the builder did something no pipeline run had done: it **filed both parts
and made the joint**. Batched `run_actions` gave `BasePart` and `LidPart` (with
the pin), then `HingeJoint`, a revolute joint about x at (0, 22.1, 24.0), the
axis `[hinge]` printed. Two defects came with it:
- **The joint limit went in as [0, 90]**, the plan's figure. `[hinge]` had
  printed that this side opens at NEGATIVE angles (−110 to 0), and the
  planner's copy of the note says two of four sides do. A lid bounded to 0..90
  on the max_y side swings only into its own box. The planner wrote the plan
  before any hinge existed. The builder had the printed sign in hand and used
  the plan's number anyway. Open: nothing compares a `[joint_limit]` to the
  sign `[hinge]` printed.
- **The builder ran the plan's filing (steps 8–11) before its fillets
  (steps 6–7)**, so the fillet then could not find 'Base' ("Base body not
  found"), which is the one-way door of **Filing a part** above, live. Four more
  attempts failed:
  - a `BRepEdge` put in a Python set;
  - `occurrence.brepBodies`, a typo for `bRepBodies`;
  - a bare-number fillet radius, which `_raw_fillet_radius` stopped before
    Fusion, a live true positive of the 10x guard;
  - Fusion's own fillet failure on the knuckled bodies.

  The build stalled with the hinge, the parts and the joint all standing, and
  no fillet anywhere.

The analysis after it came back with 8 issues. Several are wrong the way run A's
were: the lid "lacks a flat base", and the base is "lying on its side" (height
28.7, which is the knuckles). That is `analysisAgent`, left for the reviewer
round.

**Run B finished too: `ended: completed`, `reached: finished`**, 3 bodies in
ABS, after `accept` at both end-of-build prompts. The ledger row reads 11 of 11
plan steps marked, 11 catalog actions, 1 batched turn, 14 labelled scripts, 29
scripts with 9 failures, 41 calls, 858,917 tokens and 1,288 s working. Its
7,274 s "waiting on the user" is the geometry prompt left unanswered for two
hours while the session driving it was unavailable. That was the operator, not
the run, and the budget meter correctly did not charge it.

**Across both runs, against the three defects:** the lid was never built at z=0
and no plan wrote a move step (six plans). `[groove]` never appeared; a wrong
pocket appeared once (run A, plan 1) and the planner fixed it itself. The
planner's own filing-before-hinge happened once (run A, plan 1). Its compliance
with the reviewer was total in both runs, and in run B that compliance undid a
plan that had every order right. Both builds reached `[hinge]`, and both runs
finished, the first two hinged boxes in the record to do either.

One mutation of that check was **MISSED** first. It changed `named[0] ==
"hinge"` to `"hinge" in named`, and every case I had written contained a real
`[hinge]` step, so both readings agreed. The case that decides it has no hinge
step at all, only a `[joint]` that mentions one.

### 3. The reviewer's "file before hinge": not fixed here, by design

Run `131053`'s reviewer told the planner to file both parts before `[hinge]`,
which cannot run, since the action reads its bodies from the root. The planner
complied literally. That round is recorded under **Downstream of a correct
spec** above. The reviewer is next round's work. What the planner did with it
is recorded in the live runs below.

### Mutation-checked

Every mutation below fails the suite. The first 17 cover 1–2c:
- the move regex loosened;
- either new call site deleted from `check_plan`, either tier flipped;
- the ring lineage turned off or widened (`any` for `all`, a quoted neighbour
  read as made, `extrude_polygon` made square);
- the `STANDS_AT_LINE` append removed, the planner paragraph removed;
- the pocket slack removed, the repeat guard put back on the last entry;
- the groove note, the pocket note and the pocket message reverted, and the
  Enclosure move put back.

The other 12 cover 2d:
- both pocket call sites deleted, both tiers flipped;
- the wrong-face list narrowed to `bottom`, the round-shape test switched off;
- the through-cut made strict (`>` for `>=`), the side-face guard removed, a
  `[combine]` no longer clearing the block;
- the two note changes reverted;
- a non-list `parameters` iterated again, which is the crash the first
  version of the check shipped with and the malformed-input case caught.

Seven more cover what the live runs found:
- the hinge order: the D1 skip for a trailing `[hinge]`, the note's order and
  MODELING ORDER each put back;
- run B's two changes: the filing-order check reading any marker again, the
  finish-after-hinge call site deleted, its tier flipped, and its hinge test
  reading any marker. That last one was MISSED first; see Run B.

36 in all, every one caught.

**The cost is 2,682 characters on the planner prompt** (104,339 → 107,021),
which is sent once or twice a run. None of it goes on the builder sheet that is
resent every builder call.


## The design gate had never seen the action catalog — and invents actions

`planner_view()` goes to the planner and `builder_view()` to the builder. **The
one stage that JUDGES a plan, and writes advice naming actions, was shown
neither.** Measured over the 104 `designReviewAgent` verdicts logged on this
machine: a verdict names an action **36 times**, and **6 of those name one that
does not exist** — `[translate]` twice, `[cylinder]` twice,
`[extrude_cylinder]`, `[join]`. The planner follows the advice, and
`_action_findings` then BLOCKS the plan for the invented marker, so an invented
action costs a whole gate round at the 138–700 s a planner call this file
measures.

**`20260911_152344` is the case in full, and it is worse than the invention
rate suggests: all five distinct issues its three verdicts raised were wrong**,
and each was wrong about one of three facts —

| the verdict said | the fact |
|---|---|
| *"move the [joint] and [joint_limit] steps before the [make_component] steps"* | a joint connects COMPONENTS; it cannot run before filing |
| *"create the hinge first, then fillet all external edges"* | the order the first live hinge stalled on |
| *"the hinge is created with no clearance ... add 0.35 mm per side"*, twice | `hinge`'s own `clearance_mm` slot DEFAULTS to 0.35 |

**The planner complied with all of them.** That is the separate finding this
round rests on and does not fix: the planner does not weigh advice against what
it was told, so the reviewer being right is load-bearing.

`fusion_actions.reviewer_view()` carries exactly those three facts — what
EXISTS, WHERE each action looks for the thing it works on, and what it ALREADY
DOES for itself — and **all three are DERIVED, with no new hand-maintained
field**:

- **purpose** off the action, as `planner_view` already does;
- **scope** off its own TEMPLATE (`action_scope`): `occurrences` means it works
  on filed parts, `root.bRepBodies` means it needs the body loose in the root,
  and `make_component` is the door between them. That is the ordering fact the
  reviewer had backwards twice, and it is readable from the code that runs;
- **"already applies"** off the optional slots' DEFAULTS. **A default IS what
  the action does when the plan says nothing**, which is precisely what the
  reviewer kept asking the planner to add by hand. A default of **zero** is
  left out on purpose — `base_z_mm=0.0`, `corner_r_mm=0.0` mean the action does
  nothing unless asked, so listing them would say the opposite of what the line
  is for and add sixteen entries of noise.

**6,122 characters**, against the builder sheet's 55,000 bound, and sent once
or twice a run rather than on every one of up to `MAX_PHASE_BUILDER_STEPS`
calls. Two sizing decisions:

- **UNSCOPED, unlike `builder_view(focus)`.** Focusing it would hide exactly
  the actions a reviewer invents, which are by definition the ones the plan
  does not name.
- **NO planner notes.** They are 17,399 characters for the catalog and about
  3,000 for a typical plan's own actions. Not one of the six wrong verdicts in
  the record needed one — each was wrong about what exists, where an action
  looks, or what it already does. Add them when a verdict is wrong in a way a
  note would have answered, not before.

**8 mutations, all caught**, including the call site dropped from
`stage_design_gate` — the trap this file records for the settled-row chip at
`_settle` — so the checks read the prompt a real gate call was handed, and
assert the catalog arrives BEFORE the plan it judges. One was MISSED: asserting
the invented NAMES passed with the instruction above them gutted, because the
names sit in the same sentence.

### And the prompt alone is not enforcement

`reviewer_view` tells the gate what exists. By this file's own standing
verdict a rule only a model reads is a rule nothing enforces, so
`_invented_action_note` is the arithmetic beside it: the harness reads the
issue list, and an issue naming an id `fusion_actions.get` does not have is
answered in the replan's feedback.

Four things are load-bearing, and all 6 mutations fail
`tests/test_design_gate.py`:

- **IT CAN NEVER ADD A ROUND.** It reads the ISSUE LIST, which is only
  non-empty on a round already going to rework, and `passed` is computed
  before it runs. So it travels with a replan that was happening anyway.
- **CERTAIN, not a vocabulary guess.** `fusion_actions.get` either has the id
  or does not — `_action_findings`' own footing, applied to the stage that
  SUGGESTED the action rather than the one that wrote it down. That asymmetry
  is the whole point: today the planner is blocked for a defect the reviewer
  introduced.
- **KEPT OUT OF `previous_issues`.** `_gate_history_block` hands that list back
  to the reviewer as "you rejected it for exactly these reasons", and a harness
  note in there is the misattribution this file already records costing a round
  when the measured findings went in that way. The note goes to `stage_plan`'s
  feedback and nowhere else, and that mutation fails the suite.
- **A near miss is offered only when it is NEAR**, and the floor is read off
  the record's own four inventions rather than chosen: `join` → `joint` scores
  0.89, `extrude_cylinder` → `extrude_outline` 0.77, `translate` matches
  nothing, and `cylinder` → **`combine`** scores 0.53 — a suggestion that would
  have the planner add a boolean it does not need. 0.6 sits in that gap.
  `fusion_actions.suggest`'s own 0.5 is left alone, since there a loose guess
  costs nothing.

**What this does NOT do.** Nothing detects a reviewer asking for something an
action already DOES — that would mean matching free-text advice against slot
defaults, which is the vocabulary guess this file has reverted before, and the
view is the only answer to it for now. Nothing detects a reviewer getting the
ORDER backwards either. And whether a reviewer that can see the catalog gives
better advice is a question for real runs; see below for what this round could
and could not measure.


## The first live run on the reviewer's catalog view — 20260912_002353

The view above shipped WITHOUT the catalog's planner notes, on a size
argument, with the condition stated in its own docstring: *add them when a
verdict is wrong in a way a note would have answered, not before.* **The first
live run met that condition in its first two gate rounds**, so this is the
record of what a catalog-aware reviewer did and did not fix.

Same brief as the PR #177 runs — *"Design a small hinged box with a lid that
opens."* — on `nvidia/nemotron-3-super-120b-a12b` +no_think.
`requirementsAgent` did not pause and chose 60 x 40 x 30, the size run C chose.

### What the view fixed

**No invented action, anywhere.** Across all three verdicts the reviewer named
an action **7 times and every one exists** — `cut_pocket`, `slot_cut`,
`face_pocket`, `fillet_edges`. The historical baseline is **6 of 36 mentions
invented** across 104 verdicts. One run and small numbers, so read it as
consistent-with rather than proof; what it does show is that the failure the
view was built for did not occur.

### What it did NOT fix, and why

Both remaining failures turned on **what an action CANNOT do**, and a purpose
line says what an action is FOR:

| round | the verdict | where the fact lives |
|---|---|---|
| 1 | *"Add a [cut_pocket] (or [slot_cut]) on the Lid front face (Y = 0)"* | `cut_pocket`'s PURPOSE says "into the top of a body" — **in the view, and read straight past**. Its NOTE says "CUTS A RECTANGLE DOWN INTO THE TOP FACE, **and nowhere else**" and routes to `[face_pocket]`. |
| 2 | *"Move the [fillet_edges] steps to after the hinge"* | `hinge`'s NOTE — "BREAK BOTH PARTS' EDGES FIRST". **No purpose line states it**, so the view could not have prevented it at all. |

That second row is the sharper one: the fact was not weakly present, it was
absent. So the notes are in, the view is 23,522 characters — about the size of
`planner_view` — and the rule to keep is **the gate sees what the planner saw,
plus the scope tag and the defaults the planner does not need**.

### The loop closed once, and cost a round each time

Round 1's wrong remedy is the shape this whole file is about, and it ran to
completion inside one run:

1. the reviewer asks for `[cut_pocket]` on a front face;
2. **the planner complies** — plan 2's step 6, verbatim;
3. `_pocket_reach_findings` **BLOCKS** it;
4. the measured finding reaches the reviewer, and **round 2 corrects itself** —
   *"Replace it with a [face_pocket]"*, which is right.

So the arithmetic does recover from the reviewer's bad advice, and the price
is one full gate round at the 138-700 s a planner call this file measures.
That is the argument for the reviewer being right the first time rather than
for the backstop being enough.

### And the backstop was SILENT on the advisory half

Round 2's other instruction — fillet after `[hinge]` — was also complied with,
in plan 3, and `_finish_after_hinge_findings` **said nothing**. It read only
QUOTED, capitalised body names, and that plan writes `Fillet all outside
vertical edges of Base` with no quotes. The check existed, the defect was
there, and it went silent on the one round it was written for.

It now speaks when a step names **no** body and stays silent when it names a
**different** one — PR #177's guard kept, since filleting a part the hinge
never touched is not this defect. Replayed over all 113 logged plans: **24
findings across the 5 hinged-box runs**, adding this one, and the duplicate
finding a step naming three bodies used to produce is gone.

**The general lesson is the one this file keeps paying for**: a check that
depends on a formatting convention the planner is never told to follow is a
check that fires only when the planner happens to cooperate. Quoted names are
a convention, not a contract.

### Run 2, with the notes in — 20260912_013504

Same brief, same 60 x 40 x 30 answered at the same pause, same model and
switches. The ONLY difference from run 1 is that the reviewer's view now
carries the catalog's planner notes. Three gate rounds:

| round | what the reviewer said | backed by arithmetic? |
|---|---|---|
| 1 | `[hinge]` makes no body called `'HingedBox'` — "it modifies 'BoxBody' and 'Lid' and adds a pin body" | **no** |
| 1 | the plan is missing `[joint]`/`[joint_limit]`, and they go "**after** filing the lid and body as components" | **no** |
| 1 | the `[fillet_edges]` step runs after `[hinge]` — fillet **before** it | yes, it cites the D1 note |
| 2 | "Joint limit set to 0° to 90°, but hinge action on back edge causes positive rotation to move lid downward; change to -90° to 0°" | **no — `check_plan` returned ZERO findings on that plan** |
| 3 | **pass, 0 issues** | — |

**The round-2 issue is the one that matters, and its attribution is clean.**
No check in `design_checks.py` compares a `[joint_limit]` to the sign `[hinge]`
prints — this file records that gap as open, in those words — and `check_plan`
returned nothing at all on that plan. The fact lives in ONE place: `hinge`'s
own planner note, *"on two of the four sides the lid opens at NEGATIVE
angles"*. **That is the defect PR #177's run B shipped into its build**, where
the builder had the printed sign in hand and used the plan's 0..90 anyway.

So the notes bought a catch that no arithmetic here can make. That is the
strongest single result of this round, and it is one run.

**The ordering advice reversed, too.** On the fillet-vs-hinge question the
reviewer said *"move the [fillet_edges] steps to after the hinge"* in run 1
and in run B, and *"apply the filleting BEFORE the hinge action"* in run 2 —
though that one cites the measured D1 note, so read it as the reviewer
agreeing with the harness rather than as the notes alone. On the
joint-vs-filing question there is no such caveat: run B said *"move the
[joint] and [joint_limit] steps before the [make_component] steps"*, which
cannot run, and run 2 said the opposite with no finding either way. That is
the scope tag.

**Invented actions: 0 of 5 mentions**, after 0 of 7 in run 1, against 6 of 36
in the 104 verdicts logged before the view existed.

**Read the whole thing as two runs.** `MIN_RUNS_PER_CONFIG` is 2 for the
reason this file gives everywhere, the free tier moves 24x on identical work,
and a reviewer that approves on round 3 has not been shown to build a better
part — only to give advice the harness stops contradicting.

### AND NEITHER BUILD WORKED, which is the honest end of it

Both runs reached `finished`, and neither produced a part:

| | run 1 | run 2 |
|---|---|---|
| gate | 3 rounds, rejected at the cap | 3 rounds, **approved** |
| geometry | **stalled** — 33 steps, 16 failures | attempt 1 `done`, rebuild **stalled** — 56 steps, 9 failures |
| what went wrong | `ConstructionPlane.isVisible` has no setter; `createByReal` in centimetres | **built at 628 x 420 x 320 mm against a declared 60 x 40 x 32** — the silent 10x again, and a Ø40 hinge pin for a stated Ø4 |
| calls / tokens | 51 / 1.56 M | 87 / 2.68 M |
| working | 4017 s | 4521 s |

So the reviewer got better and the part did not. Every failure in both builds
is a UNIT or API mistake in hand-written script, which is the bottleneck this
file has measured since the beginning — `geometryAgent` spent 34 and 65 of the
runs' 51 and 87 calls. **Nothing in this round touches that**, and a reviewer
that approves a plan the builder then botches is worth exactly as much as the
builder. Do not read "the gate approved" as progress toward a working box.

Two things did earn their place in the builds, neither from this round:
`_raw_dimension_values` refused a `createByReal(2)` before Fusion saw it,
naming the 10x, and `_parameter_value_into_helper` and the repeat-detection
guard both fired. Run 2 also reached `critiqueAgent`, which this file records
as reached twice in the whole history.


## The builder sends `0..110` out of habit, and it is right half the time

`[hinge]` prints which way the lid opens, in as many words. Both of PR #180's
runs sent `[joint_limit] 0..110` anyway, and the outcome differed only because
the side did:

| run | edge | `[hinge]` printed | `[joint_limit]` sent | |
|---|---|---|---|---|
| `20260916_220103` | `min_y` | opens POSITIVE, "0 to 110" | 0..110 | correct |
| `20260916_205543` | `max_y` | opens **NEGATIVE**, "**-110 to 0**" | 0..110 | **wrong** |

**One run looks fine and hides the defect in the other**, which is why this has
to be arithmetic rather than a reading of the logs. A lid bounded to the wrong
side can only swing into the box it closes onto.

**The defect originates in the PLAN**, not in the builder: `205543`'s own step
14 reads *"to 0° minimum and 110° maximum"*, and the builder executed it
faithfully. So the gate is where it costs no agent call and no build step.

The sign is a pure function of the side, so a plan written before anything is
built can still be judged. `fusion_actions.hinge_opens_positive` is that rule,
and it is the SECOND statement of a fact the template also makes —
`test_actions` executes the rendered `hinge` template on all four sides and
requires the two to agree, so they cannot drift.

**ADVISORY, and the reason is specific rather than a default.** The underlying
arithmetic is certain; what is inferred is the SIDE, read from the step's
prose. This project has reverted a prose-vocabulary check before — the
landmark check in **A vase came out a lens** — after a replay that looked
exactly this clean, and the false positive here is unusually harmful: telling a
planner to flip a correct sign INTRODUCES the defect rather than wasting a
round. Promote it when a second run's worth of readable sides comes back
silent.

Replayed over **148 logged plans**: 51 mark a `[hinge]`, 12 state a side this
can read, and it fires **twice — both in `20260916_205543`**, on the two plans
that shipped the wrong limit. **0 false positives.** Every one of the 12
readable sides was checked by hand, and two were confirmed against ground
truth: the builder's own `hinge` call carried `edge: max_y` and `edge: min_y`
respectively, matching what the parser read out of the prose.

Every doubt makes it quieter: an unreadable side, an unreadable angle, a range
that STRADDLES zero (a two-way stop is never this defect), two hinges on
different sides, no hinge step, no limit step. `_dash_normal` earned its place
immediately — `220103`'s own plans write "the –Y side" with U+2013 and "the −Y
side" with U+2212, so an ASCII-only reading would have gone silent on one of
the two runs this exists for.

### Verified against real Fusion 2705.1.15

`python fusion_selftest.py` with the add-in stopped and re-run from this
checkout: **306 PASS**, and the only 2 failures are `pattern_rectangular`'s
6-elements-for-a-2x1, which this file has recorded since it was found and
deliberately refuses to fudge. Both new groups pass on their first live run,
with no template change:

| group | declares | result |
|---|---|---|
| a teardown: two scratch bodies deleted, the keeper untouched | 1 body | pass |
| an emptied root: every body deleted by name | 0 bodies | pass |

**A body count is not the whole proof for the first of those, so it ends on a
FILLET.** A delete that reported success while leaving the bodies would pass a
count taken before it, and one that took the wrong body would leave nothing for
the fillet to find — the device the `unfile_component` group already uses.
Measured directly in a scratch document as well: `deleted 2: ['Scrap1',
'Scrap2']; root bodies 3 -> 1`, the survivor reading back as `['Keep']`, and a
name the root lacks refused as `no body in the root named ['Nope']`.

### Two live runs, and the builder reached for it — 20260917_204626, 20260918_094710

Same brief and configuration as PR #180's, on Fusion 2705.1.15.

**Run 1 died on the gateway, not on anything here.** `ended: failed
(PipelineError)`, `Error code: 503 - Service temporarily overloaded`, 26
minutes in. Its build ran six catalog actions clean and then had one
hand-written fillet script REFUSED by the preflight for
`addConstantRadiusEdgeSet(... createByReal(1) ...)` — a live true positive for
`_raw_dimension_values`, on the 10x route that reports success. It never
reached a rebuild, so it had no occasion to tear anything down.

**Run 2 is the first plan in the whole record to carry `[hinge]`, `[joint]`
AND `[joint_limit]` together**, and it did two useful things.

**It exposed a false silence in the new sign check**, which is recorded above:
its limit reads `-80 deg ... 0 deg (lid opens upward ~80 deg)` and the
parenthetical MAGNITUDE made the range look like it straddled zero. Fixed, and
the fix is one-directional.

**And its REBUILD reached for `[delete_bodies]` rather than hand-writing a
teardown loop** — twice, at steps 36 and 37, its own thought reading *"Delete
incorrect bodies MugBody and LidOuter"*. That is the question this work was
built to answer, and it is answered: given the action, the builder used it.

Both calls were REFUSED, by the action's own guards, and both refusals are the
designed behaviour rather than a defect:

| step | what it asked | what it got back |
|---|---|---|
| 36 | delete `MugBody` **and** `LidOuter` | `no body in the root named ['LidOuter']. The root holds ['MugBody'].` |
| 37 | delete `MugBody` | `the root went from 1 to 1 bodies where deleting 1 should have left 0` |

The first is the resolve-every-name-before-deleting guard doing exactly what it
exists for: one bad name in the list, and **nothing was deleted** — the batch
was refused with the root's real contents named, rather than half-emptying the
design. The second is the count guard, and **it is not fully explained by the
log**: the document was already in a confused state (a `MugBody` belongs to no
step of this plan) and read completely empty two steps later. What the guard
did is the point — it refused rather than reporting a success it could not
substantiate, which is the whole of *"the Boolean is only a claim"*.

**The action itself was re-verified live against that exact shape afterwards**,
on a PARAMETRIC design, since that is the one thing the self-test's fresh
documents do not prove: one body named `MugBody`, `deleted 1: ['MugBody']; root
bodies 1 -> 0`, body gone and the timeline 2 -> 1. So the refusals were about
the document, not the template.

**Build attempt 1 reached `done`** — 21 steps, 18 scripts, 1 failure, through
`[hinge]` (step 23), `[joint]` (26) and `[joint_limit]` (27) — and BOTH
reviewers ran, `analysisAgent` at 8.4 s and `critiqueAgent` at 18.8 s. The run
then died at step 40 on a 90 s bridge timeout, on a parameter-table script that
is **not** a teardown and whose `createByReal(value / 10.0)` is correctly
converted. 39 calls, 1,144,774 tokens, 2441 s working.

**THE PREFLIGHT CHECK NEVER FIRED LIVE, and the reason is the honest one:
neither run hand-wrote a delete loop.** It is insurance against the route
`20260916_205543` took, not a mechanism these two runs exercised. What they did
exercise is the other half of the same fix — the builder had an action to reach
for, and reached for it.

Two things stayed broken and are not fixed here. The hinge SIDE is still
unreadable on real plans (`the face at y = width`, and a first draft's
`y = 60 mm` with no sign), so the sign check is silent on run 2 — correctly, as
it happens, since a `max_y` hinge does open negative and `-80..0` is right. And
`face_pocket` refused a call for a missing `center_z_mm`, which cost a step and
a `lookup_api` before the builder supplied it.


## The hinge opened backwards, and the sign had only ever been checked against itself

Reported from the screen: the lid swings the wrong way. It does.
`20260918_094710`'s hinge, driven in its own document and measured by the
lid's bounding box rather than by anything printed:

| rotationValue | lid z-range | |
|---|---|---|
| 0 | 38.29 .. 47.71 | closed, sitting on the base |
| **-20 deg** | **16.31** .. 49.04 | underside drops INTO the box |
| **-60 deg** | **-15.74** .. 49.43 | underside is BELOW the base's own floor |
| +60 deg | 36.57 .. **101.74** | opens |
| +110 deg | 36.96 .. **105.79** | fully open, swung back over the hinge |

That run's `[joint_limit]` is **-80..0**, so the only motion the plan allowed
is the one that buries the lid. `[hinge]` printed `THE LID OPENS at NEGATIVE
angles` and `hinge_opens_positive("max_y")` returns `False`; both are wrong.

### The arithmetic is right and its precondition was never stated

Fusion turns a revolute joint's **FIRST geometry relative to its second**. The
template's reasoning — *"the lid lies inward of the axis, so about +x it rises
for a positive angle on the min_y side"* — is correct **for the lid turning by
+theta**. Pass the BASE first and a positive angle turns the base, so the lid
is seen to move the other way and every sign inverts.

Measured live 2026-09-18 by driving the joint on all four sides in both
orders, a fresh scratch document each time, the shipped templates throughout:

| the joint's first part | agreement with `hinge_opens_positive` |
|---|---|
| **lid first** | **4 of 4 correct** |
| **base first** | **4 of 4 inverted** |

The numbers mirror exactly — `min_y` and `max_y` swap the same pair of lid
tops (49.66 / 92.37), as do `min_x` and `max_x` (49.66 / 106.51) — which is
what a one-frame sign error looks like and not what four independent mistakes
would look like.

### Why nothing caught it, which is the part worth keeping

**`hinge_opens_positive` and the template's print are the same expression**,
and `test_actions` executes the rendered template on all four sides and
requires the two to agree. That check passed throughout. It could not have
failed: it compares a copy of a rule with the rule. **Two statements of one
fact agreeing is not evidence about the world** — and this file had recorded
that idiom as a strength (*"a second, independent statement of the same
fact"*) without noticing that here the second statement is not independent,
it is the same arithmetic pasted twice. No test had ever driven a joint.

**And the live self-test passed for a reason that is worse than not testing
it.** Its hinged-box group names the base first AND grounds it — so
`joint`'s grounded swap fires, the lid becomes the moving part, and the sign
comes out right BY ACCIDENT. `20260918_094710` named the base first and
grounded nothing, so no swap happened, the base stayed first, and the lid
swung backwards. The self-test was green on a configuration no real run
produces.

**The grounded swap was documented as free, and it is not.** `joint`'s own
comment read *"which one Fusion would have moved is immaterial and the swap
costs nothing"*. That is true of POSITION — both points are put at the same
world coordinates, so nothing moves either way — and false of the ROTATION
SIGN, which it silently reverses. A claim that is right about one property
and wrong about another is exactly the shape this file keeps paying for.

### The fix, and why it is the order rather than the sign

Negating the arithmetic was the obvious repair and is wrong: it would be
correct for a run that grounds nothing and wrong for a properly grounded
assembly, where `joint` already swaps to lid-first. `ASSEMBLY_FIT` requires
exactly one grounded part, so the well-formed case is the one negation would
break.

So the convention is made explicit instead, in the direction that is already
true whenever the assembly is well formed:

- **`hinge` tells the builder to name the LID first** and says why — Fusion
  turns the first part, and the other order reverses the sign. The arithmetic
  is then correct as written, in both the grounded and the ungrounded case,
  because the lid is never the grounded part.
- **`joint` prints which part a positive value drives**, and says outright
  when it swapped the order it was given. A swap that reverses every
  `[joint_limit]` in the plan must not be silent.
- **`hinge_opens_positive`'s docstring states the precondition** and records
  that the pair-agreement check is not evidence.

`_joint_limit_sign_findings` and `hinge_opens_positive` are unchanged
arithmetically — the bug was never in the expression.

### The standing guard DRIVES the joint

`fusion_selftest.py`'s **"A hinge opens the way the sign says"** builds a
hinged box on each of the four sides, joints it lid-first, sets
`rotationValue` to +45 and -45 deg, and reads the lid's own bounding box back.
It asserts the lid is HIGHER at the sign `hinge_opens_positive` claims. A
printed claim about a sign is what let this through, so the check moves
something and measures it.

### What this does NOT do

It does not stop a plan naming the base first with nothing grounded — that
build now gets a printed warning naming the mover, and nothing refuses it.
Enforcing the order at the gate would mean reading the `[joint]` step's
component order out of prose and predicting the grounded state, which is the
vocabulary guess this file has reverted before. And the four sides are
measured on ONE box geometry; the sign is a function of the side and the
joint order, both of which are exercised, but not of every shape a hinge can
be asked for.


## The planner was told the opposite of the builder — 20260918_192916

PR #183 fixed the hinge sign by making the ORDER explicit: `joints.add` turns
the FIRST geometry, so the template stopped saying "joint base first, lid
second" and started saying "State the [joint] with the LID's component FIRST".
It changed the template's printed line and **left `hinge`'s `planner_note`
alone**, and that note still read *"after filing, state the [joint] revolute
at that point, base first"* — written 2026-09-10 in `e1bd463`, when the sign
had been measured base-first and the measurement was wrong.

So for eight days the two halves of the system were told opposite things:

| | what it read |
|---|---|
| the PLANNER, from `planner_view()` | state the [joint] **base first** |
| the BUILDER, from the template's own output | state it with the **LID first** |

**The planner writes the `[joint]` step, so the planner's copy is the one that
decides the build.** `20260918_192916` — the first run after #183 — read that
note and wrote `[joint] Join 'Base' and 'Lid' with revolute joint`, base
first, with nothing grounded. It did exactly what it was told.

Found by reading `planner_view()` rather than by running anything: both
statements render from the same module and neither test compared them. The
existing checks pinned the note's BORE claims ("twice its bore", "0.35 per
side") and the template's SIGN, and nothing pinned the one fact they now
disagreed about.

### The ground truth, measured a second way

`fusion_selftest.py`'s guard drives the joint and scores the lid's bounding
box `maxPoint.z`. That is one method, and #183 records its first cut reading a
0.0 box as "did not rise". So this was re-measured independently, on Fusion
2705.1.15, scoring **the volume the lid and base actually SHARE** — temporary
B-Rep booleans, because "swings into its own box" is an interference claim and
interference is what to measure. All four sides, both orders, nothing
grounded:

| edge | `hinge_opens_positive` | lid named first | base named first |
|---|---|---|---|
| min_y | positive | **positive** ✓ | negative ✗ |
| max_y | negative | **negative** ✓ | positive ✗ |
| min_x | negative | **negative** ✓ | positive ✗ |
| max_x | positive | **positive** ✓ | negative ✗ |

Opening reads **0.0 mm³ shared**; the wrong sign buries **3202–3914 mm³** of
lid inside the base with its underside below the base's own floor (z −6.4 at
45°, −15.7 at 60°, against a floor at −0.01). **Lid-first agrees 4 of 4,
base-first inverts 4 of 4** — #183's claim, confirmed by a method that shares
none of its arithmetic.

### Both of PR #180's verdicts were read off that sign without its precondition

The table in **The builder sends `0..110` out of habit** calls one run right
and the other wrong. Both were read from the template's printed sign, and
neither joint was ever driven. Re-read against the measurement above:

| run | side | order | grounded | its limit | that table | actually |
|---|---|---|---|---|---|---|
| `20260916_205543` | max_y | BASE-first | nothing | 0..110 | **wrong** | **right** |
| `20260916_220103` | min_y | BASE-first | builder grounded `BasePart` | 0..110 | right | right |

`20260916_205543` is the run `_joint_limit_sign_findings` was built on and the
only thing it ever fired on — **twice, and both findings were the exact
inverse of the truth.** Its step 34 printed the pre-#183 line *"THE LID OPENS
at NEGATIVE angles (joint base first, lid second)"*, its steps 35/36 filed
both parts with no `GROUNDED` line, and its step 37 jointed `'BaseComp'` to
`'LidComp'`. Base-first on max_y opens POSITIVE, so its 0..110 was correct and
the check's *"Bound it -110 to 0 degrees instead"* would have buried the lid.

**The check would have introduced the defect it describes.**

### And the gate cannot decide it for a base-first plan at all

The obvious repair is to read the `[joint]` step's order and invert. That was
written, and `20260916_220103` killed it. Its plan says only *"Turn 'Base'
into a component named 'BasePart'"* — and its **step 31 printed `'BasePart' is
GROUNDED`**. The builder grounded it; the plan never said so. `joint` swaps
its two geometries when the part named first is grounded, so the mover swings
back to the lid and that plan's 0..110 is right for a reason nothing in its
text states.

So the mover is a function of the part order AND the grounded state, and
**grounding is routinely a BUILD-time decision**. A gate reading plan text
cannot tell a base-first-and-grounded plan from a base-first-and-floating one,
and those two want opposite limits.

`_joint_limit_sign_findings` therefore speaks in **one configuration only —
the LID named first**, which is what this system now prescribes and what
`hinge` prints. Five things are load-bearing, and all 7 mutations of them fail
`tests/test_design_checks.py`:

- **The order is read from the plan's OWN names, never from a vocabulary.**
  `hinge` takes its bodies base-then-lid, so the joint's first component is
  tied to whichever of those two the hinge step named, by shared prefix. A tie
  to both or to neither is silence.
- **`_MIN_PART_PREFIX` is 3**, because the domain's own word is `Lid` and
  nothing shorter separates it from `Base`/`Box`. Safe at three here and
  nowhere else in that file: this is a two-way test between the plan's own two
  names rather than a search over a vocabulary. At one, `Cap` ties to `Cover`
  on a single letter and the check rules on a plan naming neither part.
- **A plan that grounds ANYTHING is silent**, per `20260916_220103`.
- **Two `[joint]` steps are two orders**, the rule two hinges already follow.
  The case that proves it states base-first THEN lid-first: with the lid-first
  joint written first it passes whatever the guard does, and that version was
  written first and the mutation walked straight through it.
- **An unreadable order is not a licence to assume the good one.** 19 of the
  23 readable `[joint]` steps in the logged record name the BASE first, so
  assuming lid-first assumes the rarer case and hands back inverted advice.

Replayed over all 150 logged plans (53 marking a `[hinge]`): **0 findings**,
against 2 before — and the 2 were the inverted pair above. The check is
narrower than it was and it is now correct rather than lucky.

### The two runs

Same brief and answer as every prior round (*"Design a small hinged box with a
lid that opens."*, 80 × 60 × 45), same configuration
(`nvidia/nemotron-3-super-120b-a12b` +no_think, vision
`nemotron-3-nano-omni-30b-a3b-reasoning`), Fusion 2705.1.15.

- **`20260918_192916`** — `reached: design gate`, `ended: failed
  (PipelineError)`. Its plan was fully marked 13/13 and named the **base
  first**, which is the live confirmation of the defect above. It then died
  when `designReviewAgent` returned an invalid tool and, on the repair pass, a
  `verdict` missing `pass`. That is the model failing the output contract
  twice, not a gateway fault: no 503, no timeout, and the gate's own calls
  averaged 163.6 s. 10 calls, 199,148 tokens, 891 s.
- **`20260919_040104`** — run with the corrected note. `ended: completed`,
  `reached: finished`, plan marked 10/10, 2 bodies in PLA, 28 calls, 619,518
  tokens, 1816 s. **And it never built a hinge.** Three gate rejections, fell
  through at the revision cap; its planner never wrote a `[joint]` step in any
  of the three plans (plan 1 invented `[finger_notch]`; plans 2 and 3 state a
  `[joint_limit]` with no `[joint]` to limit), so it does not answer the order
  question either. Its `[hinge]` was refused by the action's own guard —
  *"'Lid' does not stand ON 'OuterBox': the base's top is at z=45.0 and the lid
  spans z 43.0..45.0"* — the plan having built the lid overlapping the base
  rather than on it. The builder then hand-wrote replacements and was stopped
  twice by the preflight's 10x guard (`Point3D.create` handed millimetres from
  a `.value * 10`), which is `_millimetres_into_raw_sink` earning its place
  live. Geometry stalled at 10 steps / 9 scripts / 5 failures; the materials
  phase stalled on the no-progress guard, because applying a material adds
  no timeline entry (since fixed: **The materials phase is not a stall**). `analysisAgent` read the
  result correctly: *"the hinge mechanism is missing, and the lid is solid and
  sealed, so it cannot be opened or closed."* Its brief was reworded by the
  orchestrator to *"Design a small hinged box featuring a lid that attaches via
  hinges and can be opened and closed."*, so compare it on that rather than on
  what was typed.

**NEITHER RUN DROVE A HINGE, and that is the honest limit of this round.** The
sign is now measured 4 of 4 both ways and the arithmetic agrees with it, but
no pipeline run has yet built a hinge, jointed it and had the result driven.
The question #183 left open — *does a real planner follow "name the lid
first"* — is still open: run 1 predates the fix and run 2 wrote no joint.

### The A/B, and what it does and does not show

The open question — *does a real planner follow "name the lid first"* — does
not need a 40-minute run. The technique this file already records for the
`requirementsAgent` hinge change works here: call the REAL
`designPlannerAgent` prompt on the same brief and spec, once with the old note
and once with the new, and read which part the `[joint]` step names. The only
difference between the arms is `hinge`'s `planner_note`, swapped by exact
string replacement in the instructions the agent actually receives
(`_evidence_20260919_hinge/note_ab_sampler.py`).

| arm | readable | wrote a `[joint]` | order |
|---|---|---|---|
| OLD note ("base first") | 3 | 3 | **all BASE-first** |
| NEW note, 420 chars | 3 | 0 | — |
| NEW note, 321 chars | 3 | 1 | **LID-first** |

The one plan that wrote a joint under the corrected note named `'LidPart'
(first)` and `'BoxPart' (second)`, annotating the order itself. **That is one
sample.** It points the right way and settles nothing on its own, which is the
same bar `MIN_RUNS_PER_CONFIG` sets everywhere else here.

**A HYPOTHESIS WAS FORMED FROM THESE SAMPLES AND IS NOT SUPPORTED, and it is
recorded because it was nearly acted on.** The first corrected note ran 420
characters against the original's 221, and all three of its readable samples
dropped the `[joint]` step — as did all three of `20260919_040104`'s plans,
which ran with it. Six observations in a row reads like a cause, and the
obvious reading was that the extra text pushed the step out. Then the baseline
was measured: **20 of the 53 hinge plans in the logged record wrote no
`[joint]` step at all, 38%, every one of them under the OLD note.** At n=3,
three omissions against a 38% base rate is a 5% draw and two is unremarkable.
The omission is a standing planner behaviour that long predates this change,
and nothing here shows the note made it worse.

The note was shortened to 321 characters anyway, for the reason that always
applies rather than the one that turned out to be wrong: it goes to the
planner on every run and this file spends a section on prompt growth being one
of two measured causes of runs failing to finish. Do not read the shortening
as a fix for an omission problem — there is no evidence of one.

**The unparsed rate is the other thing to carry forward.** Two of five samples
in the short arm and one of four in each of the others came back as a
`PipelineError` — the same output-contract failure that killed
`20260918_192916` at the design gate, on the planner rather than the reviewer.
A third of this experiment's calls produced nothing usable, which is worth
knowing before anyone sizes a future one.

### The 90-second timeout of 20260918_094710 was the add-in being stopped

That run is recorded as dying on a bridge timeout at step 40, on an ordinary
parameter-rewrite script, and the cause was left as "not this project's bug".
The add-in's own log settles it. Its last lines around that run are:

    10:26:15 stopped
    10:26:47 started — watching .../athena-fusion-local-setup-467ea8/...
    10:27:10 get_state: returned 0 bodies, 0 sketches
    10:27:17 stopped

and then **nothing until 11:10**. Step 39's response landed at 10:27:10 and
step 40's `bridge_error` at 10:36:56, so the script went out around 10:35 —
eight minutes after the add-in was stopped, and it was never picked up (no
`execute_script` line for it anywhere). Not a slow script, not App Nap, not a
dialog, not the gateway: **somebody stopped the add-in under a live run**,
which is the installer hazard this file already warns about, seen from the
other side. The `get_state` returning 0 bodies in the same window is the same
event — the document had been reset too.

Worth keeping as a diagnosis rather than a fix: the bridge cannot tell "nobody
is listening" from "Fusion is busy", and the add-in log is what separates
them. Check it before attributing a timeout to anything else.

### A bridge timeout now says which fault it was — `fusion_ack.json`

8 of the 20 logged runs that ended `failed (PipelineError)` ended on `Timed
out after 90s`, and the message could not say which of those two faults it
was. The add-in now writes a receipt, `fusion_ack.json` (request id, stage,
pickup time, pid, the `PROJECT_ROOT` it watches), atomically — when the watcher
thread picks a request up (`picked_up`), and again when Fusion's main thread
starts it (`started`), both BEFORE the request is handed on, so a Fusion that
freezes the instant it gets one still leaves a receipt. `_wait_for_response`
reads it only on a timeout: a receipt for another request means the add-in
never saw this one (stopped, or watching another checkout — and the installed
copy's `project_path.txt` is named when it points elsewhere); `picked_up`
means the main thread is held; `started` means Fusion is running it. **No
receipt at all gives today's message unchanged**, because an add-in too old to
write one must read as "cannot tell", never as "not picked up".
`RESPONSE_TIMEOUT_SECONDS` stays 90. `tests/test_bridge_ack.py` exec's the
watcher, the handler and `write_ack` out of the add-in source and drives all
the messages; 13 of 13 mutations fail it. **It has NOT been executed live**:
the receipt exists only once the add-in is reinstalled from the checkout it
should watch and Stop/Run in Fusion — until then every timeout keeps the old
message.


## Parts that drive each other: gear trains and motion links — 2026-09-23

Every joint before this related one part to the ground: a lid to its box, a
block to its rail. A mechanism whose parts depend on EACH OTHER — two meshing
gears, a rack and pinion — is several joints that are not independent, and
Fusion states that as a **motion link**. Nothing in the system could make one,
and nothing could make a tooth either.

Two parts hinged together and two parts merely touching are the same bodies;
two gears whose joints are linked and two gears spinning independently with
their teeth passing through each other are ALSO the same bodies, parts and
joints. So, like the joints before them, the links are the one statement of the
mechanism no measurement recovers — and the geometry that makes them work (the
centre distance, the tooth phase, the ratio and its direction) is exactly the
arithmetic a plan gets wrong and every measured check passes.

### Three actions, one of them changed

- **`spur_gear`** — an involute gear from module, tooth count and thickness.
  The outline (`GEAR_OUTLINE_FN`) is the textbook profile drawn as straight
  chords, so its area is exact by the shoelace formula and the built body's
  volume is ASSERTED (to 0.2%), the identity `extrude_outline` rests on. A gear
  built with `mesh_with` + `mesh_angle_deg` is placed at exactly m(z1+z2)/2 and
  turned so its teeth fall in the partner's gaps (`GEAR_PHASE_FN`), and the
  pair's shared volume is measured with a temporary B-rep boolean — the action
  REFUSES a mesh whose teeth overlap. A gear placed BY HAND is checked against
  every gear already built: at exactly the meshing distance it is phased to
  mesh automatically; closer than the tips reach is refused as a collision.
  `axle_into` stands a clearance-fit axle (0.35 per side under the bore) on the
  frame and fuses it there; the frame's surface under the gear is found by a
  containment search down the gear's axis, because once one gear has stood its
  axle the frame's bounding box top IS that axle's tip, and every later gear
  was refused (measured live). Every gear stamps its numbers onto its body as
  ATTRIBUTES, and every later step reads them back rather than re-deriving them.
- **`motion_link`** — ties two joints at a ratio. Between two `spur_gear` gears
  the values are derived from the tooth counts (360 : 360·z1/z2), the link
  refuses two gears whose centres do not mesh, and it DRIVES the pair through
  0.25, 0.5, 0.75 and 1.3 tooth pitches in each direction to find the one in
  which the teeth do not collide — because the sign of a joint's positive
  rotation depends on which part it names first, "external gears counter-
  rotate" does not decide `isReversed` on its own. Explicit values (deg for a
  revolute, mm for a slider) cover a rack and pinion.
- **`joint` gained `at_gear`**: the joint sits at the named gear's centre on
  its underside, about z, read off the gear. The origin slots became optional
  (one or the other is required).

### What only Fusion could say, and said

- **A proxy body carries no attributes.** A body filed into a part is reached
  through its occurrence as a proxy, and the proxy reported 0 attributes where
  its native body held all nine. `_gear_of` reads the native body and moves its
  centre by the occurrence's translation.
- **The collision check is evidence only because it has been seen to fire.**
  With one link's direction flipped, the reversed pair shares **100.58 mm³** at
  a quarter pitch — and **0** at a half pitch, because turning both gears half
  a pitch the wrong way lines a tooth up with a gap again. So every direction
  probe includes a quarter pitch, and the self-test judges the flip there.
- **Driving the first joint propagates through BOTH links.** Rotating J1 to
  4.5 … 200° read J2 at exactly −2/3 and J3 at exactly +4/3 (the idler reverses
  once each way), with zero overlap between any pair of gears and between each
  gear and its axle at every angle.

`fusion_selftest.py` carries both halves: the *gear train* catalog group
declares 0 loose bodies, 4 parts, 3 joints, 4 filed bodies and — a fifth count,
`LINKS`, printed by every group — 2 motion links; and **A gear train turns
together** drives it and requires the flipped link to collide.
`tests/test_selftest.py` proves the reporter with `gearslip` (a link carrying
the wrong ratio) and `gearblind` (an overlap check that never sees a collision).
**Executed on Fusion 2705.1.15, 2026-09-23: 364 PASS, and the only 2 failures
are `pattern_rectangular`'s known 6-for-a-2×1.**

The gear geometry is also executed WITHOUT Fusion in `test_actions`: every
outline from 10 to 80 teeth is one simple loop reaching exactly its tip and
root radii, and an independent point-in-polygon test shows four gear pairs
meshing clear through a turn — and colliding half a tooth out of phase or
turned the same way, which is what makes the passes mean something.

### The state export carries the links

`_motion_link_info` exports each link's joints, values, direction and
suppression; `format_state_for_prompt` prints them, and says outright when a
design has several moving joints and no link. `test_contracts` now DERIVES the
list of `_*_info` serialisers from the add-in, so the fifth collection could
not have been added unswept.

### What the first live runs found

**`20260923_135157`** — *"Design a gear train of three meshing spur gears on a
base plate, so that turning the first gear turns the other two."* The spec
listed the three gears as features (the new requirements rule worked), named
the object "Base plate for three meshing spur gears", and the planner built
each gear as a revolved CYLINDER joined into the plate. The reviewer approved
it and every check passed: `_mechanism_findings` went quiet on "clearance" in
"clearance hole", its wide silencer doing what it was built for. Fixed by
`_gear_feature_findings` — BLOCKING, a count of the spec's gear features
against the plan's `[spur_gear]` markers — plus the part line naming the WHOLE
object, a planner rule that a `gear` feature is a `[spur_gear]` step and its
own part, and `_step_strings`: that planner emitted its steps as
`{"text", "tool"}` objects (1 of 127 logged plans ever has), which left every
marker-based gate check reading nothing.

Four latent defects the runs would have met were fixed before they did:
`_pivot_findings` would have reported every gear train as "a lid printing
loose" (`spur_gear` builds the pivot); `_body_count_findings` would have
BLOCKED the loose gears mid-build (`\bcomponent` cannot see `make_component`
— the underscore is a word character); a signature's "Ten mm" was a size
refused for having none; and `joint`'s origin could not come from a gear.

**`20260923_140617`** — the same brief, and the first time the LLM pipeline
built a working moving mechanism. The plan now used `[spur_gear]`, `[joint]`
and `[motion_link]` (20, 40 and 20 teeth, module 2), but stated every centre
itself and named no `mesh_with`; the reviewer objected to the missing phase on
the third and last round, too late. The BUILDER added `mesh_with` on its own,
and build attempt 1 ended `done` with three gears on fused axles, four parts,
three revolute joints and two motion links, each link's own drive check
passing at 0.000 mm³ of tooth overlap. Fixed so it no longer rests on the
builder's initiative: the gate BLOCKS a linked gear placed without
`mesh_with`, and `spur_gear` checks a hand-placed gear against every gear
already built, root or filed.

Then the inspector reported "the motion links are missing" and "the gear
bodies were never created", about a state listing all of them, and the critic
asked for all three gears again. The rebuild tried to tear the frame down,
unfiled it — and **unfiling a part silently deleted every joint and link that
named it**. Three fixes: both reviewers now get `_mechanism_block`, the parts,
joints and links as measured, ahead of the state and silent when a design has
no joint; `unfile_component` reports the joints and links it takes down;
`spur_gear` refuses a name already filed in a part rather than building a
second gear through the first. The state text also stopped misleading: a
joint's point-only sketch no longer reads as "loops closed but enclosing
nothing", an assembly with nothing grounded says so, and link values print
in degrees. The run was stopped during the rebuild.

**`20260923_155029`** — the gate's reviewer asked for "a hole in the base plate
for each gear axle", then for the axle to be joined to the plate as a press
fit. The plan drilled three holes; `axle_into` then found no plate under the
gear's centre and said the centre was "not over" the plate (it was — over a
hole); and the builder, following the carried-forward review note, COMBINED
Gear1 INTO the plate. A gear fused to its frame cannot turn and nothing saw it:
the plate's volume simply grew. Four fixes: `combine` refuses to join a gear
into anything but another gear; `_consumed_gear_findings` BLOCKS a state in
which a gear's sketch (`<name> gear outline`) exists and no body of that name
does; the gate BLOCKS a `[hole]` drilled for an axle under gears that build
their own; and the `axle_into` message tells a drilled hole from a centre off
the frame. The knowledge and the action's note now say plainly that the axle is
fused INTO the frame and runs CLEAR through the gear, and is the whole bearing.

### A moving part never touches what it moves over

Reported from the render of `20260923_140617`: the top of the plate touched
the bottom of the gears. Its plan stood them at `base_z = base_thickness` — the
natural reading of "on the plate" — and `axle_into` looked for material only
under the gear's CENTRE, where the plan happened to have pocketed a Ø6 recess,
so a gear lying flush on the plate built cleanly.

`spur_gear` now keeps `running_clearance_mm` (0.5, the free-running fit
rounded up) to its `axle_into` frame. The frame's highest point anywhere under
the gear is found by intersecting the frame with a cylinder the size of the tip
circle, so a boss or a raised pad under the teeth counts as well as the plate's
top. A gear stated less than the clearance above it is LIFTED — by up to 3 mm,
which is the plan meaning "on the plate" — and says so; anything deeper is a
gear buried in its frame and is refused with the height to use. The gap is then
PROVED rather than assumed: a copy of the built gear moved down by the
clearance must intersect nothing. Measured live on 2705.1.15 with gears stated
flush on a 4 mm plate: both lifted to z 4.50, and Fusion's own
`measureMinimumDistance` from each gear to its frame reads 0.35 mm — the
axle's radial fit, the tightest gap anywhere — where it read 0 before.
`fusion_selftest.py`'s gear train now states its gears flush on purpose and
requires that distance to be at least 0.3.

### `gear_train`: the whole mechanism in one step, because composition kept failing

Three live runs composed a train from `spur_gear`, `make_component`, `joint`
and `motion_link`, and each got a DIFFERENT piece wrong: centres stated by
hand with no phase, fillets after filing, a plate narrower than its gears,
axle holes drilled where the axles had to stand, a gear placed off the plate's
edge. That is `hinge`'s argument met again — the arithmetic is spread over a
dozen steps — and the answer is the same: one step.

`gear_train` is the catalog's first MACRO. An `Action` may carry `expand`, a
function from its slot values to a list of `(action_id, args)`; `render()`
validates the macro's own slots as usual, then renders each piece through its
OWN template and joins them into ONE script. Two properties fall out of that
and both matter. Every piece keeps the outcome guards it was proved with — the
volume identity, the collision measurement, the clearance proof, the drive
check — so the macro adds no unverified Fusion code at all. And the whole train
is ONE bridge request, so the add-in rolls the lot back if any piece raises:
a half-built train cannot be left behind.

The expansion derives what the plans kept getting wrong: each centre from the
one before at m(z1+z2)/2 along `angles_deg`, a plate sized to the union of every
tip circle plus max(5, 2m), the gears' height from the plate's top (each then
lifts itself to its running clearance), a grounded plate, one `<gear> axle`
joint per gear and one `<a>-<b> mesh` link per pair. A train whose angles fold
it back so two non-meshing gears would collide is refused before Fusion is
touched. The gate treats a `[gear_train]` step as having built the spec's gears
and needing no joint or link steps of its own; `_moves_no_material` excludes
macros, since an empty template is not an empty build.

Measured live on 2705.1.15: one request, 18.6 s, and the self-test now drives
BOTH the composed train and the macro — exact ratios to 200°, zero tooth
overlap, every gear clear of the plate by Fusion's own minimum distance, and
the reversed link colliding in each.

### The spec is checked against the brief — 20260923_182347

The brief asked for "three meshing spur gears on a base plate".
`requirementsAgent` listed **four** gear features and a **148 x 12 mm** plate
under gears up to 63 mm across; its own assumption reads "width 12 mm to
accommodate gear face plus 2 mm clearance", so it took the gears' face width
for the plate's width. Everything downstream then enforced that spec. The
planner noticed, paused twice, and was told "three gears" twice. The gate's
`_gear_feature_findings` still BLOCKED it for building three. The reviewer
told it to shrink its correctly sized 73 mm plate to 12 mm. The last plan built
four gears on a 12 mm strip.

Every check here judges a plan against the spec, and nothing judged the spec.
`design_checks.spec_findings` is that check. It makes two claims, both
arithmetic on the spec's own numbers:

- **A gear count the user's words contradict.** `brief_gear_count` reads "three
  meshing spur gears" or "3 gears". A tooth count ("a 20 teeth gear") is not a
  gear count, and a brief stating two different counts states none.
- **A frame narrower than its biggest gear's tip circle**, m(z + 2). That is
  true whatever the layout. A line of gears longer than its plate depends on a
  layout the spec does not state, so it is not claimed.

`stage_requirements` hands a failing spec back **once**
(`MAX_SPEC_REVISIONS` is 1) with the findings in the prompt, so fixing it costs
one call rather than a gate round per stage it misleads. A second miss goes on
to the gate. Separately, the gate's own gear count now takes the **user's**
number over the spec's list, the rule `_dims_pinned` follows for a size.

Replayed over all 72 logged specs, it fires on 3 runs and on nothing else.
All three are gear runs whose plate was narrower than its gears (30 mm under
84 mm in `140617`, 20 mm in `155029`, 12 mm here). Five mutations fail
`test_actions`. One was MISSED first: the `gears` exclusion in the count
regex, until a case with no "and" between two counts was written.

### Runs 8 and 9: a working train, then a rebuild that took it apart — 20260923_185027, 20260923_190310

Same brief, same configuration, materials skipped as irrelevant to a gear test.
Run 9's FIRST build is the first LLM-built gear train that does everything the
goal asks for. Three gears stood 0.5 mm clear of the plate, filed as 4 parts
with 3 revolute joints and 2 motion links, and both links' drive checks passed
at 0.000 mm³ of tooth overlap. The critique then asked for a rebuild, and the
rebuild took the working mechanism apart and never put it back together.
Each defect below was found in that sequence and fixed at its source.

**The spec is widened when a respec still gets the plate wrong.** Run 8's
respec came back with the plate still narrower than its gears.
`design_checks.widen_frame` raises the plate's narrowest side to the largest
tip circle plus max(5, 2m), and writes the change into `assumptions` in its
own words. It never overrides a size the user stated: a brief carrying a
measurement is left alone.

**A train composed by hand on one plate is BLOCKED toward `[gear_train]`.**
All 15 composed gear plans on record got a different piece wrong. So did run
8's, which laid out meshing `[spur_gear]` steps axled into one plate. The same
footing `hinge` stands on: one step builds what composition keeps failing. A
fillet or chamfer after `[gear_train]` is blocked with "delete it". The macro
filed every body it would act on, and the plate comes rounded.

**"Never reached" was a false claim about a finished build.** Steps that are
not labelled BELOW the highest step the build claimed were built under another
step's label. They are now `unlabelled`, and the block says to judge them by
the state. The old wording became the inspector's claim that the build
"stopped after script 13", about a finished gear train.

**`delete_bodies` uses a Remove feature in a parametric design, never
`deleteMe()`.** The rebuild unfiled all four parts and deleted them, and the
delete reported "the root went from 4 to 3". `deleteMe()` deletes the FEATURE
that made the body, and every later feature that joined into it recomputes
without it. Measured live on 2705.1.15, on a plate with two gears whose axles
were fused into it: deleting the plate turned the two axles into loose bodies
named `Body4` and `Body5`, **in either delete order**. The add-in's rollback
cannot restore a deleted feature either: after the failed script the document
still held `Body4`/`Body5`, and run 9's next step hand-deleted `Body10`–`Body12`
for the same reason. `root.features.removeFeatures.add(body)` takes the body out
of the result and leaves the history, and every name, as it was. It is also a
timeline item, so a failed delete rolls back cleanly. A direct design has no
history and still uses `deleteMe()`. Verified live: the train built, all four
parts unfiled, deleted 4 → 0, and rebuilt under the same names with 4 parts
and 3 joints. The template now also compares the survivors' NAMES before and
after, because a recompute can leave the count right and every name wrong.

**A joint that will not turn was reported as a link that does not carry the
motion.** In run 9's rebuilt document, `Joint_Gear1_BasePlate` ignores being
driven. Set to 0.3 rad it reads back 0.0, with or without a link, while the
other two joints and every other gear document on the machine drive normally.
The joint's limits, lock, suppression, health, rigid groups, snapshots and
the part's grounding all read the same as in a working document. So
`motion_link` said *"driving J1 by 0.1745 moved J2 by 0.0000 — the link does
not carry the motion"*, and the builder resent the link four times. The drive
check now reads the DRIVEN joint back first. A joint that did not move is
reported as stuck, with the advice that resending the link cannot help.

### The whole base moved with the gears: nothing was grounded

Reported from the screen: in some runs, turning the gears moved the whole
base. Every open gear document on the machine was read back for grounding,
and the split is clean. The trains built by `[gear_train]`, the self-test and
run 9 ground their frame, and they behave. Run `20260923_140617`, the first
working LLM-built train, filed its plate with `grounded` left at
`make_component`'s default of no. So did four experiment documents. In those
nothing held the plate, and dragging a gear in Fusion carries every part
jointed to it, the plate included.

**Driving a joint through the API does not show this**, which is why every
drive check passed on those trains. Measured on 2705.1.15, with the plate
ungrounded and named first or second in the joint: setting `rotationValue`
turned only the gears. The drag is what the solver resolves differently, and
the only fix is for the assembly to have a fixed part.

`joint` now grounds the frame itself when nothing in the design is grounded
and exactly one of its two parts holds a `[spur_gear]` gear. Three things
about how it does that matter:

- **The frame is found by what the parts hold, not by `at_gear`.** Run
  `140617` gave its axle joints explicit origins, so keying on `at_gear`
  would have missed the very run that prompted this.
- **It says so**: `'Plate' is now GROUNDED`. The printed mover still names the
  gear. A frame named first is swapped second, as a grounded first part always
  was.
- **Any other joint is only warned about** (`NOTHING IS GROUNDED`). Which of a
  hinge's two parts is the base is the plan's call, and grounding the wrong
  one would move the box instead of the lid. A design whose grounding cannot be
  read is left alone.

Verified live in both joint orders: the plate grounded on the first joint and
stayed put, and the gears turned at the linked ratio. Three mutations fail
`test_actions`.

**And the other route to the same defect was Fusion pinning the first part.**
Fusion marks the FIRST occurrence made in a design `isGroundToParent`,
which fixes it to the root. Measured across every open document on 2705.1.15:
the first part made read True and every later part False. `[gear_train]` and
the self-test file the frame first, so the pinned part was the frame and
nothing showed. Run 9 filed Gear1 before its plate. Gear1 was pinned, so its
revolute joint read 0.0 whatever it was driven to. That is the "stuck joint"
above, reproduced in 12 steps. Clearing the flag made the joint turn (0.3002).
The `exp_link` trains filed Gear1 first AND left the plate ungrounded. There
the pinned gear cannot move at all, so the only way to satisfy a drag on it is
to swing the whole base round it.

Two changes, both verified live:

- **`make_component` frees a part it is not asked to ground.** It clears the
  first-part pin, reads it back, and says so. A pin that will not clear is
  raised rather than left to lock a joint later.
- **`joint` frees a pinned GEAR** that was filed before this change, and only
  a gear. A pinned hinge base is the plan's call, and freeing it would set it
  floating.

The same file, unfile and re-file sequence that stuck run 9's Gear1 now drives
both joints. `fusion_selftest.py`'s gear-train drive now builds the train
three ways: composed, `[gear_train]`, and **gears filed first with the frame
ungrounded**. It requires the frame to be grounded and no gear pinned, as well
as the ratio, the clearance and the collision. All 15 checks pass live.
`test_selftest`'s `gearfloat` flavour proves the check FAILS on the defect.
Nine mutations of the two changes fail `test_actions`.

### Double gears, and a compound train that climbs a level per double — 2026-09-24

Asked for "a chain of connected vertical double gears in a two-wide line".
Before this, every gear was one flat disc on one axle and a body carried one
gear's numbers. A double gear, two tooth counts fixed on one axle, was not
expressible.

- **A body carries one stamp group per LEVEL**: `athena_gear`, then
  `athena_gear_2`, and so on. `_gear_levels` reads them all, `_gear_of` stays
  the first level, and `_gear_level_at` picks the level at a given height.
  `spur_gear`'s `mesh_with` meshes the partner's level at its own height, and
  its placement check walks every level.
- **`stack_gear`** adds a level above or below an existing gear, never
  through it:
  - The new level is centred on the same axle, and its bore is READ off the
    gear by containment rather than restated.
  - A hub joins the levels. It is a tube inside both roots, reaching 0.5 mm
    into each level so the join fuses rather than meeting on a face.
  - The volume gained is asserted exactly (level area × thickness plus the
    hub's ring over the gap), and the axle is carried up through the level.
  - The sketches are named `level N outline`, never `gear outline`, which
    would read to `_consumed_gear_findings` as a gear that was joined away.
- **`motion_link`** ties the level pair that shares a height at m(z1+z2)/2.
  None is "do not mesh". Two such pairs are refused as locked.
- **`gear_train` takes `lower/upper` teeth** (`15, 40/15, 40/15, 40`). **A
  compound train STEPS UP**: a double is driven through its lower gear and
  drives the next shaft one level higher, and a single gear stays on its
  level. The two-level alternation came first and was refused by its own
  check: with 40/15 doubles, each pair's other gears sit 55 mm apart with tips
  reaching 59. They would mesh a second time and lock the train. Stepping
  gives neighbours exactly one shared level, and `angles_deg` 60,-60,60 lays
  the chain in a two-wide zig-zag. Before Fusion is touched, the layout is
  refused for any two same-level gears that are not a meshing pair and whose
  tips would meet, and for any gear that reaches another shaft's axle.

Verified live on 2705.1.15. `15, 40/15, 40/15, 40/15, 40` zig-zagged 60/-60
built in one request: 5 parts, 5 joints, 4 links. Every link passed its own
drive check at 0.000 mm³. Driving the first gear to 200° turned every shaft
at exactly the compound ratio (error 0.000000°), and no two parts, frame
included, touched at any of 7 angles. The self-test gains a single double
gear (2 bodies) and a double train (5 parts, 4 joints, 3 links); both pass
live.

The reviewer-view budget went to 29,000 and the marked-builder saving bound
to 0.82 (with an absolute floor of 18,000), each with its reason beside it:
the catalog grew, the savings did not shrink. The self-test's fake matched
groups by action ids alone, and two single-step `gear_train` groups share
them, so it now matches by script too.

**Not done: gears standing on edge.** Every gear still turns about Z.

### Gears are part of a design, not the whole of it — `assemble no` and `assemble_gears`

Reported as a direction rather than a bug: the gear and movement tools must
integrate into full designs. They did not. `gear_train` built the gears AND
filed every gear and the frame as parts, jointed and linked, in one step.
Filing is a one-way door for every action that edits a body. So once the train
existed, nothing could:

- join a crank or a pointer into a gear;
- hinge a lid to the housing the train stood in;
- add anything to the parts it had filed.

The mechanism had to be the last thing built, and a product with a mechanism
in it was not expressible.

**Building and assembling are now separate steps.** `gear_train assemble no`
builds the train and files nothing. The plan then edits the gears and the
frame like any other bodies:

- anything that turns WITH a gear is `[combine]`-joined into it, and the gear
  keeps its name and its stamps;
- the housing takes a `[hinge]`.

**`assemble_gears`** is the one step at the end. It files the frame (grounded,
with any `fixed_bodies`) and every gear, and joints each gear at its own axle.
Then it links **whichever pairs mesh, decided in Fusion** from the gears'
stamps (a level of one at the other's height at m(z1+z2)/2), because the
gears may have come from `[spur_gear]`/`[stack_gear]` steps the plan
describes only in prose. Four things are load-bearing:

- **The check runs first, while every gear is still loose.** It refuses a
  body that is not a stamped gear, and a gear that meshes with none of the
  others (nothing would drive it).
- **Each link piece runs only for a pair the check found.** `render()` gained
  `__if__` on a macro piece: the piece is indented under a condition
  computed in Fusion, so a pair that does not mesh is skipped, not refused.
- **It reads back what it made**: a part and a joint per gear, the frame
  grounded, and a link for every meshing pair. Anything missing raises.
- **The assembly steps are shared with `gear_train`** (`_assembly_steps`),
  so the two cannot drift.

The gate follows: `_gear_train_findings` is silent when `assemble_gears` is in
the plan, and `_filing_order_findings` treats `gear_train ... assemble no` as
filing nothing and `assemble_gears` as the filing step.

**Verified live on 2705.1.15, as a full product**:
- a housing shelled open at the top;
- `20, 40/15, 40` on its floor, built with `assemble no`;
- a crank joined into Gear1, and a lid hinged on the back edge;
- `assemble_gears`, which found `Gear1-Gear2` and `Gear2-Gear3`, skipped
  Gear1–Gear3, and linked both;
- then the lid filed and jointed lid-first.

Driving Gear1 to 250° turned the others at exactly the compound ratio, and no
two of the housing, the gears (crank included), the lid and the hinge pin
touched at any angle. The lid rose to 133 mm at −60°, the side `[hinge]`
predicts for `max_y`. It is a self-test group now: 1 loose body, 4 parts, 3
joints, 2 links, 5 filed bodies.

**And the spec check had become a limit of its own.** `spec_findings` read
"six double gears" as six and bounced a spec listing twelve gear levels.
`requirementsAgent` answered with six plain 20-tooth gears, and the doubles
were gone (`20260924_132329`). When the user's words say
double/compound/stacked/cluster, a count of N or 2N now agrees with them.
`requirementsAgent` is told a double gear is ONE feature,
`{"type": "double gear", "teeth": [40, 15]}`, and that gears sit beside the
housing, lid and crank as features of a larger design.


## The inspector read a hinged box as a mug with no base — 20261002_071405, 20261002_095255

Two finished hinged-box runs were failed by `analysisAgent` for things that
were not wrong. The lid and the pin read `base 0 mm2`, so the box "has no flat
base"; the knuckles raise the height, so it "lies on its side"; the
Coffee-mug H/D band was applied to a box; and three extra fillet attempts that
failed and rolled back were read as "the fillets failed" on a part whose plan
fillets had all built.

Each reading is the reviewer reasoning from a number with no context. The fixes
give it that context in its own prompt:

- **`_mechanism_block` says WHAT STANDS.** When some body stands (footprint
  ≥ 1 mm²) and another reads none, the block names the body that stands on its
  base and says the others ride on it. This is ahead of CURRENT FUSION STATE,
  for both reviewers, with or without joints.
- **An assembly of two or more parts says so,** and says one object's family
  proportion band does not apply to it.
- **A finished build's failed scripts are described as ROLLED BACK.**
  `_build_outcome_block` used to be silent, or worse, on a `done` build that
  carried recurring errors. Now it says the build finished, that each failed
  script left nothing behind, and to judge the part by the state.

**The state text is deliberately unchanged.** `format_state_for_prompt` still
prints NO FLAT BASE for an ungrounded lid: a cone beside a mug must stay
flagged, and `test_design_gate` and `test_defect_evidence` pin that. The
correction lives only where the reviewer reads it. A first version put it in
the state formatter and broke both.

**Not confirmed by a live run.** The prompts are asserted in `test_actions` and
`test_pipeline_flow`, and every change fails a test when reverted. Whether the
inspector now passes a correct hinged box needs a run on the Mac.



> **2026-10-23:** the default `NVIDIA_MODEL` changed from `nvidia/nemotron-3-super-120b-a12b` to `nvidia/nemotron-3.5-super-vl-120b-a12b`; the old id began returning 404 `Not found for account` on the project's key. Figures above describe runs on the old id.
