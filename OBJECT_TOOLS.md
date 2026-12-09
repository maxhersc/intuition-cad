# Removing the object-specific tools — design note

> **2026-12-09:** The status line below predates the removals this note records later (each **Removed:** paragraph); the pipeline it names was removed on 2026-11-29 (`PIPELINE_REMOVAL.md`).

**Status: proposal, 2026-10-23. Nothing is built.** This is your top
priority (Linear MAX-23). Written to be answered (section 8) before any code;
the removal then lands as small ordered commits.

## 1. The rule

Intuition CAD keeps tools that are **operations**, **mechanisms** and
**features**, and removes tools that **make or lay out one particular kind of
object**.

| Keep | Remove |
|---|---|
| **Operations** that make any shape: extrude, revolve, shell, fillet, hole, pocket, boolean, pattern | **Object makers**: a tool whose job is "a box with a lid", "a mug handle", "a case for this device", "a vase body" |
| **Mechanisms** that recur in many objects: hinge, pin and socket, screw holes and counterbores, gears, joints | **Object layouts**: harness code that lays out a particular object for the agent (a Pi case's posts and port openings) |
| **Features** that apply to any body: ribs, flutes, perforations, grooves, text | **Object knowledge used as instructions**: per-family dimension tables and checks that assume what the object is (a mug's handle reach, a vase's foot) |

The test for anything not obviously on one side: **would it be used in
designs that are not that object?** A hinge is in boxes, doors, glasses cases
and laptops. `sweep_handle` is in mugs.

## 2. What real designs use

The 39 saved sessions with a recipe (main checkout,
`self_correction_logs/sessions/`, 2026-10-23) used these actions:

| Action | Entries | Designs |
|---|---|---|
| `user_parameters` | 43 | 39 |
| `face_pocket` | 34 | 5 |
| `fillet_edges` | 12 | 5 |
| `extrude_rectangle`, `hole` | 10 each | 5, 4 |
| `rod` | 8 | 2 |
| `combine` | 5 | 3 |
| `make_component` | 4 | 2 |
| **`enclosure`** | 3 | 3 |
| `chamfer_edges`, `shell_body` | 2 each | 2 each |
| `counterbore`, `revolve_outline` | 1 each | 1 each |
| **`revolve_curved_profile`** | 1 | 1 |

The object makers are barely used. What they cost is everything built
around them: the repairs, the harness layouts and the gate checks below,
roughly 3,000 lines in total.

## 3. The inventory

### 3.1 Catalog actions (`fusion_actions.py`, kernel `ops.py`)

| Action | Verdict | What covers it once it's gone |
|---|---|---|
| `enclosure` (box, lid, closure, screws, lip) | **Remove** | `extrude_rectangle` + `shell_body` + `extrude_outline` for the lid's lip + `counterbore` / `hole` for screws + `combine`. All exist today |
| `fitted_case` (shell round a device) | **Remove** | `extrude_rectangle` with `corner_r_mm` + `shell_body` + `face_pocket` for openings; later the parts library (MAX-22) places the device as a reference solid and `fit` measures it |
| `revolve_profile` (rim and foot diameters) | **Remove** | `revolve_outline` (radius and height stations), which exists |
| `revolve_curved_profile` (a vessel's bulge) | **Remove** | `revolve_outline` with more stations |
| `clear_void` (a vessel's interior) | **Remove** | `shell_body` with an open face, or a cut with `revolve_outline` |
| `sweep_handle` (a mug handle) | **Remove, after a general sweep exists** | A general `sweep(profile, path)`, which does **not** exist yet. Removing it first leaves no way to build a handle (section 5) |
| `hinge`, `pin_socket` | Keep | Mechanisms |
| `hole`, `counterbore`, `slot_cut`, `face_pocket`, `cut_pocket` | Keep | Operations; screws |
| `spur_gear`, `stack_gear`, `motion_link`, `joint`, `joint_limit`, `make_component`, `unfile_component` | Keep | Mechanisms and assembly |
| `gear_train`, `assemble_gears` | **Ask** (section 8) | A gear train is a mechanism, but `gear_train` also builds its own frame plate: half mechanism, half object |
| `radial_ribs`, `flute_band`, `perforate_surface`, `groove`, `emboss_text` | Keep | Features on any body. The ribs are being made to follow a curved body in another session (MAX-47) |
| `extrude_*`, `revolve_outline`, `loft`, `rod`, `shell_body`, `fillet_edges`, `chamfer_edges`, `combine`, `delete_bodies`, patterns, `angled_cut`, `user_parameters` | Keep | Operations. `loft` only joins two circles and is generalised by the core API later (MAX-26), not removed here |

### 3.2 Harness layouts and plan repairs (`plan_repair.py`, `pipeline.py`)

These lay out a particular object for the agent, which is the thing you
asked to remove. About 590 of `plan_repair.py`'s 1,992 lines.

| Code | What it does | Verdict |
|---|---|---|
| `_board_case_layout` | Turns a known board into case posts, pilot holes and port openings as literal steps | **Remove** |
| `_spec_opening_layout`, and the pipeline's `harness_actions`, `_harness_owns`, `_harness_twin` (`pipeline.py` around line 6700 and line 6834) | The harness cuts openings the spec places, and refuses the builder's own attempt at them | **Remove** |
| `_fitted_case_from_article`, `_mouth_of_fitted_case`, `_lip_is_the_retainer`, `_finished_by_fitted_case` | Repairs specific to `fitted_case` | **Remove** with it |
| `_enclosure_closes_the_rest`, `_rounded_by_enclosure`, `_box_rounding_said`, `_box_round_device`, `_closure_from_screw`, `_lid_is_on_top`, `_box_size_from_parameters`, `_cavity_from_pockets` | Repairs specific to `enclosure` | **Remove** with it |
| `_finish_before_hinge`, `_file_last`, `_mark_parameters`, `_ascii_minus`, `_parameters_from_strings`, `_bodies_named_as_slots`, `_box_at_its_corner`, `_block_at_its_corner`, `_corner_over_wall` | General plan hygiene: order, numbering, units, where a block's corner is | Keep. The last three are about any block, not boxes; to be renamed if their names mislead |
| `design_checks.board_case_note` and `_board_case_box_findings` | Tell the spec and the gate that a board's case must be `[enclosure]` | **Remove** |
| The device-case research searches (`pipeline.py` around line 3049: "ports connectors layout", "case cutout dimensions button camera") | Search wording for device cases | **Ask**: it's research, not a tool, but it's written for one kind of object |

### 3.3 Object knowledge in the checks (`design_checks.py`, `agents/design_knowledge.py`)

About 2,200 of `design_checks.py`'s 11,417 lines are written around
particular objects. This is **not a tool**, which is why it's listed
separately. It is object-specific all the same, and it's what the planner
and the gate argue with.

| Code | What it assumes | Verdict |
|---|---|---|
| `FAMILIES` (18: coffee mug, tumbler, bowl, vase, bottle, pen cup, coaster, knob, enclosure, wall hook, drawer pull, L-bracket, washer, spur gear, hinge, lid, bin, phone stand), `resolve_family`, `KNOWN_OBJECTS`, `SIGNATURE_MOVES` | A dimension range and "signature" features per object family | **Ask** |
| Vessel and family checks: capacity, floor, foot diameter, tip-prone, handle reach (`_handle_reach_findings`, `HandlePath`), signature and fidelity findings | That the part is a mug, vase or cup | **Ask** |
| Enclosure checks: `_enclosure_findings`, `_enclosure_slots`, `_enclosure_hand_screws_findings`, `_enclosure_redrill_findings`, `_enclosure_head_findings`, `_enclosure_lip_promise_findings` | That the part was made by `enclosure` | **Remove** with the action |
| Article and case checks: `_article_fit_findings`, `_release_findings`, `_notch_reach_findings`, `_mouth_findings`, `article_into_plan`, `place_on_article` | That something is held in a cavity: cases, holders, sleeves | **Ask**. This one is closer to a mechanism ("a thing fits in a cavity") than to an object |
| `BOARDS` (5 boards), `CONNECTORS` (11 connectors) | Real data, not a tool | Keep as data. It moves into the parts library (MAX-22) later; only the harness layout that used it goes now |
| Generic checks: minimum wall, overhang, joints and hinge order, filing order, parameter shape, dimensions pinned | Nothing about the object | Keep |

### 3.4 Prompts (`agents/`)

`designPlannerAgent.py`, `geometryAgent.py`, `requirementsAgent.py`,
`leadAgent.py`, `analysisAgent.py` and `design_knowledge.py`'s prompt text
describe the removed actions and families. Each removal deletes its prompt
text in the same commit. `test_contracts` already fails when a prompt
describes a tool `AGENT_TOOL_SPECS` doesn't allow. Whether it also catches a
prompt naming a catalog action that no longer exists is to be checked in
step 1, and a check added if not.

## 4. What it costs, honestly

- **The Pi 5 and Pi 4 cases** pass 83 of 83 and 92 of 92 checks today
  *because* of `_board_case_layout`. With it gone, the agent lays out posts
  and port openings itself, from research and `BOARDS`/`CONNECTORS` as data.
  On today's free NVIDIA model that will very likely regress. On a frontier
  model it may not; the baseline (MAX-38) is what tells. Until the parts
  library and `fit` exist (MAX-22, MAX-43), nothing measures the layout.
- **Mugs** need `sweep_handle` until a general sweep exists, hence its
  order in section 5.
- **Saved designs that no longer replay**: 3 saved recipes use
  `enclosure`, 1 uses `revolve_curved_profile`. Rewind, amend and the design
  files (`DESIGN_FILES.md`) replay recipes, so those four designs could no
  longer be edited by recipe. Section 8 asks whether to keep the removed ids
  as hidden replay-only functions or let those four go.
- **Tests**: `test_fitted_case` and `test_amend_board_case` go entirely.
  `test_design_checks` (16 references to the case code), `test_plan_repair`,
  `test_actions`, `test_kernel`, `test_selftest`, `test_knowledge_consistency`,
  `test_function_logic`, `test_contracts` and others lose the cases for removed
  code. A module that's deleted takes its assertion floor with it. A module
  that stays has its floor re-set to what still runs, with the reason in the
  commit, and is **never lowered just to pass**.
- **Notes that pin numbers**: `docs/notes/action-catalog.md` states the
  catalog's size and id list, and `test_contracts` checks it. They change
  together, in the same commit.

## 5. Order of work

Each step is its own commit, with the suite green and a live check on the
kernel. Removal is the last part of each step, after every reference is
listed in the commit message.

1. **Harness layouts and their gate.** Remove `_board_case_layout`,
   `_spec_opening_layout`, the pipeline's `harness_actions` path,
   `board_case_note` and `_board_case_box_findings`. Live check: a Pi 5 case
   on the kernel, recording what the agent now does on its own. This is the
   change you named, and the one with the biggest effect.
2. **`fitted_case`** and its four repairs and checks. Live check: the iPhone
   16 case brief.
3. **`enclosure`** and its eight repairs and five or six checks. Live check:
   the hinged box brief, whose lid is now built from operations.
4. **The vessel makers**: `revolve_profile`, `revolve_curved_profile`,
   `clear_void`, replaced by `revolve_outline` and `shell_body`. Live check: the
   vase brief.
5. **A general `sweep(profile, path)`**, then remove `sweep_handle`. Live
   check: a mug.
6. **The family knowledge, if you decide it goes** (section 8, questions 2
   and 3): `FAMILIES` and the vessel and family checks, and the prompt text
   about them.

Fusion is frozen (`CAD_BACKEND.md` §11), so removed actions lose their Fusion
templates with them and nothing new gets one.

## 6. Coordination with work already running

- **Ribs (MAX-47)** is changing `kernel/athena_kernel/surface.py`. Nothing
  here touches the surface features, so the two don't overlap.
- **Benchmark infrastructure (MAX-39, MAX-40)** adds new modules and a
  ledger column. No overlap.
- **Export (MAX-61)** touches `llm.py`, `tui.py`, `gui_bridge.py` and the app.
  Step 1 here touches `pipeline.py` and `plan_repair.py`. Merge whichever
  lands second onto the first.
- **The core API (MAX-26)** is the long-term replacement for all of
  this. This note removes the object tools now with the operations that
  already exist, and doesn't wait for it.

## 7. How it is measured

- **Before step 1**, run the Pi 5, iPhone 16, hinged box and vase briefs from
  `BASELINE_BRIEFS.md` on the kernel with today's pipeline, and score them.
  That's the before. Pass rate and time per brief go in the ledger.
- **After each step**, the same brief again. A step may lower a family's
  score; what it must not do is make the family impossible to build. A
  family that can no longer be built at all stops the removal until the
  operation that covers it exists.
- The suite as always. Every check that changes is broken on purpose to
  confirm its test still fails.

## 8. Questions for you

1. **Replay of old designs.** Keep the removed ids as hidden, replay-only
   functions (never shown to the agent) so the four saved designs that use
   them still replay? Or let those four go?
2. **Family knowledge** (section 3.3): remove `FAMILIES`, the vessel and
   family checks and their prompt text too, in step 6? Or keep them as checks
   while the tools go?
3. **Article and case fit checks**: do they count as a mechanism ("a thing
   fits in a cavity") and stay, or as case-specific and go?
4. **`gear_train` and `assemble_gears`**: keep as mechanisms, or keep only
   `spur_gear` / `stack_gear` and let the agent build frames from operations?
5. **The device-case research searches**: keep, or make them general?
6. **Regression tolerance**: is it acceptable for the Pi cases to get worse
   on today's NVIDIA model, if the frontier models do fine without the
   layout? Or should step 1 wait for the baseline result on a frontier model?

## 9. Not verified

- The line counts are estimates from a name-based scan of definitions, not a
  reading of every function.
- Whether existing operations really cover `enclosure` and `fitted_case`
  in practice. They cover them on paper. The live checks in section 5 are
  what show it.
- How the Pi 5 case does without `_board_case_layout`, on any model.
- That nothing else in `pipeline.py` relies on `harness_actions` beyond the
  lines named. Step 1's reference list is where that gets settled.

## 10. Step 1 done (2026-10-24)

Removed: `plan_repair._board_case_layout` and `_spec_opening_layout`, the
pipeline's `harness_actions` path, `design_checks.board_case_note`,
`_board_case_box_findings`, `spec_openings_from_layout` and
`opening_pocket_args`, and the prompt text that promised the harness did
these. Kept as data: `BOARDS`, `CONNECTORS`, `board_named`. `test_contracts`
now also fails when a prompt names a `[marker]` that is not a catalog action
(it did not before).

Live check, "make a case for a pi5", kernel backend, `nvidia/nemotron-3.5-super-vl-120b-a12b`,
scored with `benchmark/sheets/examples/pi5-case.json` (7 measured items):

| | before (3e80f46) | after (ef0aac9) |
|---|---|---|
| items passed | 7 of 7 | 2 of 7 (3 could not be measured, 2 failed) |
| bodies built | 2 | 2 |
| run time | 66 min working | 130 min working (one planner call took 64 min) |
| tokens (the run that built it) | 561,742 | 215,433 |

After, the board could not be placed in the case at all (it rests on the
walls or intersects the part), one wall is 0.04 mm thick, and the lid seats.
One run each, on a gateway that returned HTTP 500 and timeouts on four of the
runs started, so the time and token columns say little; the pass rate is the
finding. It is the regression section 4 predicted: the agent now lays out
posts and ports itself and does not manage it on this model. It still builds
a case.

## 11. Step 2 done (2026-10-27)

Removed: the `fitted_case` catalog action (and its Fusion expansion), the four
`plan_repair` repairs written for it (`_fitted_case_from_article`,
`_mouth_of_fitted_case`, `_lip_is_the_retainer`, `_finished_by_fitted_case`),
`design_checks._fitted_case_findings`, `fitted_case_of`, `fitted_cases` and
`FITTED_SNAP_LIP_MM`, the fitted-case branches of the cavity, finishing and
release checks, the planner's "ONE [fitted_case] step" paragraphs, and
`tests/test_fitted_case.py`. The catalog is 42 actions. `ops.py` had nothing
to remove: `fitted_case` was an `expand=` action over `extrude_rectangle` and
`fillet_edges`. No saved session's recipe mentions it. Kept, undecided
(section 8, question 3): `_article_fit_findings`, `_release_findings`,
`_notch_reach_findings`, `_mouth_findings`, `article_into_plan`,
`place_on_article`; `_release_findings` only lost its exemption for a
`fitted_case` lip.

Live check, the iPhone 16 case brief, kernel backend,
`nvidia/nemotron-3.5-super-vl-120b-a12b`, one run each:

| | before (3e97ff4) | after (9195be0) |
|---|---|---|
| plan | `[fitted_case]` + 6 `face_pocket` + 2 `fillet_edges` | `extrude_rectangle` (R4) + `cut_pocket` + 6 `face_pocket` + 2 `fillet_edges` |
| bodies built | 1 (`Case`) | 1 (`CaseBlock`) |
| outside | 150.8 x 74.8 x 11 mm, corners R10 concentric with the phone | 151.4 x 75.4 x 10 mm, corners R4 |
| wall | 1.5 mm, 1.0 mm lip over the phone's edge | 1.5 mm, no lip (the plan said "screen lip" and built none) |
| openings | camera 38 x 38, USB-C 12.5 x 7, two speakers 25 x 5, two button slots 50 x 5 | camera 35 x 35, USB-C 12.5 x 7, two speakers 24 x 4, two button slots 50 x 5 |
| edges | R1.2 fillets | R0.5 top and bottom |
| gate | rejected once, passed on round 2 | rejected once, passed on round 2 |
| geometry review | 5 issues, accepted | "sealed top" D4 block on a part whose mouth is open (below), accepted |
| working time, tokens | 1,394 s, 405,988 | 3,811 s, 761,314 (planning 509,458 + build 251,856) |

The after case is a worse case and still a case: the phone's own rounded
outline and the snap lip are what `fitted_case` derived and the agent does not
derive for itself. Each of the two runs needed restarts first (before: two
planner timeouts and a 500; after: a timeout and four 500s at the build call,
two of them retried from the build stage by asking the lead), so the time and
token rows say little; a raised `AI_CAD_MODEL_TIMEOUT=1200` was used on the
last attempt of each.

**A kernel measurement fault this exposed.** The after run's reviewer blocked
the case with "no opening in its top face — the cavity is SEALED" (D4) while
the builder's own state showed a 10,744 mm2 mouth. Reproduced in the kernel:
block 151.4 x 75.4 x 10 R4, pocket 148.4 x 72.4 x 8.5, then
`fillet_edges(radius_mm=0.5, where="top")` takes `top_opening_mm2` from
10744.16 to 0.0, and R0.6 does the same. The fillet splits the 1.5 mm rim's
flat top into four separate planar faces, none a ring, and
`state.top_opening_mm2` reads the one largest top face and finds no inner
wire. It predates this change; `fitted_case` hid it with a wider rim. Not
fixed here.

## 12. A general sweep exists (2026-10-27, MAX-26)

Step 5 is no longer blocked: `sweep` (kernel-only) carries a circle, rectangle
or outline along a spline, polyline or arc path as a new body, a join or a cut,
with the volume checked against profile area x path length. A mug handle is a
circle swept along an arc whose ends are sunk into the wall (`join`).

## 13. Step 5 done: `sweep_handle` removed (2026-10-27, MAX-26)

Removed: the `sweep_handle` catalog action and its Fusion template (Fusion's
frozen set is 41), the kernel operation, `design_checks._body_making_actions`'s
hand-written entry (`sweep` is tagged `body`), the prompt line that named it,
`fusion_selftest`'s fixture, and every test that executed its template (57
assertions of `test_actions`, whose floor is re-set from 1541 to the 1608 that
now run; the same sections' `test_selftest` fixture checks). The tests that
stay were re-pointed at `sweep`: `test_kernel` builds a swept loop whose ends
breach the cavity and `clear_void` takes back what reached it;
`test_kernel_pipeline`'s mug plan sweeps a Ø11 arc. Reference list (the files
that named it): `fusion_actions.py`, `kernel/athena_kernel/ops.py`,
`design_checks.py`, `agents/design_knowledge.py`, `fusion_selftest.py`,
`tests/test_{actions,backend,contracts,design_checks,fusion_freeze,kernel,
kernel_pipeline,selftest}.py`, `CLAUDE.md`, `README.md`, `CAD_BACKEND.md`,
`docs/notes/action-catalog.md` (the count, the id list, two prompt-size
figures, and 14 history mentions that no longer read as live action ids).
`test_contracts` fails on a backticked `*_handle` that is not an action, which
is how the last of those were found.

`loft` was generalised in the same change: `ops.loft` is now two circles
through `loft_sections`.

**Saved designs.** One saved session in `self_correction_logs/sessions` mentions
`sweep_handle` (a process test file, not a design). No hidden replay-only shim
was kept (section 8, question 1): a recipe that names it fails on open with the
step named, and the file is left untouched.

**Live check, the mug brief**, kernel backend, `nvidia/nemotron-3.5-super-vl-120b-a12b`,
"Design a coffee mug: 85 mm diameter, 95 mm tall, 3 mm walls, with a comfortable
D-shaped handle.", one run each, same machine, `caffeinate -is`, lid open:

| | before (7c4a4ee, `sweep_handle`) | after (`sweep`) |
|---|---|---|
| handle | `sweep_handle` (arc, Ø section) | `sweep` of a D-shaped outline along a spline, joined, then `clear_void` |
| gate | rejected 4 times (replan 4 of 4), passed after one repair | rejected once, passed on round 2 |
| build | 15 steps, 14 scripts, 3 failures | 13 steps, 12 scripts, 3 failures; step 7 (R1.5 fillet at the handle junctions) refused by the kernel and set aside |
| geometry review | passed | 1 issue: the missing junction fillet |
| bodies | 1 | 1 (genus 1: the handle is a loop) |
| working time, tokens | 3,220 s, 690,243 | 2,101 s, 456,342 |

One run each on a slow gateway, so the time and token rows say little; what the
runs show is that a mug with a swept handle is built without the object tool,
and what it cost: the fillet where a swept bar meets the wall is refused by the
kernel ("the kernel could not fillet 14 edges ... 0.2 mm does take all 14").

**A fault this exposed, fixed.** The first "after" attempt was blocked by the
design gate for "a Ø60 bar": `design_checks._handle_geometry` searched the whole
plan for a section diameter, and the plan's handle was a 12 x 12 square while
its foot recess said "a centred Ø60 circle". The handle's own step is searched
first now and a square there ends the search (`test_design_checks`, two cases,
both broken on purpose). The same whole-plan search had been reading a
revolve step's "Ø85 profile" as a handle section in one fixture, which hid a
too-closed arc there. The handle checks as a whole (`HandlePath`, the opening,
reach and bite arithmetic) are still written around the old action's prose
and still belong to question 2 of section 8.

## 14. Still not done (2026-10-27)

Step 3 (`enclosure`) is done, section 15. Step 4 (`revolve_profile`,
`revolve_curved_profile`, `clear_void`) is done in section 16. Step 6 and questions 1-6 of section 8 are
unanswered. `emboss_text`, `rod`, `extrude_ellipse`, `extrude_polygon`,
`extrude_outline` and the revolves were not re-implemented on the core:
`extrude_ellipse` has a `rotate_deg` the profile does not, and each of the
others carries guards and refusal texts that tests, recipes and
`face_origin` read; moving them would change those messages for no new
capability.

## 15. Step 3 done: `enclosure` removed (2026-10-28)

Removed: the `enclosure` catalog action and its Fusion expansion (Fusion's
frozen set is 40), `fusion_actions.enclosure_layout`,
`enclosure_head_problem` and the screw and head tables; eleven `plan_repair`
repairs; `design_checks`' enclosure checks and every check that could only read a
box through an `[enclosure]` step (`_enclosure_box` and the nine or so checks
built on it); the planner's "ONE [enclosure] step" paragraph and two sentences
of `design_knowledge`; the live-Fusion self-test cases; and their tests. The
full reference list, with counts per file, is in the commit message.
`ops.py` had no operation to remove: `enclosure` was an `expand=` action over
`extrude_rectangle`, `shell_body`, `combine`, `rod`, `hole` and `counterbore`.

Differences from section 3 worth knowing. The note counted eight repairs and
"five or six" checks; there were eleven repairs and about twenty checks, because
three repairs the note filed under "general hygiene" (`_box_at_its_corner`,
`_corner_over_wall`, `_bodies_named_as_slots`) act on an `enclosure` step only,
and the checks on a screwed box's bosses, openings, device fit and port heights
read the box size through the one `[enclosure]` reader. All gone with it.
Two checks that are not about an `enclosure` lost what they got from it:
`_board_hole_findings` and `_port_edge_findings` now read a board's posts alone.
Without a box size they cannot tell a board from the same board turned end for
end, so a port in a wall that is right for only one of the two turns is no
longer flagged. `_article_fit_findings` lost its "a box with a lid holds ALL of
its article" case, which only an `[enclosure]` step switched on.

**Saved designs.** One checked-in recipe names `enclosure`:
`tests/fixtures/pi5_case_20261014_000458.json`. It is recorded as the seven
general operations the step expanded into (22 entries become 28, same sizes).
No hidden replay-only shim (section 8, question 1): a saved recipe that names
it fails on open with the step named.

**Live check, the hinged box brief** (`BASELINE_BRIEFS.md` brief 4 in commit
dd57626: "A small hinged box for earrings and jewellery, 80 mm long x 60 mm wide
x 45 mm tall outside, with 2 mm walls and a pin hinge along the back edge. 3D
printed in PETG."), kernel backend, `nvidia/nemotron-3.5-super-vl-120b-a12b`,
one run each, `AI_CAD_MODEL_TIMEOUT=1200`:

| | before (bfd4a34, `enclosure`) | after (2f19a11) |
|---|---|---|
| plan | `[enclosure]` (lid 4) + detent `[extrude_profile]` + 3 `[fillet_edges]` + `[hinge]` + 3 `[make_component]` + `[joint]` + `[joint_limit]` | `[extrude_rectangle]` base + `[shell_body]` + `[extrude_rectangle]` lid + `[fillet_edges]` / `[chamfer_edges]` + `[hinge]` + 2 `[make_component]` + `[joint]` + `[joint_limit]` |
| gate | rejected once, passed on round 2 | rejected once, passed on round 2 |
| build | 19 steps, 18 scripts, 2 failures | 18 steps, 17 scripts, 1 failure (an R2 fillet refused, set aside) |
| bodies | 3: Base, Lid, Pin (all filed) | 3: Base, Lid, HingePin (the pin is not filed as a part) |
| size, with knuckles | 80 x 69.8 x 45.7 | 80 x 67.8 x 45.7 |
| joint | `LidHinge`, revolute | `LidHinge`, revolute |
| geometry review | 2 issues (a "handle" read off the knuckles, fillet radii), accepted as it stood | passed |
| working time, tokens | 3,829 s, 548,687 | 1,568 s, 424,825 |

With `enclosure` gone the agent builds the base block, shells it open at the top,
stands the lid plate on the rim and calls `hinge` on the pair: the hinged box is
buildable from the general operations. It did not build a lip or screw bosses,
which the brief does not ask for. Where it differs from the `enclosure` run is the
parts it was never given: it did not file the pin as a part, and the lid is 3 mm
where the earlier run chose 4. One run each on a gateway that returned
connection errors and took 15 to 60 minutes for a planner call, so the time and
token rows say little. A first "after" attempt (a second run) spent its 90
minute budget in planning, with planner calls of 1,000 s, and built nothing; it
was repeated with `AI_CAD_MAX_RUN_SECONDS=14400`, which is the run in the table.
No acceptance sheet exists for this brief, so none of this was scored: the sizes
above are read from the replayed `.athena` files.

## 16. Step 4 done: the vessel makers removed (2026-10-28)

Removed: the `revolve_profile`, `revolve_curved_profile` and `clear_void`
catalog actions with their Fusion templates (Fusion's frozen set is 37) and their
kernel operations in `ops.py`; the planner-note text and error strings that routed
to them (`loft`, `extrude_polygon`, `revolve_outline`, `shell_body`'s refusal, the
knowledge's "SUBTRACT THE NEGATIVE" move, the builder prompt's batch example, now a
three-station `revolve_outline`); `design_checks._POCKET_STEP`'s `clear_void`
alternative; the live-Fusion self-test fixtures (every `revolve_profile` and
`revolve_curved_profile` fixture is now a `revolve_outline`, the one `clear_void`
step is gone); and their tests (four whole sections of `test_actions`, the swept
loop's `clear_void` checks, the curved-profile weighing checks). There was no
`plan_repair` or gate check written for them: the vessel family checks that read a
mug's or vase's profile belong to question 2 of section 8 and were not touched.
`revolve_outline` already had the `body` and `vessel` tags, so the catalog's derived
lists (`_stands_at_actions`, the body-makers) needed nothing.

**What is weaker.** (1) A plain straight taper is a three-station outline now
(`revolve_outline` needs at least three stations as an action; the kernel
operation takes two), so a planner that used to state a rim and a foot diameter
states a middle station too. (2) `clear_void` carried guards no other action has:
the void must start above the floor, a blind cut must not add a hole through the
part, and what intruded into the cavity is reported. A cavity is now `shell_body`
or a second `revolve_outline` taken off with `combine` cut, and `combine` does
not check any of those. (3) The finding that names the body-makers that take a
start height (`_stands_at_actions`) lists one fewer. (4) The kernel `shell_body`
refusal text now names `revolve_outline`; no test provokes that failure, so the
wording is untested. (5) `revolve_outline` has no spline option: the
spline variant of the curved profile is gone.

**Saved designs.** `self_correction_logs/sessions` was not searched again; the
checked-in recipes (`tests/fixtures`) name none of the three. No hidden
replay-only shim (section 8, question 1): a saved recipe that names one fails on
open with the step named.

**Live check, the vase brief** (BASELINE_BRIEFS.md brief 1: "A flower vase about
200 mm tall that bulges out in the middle and narrows towards the neck, with 12
vertical ribs on the outside running most of its height. It must hold water. 3D
printed in PLA."), kernel backend, `nvidia/nemotron-3.5-super-vl-120b-a12b`, one
run each, `AI_CAD_MODEL_TIMEOUT=1200`, `AI_CAD_MAX_RUN_SECONDS=14400`:

| | before (89e438b) | after |
|---|---|---|
| silhouette | `revolve_curved_profile`, one arc from a Ø70 foot to a Ø45 rim | `revolve_outline` `30,0; 45,100; 24.5,200`: three stations, straight runs, a kink at the belly |
| cavity | `shell_body` open at the top | `shell_body` open at the top |
| ribs | one `flute_band` raised, 12 ribs z 20 to 170 | two `radial_ribs` bands, 12 ribs each, z 20 to 100 and 100 to 180 |
| finishing | two `fillet_edges` (rim, base) | one `fillet_edges` (rim and base together) |
| gate | rejected once, passed round 2 | rejected once, passed round 2 |
| build | 9 steps, 9 scripts, 1 failure | 6 steps, 6 scripts, 0 failures |
| bodies | 1; 91.2 x 91.2 x 200 mm, 107.2 cm3, no hole through it | 1; 93.0 x 93.0 x 200 mm, 106.2 cm3, no hole through it |
| geometry review | passed | passed |
| working time, tokens | 1,330 s, 380,689 | 2,484 s, 277,072 |

The vase is buildable without the three actions, and both runs pass the checks
they were given. The after silhouette is a polyline: the agent did not use the
station bulge that `revolve_outline` offers, so the "bulge" is a corner at the
middle station where the before run had an arc. One run each on a slow gateway
(planner calls of 760 s and 210 s): the time and token rows say little. No
acceptance sheet exists for this brief, so none of this was scored; sizes are read
from the replayed recipes (the before recipe replayed with the code before this
step, the after recipe with this step's). Both runs also hit a separate fault: the
`.athena` file name is built from the plan's long part name, and the first run's
was too long for the file system (`File name too long`), so that design was not
saved. Not fixed here.

## 17. Still not done (2026-10-28)

Step 6 and questions 1-6 of section 8 remain. `gear_train` is still a frame plate
and a mechanism in one action (question 4). The vessel family knowledge
(`FAMILIES`, the foot, handle and capacity checks) is untouched.

## 18. The audit, and the tools that were missing (2026-11-11)

The owner asked for every tool to be general ("an extrude tool is good, a case
maker is not") and for the agents to have every tool they need. With Fusion
removed the same day, the catalog is the kernel's 51 actions, and each was put
to section 1's test.

**No object maker is left.** The four that were (`enclosure`, `fitted_case`,
the vessel makers, `sweep_handle`) went in steps 2 to 5. What remains is
operations, features and mechanisms:

- **Mechanisms kept: `hinge`, `pin_socket`, `gear_train`, `assemble_gears`,
  `spur_gear`, `stack_gear`, `motion_link`, `joint`, `joint_limit`.**
  `gear_train` was question 4. It stays, as a mechanism: a meshing train is in
  gearboxes, clocks, winches and toys, and its plate is the axles' frame, which
  `frame_body` replaces with the user's own. The record is why it was built:
  every one of the 15 gear plans composed by hand got a different piece wrong
  (`design_checks._gear_train_findings`). The owner may still rule otherwise.
- **Features on any body of revolution kept: `flute_band`, `radial_ribs`,
  `perforate_surface`, `groove`.** Their purposes name grips and shoulders as
  examples; the operations know nothing of the object.
- **Narrower duplicates kept, as operations:** `hole` / `counterbore` beside
  `drill`, `cut_pocket` beside `face_pocket` and `extrude_profile`,
  `emboss_text` beside `text_on_face`, `loft` beside `loft_sections`,
  `extrude_ellipse` beside `extrude_profile`, `angled_cut` beside `split`.
  Each is general; folding them into the core actions would cost every saved
  recipe that names them (no replay shim, section 15), so it is left for a
  decision of its own.

**Added, because no action or combination reached them:**

| Action | What it makes | Why it was missing |
|---|---|---|
| `primitive` | sphere, cone or frustum, torus; new, join or cut | each could only be drawn as a revolve by hand |
| `scale_body` | a body bigger or smaller, by one factor or per axis, in place or as a copy | nothing could resize a part at all |
| `helix` | a section round a helix: springs, coils, external and internal threads | `design_knowledge` told the planner threads CANNOT BUILD; it now says how |

All three are kernel operations in `kernel/athena_kernel/core.py`, driven on
the real kernel by `tests/test_kernel_solids.py` (a spring, an M8-like thread
joined onto a rod and one cut into a nut, every primitive against its
arithmetic). One finding while testing: a thread whose base only touches the
rod is refused by the join's own guard, so the planner note puts the base
0.13 x size inside it.

**The one agent's tools** gained `measure` (the six read-only kernel
measurements, which only the acceptance list could reach before) and `look`
(a render of the part, as an image block in the tool result, so the model can
judge proportion). The MCP server keeps its own `render` in place of `look`.

Not verified: any of this in a live model run.
